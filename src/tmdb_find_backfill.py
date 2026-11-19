# -*- coding: utf-8 -*-
"""TMDB /find 按 IMDb ID 反查，为 IMDb 独有条目补海报/中文简介/热度
单写线程 + 批量提交，避免多线程争锁；断点续跑（backfill_log）
"""
import os, sys, sqlite3, time, threading, queue
import requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
try:
    from config import TMDB_KEY as API_KEY
except Exception:
    from config import API_KEY

DB = os.path.join(ROOT, "data", "media.db")
BASE = "https://api.themoviedb.org/3"
PROXY = os.environ.get("TMDB_PROXY", "http://127.0.0.1:10808")
PROXIES = {"http": PROXY, "https": PROXY} if PROXY else None
FETCH_THREADS = 20
BATCH = 300
MIN_VOTES = 100

def main():
    conn = sqlite3.connect(DB, timeout=600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA busy_timeout=600000")
    conn.execute("""CREATE TABLE IF NOT EXISTS backfill_log(
        imdb_id TEXT PRIMARY KEY, status TEXT, ts TEXT)""")
    rows = conn.execute("""
        SELECT t.id, t.imdb_id FROM titles t
        WHERE t.tmdb_id < 0 AND t.imdb_id IS NOT NULL AND t.imdb_id <> ''
          AND (COALESCE(t.imdb_votes,0) >= ? OR COALESCE(t.imdb_rating,0) >= 6.5)
          AND NOT EXISTS (SELECT 1 FROM backfill_log b WHERE b.imdb_id = t.imdb_id)
        ORDER BY COALESCE(t.imdb_votes,0) DESC
    """, (MIN_VOTES,)).fetchall()
    print(f"[backfill] pending = {len(rows)}", flush=True)
    if not rows:
        conn.close(); return

    fq = queue.Queue(maxsize=2000)
    wq = queue.Queue(maxsize=5000)
    for r in rows: fq.put(r)
    total = len(rows)
    stat = {"hit": 0, "miss": 0, "err": 0, "dup": 0, "written": 0}
    stop = threading.Event()

    def fetcher():
        s = requests.Session()
        while not stop.is_set():
            try: tid, imdb = fq.get_nowait()
            except queue.Empty: return
            res = None
            for att in range(3):
                try:
                    r = s.get(f"{BASE}/find/{imdb}", timeout=20, proxies=PROXIES,
                              params={"api_key": API_KEY, "external_source": "imdb_id", "language": "zh-CN"})
                    if r.status_code == 200:
                        res = r.json(); break
                    if r.status_code == 429:
                        time.sleep(1.5 + att * 2); continue
                    time.sleep(0.3)
                except Exception:
                    time.sleep(0.8 + att)
            wq.put((tid, imdb, res))

    def writer():
        buf = []
        last = time.time()
        while True:
            try:
                item = wq.get(timeout=2)
                buf.append(item)
            except queue.Empty:
                pass
            if buf and (len(buf) >= BATCH or time.time() - last > 2):
                conn.execute("BEGIN")
                try:
                    for tid, imdb, res in buf:
                        if res is None:
                            stat["err"] += 1
                            conn.execute("INSERT OR REPLACE INTO backfill_log VALUES(?,?,datetime('now','localtime'))", (imdb, "err"))
                            continue
                        cand = None; kind = None
                        for k, key in (("movie", "movie_results"), ("tv", "tv_results")):
                            lst = res.get(key) or []
                            if lst:
                                cand = lst[0]; kind = k; break
                        if not cand:
                            stat["miss"] += 1
                            conn.execute("INSERT OR REPLACE INTO backfill_log VALUES(?,?,datetime('now','localtime'))", (imdb, "miss"))
                            continue
                        tmd = cand.get("id")
                        dup = conn.execute("SELECT 1 FROM titles WHERE tmdb_id=? AND media_type=? AND id<>? LIMIT 1",
                                           (tmd, kind, tid)).fetchone()
                        poster = cand.get("poster_path")
                        overview = cand.get("overview") or ""
                        title_cn = cand.get("title") or cand.get("name") or ""
                        orig = cand.get("original_title") or cand.get("original_name") or ""
                        year = None
                        for f in ("release_date", "first_air_date"):
                            v = cand.get(f) or ""
                            if len(v) >= 4 and v[:4].isdigit():
                                year = int(v[:4]); break
                        if dup and not poster:
                            stat["dup"] += 1
                        else:
                            conn.execute("""UPDATE titles SET
                                tmdb_id = ?,
                                poster_path = COALESCE(NULLIF(poster_path,''), ?),
                                overview = COALESCE(NULLIF(overview,''), ?),
                                title_zh = COALESCE(NULLIF(title_zh,''), ?),
                                original_title = COALESCE(NULLIF(original_title,''), ?),
                                year = COALESCE(year, ?),
                                popularity = COALESCE(popularity, ?),
                                vote_average = COALESCE(vote_average, ?),
                                vote_count = COALESCE(vote_count, ?),
                                source_count = COALESCE(source_count,1) + 1,
                                sources = CASE WHEN COALESCE(sources,'') LIKE '%tmdb%' THEN sources
                                               ELSE COALESCE(sources,'imdb') || ',tmdb' END,
                                updated_at = datetime('now','localtime')
                                WHERE id=?""",
                                (tmd if not dup else -abs(tmd), poster, overview, title_cn, orig,
                                 year, cand.get("popularity"), cand.get("vote_average"),
                                 cand.get("vote_count"), tid))
                            if dup: stat["dup"] += 1
                        stat["hit"] += 1
                        conn.execute("INSERT OR REPLACE INTO backfill_log VALUES(?,?,datetime('now','localtime'))", (imdb, "hit"))
                    conn.execute("COMMIT")
                except Exception as e:
                    try: conn.execute("ROLLBACK")
                    except Exception: pass
                    print("  [writer-err]", e, flush=True)
                stat["written"] += len(buf)
                buf = []
                last = time.time()
                if stat["written"] % 5000 == 0:
                    print(f"  [backfill] {stat['written']}/{total} hit={stat['hit']} miss={stat['miss']} dup={stat['dup']} err={stat['err']}", flush=True)
                if stat["written"] >= total:
                    return

    w = threading.Thread(target=writer, daemon=True)
    w.start()
    fs = [threading.Thread(target=fetcher, daemon=True) for _ in range(FETCH_THREADS)]
    for t in fs: t.start()
    for t in fs: t.join()
    w.join()
    print(f"[backfill] DONE hit={stat['hit']} miss={stat['miss']} dup={stat['dup']} err={stat['err']}", flush=True)
    print("[backfill] 有海报 =", conn.execute(
        "SELECT count(*) FROM titles WHERE poster_path IS NOT NULL AND poster_path<>''").fetchone()[0], flush=True)
    print("[backfill] 中文名 =", conn.execute(
        "SELECT count(*) FROM titles WHERE title_zh IS NOT NULL AND title_zh<>''").fetchone()[0], flush=True)
    conn.close()

if __name__ == "__main__":
    main()
