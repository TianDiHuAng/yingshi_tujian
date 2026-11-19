# -*- coding: utf-8 -*-
"""TMDB 采集器：按年份切片突破 20001 条上限，并发拉取详情/演职员/关键词"""
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import requests

from config import (API_KEY, BASE_URL, LANG, LANG_FALLBACK, MAX_WORKERS,
                    REQ_TIMEOUT, RETRY, YEAR_MIN, YEAR_MAX, LOG_DIR)
from db import get_conn

# ---------------- 国家中英文映射 ----------------
COUNTRY_CN = {
    "CN": "中国大陆", "HK": "中国香港", "TW": "中国台湾", "MO": "中国澳门",
    "US": "美国", "JP": "日本", "KR": "韩国", "GB": "英国", "FR": "法国",
    "IN": "印度", "TH": "泰国", "DE": "德国", "IT": "意大利", "ES": "西班牙",
    "CA": "加拿大", "AU": "澳大利亚", "RU": "俄罗斯", "SG": "新加坡",
    "MY": "马来西亚", "NZ": "新西兰", "SE": "瑞典", "DK": "丹麦",
    "NO": "挪威", "NL": "荷兰", "BR": "巴西", "MX": "墨西哥", "IE": "爱尔兰",
    "BE": "比利时", "CH": "瑞士", "AT": "奥地利", "PL": "波兰", "TR": "土耳其",
    "IR": "伊朗", "IL": "以色列", "AR": "阿根廷", "ZA": "南非", "VN": "越南",
    "PH": "菲律宾", "ID": "印度尼西亚", "PK": "巴基斯坦", "UA": "乌克兰",
}

# ---------------- 增强标签规则（中文标签 <- TMDB keyword 英文名） ----------------
TAG_RULES = {
    "烧脑": ["plot twist", "mind bending", "mind-bending", "nonlinear timeline",
             "twist ending", "puzzle", "surreal", "time loop", "multiple timelines",
             "unreliable narrator", "psychological", "plot", "mystery"],
    "悬疑": ["mystery", "detective", "investigation", "murder", "suspense",
             "whodunit", "crime investigation", "serial killer"],
    "爽片": ["revenge", "martial arts", "gunfight", "car chase", "explosion",
             "one man army", "assassin", "heist"],
    "热血": ["friendship", "competition", "tournament", "training", "comeback",
             "teamwork", "youth", "school club"],
    "治愈": ["slice of life", "friendship", "family", "food", "countryside",
             "healing", "daily life", "warm"],
    "催泪": ["tragedy", "death", "loss", "grief", "tearjerker", "illness",
             "parting", "sacrifice"],
    "爱情": ["romance", "love", "first love", "romantic", "love triangle"],
    "科幻": ["dystopia", "artificial intelligence", "space", "robot", "future",
             "time travel", "cyberpunk", "alien"],
    "恐怖": ["ghost", "haunted house", "supernatural", "zombie", "demon",
             "exorcism", "curse", "horror"],
    "武侠": ["wuxia", "martial arts", "swordsman", "jianghu", "chinese martial arts"],
    "仙侠": ["immortal", "cultivation", "xianxia", "taoism", "fairy"],
    "古装": ["period drama", "ancient china", "dynasty", "historical", "imperial court"],
    "战争": ["world war", "war", "battlefield", "soldier", "military", "army"],
    "犯罪": ["crime", "mafia", "gangster", "drug", "police", "heist", "triad"],
    "喜剧": ["comedy", "parody", "satire", "slapstick", "farce"],
    "纪实": ["biography", "based on true story", "documentary", "real story"],
    "职场": ["workplace", "office", "career", "business", "corporate"],
    "青春": ["high school", "teenager", "coming of age", "youth", "campus"],
    "家庭": ["family", "parenthood", "marriage", "generation", "home"],
    "奇幻": ["magic", "fantasy", "mythology", "dragon", "witch", "fairy tale"],
}

