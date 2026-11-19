# -*- coding: utf-8 -*-
"""TMDB /find 按 IMDb ID 反查补全：抓取线程 + 独立写线程（各自独立连接）
用法: python tmdb_find_backfill2.py [max_rows]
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
FETCH_THREADS = int(os.environ.get("FETCH_THREADS", "20"))
BATCH = 200
MIN_VOTES = 100
MAX_ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 0


def log(*a):
    print(*a, flush=True)


def main():
    c0 = sqlite3.connect(DB, timeout=600, isolation_level=None)
    c0.execute("PRAGMA busy_timeout=600000")
    c0.execute("""CREATE TABLE IF NOT EXISTS backfill_log(
        imdb_id TEXT PRIMARY KEY, status TEXT, ts TEXT)""")
    q = """SELECT t.id, t.imdb_id FROM titles t
        WHERE t.tmdb_id < 0 AND t.imdb_id IS NOT NULL AND t.imdb_id <> ''
          AND (COALESCE(t.imdb_votes,0) >= ? OR COALESCE(t.imdb_rating,0) >= 6.5)
          AND NOT EXISTS (SELECT 1 FROM backfill_log b WHERE b.imdb_id = t.imdb_id)
        ORDER BY COALESCE(t.imdb_votes,0) DESC"""
    if MAX_ROWS:
        q += f" LIMIT {MAX_ROWS}"
    rows = c0.execute(q, (MIN_VOTES,)).fetchall()
    c0.close()
    log(f"[bf] pending = {len(rows)} threads={FETCH_THREADS} proxy={PROXY}")
    if not rows:
        return

    fq = queue.Queue()
    wq = queue.Queue(maxsize=20000)
    for r in rows:
        fq.put(r)
    total = len(rows)
    stat = {"hit": 0, "miss": 0, "err": 0, "dup": 0, "written": 0}
    t_start = time.time()

    def fetcher():
        s = requests.Session()
        s.proxies = PROXIES or {}
        while True:
            try:
                tid, imdb = fq.get_nowait()
            except queue.Empty:
                return
            res = None
            for att in range(3):
                try:
                    r = s.get(f"{BASE}/find/{imdb}", timeout=15,
                              params={"api_key": API_KEY, "external_source": "imdb_id",
                                      "language": "zh-CN"})
                    if r.status_code == 200:
                        res = r.json()
                        break
                    elif r.status_code == 429:
                        time.sleep(1.5 + att * 2)
                    else:
                        time.sleep(0.2)
                except Exception:
                    time.sleep(0.5 + att)
            wq.put((tid, imdb, res))

    def writer():
        conn = sqlite3.connect(DB, timeout=600, isolation_level=None, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA busy_timeout=600000")
        buf = []
        last = time.time()
        while True:
            try:
                buf.append(wq.get(timeout=1))
            except queue.Empty:
                pass
            if not buf or (len(buf) < BATCH and time.time() - last < 1.5):
                if stat["written"] >= total:
                    break
                continue
            conn.execute("BEGIN")
            try:
                for tid, imdb, res in buf:
                    if res is None:
                        stat["err"] += 1
                        conn.execute("INSERT OR REPLACE INTO backfill_log VALUES(?,?,datetime('now','localtime'))", (imdb, "err"))
                        continue
                    cand = None
                    kind = None
                    for k, key in (("movie", "movie_results"), ("tv", "tv_results")):
                        lst = res.get(key) or []
                        if lst:
                            cand = lst[0]
                            kind = k
                            break
                    if not cand:
                        stat["miss"] += 1
                        conn.execute("INSERT OR REPLACE INTO backfill_log VALUES(?,?,datetime('now','localtime'))", (imdb, "miss"))
                        continue
                    tmd = cand.get("id")
                    dup = conn.execute(
                        "SELECT 1 FROM titles WHERE tmdb_id=? AND media_type=? AND id<>? LIMIT 1",
                        (tmd, kind, tid)).fetchone()
                    poster = cand.get("poster_path")
                    overview = cand.get("overview") or ""
                    title_cn = cand.get("title") or cand.get("name") or ""
                    orig = cand.get("original_title") or cand.get("original_name") or ""
                    year = None
                    for f in ("release_date", "first_air_date"):
                        v = cand.get(f) or ""
                        if len(v) >= 4 and v[:4].isdigit():
                            year = int(v[:4])
                            break
                    if dup and not poster:
                        stat["dup"] += 1
                    else:
                        try:
                            conn.execute("""UPDATE titles SET tmdb_id=?,
                            poster_path=COALESCE(NULLIF(poster_path,''),?),
                            overview=COALESCE(NULLIF(overview,''),?),
                            title_zh=COALESCE(NULLIF(title_zh,''),?),
                            original_title=COALESCE(NULLIF(original_title,''),?),
                            year=COALESCE(year,?),
                            popularity=COALESCE(popularity,?),
                            vote_average=COALESCE(vote_average,?),
                            vote_count=COALESCE(vote_count,?),
                            source_count=COALESCE(source_count,1)+1,
                            sources=CASE WHEN COALESCE(sources,'') LIKE '%tmdb%' THEN sources
                                         ELSE COALESCE(sources,'imdb')||',tmdb' END,
                            updated_at=datetime('now','localtime')
                            WHERE id=?""",
                            (tmd if not dup else -abs(tmd), poster, overview, title_cn, orig,
                             year, cand.get("popularity"), cand.get("vote_average"),
                             cand.get("vote_count"), tid))
                        except sqlite3.IntegrityError:
                            # 同一 TMDB 条目已被本批内其它 IMDb 行占用：只补展示字段，不写 tmdb_id
                            try:
                                conn.execute("""UPDATE titles SET
                                    poster_path=COALESCE(NULLIF(poster_path,''),?),
                                    overview=COALESCE(NULLIF(overview,''),?),
                                    title_zh=COALESCE(NULLIF(title_zh,''),?),
                                    updated_at=datetime('now','localtime') WHERE id=?""",
                                    (poster, overview, title_cn, tid))
                            except Exception:
                                pass
                            stat["dup"] += 1
                        if dup:
                            stat["dup"] += 1
                    stat["hit"] += 1
                    conn.execute("INSERT OR REPLACE INTO backfill_log VALUES(?,?,datetime('now','localtime'))", (imdb, "hit"))
                conn.execute("COMMIT")
            except Exception as e:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                log("  [writer-err]", type(e).__name__, e)
            stat["written"] += len(buf)
            buf = []
            last = time.time()
            if stat["written"] % 2000 < BATCH:
                sp = stat["written"] / max(time.time() - t_start, 1)
                eta = (total - stat["written"]) / sp / 60 if sp > 0 else 0
                log(f"  [bf] {stat['written']}/{total} hit={stat['hit']} miss={stat['miss']} dup={stat['dup']} err={stat['err']} {sp:.1f}/s eta={eta:.0f}min")
        conn.close()

    wt = threading.Thread(target=writer, daemon=True)
    wt.start()
    fs = [threading.Thread(target=fetcher, daemon=True) for _ in range(FETCH_THREADS)]
    for t in fs:
        t.start()
    for t in fs:
        t.join()
    wt.join()
    log(f"[bf] DONE hit={stat['hit']} miss={stat['miss']} dup={stat['dup']} err={stat['err']} in {(time.time()-t_start)/60:.1f}min")


if __name__ == "__main__":
    main()
