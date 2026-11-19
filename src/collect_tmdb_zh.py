# -*- coding: utf-8 -*-
"""TMDB 涓枃/澶氳瑷€澧炲己
瀵瑰簱鍐呭凡鏈?tmdb_id 鐨勪綔鍝佽ˉ鎶?zh-CN 鏍囬銆佺畝浠嬨€佸埆鍚嶃€佸叧閿瘝銆佸垎绾с€佸椤圭瓑銆?"""
import os, sys, json, time, argparse, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn_safe as get_conn, progress_set
from config import API_KEY as TMDB_KEY

API = "https://api.themoviedb.org/3"
S = make_session(pool=24)
LIMITER = RateLimiter(qps=20.0)

def fetch(mt, tid, retry=4):
    url = f"{API}/{mt}/{tid}"
    params = {"api_key": TMDB_KEY, "language": "zh-CN",
              "append_to_response": "alternative_titles,keywords,release_dates,content_ratings,external_ids,translations"}
    for i in range(retry):
        LIMITER.wait()
        try:
            r = S.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                time.sleep(2 + i * 2); continue
            time.sleep(1.5 * (i + 1))
        except Exception:
            time.sleep(1 + i)
    return None

def ensure_cols(conn):
    cols = ["title_zh", "overview_zh", "tagline_zh", "zb_aliases", "zb_keywords",
            "zb_cert", "zb_translations", "tmdb_raw_zh_fetched"]
    cur = conn.cursor()
    existing = {r[1] for r in cur.execute("PRAGMA table_info(titles)")}
    for c in cols:
        if c not in existing:
            try:
                cur.execute(f"ALTER TABLE titles ADD COLUMN {c} TEXT")
            except Exception:
                pass
    conn.commit()

def run(conn, workers=16, limit=0, only_missing=True):
    ensure_cols(conn)
    cur = conn.cursor()
    q = "select id, tmdb_id, media_type, title, overview from titles where tmdb_id is not null and tmdb_id>0"
    if only_missing:
        q += " and tmdb_raw_zh_fetched is null"
    q += " order by popularity desc"
    rows = cur.execute(q).fetchall()
    if limit:
        rows = rows[:limit]
    print(f"[tmdb-zh] pending={len(rows)}", flush=True)
    done = 0
    lock = threading.Lock()
    buf = []

    def work(row):
        tid, tmid, mt, title, ov = row
        d = fetch(mt, tmid)
        return row, d

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, r) for r in rows]
        for f in as_completed(futs):
            (tid, tmid, mt, title, ov), d = f.result()
            if d is None:
                cur.execute("update titles set tmdb_raw_zh_fetched='-1' where id=?", (tid,))
                conn.commit(); continue
            zt = d.get("title") or d.get("name") or ""
            zo = d.get("overview") or ""
            tg = d.get("tagline") or ""
            alt = d.get("alternative_titles") or {}
            alts = [a.get("title") or a.get("name") for a in (alt.get("titles") or [])][:20]
            kw = [k.get("name") for k in ((d.get("keywords") or {}).get("keywords") or (d.get("keywords") or {}).get("results") or [])][:30]
            cert = ""
            if mt == "movie":
                rd = ((d.get("release_dates") or {}).get("results") or [])
                for c in rd:
                    if c.get("iso_3166_1") in ("CN", "HK", "TW", "US"):
                        for rel in c.get("release_dates") or []:
                            if rel.get("certification"):
                                cert = rel["certification"]; break
                        if cert: break
            else:
                cr = ((d.get("content_ratings") or {}).get("results") or [])
                for c in cr:
                    if c.get("iso_3166_1") in ("CN", "HK", "TW", "US") and c.get("rating"):
                        cert = c["rating"]; break
            cur.execute(
                "update titles set title_zh=?, overview_zh=?, tagline_zh=?, zb_aliases=?, zb_keywords=?, "
                "zb_cert=?, zb_translations=?, original_language=COALESCE(original_language,?), "
                "runtime=COALESCE(runtime,?), homepage=COALESCE(homepage,?), tmdb_raw_zh_fetched='1' where id=?",
                (zt, zo, tg, " | ".join([a for a in alts if a]), " | ".join([k for k in kw if k]),
                 cert, None, d.get("original_language"),
                 d.get("runtime") or (d.get("episode_run_time") or [None])[0],
                 d.get("homepage"), tid))
            with lock:
                done += 1
            if done % 500 == 0:
                conn.commit()
                print(f"  [tmdb-zh] {done}/{len(rows)}", flush=True)
    conn.commit()
    progress_set(conn, "tmdb_zh", page_done=done, status="done", item_count=done)
    print(f"[tmdb-zh] DONE {done}", flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    conn = get_conn()
    run(conn, a.workers, a.limit, only_missing=not a.all)
    cur = conn.cursor()
    print("with zh title:", cur.execute("select count(*) from titles where title_zh is not null and title_zh!=''").fetchone()[0])
    conn.close()

