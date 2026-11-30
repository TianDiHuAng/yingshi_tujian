# -*- coding: utf-8 -*-
"""多源影视图鉴 API v2（只读，不干扰后台采集写入）"""
import os, sys, sqlite3, json, time, re, hashlib, urllib.request, urllib.parse
from typing import Optional, List
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DB_PATH, IMG_BASE, ROOT

CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_t2s = None


def t2s(s: str) -> str:
    """繁体转简体；未安装 opencc 时原样返回"""
    global _t2s
    try:
        if _t2s is None:
            from opencc import OpenCC
            _t2s = OpenCC("t2s")
        return _t2s.convert(s)
    except Exception:
        return s

IMG_SIZES = {"poster": "w342", "poster_l": "w500", "backdrop": "w780", "profile": "w185", "original": "original"}
app = FastAPI(title="全网影视图鉴 API v2")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_db = {"conn": None, "ts": 0}
_TAGS_CACHE = {"data": None, "ts": 0}


def conn():
    now = time.time()
    if _db["conn"] is None or now - _db["ts"] > 300:
        try:
            if _db["conn"]:
                _db["conn"].close()
        except Exception:
            pass
        c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA query_only=1")
        _db["conn"] = c
        _db["ts"] = now
    return _db["conn"]


_DOUBAN_HOSTS = ("doubanio.com", "douban.com")
_IMG_CACHE = os.path.join(ROOT, "data", "cache", "img")


def img(path, kind="poster"):
    """封面地址：TMDB 相对路径拼 CDN；豆瓣图床外链被反爬(418)，改走本地代理缓存"""
    if not path:
        return None
    if path.startswith("http"):
        if any(h in path for h in _DOUBAN_HOSTS):
            return "/img/douban?u=" + urllib.parse.quote(path, safe="")
        return path
    return IMG_BASE + IMG_SIZES.get(kind, "w342") + path


_PCACHE = {}


def name_profile(c, name):
    """同名人物头像兜底：多源导入会产生同名 person 记录，取任意有头像的同名记录"""
    if not name:
        return None
    if name in _PCACHE:
        return _PCACHE[name]
    try:
        r = c.execute("""SELECT profile_path FROM persons WHERE name=? AND profile_path IS NOT NULL
            AND profile_path<>'' LIMIT 1""", (name,)).fetchone()
        v = r[0] if r else None
    except Exception:
        v = None
    if len(_PCACHE) > 200000:
        _PCACHE.clear()
    _PCACHE[name] = v
    return v


def r2d(r):
    return {k: r[k] for k in r.keys()}


LIST_FIELDS = """id, tmdb_id, media_type, category, title, title_zh, title_zh_s, original_title, year, release_date,
    origin_country, country_name, runtime, season_count, episode_count, status, overview,
    poster_path, backdrop_path, vote_average, vote_count, popularity,
    imdb_id, imdb_rating, imdb_votes, douban_id, douban_score, douban_votes,
    bangumi_id, bangumi_score, bangumi_rank, anilist_id, anilist_score,
    is_anime, source_count, sources, tags"""

HOT_ORDER = "COALESCE(NULLIF(popularity,0), COALESCE(imdb_votes,0)/1000.0) DESC"

# 组合筛选：可排序字段（白名单，杜绝 SQL 注入）
SORT_FIELDS = {
    "imdb": ["imdb_rating", "imdb_votes"],
    "douban": ["douban_score", "douban_votes"],
    "bgm": ["bangumi_score", "bangumi_rank"],
    "rating": ["vote_average", "vote_count"],
    "votes": ["imdb_votes"],
    "year": ["year"],
    "popularity": ["popularity"],
    "updated": ["updated_at"],
}
TAGS_MODE_ALL = ("all", "and", "every")


def _parse_list(v):
    """把 "a,b" / ["a","b"] 统一解析为去空去重的列表"""
    if v is None:
        return []
    if isinstance(v, (list, tuple, set)):
        raw = list(v)
    else:
        raw = re.split(r"[,;|、，]+", str(v))
    out = []
    for x in raw:
        s = str(x).strip()
        if s and s not in out:
            out.append(s)
    return out