# TMDB 类型 ID
GENRE_CN = {
    28: "动作", 12: "冒险", 16: "动画", 35: "喜剧", 80: "犯罪", 99: "纪录",
    18: "剧情", 10751: "家庭", 14: "奇幻", 36: "历史", 27: "恐怖", 10402: "音乐",
    9648: "悬疑", 10749: "爱情", 878: "科幻", 10770: "电视电影", 53: "惊悚",
    10752: "战争", 37: "西部",
    10759: "动作冒险", 10762: "儿童", 10763: "新闻", 10764: "真人秀",
    10765: "科幻奇幻", 10766: "肥皂剧", 10767: "脱口秀", 10768: "战争政治",
}

ANIMATION_GENRE_ID = 16

_lock = threading.Lock()
_session_local = threading.local()


def _sess():
    if not hasattr(_session_local, "s"):
        s = requests.Session()
        s.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MovieEncyclopedia/1.0",
            "Accept": "application/json",
        })
        _session_local.s = s
    return _session_local.s


def api_get(path, **params):
    """带重试的 GET"""
    params = dict(params)
    params["api_key"] = API_KEY
    last_err = None
    for attempt in range(RETRY):
        try:
            r = _sess().get(BASE_URL + path, params=params, timeout=REQ_TIMEOUT)
            if r.status_code == 429:
                time.sleep(2 + attempt * 2)
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            last_err = f"HTTP {r.status_code}"
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        time.sleep(1 + attempt)
    return {"__error__": last_err}


