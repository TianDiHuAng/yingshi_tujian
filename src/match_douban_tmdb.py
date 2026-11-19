# -*- coding: utf-8 -*-
"""豆瓣未匹配条目 → TMDB search 反查，建立精确关联（避免同一影片库内重复）
用法：python match_douban_tmdb.py [--limit N]
"""
import os, sys, json, time, sqlite3, threading, queue, argparse
import requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
try:
    from config import TMDB_KEY as API_KEY
except Exception:
    from config import API_KEY
BASE = "https://api.themoviedb.org/3"
DB = os.path.join(ROOT, "data", "media.db")
CONC = 8

def get_conn():
    c = sqlite3.connect(DB, timeout=180, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA busy_timeout=180000")
    return c

def search(sess, query, year, kind):
    params = {"api_key": API_KEY, "query": query, "language": "zh-CN", "include_adult": "false"}
    if year:
        params["primary_release_year" if kind == "movie" else "first_air_date_year"] = year
    for attempt in range(3):
        try:
            r = sess.get(f"{BASE}/search/{kind}", params=params, timeout=20)
            if r.status_code == 200:
                res = (r.json() or {}).get("results") or []
                return res[:5]
            if r.status_code == 429:
                time.sleep(2 + attempt * 3); continue
        except Exception:
            time.sleep(1 + attempt)
    return []

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    conn = get_conn()
    rows = conn.execute("""SELECT douban_id,type,title,year,countries,genres FROM douban_item
                           WHERE matched_title_id IS NULL AND title IS NOT NULL""").fetchall()
    # 也包含 -1 标记但其实是新建的，不再重试
    print(f"[match] pending = {len(rows)}", flush=True)
    sess = requests.Session()
    sess.headers.update({"User-Agent": "film-atlas/1.0"})
    q = queue.Queue()
    for r in rows: q.put(r)
    lock = threading.Lock()
    stat = {"ok": 0, "miss": 0, "done": 0}

    def worker():
        s = requests.Session(); s.headers.update({"User-Agent": "film-atlas/1.0"})
        while True:
            try: did, typ, title, year, countries, genres = q.get_nowait()
            except queue.Empty: return
            kind = "tv" if (typ or "").lower() in ("tv", "剧集") else "movie"
            cands = search(s, title, year, kind)
            if not cands and kind == "movie":
                cands = search(s, title, year, "tv"); kind2 = "tv"
            else:
                kind2 = kind
            tid = None; tmdb_id = None; mt = None
            for c in cands:
                cid = c.get("id")
                # 名称必须一致（规范化后）
                names = {c.get("title") or "", c.get("name") or "", c.get("original_title") or "", c.get("original_name") or ""}
                tgt = __import__("unicodedata").normalize("NFKC", title or "").lower().replace(" ", "")
                def nm(x): return __import__("unicodedata").normalize("NFKC", x or "").lower().replace(" ", "")
                if not any(nm(n) == tgt for n in names if n):
                    continue
                for k in ("movie", "tv"):
                    row = conn.execute("SELECT id FROM titles WHERE tmdb_id=? AND media_type=?", (cid, k)).fetchone()
                    if row:
                        tid = row[0]; tmdb_id = cid; mt = k; break
                if tid: break
            if tid:
                with lock:
                    stat["ok"] += 1
                    conn.execute("UPDATE douban_item SET matched_title_id=? WHERE douban_id=?", (tid, did))
                    conn.execute("""UPDATE titles SET douban_id=COALESCE(douban_id,?) WHERE id=?""", (str(did), tid))
            else:
                with lock: stat["miss"] += 1
            with lock:
                stat["done"] += 1
                if stat["done"] % 500 == 0:
                    print(f"  [match] {stat['done']}/{q.qsize()+stat['done']} ok={stat['ok']} miss={stat['miss']}", flush=True)
            q.task_done()
            time.sleep(0.05)

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(CONC)]
    for t in threads: t.start()
    for t in threads: t.join()
    print(f"[match] DONE ok={stat['ok']} miss={stat['miss']}", flush=True)
    conn.close()

if __name__ == "__main__":
    main()