def _tags_clause(tags, mode="any"):
    """标签多值条件：tags 字段为逗号分隔文本，用 ',tags,' 包裹做整词匹配"""
    tl = _parse_list(tags)
    if not tl:
        return None, []
    parts, args = [], []
    for tg in tl:
        norm = tg.replace(" ", "")
        parts.append("(COALESCE(tags,'') <> '' AND (',' || REPLACE(tags,' ','') || ',') LIKE ?)")
        args.append("%," + norm + ",%")
    joiner = " AND " if str(mode or "").lower() in TAGS_MODE_ALL else " OR "
    return "(" + joiner.join(parts) + ")", args


def _order_by(sort, order=None):
    """构造 ORDER BY：支持 asc/desc；空值恒排最后"""
    s = (sort or "hot").strip().lower()
    direction = "ASC" if str(order or "").strip().lower() in ("asc", "ascend", "up") else "DESC"
    if s in ("hot", "relevance"):
        if direction == "DESC":
            return HOT_ORDER
        return "COALESCE(NULLIF(popularity,0), COALESCE(imdb_votes,0)/1000.0) ASC"
    cols = SORT_FIELDS.get(s)
    if not cols:
        return HOT_ORDER
    expr = []
    for col in cols:
        expr.append("(%s IS NULL) ASC" % col)
        d = direction
        if col == "bangumi_rank":      # 排名越小越好，方向取反
            d = "DESC" if direction == "ASC" else "ASC"
        expr.append("%s %s" % (col, d))
    expr.append(HOT_ORDER)             # 稳定兜底
    return ", ".join(expr)


# ---------- 职务中文化 ----------

JOB_CN = {
    "actor": "演员", "director": "导演", "writer": "编剧", "producer": "制片人",
    "voice_actor": "配音", "author": "原著", "screenplay": "编剧", "story": "故事",
    "executive producer": "执行制片", "novel": "原著小说", "book": "原著",
    "adaptation": "改编", "original story": "原创故事", "characters": "角色",
    "original film writer": "原作编剧", "comic book": "原著漫画",
}


def job_cn(role_type=None, job=None, character=None):
    """credits 英文职务 -> 中文展示名；有角色名时优先显示角色名"""
    if character:
        return str(character)
    for key in (job, role_type):
        if not key:
            continue
        k = str(key).strip().lower()
        return JOB_CN.get(k, str(key))
    return ""


# ---------- 检索：拼音首字母 / 全拼 / 中文 ----------

def _score_order(term):
    """相关性排序表达式（匹配度优先，其次按用户选择的排序）"""
    t_s = t2s("".join(CJK.findall(term))) or t2s(term)
    expr = ("CASE WHEN title_zh_s = ? OR title_zh = ? OR title = ? THEN 0 "
            "WHEN title_zh_s LIKE ? OR title_zh LIKE ? OR title LIKE ? THEN 1 "
            "WHEN COALESCE(title_zh_s,'') LIKE ? OR COALESCE(title_zh,'') LIKE ? "
            "OR COALESCE(original_title,'') LIKE ? OR COALESCE(english_title,'') LIKE ? THEN 2 "
            "ELSE 3 END ASC, ")
    pargs = [t_s, term, term, t_s + "%", term + "%", term + "%",
             "%" + t_s + "%", "%" + term + "%", "%" + term + "%", "%" + term + "%"]
    return expr, pargs


def _q_tokens(term):
    low = term.lower()
    toks = [x for x in re.split(r"[^0-9a-z]+", low) if x]
    return low, toks


def _search_fast(term):
    """快速路径：中文按字短语走 FTS，英文/拼音走 FTS 前缀（title_py1 无分隔，gtjr -> gtj* / gtjr*）"""
    parts, pargs = [], []
    cjk = "".join(CJK.findall(term))
    if cjk:
        phrase = " ".join(list(t2s(cjk)))
        parts.append("id IN (SELECT rowid FROM titles_fts_zh WHERE titles_fts_zh MATCH ?)")
        pargs.append('"' + phrase + '"')
    low, toks = _q_tokens(term)
    if toks and all(ord(ch) < 128 for ch in low):
        fts = [x + "*" for x in toks[:4] if x not in ("and", "or", "not", "near")]
        if fts:
            parts.append("id IN (SELECT rowid FROM titles_fts WHERE titles_fts MATCH ?)")
            pargs.append(" OR ".join(fts))
    if not parts:
        return None
    return "(" + " OR ".join(parts) + ")", pargs