def log(msg):
    os.makedirs(LOG_DIR, exist_ok=True)
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(os.path.join(LOG_DIR, "collect.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ============ 详情拉取 ============
def fetch_detail(media_type, tmdb_id):
    if media_type == "movie":
        data = api_get(f"/movie/{tmdb_id}",
                       language=LANG,
                       append_to_response="credits,keywords,external_ids")
    else:
        data = api_get(f"/tv/{tmdb_id}",
                       language=LANG,
                       append_to_response="aggregate_credits,keywords,external_ids,credits")
    if not data or "__error__" in data:
        return None
    # 中文字段缺失时补英文
    if not data.get("overview"):
        d2 = api_get(f"/{media_type}/{tmdb_id}", language=LANG_FALLBACK)
        if d2 and "__error__" not in d2:
            data["overview_en"] = d2.get("overview")
            if not data.get("title") and not data.get("name"):
                data["__fallback_title"] = d2.get("title") or d2.get("name")
    return data


# ============ 入库 ============
def _upsert_person(conn, p):
    if not p or not p.get("id"):
        return None
    tid = p["id"]
    row = conn.execute("SELECT id FROM persons WHERE tmdb_id=?", (tid,)).fetchone()
    if row:
        pid = row[0]
        conn.execute("""UPDATE persons SET name=?, gender=?, profile_path=?,
                        department=?, popularity=? WHERE id=?""",
                     (p.get("name"), p.get("gender"), p.get("profile_path"),
                      p.get("known_for_department"), p.get("popularity"), pid))
        return pid
    cur = conn.execute("""INSERT INTO persons(tmdb_id,name,gender,profile_path,department,popularity)
                          VALUES(?,?,?,?,?,?)""",
                       (tid, p.get("name"), p.get("gender"), p.get("profile_path"),
                        p.get("known_for_department"), p.get("popularity")))
    return cur.lastrowid


def _add_genres(conn, title_pk, genre_ids):
    for gid in genre_ids or []:
        conn.execute("INSERT OR IGNORE INTO title_genres(title_id,genre_id) VALUES(?,?)",
                     (title_pk, gid))


def _add_keywords(conn, title_pk, kws):
    for kw in kws or []:
        kid = kw.get("id")
        if not kid:
            continue
        conn.execute("INSERT OR IGNORE INTO keywords(id,name) VALUES(?,?)", (kid, kw.get("name")))
        conn.execute("INSERT OR IGNORE INTO title_keywords(title_id,keyword_id) VALUES(?,?)",
                     (title_pk, kid))


def _build_tags(genre_ids, keywords, vote_avg, vote_count, media_type, is_anime):
    tags, names = set(), []
    for kw in keywords or []:
        n = (kw.get("name") or "").lower()
        for tag, words in TAG_RULES.items():
            if any(w in n for w in words):
                tags.add(tag)
    for gid in genre_ids or []:
        n = GENRE_CN.get(gid)
        if n:
            names.append(n)
            tags.add(n)
    if is_anime:
        tags.add("动画")
    # 质量标签
    if vote_count and vote_count >= 500:
        if vote_avg and vote_avg >= 8.0:
            tags.add("神作")
        elif vote_avg and vote_avg >= 7.0:
            tags.add("佳作")
        elif vote_avg and vote_avg < 4.0:
            tags.add("低分预警")
    if vote_count and 0 < vote_count < 200:
        tags.add("冷门")
    return ",".join(sorted(tags))


def save_title(conn, media_type, d):
    """把 TMDB 详情写入库，返回 title 主键"""
    tmdb_id = d["id"]
    is_movie = media_type == "movie"
    genre_ids = [g["id"] for g in (d.get("genres") or [])]

    # ---- 三大类判定 ----
    is_anime = ANIMATION_GENRE_ID in genre_ids
    if is_anime:
        category = "动漫动画"
    elif is_movie:
        category = "电影"
    else:
        category = "电视剧"

    title = d.get("title") or d.get("name") or d.get("__fallback_title") or d.get("original_title") or d.get("original_name")
    original_title = d.get("original_title") or d.get("original_name")
    release = d.get("release_date") or d.get("first_air_date") or ""
    year = int(release[:4]) if release[:4].isdigit() else None

    countries = d.get("origin_country") or [p.get("iso_3166_1") for p in (d.get("production_countries") or []) if p.get("iso_3166_1")]
    countries = [c for c in countries if c]
    country_name = ",".join(COUNTRY_CN.get(c, c) for c in countries)

    keywords = (d.get("keywords") or {}).get("keywords") or (d.get("keywords") or {}).get("results") or []
    tags = _build_tags(genre_ids, keywords, d.get("vote_average"), d.get("vote_count"),
                       media_type, is_anime)

    langs = ",".join(p.get("english_name") or p.get("name", "") for p in (d.get("spoken_languages") or []))

    vals = (
        tmdb_id, media_type, category, title, original_title,
        (d.get("title") or d.get("name")) if LANG.startswith("zh") else None,
        year, release or None, d.get("last_air_date"),
        ",".join(countries), country_name, d.get("original_language"), langs,
        d.get("runtime") or (d.get("episode_run_time") or [None])[0],
        d.get("number_of_seasons"), d.get("number_of_episodes"),
        d.get("status"), d.get("tagline"),
        d.get("overview"), d.get("overview_en"),
        d.get("poster_path"), d.get("backdrop_path"),
        d.get("vote_average"), d.get("vote_count"), d.get("popularity"),
        1 if d.get("adult") else 0, d.get("homepage"),
        (d.get("external_ids") or {}).get("imdb_id"),
        1 if is_anime else 0, tags,
    )

    cur = conn.execute("""
        INSERT INTO titles(tmdb_id,media_type,category,title,original_title,english_title,
            year,release_date,end_date,origin_country,country_name,original_language,
            spoken_languages,runtime,season_count,episode_count,status,tagline,overview,
            overview_en,poster_path,backdrop_path,vote_average,vote_count,popularity,
            adult,homepage,imdb_id,is_anime,tags,detail_fetched)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
        ON CONFLICT(tmdb_id,media_type) DO UPDATE SET
            category=excluded.category, title=excluded.title, year=excluded.year,
            poster_path=excluded.poster_path, overview=excluded.overview,
            vote_average=excluded.vote_average, vote_count=excluded.vote_count,
            popularity=excluded.popularity, tags=excluded.tags,
            detail_fetched=1, updated_at=datetime('now','localtime')
    """, vals)
    row = conn.execute("SELECT id FROM titles WHERE tmdb_id=? AND media_type=?",
                       (tmdb_id, media_type)).fetchone()
    title_pk = row[0]

    _add_genres(conn, title_pk, genre_ids)
    _add_keywords(conn, title_pk, keywords)

    # ---- 演职员 ----
    if is_movie:
        cast = (d.get("credits") or {}).get("cast") or []
        crew = (d.get("credits") or {}).get("crew") or []
        _save_cast(conn, title_pk, cast, is_anime, media_type)
        _save_crew(conn, title_pk, crew)
    else:
        agg = (d.get("aggregate_credits") or {})
        cast = agg.get("cast") or []
        crew = agg.get("crew") or []
        if cast:
            _save_cast_agg(conn, title_pk, cast, is_anime)
            _save_crew_agg(conn, title_pk, crew)
        else:
            cast2 = (d.get("credits") or {}).get("cast") or []
            crew2 = (d.get("credits") or {}).get("crew") or []
            _save_cast(conn, title_pk, cast2, is_anime, media_type)
            _save_crew(conn, title_pk, crew2)
        # 分季
        for s in (d.get("seasons") or []):
            conn.execute("""INSERT OR IGNORE INTO seasons
                (title_id,season_number,name,air_date,episode_count,overview,poster_path)
                VALUES(?,?,?,?,?,?,?)""",
                         (title_pk, s.get("season_number"), s.get("name"),
                          s.get("air_date"), s.get("episode_count"),
                          s.get("overview"), s.get("poster_path")))
    return title_pk


ROLE_MAP = {
    "Director": "director",
    "Screenplay": "writer", "Writer": "writer", "Story": "writer",
    "Original Story": "writer", "Novel": "author", "Book": "author",
    "Comic Book": "author", "Original Film Writer": "writer",
    "Characters": "author", "Adaptation": "writer",
    "Producer": "producer", "Executive Producer": "producer",
}


def _save_cast(conn, title_pk, cast, is_anime, media_type):
    for c in cast[:40]:
        pid = _upsert_person(conn, c)
        if not pid:
            continue
        role = "voice_actor" if is_anime else "actor"
        conn.execute("""INSERT OR IGNORE INTO credits
            (title_id,person_id,department,job,role_type,character,cast_order)
            VALUES(?,?,?,?,?,?,?)""",
                     (title_pk, pid, "Acting", "Actor", role,
                      c.get("character"), c.get("order")))


def _save_cast_agg(conn, title_pk, cast, is_anime):
    for c in cast[:40]:
        pid = _upsert_person(conn, c)
        if not pid:
            continue
        roles = c.get("roles") or []
        char = "/".join(r.get("character", "") for r in roles[:2] if r.get("character"))
        order = c.get("order") or (roles[0].get("episode_count") if roles else None)
        role_type = "voice_actor" if is_anime else "actor"
        conn.execute("""INSERT OR IGNORE INTO credits
            (title_id,person_id,department,job,role_type,character,cast_order,episode_count)
            VALUES(?,?,?,?,?,?,?,?)""",
                     (title_pk, pid, "Acting", "Actor", role_type, char,
                      c.get("order"), sum((r.get("episode_count") or 0) for r in roles)))


def _save_crew(conn, title_pk, crew):
    for c in crew:
        job = c.get("job")
        role = ROLE_MAP.get(job)
        if not role:
            continue
        pid = _upsert_person(conn, c)
        if not pid:
            continue
        conn.execute("""INSERT OR IGNORE INTO credits
            (title_id,person_id,department,job,role_type,character,cast_order)
            VALUES(?,?,?,?,?,?,?)""",
                     (title_pk, pid, c.get("department"), job, role, None, None))


def _save_crew_agg(conn, title_pk, crew):
    for c in crew:
        jobs = c.get("jobs") or []
        for j in jobs[:3]:
            job = j.get("job")
            role = ROLE_MAP.get(job)
            if not role:
                continue
            pid = _upsert_person(conn, c)
            if not pid:
                continue
            conn.execute("""INSERT OR IGNORE INTO credits
                (title_id,person_id,department,job,role_type,character,cast_order,episode_count)
                VALUES(?,?,?,?,?,?,?,?)""",
                         (title_pk, pid, c.get("department"), job, role, None,
                          None, j.get("episode_count")))


# ============ 发现列表 ============
def discover_ids(media_type, year, country="CN"):
    """按年份拉取某国作品 id 列表"""
    ids = []
    page = 1
    while page <= 500:
        params = {"language": LANG, "page": page, "sort_by": "popularity.desc"}
        if media_type == "movie":
            params["primary_release_year"] = year
        else:
            params["first_air_date_year"] = year
        if country:
            params["with_origin_country"] = country
        d = api_get(f"/discover/{media_type}", **params)
        if not d or "__error__" in d:
            break
        results = d.get("results") or []
        if not results:
            break
        ids.extend((r["id"], r.get("poster_path"), r.get("popularity")) for r in results)
        if page >= (d.get("total_pages") or 1):
            break
        page += 1
        time.sleep(0.05)
    return ids


def run_collect(media_types=("movie", "tv"), countries=("CN",),
                year_min=YEAR_MIN, year_max=YEAR_MAX, limit=None):
    """主采集流程"""
    conn = get_conn()
    # 先灌入类型表
    for gid, name in GENRE_CN.items():
        conn.execute("INSERT OR REPLACE INTO genres(id,name_cn) VALUES(?,?)", (gid, name))
    conn.commit()

    tasks = []
    for mt in media_types:
        for co in countries:
            for y in range(year_min, year_max + 1):
                tasks.append((mt, co, y))

    total_saved = 0
    for mt, co, y in tasks:
        key = f"{mt}_{co}_{y}"
        row = conn.execute("SELECT status FROM collect_progress WHERE task_key=?", (key,)).fetchone()
        if row and row[0] == "done":
            continue
        conn.execute("""INSERT OR REPLACE INTO collect_progress(task_key,status,updated_at)
                        VALUES(?,?,datetime('now','localtime'))""", (key, "running"))
        conn.commit()

        ids = discover_ids(mt, y, co)
        if limit:
            ids = ids[:limit]
        log(f"{key}: discover {len(ids)} 条")

        if not ids:
            conn.execute("UPDATE collect_progress SET status='done' WHERE task_key=?", (key,))
            conn.commit()
            continue

        saved = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futures = {ex.submit(fetch_detail, mt, tid): tid for tid, _, _ in ids}
            for fut in as_completed(futures):
                d = fut.result()
                if not d:
                    continue
                try:
                    save_title(conn, mt, d)
                    saved += 1
                    if saved % 50 == 0:
                        conn.commit()
                        log(f"  {key} 已入库 {saved}/{len(ids)}")
                except Exception as e:
                    log(f"  save error {futures[fut]}: {type(e).__name__} {e}")
        conn.commit()
        total_saved += saved
        conn.execute("""UPDATE collect_progress SET status='done',item_count=?,
                        updated_at=datetime('now','localtime') WHERE task_key=?""",
                     (saved, key))
        conn.commit()
        log(f"{key}: 入库 {saved} 条，累计 {total_saved}")

    conn.close()
    log(f"采集完成，本次共入库 {total_saved} 条")
    return total_saved


if __name__ == "__main__":
    import sys
    init_args = sys.argv[1:]
    if init_args and init_args[0] == "p1":
        run_collect(media_types=("movie",), countries=("CN",),
                    year_min=2024, year_max=2024, limit=300)
    else:
        run_collect()
