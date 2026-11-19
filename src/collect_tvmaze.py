# -*- coding: utf-8 -*-
"""TVmaze 采集器
免费无 key，覆盖全球电视剧（含分集、演员、播出网、外链 IMDB/TVDB/TMDB）。
两阶段：list（全量 /shows?page=N）-> detail（仅与库内匹配的抓 embed）
"""
import os, sys, json, time, argparse, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn_safe as get_conn, progress_set

BASE = "https://api.tvmaze.com"
S = make_session(pool=12)
LIMITER = RateLimiter(qps=1.8)  # TVmaze: 20 req / 10s

def get(path, retry=5):
    for i in range(retry):
        LIMITER.wait()
        try:
            r = S.get(BASE + path, timeout=40)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                time.sleep(10 + i * 5); continue
            time.sleep(2 * (i + 1))
        except Exception:
            time.sleep(2 + i * 2)
    return None

def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS tvmaze_show (
        show_id INTEGER PRIMARY KEY,
        name TEXT, type TEXT, language TEXT, genres TEXT, status TEXT,
        runtime INTEGER, premiered TEXT, ended TEXT, official_site TEXT,
        rating REAL, weight INTEGER, network TEXT, country TEXT,
        summary TEXT, image TEXT,
        imdb_id TEXT, thetvdb_id INTEGER, tmdb_id INTEGER, tvrage_id INTEGER,
        externals_json TEXT, raw_json TEXT,
        title_id INTEGER, detail_fetched INTEGER DEFAULT 0,
        updated_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE INDEX IF NOT EXISTS idx_tv_imdb ON tvmaze_show(imdb_id);
    CREATE INDEX IF NOT EXISTS idx_tv_tmdb ON tvmaze_show(tmdb_id);
    CREATE INDEX IF NOT EXISTS idx_tv_title ON tvmaze_show(title_id);

    CREATE TABLE IF NOT EXISTS title_episodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title_id INTEGER, source TEXT, season_no INTEGER, episode_no INTEGER,
        name TEXT, air_date TEXT, runtime INTEGER, rating REAL, image TEXT,
        summary TEXT,
        UNIQUE(title_id, source, season_no, episode_no)
    );
    CREATE INDEX IF NOT EXISTS idx_ep_title ON title_episodes(title_id, season_no, episode_no);
    """)
    conn.commit()

def stage_list(conn, max_page=400):
    cur = conn.cursor()
    row = cur.execute("select status,page_done from collect_progress where task_key='tvmaze_list'").fetchone()
    start = 0
    if row and row[1]:
        start = row[1]
    total = 0
    page = start
    while page < max_page:
        data = get(f"/shows?page={page}")
        if data is None or not isinstance(data, list) or not data:
            print(f"[tvmaze] page {page} empty -> stop", flush=True)
            break
        rows = []
        for s in data:
            ext = s.get("externals") or {}
            rows.append((
                s.get("id"), s.get("name"), s.get("type"), s.get("language"),
                ", ".join(s.get("genres") or []), s.get("status"), s.get("runtime"),
                s.get("premiered"), s.get("ended"), s.get("officialSite"),
                ((s.get("rating") or {}) or {}).get("average"), s.get("weight"),
                ((s.get("network") or {}) or {}).get("name"),
                (((s.get("network") or {}) or {}).get("country") or {}).get("name"),
                s.get("summary"), ((s.get("image") or {}) or {}).get("original"),
                ext.get("imdb"), ext.get("thetvdb"), ext.get("tmdb"), ext.get("tvrage"),
                json.dumps(ext, ensure_ascii=False), json.dumps(s, ensure_ascii=False),
            ))
        cur.executemany(
            "INSERT INTO tvmaze_show(show_id,name,type,language,genres,status,runtime,premiered,ended,"
            "official_site,rating,weight,network,country,summary,image,imdb_id,thetvdb_id,tmdb_id,tvrage_id,"
            "externals_json,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(show_id) DO UPDATE SET name=excluded.name,rating=excluded.rating,weight=excluded.weight,"
            "status=excluded.status,imdb_id=excluded.imdb_id,tmdb_id=excluded.tmdb_id,raw_json=excluded.raw_json,"
            "updated_at=datetime('now','localtime')", rows)
        conn.commit()
        total += len(rows)
        page += 1
        progress_set(conn, "tvmaze_list", page_done=page, status="running", item_count=total)
        if page % 20 == 0:
            print(f"  [tvmaze] page={page} total={total}", flush=True)
    progress_set(conn, "tvmaze_list", page_done=page, status="done", item_count=total)
    print(f"[tvmaze] list DONE pages={page} shows={total}", flush=True)

def match_shows(conn):
    """按 imdb / tmdb 匹配库内 titles，并回填基础字段"""
    cur = conn.cursor()
    cur.execute("CREATE INDEX IF NOT EXISTS idx_titles_imdb ON titles(imdb_id)")
    # imdb 匹配
    cur.execute("""UPDATE tvmaze_show SET title_id = (
            SELECT t.id FROM titles t WHERE t.imdb_id = tvmaze_show.imdb_id AND t.media_type='tv' LIMIT 1)
        WHERE title_id IS NULL AND imdb_id IS NOT NULL AND imdb_id != ''""")
    n1 = cur.rowcount
    # tmdb 匹配
    cur.execute("""UPDATE tvmaze_show SET title_id = (
            SELECT t.id FROM titles t WHERE t.tmdb_id = tvmaze_show.tmdb_id AND t.media_type='tv' LIMIT 1)
        WHERE title_id IS NULL AND tmdb_id IS NOT NULL AND tmdb_id != 0""")
    n2 = cur.rowcount
    conn.commit()
    print(f"[tvmaze] match imdb={n1} tmdb={n2} total={cur.execute('select count(*) from tvmaze_show where title_id is not null').fetchone()[0]}", flush=True)

def stage_detail(conn, workers=8, limit=0):
    cur = conn.cursor()
    ids = [r[0] for r in cur.execute(
        "select show_id from tvmaze_show where title_id is not null and detail_fetched=0 order by weight desc")]
    if limit:
        ids = ids[:limit]
    print(f"[tvmaze] detail pending={len(ids)}", flush=True)
    done = 0
    lock = threading.Lock()

    def one(sid):
        return sid, get(f"/shows/{sid}?embed[]=episodes&embed[]=cast&embed[]=crew&embed[]=akas")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(one, sid): sid for sid in ids}
        for f in as_completed(futs):
            sid, d = f.result()
            if not d:
                cur.execute("update tvmaze_show set detail_fetched=-1 where show_id=?", (sid,))
                conn.commit()
                continue
            tid = cur.execute("select title_id from tvmaze_show where show_id=?", (sid,)).fetchone()[0]
            emb = d.get("_embedded") or {}
            # 分集
            eps = []
            for e in emb.get("episodes") or []:
                eps.append((tid, "tvmaze", e.get("season"), e.get("number"), e.get("name"),
                            e.get("airdate"), e.get("runtime"), ((e.get("rating") or {}) or {}).get("average"),
                            ((e.get("image") or {}) or {}).get("medium"), e.get("summary")))
            if eps:
                cur.executemany(
                    "INSERT OR REPLACE INTO title_episodes(title_id,source,season_no,episode_no,name,air_date,"
                    "runtime,rating,image,summary) VALUES(?,?,?,?,?,?,?,?,?,?)", eps)
            # 演员
            for c in emb.get("cast") or []:
                p = c.get("person") or {}
                ch = c.get("character") or {}
                if not p.get("name"): continue
                cur.execute("INSERT OR IGNORE INTO voice_credits(title_id,source,character,person_name,language,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", (tid, "tvmaze", ch.get("name"), p.get("name"), None, str(p.get("id"))))
                cur.execute("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", (tid, "tvmaze", "cast", "actor", p.get("name"), str(p.get("id"))))
            for p in emb.get("crew") or []:
                pe = p.get("person") or {}
                if not pe.get("name"): continue
                cur.execute("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", (tid, "tvmaze", p.get("type"), p.get("type"), pe.get("name"), str(pe.get("id"))))
            # 别名
            for a in emb.get("akas") or []:
                if a.get("name"):
                    cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)",
                                (tid, f"别名({a.get('country') or ''})", a["name"], "tvmaze"))
            # 播出网 / 首播
            net = (d.get("network") or {}) or {}
            if net.get("name"):
                cur.execute("INSERT OR IGNORE INTO title_studios(title_id,source,studio_id,name,role) VALUES(?,?,?,?,?)",
                            (tid, "tvmaze", str(net.get("id")), net["name"], "network"))
            cur.execute("update tvmaze_show set detail_fetched=1, raw_json=? where show_id=?", (json.dumps(d, ensure_ascii=False), sid))
            cur.execute("update titles set episode_count=coalesce(episode_count, ?) where id=? and episode_count is null",
                        (len(eps) // max(1, len({e[2] for e in eps})) if eps else None, tid))
            with lock:
                done += 1
            if done % 200 == 0:
                conn.commit()
                print(f"  [tvmaze] detail {done}/{len(ids)}", flush=True)
    conn.commit()
    print(f"[tvmaze] detail DONE {done}", flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all")
    ap.add_argument("--max-page", type=int, default=400)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    conn = get_conn()
    ensure_tables(conn)
    if a.stage in ("all", "list"):
        stage_list(conn, a.max_page)
    if a.stage in ("all", "match"):
        match_shows(conn)
    if a.stage in ("all", "detail"):
        match_shows(conn)
        stage_detail(conn, a.workers, a.limit)
    cur = conn.cursor()
    print("tvmaze_show:", cur.execute("select count(*) from tvmaze_show").fetchone()[0])
    print("matched:", cur.execute("select count(*) from tvmaze_show where title_id is not null").fetchone()[0])
    print("episodes:", cur.execute("select count(*) from title_episodes").fetchone()[0])
    conn.close()