def _search_like(term):
    """兜底路径：中文字串 / 拼音首字母连续（子串）匹配，兼容全拼与大小写"""
    low, toks = _q_tokens(term)
    cjk = "".join(CJK.findall(term))
    ors, pargs = [], []
    for x in (toks or [low])[:4]:
        if not x:
            continue
        ors.append("(COALESCE(title_py1,'') LIKE ? OR COALESCE(title_py,'') LIKE ? "
                   "OR COALESCE(title,'') LIKE ? OR COALESCE(original_title,'') LIKE ? "
                   "OR COALESCE(english_title,'') LIKE ?)")
        pargs += ["%" + x + "%", "%" + x + "%", "%" + x + "%", "%" + x + "%", "%" + x + "%"]
    if cjk:
        ors.append("(COALESCE(title_zh_s,'') LIKE ? OR COALESCE(title_zh,'') LIKE ? OR title LIKE ?)")
        pargs += ["%" + cjk + "%"] * 3
    if not ors:
        return None
    return "(" + " OR ".join(ors) + ")", pargs


@app.get("/api/stats")
def stats():
    c = conn()
    q1 = c.execute("""SELECT count(*) total,
        sum(case when media_type='movie' then 1 else 0 end) movies,
        sum(case when media_type='tv' then 1 else 0 end) tvs,
        sum(case when category='动漫动画' then 1 else 0 end) animes,
        sum(case when poster_path is not null and poster_path<>'' then 1 else 0 end) posters,
        sum(case when title_zh is not null and title_zh<>'' then 1 else 0 end) zh_titles,
        sum(case when imdb_rating is not null then 1 else 0 end) imdb_rated,
        sum(case when douban_score is not null then 1 else 0 end) douban_rated,
        sum(case when bangumi_score is not null then 1 else 0 end) bgm_rated,
        sum(case when anilist_score is not null then 1 else 0 end) al_rated,
        min(year) ymin, max(year) ymax FROM titles WHERE COALESCE(is_stub,0)=0""").fetchone()
    out = r2d(q1)
    try:
        out["stub_hidden"] = c.execute("SELECT count(*) FROM titles WHERE COALESCE(is_stub,0)=1").fetchone()[0]
    except Exception:
        out["stub_hidden"] = 0
    try:
        out["persons"] = c.execute("SELECT count(*) FROM persons").fetchone()[0]
        out["credits"] = c.execute("SELECT count(*) FROM credits").fetchone()[0]
    except Exception:
        pass
    return out


@app.get("/api/filters")
def filters():
    c = conn()
    genres = [r2d(r) for r in c.execute("""SELECT g.id genre_id, COALESCE(g.name_cn, g.name_en) name, count(tg.title_id) cnt
        FROM genres g LEFT JOIN title_genres tg ON tg.genre_id=g.id
        GROUP BY g.id ORDER BY cnt DESC""")]
    countries = [r2d(r) for r in c.execute("""SELECT COALESCE(NULLIF(country_name,''), origin_country) name, count(*) cnt
        FROM titles WHERE COALESCE(NULLIF(country_name,''), origin_country) IS NOT NULL
          AND COALESCE(NULLIF(country_name,''), origin_country)<>''
          AND COALESCE(is_stub,0)=0
        GROUP BY 1 ORDER BY cnt DESC LIMIT 80""")]
    yr = c.execute("SELECT min(year), max(year) FROM titles WHERE year>1900").fetchone()
    cats = [r2d(r) for r in c.execute("SELECT category, count(*) cnt FROM titles WHERE COALESCE(is_stub,0)=0 GROUP BY 1 ORDER BY cnt DESC")]
    return {"genres": genres, "countries": countries, "years": {"min": yr[0], "max": yr[1]}, "categories": cats}


