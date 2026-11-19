# -*- coding: utf-8 -*-
"""修正融合阶段产生的伪影：tmdb_id<0 的豆瓣新建记录 → TMDB 反查真实条目并合并
用法：python repair_douban_dupes.py
"""
import os, sys, json, time, sqlite3, threading, queue, unicodedata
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

def nm(x):
    return unicodedata.normalize("NFKC", x or "").lower().replace(" ", "").replace("·", "")

def get_conn():
    c = sqlite3.connect(DB, timeout=180, isolation_level=None, check_same_thread=False)
    c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA busy_timeout=180000")
    return c

def search(s, query, year, kind):
    params = {"api_key": API_KEY, "query": query, "language": "zh-CN", "include_adult": "false"}
    if year:
        params["primary_release_year" if kind == "movie" else "first_air_date_year"] = year
    for att in range(3):
        try:
            r = s.get(f"{BASE}/search/{kind}", params=params, timeout=20)
            if r.status_code == 200:
                return (r.json() or {}).get("results") or []
            if r.status_code == 429:
                time.sleep(2 + att * 3); continue
        except Exception:
            time.sleep(1 + att)
    return []

def main():
    conn = get_conn()
    rows = conn.execute("""SELECT t.id,t.title,t.year,t.douban_id,t.media_type,t.category
                           FROM titles t WHERE t.tmdb_id < 0 AND t.douban_id IS NOT NULL""").fetchall()
    print(f"[repair] pseudo titles = {len(rows)}", flush=True)
    q = queue.Queue()
    for r in rows: q.put(r)
    lock = threading.Lock()
    stat = {"merged": 0, "keep": 0, "done": 0}

    def merge(pid, real_id, did):
        # 迁移子表数据
        for sql in (
            """INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,url,updated_at)
               SELECT ?,source,score,raw_score,scale,vote_count,rank_no,url,updated_at FROM title_ratings WHERE title_id=?
               ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score, vote_count=COALESCE(excluded.vote_count,vote_count)""",
            """INSERT INTO title_tags(title_id,tag,source,weight)
               SELECT ?,tag,source,weight FROM title_tags WHERE title_id=? ON CONFLICT(title_id,tag) DO NOTHING""",
            """INSERT INTO title_sources(title_id,source,source_id,url,match_type,confidence)
               SELECT ?,source,source_id,url,'tmdb_search',1.0 FROM title_sources WHERE title_id=?
               ON CONFLICT(source,source_id) DO NOTHING""",
            """INSERT INTO title_ext(title_id,k,v,source)
               SELECT ?,k,v,source FROM title_ext WHERE title_id=? ON CONFLICT(title_id,k,source) DO UPDATE SET v=excluded.v""",
            """INSERT INTO title_crew_ext(title_id,source,department,job,person_name,person_name_cn,source_person_id)
               SELECT ?,source,department,job,person_name,person_name_cn,source_person_id FROM title_crew_ext WHERE title_id=?
               ON CONFLICT(title_id,source,job,person_name) DO NOTHING""",
        ):
            try: conn.execute(sql, (real_id, pid))
            except Exception as e: print("  merge sub fail", e, flush=True)
        conn.execute("""UPDATE titles SET douban_id=COALESCE(douban_id,?), douban_score=COALESCE(douban_score,
                        (SELECT douban_score FROM titles WHERE id=?)),
                        douban_votes=COALESCE(douban_votes,(SELECT douban_votes FROM titles WHERE id=?)),
                        poster_path=COALESCE(NULLIF(poster_path,''),(SELECT poster_path FROM titles WHERE id=?)),
                        source_count=max(COALESCE(source_count,0),(SELECT COALESCE(source_count,0) FROM titles WHERE id=?))
                        WHERE id=?""", (did, pid, pid, pid, pid, real_id))
        for tb in ("title_ratings", "title_tags", "title_sources", "title_ext", "title_crew_ext"):
            conn.execute(f"DELETE FROM {tb} WHERE title_id=?", (pid,))
        conn.execute("DELETE FROM titles WHERE id=?", (pid,))
        conn.execute("UPDATE douban_item SET matched_title_id=? WHERE douban_id=?", (real_id, did))

    def worker():
        s = requests.Session(); s.headers.update({"User-Agent": "film-atlas/1.0"})
        while True:
            try: pid, title, year, did, mt, cat = q.get_nowait()
            except queue.Empty: return
            kinds = ["tv", "movie"] if mt == "tv" else ["movie", "tv"]
            real = None
            for kind in kinds:
                for c in search(s, title, year, kind)[:5]:
                    names = {c.get("title"), c.get("name"), c.get("original_title"), c.get("original_name")}
                    if not any(x and nm(x) == nm(title) for x in names):
                        continue
                    row = conn.execute("SELECT id FROM titles WHERE tmdb_id=? AND media_type=? AND id<>?",
                                       (c.get("id"), kind, pid)).fetchone()
                    if row: real = row[0]; break
                if real: break
            with lock:
                if real:
                    merge(pid, real, did); stat["merged"] += 1
                else:
                    stat["keep"] += 1
                stat["done"] += 1
                if stat["done"] % 500 == 0:
                    print(f"  [repair] {stat['done']} merged={stat['merged']} keep={stat['keep']}", flush=True)
            time.sleep(0.05)

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(CONC)]
    for t in ts: t.start()
    for t in ts: t.join()
    print(f"[repair] DONE merged={stat['merged']} keep(real unique)={stat['keep']}", flush=True)
    print("[repair] titles =", conn.execute("select count(*) from titles").fetchone()[0], flush=True)
    conn.close()

if __name__ == "__main__":
    main()
