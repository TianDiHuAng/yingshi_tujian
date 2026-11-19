# -*- coding: utf-8 -*-
"""多源影视图鉴 API v2（只读，不干扰后台采集写入）"""
import os, sys, sqlite3, json, time, re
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


def img(path, kind="poster"):
    if not path:
        return None
    if path.startswith("http"):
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
        min(year) ymin, max(year) ymax FROM titles""").fetchone()
    out = r2d(q1)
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
        GROUP BY 1 ORDER BY cnt DESC LIMIT 80""")]
    yr = c.execute("SELECT min(year), max(year) FROM titles WHERE year>1900").fetchone()
    cats = [r2d(r) for r in c.execute("SELECT category, count(*) cnt FROM titles GROUP BY 1 ORDER BY cnt DESC")]
    return {"genres": genres, "countries": countries, "years": {"min": yr[0], "max": yr[1]}, "categories": cats}


@app.get("/api/titles")
def titles(q: Optional[str] = None, category: Optional[str] = None, media_type: Optional[str] = None,
           country: Optional[str] = None, genre: Optional[int] = None, year_from: Optional[int] = None,
           year_to: Optional[int] = None, min_imdb: Optional[float] = None, min_douban: Optional[float] = None,
           min_bgm: Optional[float] = None, source: Optional[str] = None, has_poster: bool = False,
           sort: str = "hot", page: int = 1, size: int = 30):
    c = conn()
    size = max(1, min(size, 100))
    page = max(1, page)
    where, args = [], []
    if q and q.strip():
        term = q.strip()
        py_parts, py_args = [], []
        if term.isascii() and term.isalpha():
            t2 = term.lower()
            py_parts.append("(title_py LIKE ? OR title_py1 LIKE ?)")
            py_args = ["%" + t2 + "%", "%" + t2 + "%"]
        cjk = "".join(CJK.findall(term))
        if cjk:
            # 中文单字索引：按字切分短语匹配，支持 1-3 字快速检索
            phrase = " ".join(list(t2s(cjk)))
            where.append("id IN (SELECT rowid FROM titles_fts_zh WHERE titles_fts_zh MATCH ?)")
            args.append('"' + phrase + '"')
        elif len(term) >= 3:
            # trigram 全文索引：支持中文/英文/拼音子串匹配
            terms = ['"' + term.replace('"', '""') + '"']
            if py_parts:
                terms.append('"' + t2 + '"')
            where.append("id IN (SELECT rowid FROM titles_fts WHERE titles_fts MATCH ?)")
            args.append(" OR ".join(terms))
        else:
            like = "%" + term + "%"
            if term.isascii():
                where.append("(title LIKE ? OR COALESCE(original_title,'') LIKE ? OR COALESCE(english_title,'') LIKE ?)")
                args += [like, like, like]
            else:
                where.append("(COALESCE(title_zh_s,'') LIKE ? OR COALESCE(title_zh,'') LIKE ? OR title LIKE ?)")
                args += [like, like, like]
        if py_parts and len(term) < 3:
            where[-1] = "(" + where[-1] + " OR " + " OR ".join(py_parts) + ")"
            args += py_args
    if category:
        where.append("category = ?"); args.append(category)
    if media_type:
        where.append("media_type = ?"); args.append(media_type)
    if country:
        where.append("(country_name = ? OR origin_country = ?)"); args += [country, country]
    if genre:
        where.append("id IN (SELECT title_id FROM title_genres WHERE genre_id = ?)"); args.append(genre)
    if year_from:
        where.append("year >= ?"); args.append(year_from)
    if year_to:
        where.append("year <= ?"); args.append(year_to)
    if min_imdb:
        where.append("imdb_rating >= ?"); args.append(min_imdb)
    if min_douban:
        where.append("douban_score >= ?"); args.append(min_douban)
    if min_bgm:
        where.append("bangumi_score >= ?"); args.append(min_bgm)
    if source:
        where.append("COALESCE(sources,'') LIKE ?"); args.append("%" + source + "%")
    if has_poster:
        where.append("poster_path IS NOT NULL AND poster_path <> ''")
    w = (" WHERE " + " AND ".join(where)) if where else ""

    order = {
        "hot": HOT_ORDER,
        "imdb": "COALESCE(imdb_rating,0) DESC, COALESCE(imdb_votes,0) DESC",
        "votes": "COALESCE(imdb_votes,0) DESC",
        "year": "COALESCE(year,0) DESC, " + HOT_ORDER,
        "douban": "COALESCE(douban_score,0) DESC, COALESCE(douban_votes,0) DESC",
        "bgm": "CASE WHEN COALESCE(bangumi_rank,0)>0 THEN 0 ELSE 1 END, COALESCE(bangumi_score,0) DESC, COALESCE(bangumi_rank,999999)",
        "rating": "COALESCE(vote_average,0) DESC, COALESCE(vote_count,0) DESC",
    }.get(sort, HOT_ORDER)

    rel_args = []
    if q and q.strip():
        t_raw = q.strip()
        t_s = t2s("".join(CJK.findall(t_raw))) or t2s(t_raw)
        order = ("CASE "
                 "WHEN title_zh_s = ? OR title_zh = ? OR title = ? THEN 0 "
                 "WHEN title_zh_s LIKE ? OR title_zh LIKE ? OR title LIKE ? THEN 1 "
                 "WHEN COALESCE(title_zh_s,'') LIKE ? OR COALESCE(title_zh,'') LIKE ? "
                 "OR COALESCE(original_title,'') LIKE ? OR COALESCE(english_title,'') LIKE ? THEN 2 "
                 "ELSE 3 END ASC, " + order)
        rel_args = [t_s, t_raw, t_raw, t_s + "%", t_raw + "%", t_raw + "%",
                    "%" + t_s + "%", "%" + t_raw + "%", "%" + t_raw + "%", "%" + t_raw + "%"]

    try:
        total = c.execute("SELECT count(*) FROM titles" + w, args).fetchone()[0]
    except Exception as e:
        raise HTTPException(500, str(e))
    rows = c.execute("SELECT " + LIST_FIELDS + " FROM titles" + w + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                     args + rel_args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = r2d(r)
        d["poster"] = img(d.get("poster_path"))
        d["backdrop"] = img(d.get("backdrop_path"), "backdrop")
        items.append(d)
    return {"total": total, "page": page, "size": size, "items": items}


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
        rows = [r2d(x) for x in c.execute("""SELECT p.id person_id, p.name, c.role_type role, c.job, c.character,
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
def persons(q: str = Query(...), limit: int = 20):
    c = conn()
    rows = c.execute("""SELECT p.id, p.name, p.profile_path, count(c.id) works
        FROM persons p LEFT JOIN credits c ON c.person_id=p.id
        WHERE p.name LIKE ? GROUP BY p.id ORDER BY works DESC LIMIT ?""",
                     ("%" + q + "%", min(limit, 50))).fetchall()
    out = [r2d(r) for r in rows]
    for x in out:
        x["profile"] = img(x.pop("profile_path", None), "profile")
    return {"items": out}


@app.get("/api/person/{pid}")
def person_detail(pid: int):
    c = conn()
    p = c.execute("SELECT * FROM persons WHERE id=?", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "not found")
    d = r2d(p)
    d["profile"] = img(d.get("profile_path"), "profile")
    works = []
    for r in c.execute("""SELECT t.id, t.title, t.title_zh, t.year, t.media_type, t.category, t.poster_path,
            t.imdb_rating, t.douban_score, t.popularity, c.role, c.character
        FROM credits c JOIN titles t ON t.id=c.title_id WHERE c.person_id=?
        ORDER BY COALESCE(t.popularity,0) DESC LIMIT 200""", (pid,)):
        x = r2d(r)
        x["poster"] = img(x.pop("poster_path", None))
        works.append(x)
    d["works"] = works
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


@app.get("/")
def index():
    p = os.path.join(ROOT, "web", "index2.html")
    if not os.path.exists(p):
        p = os.path.join(ROOT, "web", "index.html")
    return FileResponse(p)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8778, log_level="warning")