@app.get("/api/titles")
def titles(q: Optional[str] = None, category: Optional[str] = None, media_type: Optional[str] = None,
           country: Optional[str] = None, genre: Optional[str] = None, year_from: Optional[int] = None,
           year_to: Optional[int] = None,
           min_imdb: Optional[float] = None, max_imdb: Optional[float] = None,
           min_douban: Optional[float] = None, max_douban: Optional[float] = None,
           min_bgm: Optional[float] = None, max_bgm: Optional[float] = None,
           min_tmdb: Optional[float] = None, max_tmdb: Optional[float] = None,
           tags: Optional[str] = None, tags_mode: str = "any",
           source: Optional[str] = None, has_poster: bool = False,
           include_stub: bool = False,
           sort: str = "hot", order: Optional[str] = None, page: int = 1, size: int = 30):
    c = conn()
    size = max(1, min(size, 100))
    page = max(1, page)
    where, args = [], []
    # 默认屏蔽空壳条目（无海报+无中文名+无简介），可通过 include_stub=true 显式查看
    if not include_stub:
        where.append("COALESCE(is_stub,0)=0")
    if category:
        where.append("category = ?"); args.append(category)
    if media_type:
        where.append("media_type = ?"); args.append(media_type)
    if country:
        where.append("(country_name = ? OR origin_country = ?)"); args += [country, country]
    # 题材支持多值：genre=28 或 genre=28,12,16（OR 语义）
    gids = []
    for g in _parse_list(genre):
        try:
            gids.append(int(g))
        except (TypeError, ValueError):
            continue
    if gids:
        where.append("id IN (SELECT title_id FROM title_genres WHERE genre_id IN (%s))"
                     % ",".join("?" * len(gids)))
        args += gids
    # 年份区间
    if year_from is not None:
        where.append("year >= ?"); args.append(int(year_from))
    if year_to is not None:
        where.append("year <= ?"); args.append(int(year_to))
    # 评分下限 / 区间（空值不参与比较）
    for col, lo, hi in (("imdb_rating", min_imdb, max_imdb),
                        ("douban_score", min_douban, max_douban),
                        ("bangumi_score", min_bgm, max_bgm),
                        ("vote_average", min_tmdb, max_tmdb)):
        if lo is not None:
            where.append("%s IS NOT NULL AND %s >= ?" % (col, col)); args.append(float(lo))
        if hi is not None:
            where.append("%s IS NOT NULL AND %s <= ?" % (col, col)); args.append(float(hi))
    # 标签多值：tags=爽片,犯罪&tags_mode=all
    tclause, targs = _tags_clause(tags, tags_mode)
    if tclause:
        where.append(tclause); args += targs
    if source:
        where.append("COALESCE(sources,'') LIKE ?"); args.append("%" + source + "%")
    if has_poster:
        where.append("poster_path IS NOT NULL AND poster_path <> ''")
    # 按源排序时只保留该源确有评分的条目（否则无该源评分的百万级记录只会排在尾部空转翻页）
    _src_col = {"imdb": "imdb_rating", "douban": "douban_score", "bgm": "bangumi_score"}.get(
        (sort or "").strip().lower())
    if _src_col and not (q or "").strip():
        where.append("%s IS NOT NULL" % _src_col)
    order_sql = _order_by(sort, order)

    term = (q or "").strip()
    rel_expr, rel_args = ("", [])
    if term:
        rel_expr, rel_args = _score_order(term)

    def run(clause, cargs):
        conds = list(where)
        if clause:
            conds.append(clause)
        w = " WHERE " + " AND ".join(conds) if conds else ""
        a = list(args) + list(cargs)
        try:
            tot = c.execute("SELECT count(*) FROM titles" + w, a).fetchone()[0]
        except Exception as e:
            raise HTTPException(500, str(e))
        rs = c.execute("SELECT " + LIST_FIELDS + " FROM titles" + w + " ORDER BY " + rel_expr + order_sql
                       + " LIMIT ? OFFSET ?", a + rel_args + [size, (page - 1) * size]).fetchall()
        return tot, rs

    clause, cargs = (None, [])
    if term:
        fast = _search_fast(term)
        if fast:
            clause, cargs = fast
    total, rows = run(clause, cargs)
    if term and total == 0:
        # 前缀未命中时退回子串匹配（首字母连续 / 中文子串），兼容全拼与大小写
        lk = _search_like(term)
        if lk:
            total, rows = run(lk[0], lk[1])
    items = []
    for r in rows:
        d = r2d(r)
        d["poster"] = img(d.get("poster_path"))
        d["backdrop"] = img(d.get("backdrop_path"), "backdrop")
        items.append(d)
    applied = {k: v for k, v in {
        "q": q, "category": category, "media_type": media_type, "country": country,
        "genre": genre, "year_from": year_from, "year_to": year_to,
        "min_imdb": min_imdb, "max_imdb": max_imdb, "min_douban": min_douban, "max_douban": max_douban,
        "min_bgm": min_bgm, "max_bgm": max_bgm, "min_tmdb": min_tmdb, "max_tmdb": max_tmdb,
        "tags": tags, "tags_mode": tags_mode, "source": source, "has_poster": has_poster,
    }.items() if v not in (None, "", False)}
    if not tags:                      # tags_mode 仅在标签筛选生效时回显
        applied.pop("tags_mode", None)
    s_norm = (sort or "hot").strip().lower()
    if s_norm not in SORT_FIELDS and s_norm not in ("hot", "relevance"):
        s_norm = "hot"                # 非法排序字段统一回显生效值，避免前端回填脏值
    return {"total": total, "page": page, "size": size, "sort": s_norm, "order": (order or "desc"),
            "applied": applied, "items": items}


