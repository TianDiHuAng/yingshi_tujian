# -*- coding: utf-8 -*-
"""豆瓣详情采集：补齐 IMDb ID / 别名 / 简介 / 编剧 / 语言 / 片长 / 上映日期
作用：① 字段丰富 ② 用 IMDb ID 作为最可靠的多源匹配桥梁
用法：python collect_douban_detail.py [--limit N]
"""
import os, sys, json, time, re, sqlite3, argparse
import requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
BASE = "https://m.douban.com/rexxar/api/v2"
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})

def get_conn():
    c = sqlite3.connect(DB, timeout=180, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA busy_timeout=180000")
    return c

EXT_COLS = [("imdb_id", "TEXT"), ("intro", "TEXT"), ("aka", "TEXT"), ("writers", "TEXT"),
            ("languages", "TEXT"), ("duration", "TEXT"), ("release_date", "TEXT"),
            ("episodes", "TEXT"), ("detail_fetched", "INTEGER DEFAULT 0"), ("pubdate", "TEXT"),
            ("country_raw", "TEXT"), ("genre_raw", "TEXT")]

def ensure(conn):
    exist = {r[1] for r in conn.execute("PRAGMA table_info(douban_item)")}
    for n, t in EXT_COLS:
        if n not in exist:
            conn.execute(f"ALTER TABLE douban_item ADD COLUMN {n} {t}")
    conn.commit()

def fetch(did):
    for att in range(3):
        try:
            r = S.get(f"{BASE}/movie/{did}", timeout=25)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (403, 429):
                time.sleep(6 + att * 8); continue
            if r.status_code == 404:
                return None
        except Exception:
            time.sleep(2 + att * 2)
    return None

def pick(info, key):
    v = info.get(key)
    if isinstance(v, list): return " / ".join(str(x) for x in v)
    return v

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    conn = get_conn(); ensure(conn)
    sql = "SELECT douban_id, title FROM douban_item WHERE COALESCE(detail_fetched,0)=0 AND title IS NOT NULL"
    if a.limit: sql += f" LIMIT {a.limit}"
    rows = conn.execute(sql).fetchall()
    print(f"[douban-detail] pending = {len(rows)}", flush=True)
    ok = 0; miss = 0
    for i, (did, title) in enumerate(rows):
        d = fetch(did)
        if not d:
            miss += 1
            conn.execute("UPDATE douban_item SET detail_fetched=-1 WHERE douban_id=?", (did,))
            if (i + 1) % 100 == 0:
                print(f"  [{i+1}/{len(rows)}] ok={ok} miss={miss}", flush=True)
            time.sleep(1.0); continue
        info = d.get("info") or d
        imdb = d.get("imdb") or info.get("imdb") or ""
        intro = d.get("intro") or ""
        aka = pick(info, "aka") or ""
        writers = pick(info, "writer") or pick(info, "screenwriter") or ""
        languages = pick(info, "language") or ""
        duration = pick(info, "duration") or ""
        pubdate = pick(info, "pubdate") or ""
        country = pick(info, "country") or ""
        genre = pick(info, "genre") or ""
        eps = info.get("episodes") or d.get("episodes_count") or ""
        rating = d.get("rating") or {}
        conn.execute("""UPDATE douban_item SET imdb_id=?, intro=?, aka=?, writers=?, languages=?, duration=?,
                        pubdate=?, country_raw=?, genre_raw=?, episodes=?, detail_fetched=1,
                        rating=COALESCE(?,rating), votes=COALESCE(?,votes), updated_at=datetime('now','localtime')
                        WHERE douban_id=?""",
                     (imdb, intro[:2000], aka[:500], writers[:300], languages[:200], duration[:100],
                      pubdate[:100], country[:100], genre[:200], str(eps)[:50],
                      (rating.get("value") if isinstance(rating, dict) else None),
                      (rating.get("count") if isinstance(rating, dict) else None), did))
        ok += 1
        if (i + 1) % 100 == 0:
            conn.commit()
            print(f"  [{i+1}/{len(rows)}] ok={ok} miss={miss}", flush=True)
        time.sleep(0.75)
    conn.commit()
    print(f"[douban-detail] DONE ok={ok} miss={miss}", flush=True)
    print("  with imdb:", conn.execute("SELECT count(*) FROM douban_item WHERE imdb_id IS NOT NULL AND imdb_id<>''").fetchone()[0], flush=True)

if __name__ == "__main__":
    main()