@app.get("/api/tags")
def tags(limit: int = 60):
    """高频标签（用于组合筛选的标签多选面板）；结果进程内缓存 10 分钟"""
    global _TAGS_CACHE
    now = time.time()
    if _TAGS_CACHE["data"] and now - _TAGS_CACHE["ts"] < 600:
        return _TAGS_CACHE["data"]
    c = conn()
    from collections import Counter
    cnt = Counter()
    n = 0
    for (raw,) in c.execute("SELECT tags FROM titles WHERE COALESCE(tags,'')<>''"):
        n += 1
        for t in str(raw).replace("，", ",").split(","):
            t = t.strip()
            if t:
                cnt[t] += 1
    data = {"tags": [{"tag": k, "cnt": v} for k, v in cnt.most_common(max(1, min(limit, 300)))],
            "sampled": n}
    _TAGS_CACHE = {"data": data, "ts": now}
    return data


@app.get("/api/title/{tid}")
def title_detail(tid: int):
    c = conn()
    r = c.execute("SELECT * FROM titles WHERE id = ?", (tid,)).fetchone()
    if not r:
        raise HTTPException(404, "not found")
    d = r2d(r)
    d["poster"] = img(d.get("poster_path"))
    d["backdrop"] = img(d.get("backdrop_path"), "backdrop")
    d["genres"] = []
    try:
        d["genres"] = [x[0] for x in c.execute(
            "SELECT COALESCE(g.name_cn,g.name_en) FROM title_genres tg JOIN genres g ON g.id=tg.genre_id WHERE tg.title_id=?",
            (tid,))]
    except Exception:
        pass
    d["ratings"] = []
    try:
        d["ratings"] = [r2d(x) for x in c.execute(
            "SELECT source, score, raw_score, scale, vote_count, rank_no, url FROM title_ratings WHERE title_id=?",
            (tid,))]
    except Exception:
        pass
    d["cast"] = []
    try:
        rows = [r2d(x) for x in c.execute("""SELECT p.id person_id,
            COALESCE(NULLIF(p.name_cn,''), p.name) name, p.name name_raw,
            c.role_type role, c.job, c.character,
            MIN(COALESCE(c.cast_order,999)) order_no, p.profile_path
            FROM credits c JOIN persons p ON p.id=c.person_id WHERE c.title_id=?
            GROUP BY p.id ORDER BY order_no LIMIT 90""", (tid,))]
        cast, seen = [], set()
        for x in rows:
            nm = (x.get("name") or "").strip()
            if not nm or nm in seen:
                continue
            seen.add(nm)
            pp = x.pop("profile_path", None) or name_profile(c, nm)
            x["profile"] = img(pp, "profile")
            x["role_cn"] = job_cn(x.get("role"), x.get("job"), x.get("character"))
            cast.append(x)
            if len(cast) >= 40:
                break
        d["cast"] = cast
    except Exception:
        pass
    d["seasons"] = []
    try:
        d["seasons"] = [r2d(x) for x in c.execute(
            "SELECT season_number, name, air_date, episode_count, poster_path FROM seasons WHERE title_id=? ORDER BY season_number",
            (tid,))]
    except Exception:
        pass
    d["episode_seasons"] = []
    d["episode_total"] = 0
    d["episodes"] = []
    try:
        d["episode_seasons"] = [{"season": r[0], "count": r[1]} for r in c.execute(
            "SELECT season_no, count(*) FROM title_episodes WHERE title_id=? GROUP BY season_no ORDER BY season_no", (tid,))]
        d["episode_total"] = sum(x["count"] for x in d["episode_seasons"])
        if d["episode_seasons"]:
            s0 = d["episode_seasons"][0]["season"]
            d["episodes"] = [r2d(x) for x in c.execute("""SELECT season_no, episode_no, name, air_date, year, runtime, rating, vote_count, image, summary
                FROM title_episodes WHERE title_id=? AND season_no=? ORDER BY episode_no LIMIT 200""", (tid, s0))]
    except Exception:
        pass
    return d


@app.get("/api/title/{tid}/episodes")
def title_episodes(tid: int, season: int = Query(...), limit: int = 300, offset: int = 0):
    c = conn()
    rows = c.execute("""SELECT season_no, episode_no, name, air_date, year, runtime, rating, vote_count, image, summary
        FROM title_episodes WHERE title_id=? AND season_no=? ORDER BY episode_no LIMIT ? OFFSET ?""",
                     (tid, season, min(limit, 500), offset)).fetchall()
    out = [r2d(x) for x in rows]
    for x in out:
        x["image"] = img(x.get("image"), "still")
    return {"season": season, "items": out}


@app.get("/api/persons")
def persons(q: str = Query(""), page: int = 1, size: int = 24, sort: str = "works"):
    c = conn()
    page = max(1, page)
    size = max(1, min(size, 60))
    kw = "%" + q.strip() + "%"
    if not q.strip():
        # 空查询：按姓名索引顺序浏览，避免全库 join 造成慢查询
        total = c.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
        rows = c.execute("SELECT p.id, COALESCE(NULLIF(p.name_cn,''), p.name) name, p.name name_raw, "
                         "p.name_en, p.gender, p.department, p.profile_path, "
                         "(SELECT count(DISTINCT title_id) FROM credits WHERE person_id=p.id) works, "
                         "COALESCE(p.popularity,0) popularity "
                         "FROM persons p ORDER BY p.name ASC LIMIT ? OFFSET ?",
                         [size, (page - 1) * size]).fetchall()
    else:
        base = (" FROM persons p LEFT JOIN credits c ON c.person_id=p.id "
                "WHERE p.name LIKE ? OR COALESCE(p.name_en,'') LIKE ? OR COALESCE(p.name_cn,'') LIKE ?")
        sql_args = [kw, kw, kw]
        total = c.execute("SELECT count(DISTINCT p.id)" + base, sql_args).fetchone()[0]
        order = {
            "works": "works DESC, COALESCE(p.popularity,0) DESC",
            "popularity": "COALESCE(p.popularity,0) DESC, works DESC",
            "name": "p.name ASC",
        }.get(sort, "works DESC, COALESCE(p.popularity,0) DESC")
        rows = c.execute("SELECT p.id, COALESCE(NULLIF(p.name_cn,''), p.name) name, p.name name_raw, "
                         "p.name_en, p.gender, p.department, p.profile_path, "
                         "count(DISTINCT c.title_id) works, COALESCE(p.popularity,0) popularity" + base
                         + " GROUP BY p.id ORDER BY " + order + " LIMIT ? OFFSET ?",
                         sql_args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = r2d(r)
        d["profile"] = img(d.pop("profile_path", None), "profile")
        items.append(d)
    return {"total": total, "page": page, "size": size, "items": items}


@app.get("/api/person/{pid}")
def person_detail(pid: int, limit: int = 120):
    c = conn()
    p = c.execute("SELECT * FROM persons WHERE id=?", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "not found")
    d = r2d(p)
    d["profile"] = img(d.pop("profile_path", None), "profile")
    limit = max(1, min(limit, 400))
    works, index = [], {}
    rows = c.execute("""SELECT t.id, t.title, t.title_zh, t.title_zh_s, t.original_title, t.year,
            t.media_type, t.category, t.poster_path, t.imdb_rating, t.douban_score, t.popularity,
            c.job, c.role_type, c.character, c.department, COALESCE(c.cast_order,999) order_no
        FROM credits c JOIN titles t ON t.id=c.title_id WHERE c.person_id=?
        ORDER BY COALESCE(t.popularity,0) DESC, order_no ASC LIMIT 400""", (pid,)).fetchall()
    for r in rows:
        x = r2d(r)
        tid = x["id"]
        label = job_cn(x.get("role_type"), x.get("job"), x.get("character"))
        if tid in index:
            w = index[tid]
            if label and label not in w["roles"]:
                w["roles"].append(label)
            continue
        if len(works) >= limit:
            continue
        x["poster"] = img(x.pop("poster_path", None))
        x["role"] = label
        x["roles"] = [label] if label else []
        index[tid] = x
        works.append(x)
    d["works"] = works
    try:
        d["work_count"] = c.execute(
            "SELECT COUNT(DISTINCT title_id) FROM credits WHERE person_id=?", (pid,)).fetchone()[0]
    except Exception:
        d["work_count"] = len(works)
    return d


@app.get("/api/ratings/top")
def top_ratings(source: str = "imdb", limit: int = 50):
    c = conn()
    lim = min(limit, 100)
    if source == "douban":
        sql = "SELECT " + LIST_FIELDS + " FROM titles WHERE douban_score IS NOT NULL ORDER BY douban_score DESC, COALESCE(douban_votes,0) DESC LIMIT ?"
    elif source in ("bangumi", "bgm"):
        sql = "SELECT " + LIST_FIELDS + " FROM titles WHERE bangumi_score IS NOT NULL AND COALESCE(bangumi_rank,0)>0 ORDER BY bangumi_score DESC, bangumi_rank LIMIT ?"
    else:
        sql = "SELECT " + LIST_FIELDS + " FROM titles WHERE imdb_rating IS NOT NULL AND COALESCE(imdb_votes,0)>=1000 ORDER BY imdb_rating DESC, imdb_votes DESC LIMIT ?"
    rows = c.execute(sql, (lim,)).fetchall()
    items = []
    for r in rows:
        d = r2d(r)
        d["poster"] = img(d.get("poster_path"))
        items.append(d)
    return {"items": items}


@app.get("/img/douban")
def img_douban(u: str):
    """豆瓣图床禁止外链（HTTP 418）：服务端带豆瓣 Referer 拉取，落盘缓存后回传"""
    if not u.startswith("http") or not any(h in u for h in _DOUBAN_HOSTS):
        raise HTTPException(400, "bad url")
    ext = os.path.splitext(urllib.parse.urlparse(u).path)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        ext = ".jpg"
    fn = os.path.join(_IMG_CACHE, hashlib.sha1(u.encode("utf-8")).hexdigest() + ext)
    if os.path.exists(fn) and os.path.getsize(fn) > 512:
        return FileResponse(fn, headers={"Cache-Control": "public, max-age=2592000"})
    try:
        os.makedirs(_IMG_CACHE, exist_ok=True)
        req = urllib.request.Request(u, headers={
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
            "Referer": "https://movie.douban.com/",
        })
        data = urllib.request.urlopen(req, timeout=20).read()
        if len(data) < 512:
            raise HTTPException(502, "empty image")
        with open(fn, "wb") as f:
            f.write(data)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "fetch failed")
    return FileResponse(fn, headers={"Cache-Control": "public, max-age=2592000"})


@app.get("/")
def index():
    p = os.path.join(ROOT, "web", "index2.html")
    if not os.path.exists(p):
        p = os.path.join(ROOT, "web", "index.html")
    return FileResponse(p)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8778, log_level="warning")
