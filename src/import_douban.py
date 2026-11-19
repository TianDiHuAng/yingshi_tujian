# -*- coding: utf-8 -*-
"""把 data/douban_items.jsonl 批量导入 douban_item 表（幂等、批处理、低锁竞争）"""
import os, sys, json, sqlite3
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
JSONL = os.path.join(ROOT, "data", "douban_items.jsonl")

COLS = [("douban_id", "TEXT"), ("type", "TEXT"), ("title", "TEXT"), ("card_subtitle", "TEXT"),
        ("year", "INTEGER"), ("countries", "TEXT"), ("genres", "TEXT"), ("directors", "TEXT"),
        ("actors", "TEXT"), ("rating", "REAL"), ("votes", "INTEGER"), ("tags", "TEXT"),
        ("honors", "TEXT"), ("pic", "TEXT"), ("source_list", "TEXT"), ("updated_at", "TEXT"),
        ("matched_title_id", "INTEGER")]

def main():
    conn = sqlite3.connect(DB, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    exist = {r[1] for r in conn.execute("PRAGMA table_info(douban_item)")}
    if not exist:
        cols = ",".join(f"{n} {t}" for n, t in COLS)
        conn.execute(f"CREATE TABLE douban_item({cols}, PRIMARY KEY(douban_id))")
    else:
        for n, t in COLS:
            if n not in exist:
                try: conn.execute(f"ALTER TABLE douban_item ADD COLUMN {n} {t}")
                except Exception as e: print("alter fail", n, e)
    conn.commit()
    seen = set()
    batch = []
    total = 0
    for line in open(JSONL, encoding="utf-8"):
        line = line.strip()
        if not line: continue
        try: rec = json.loads(line)
        except Exception: continue
        did = rec.get("douban_id")
        if not did or did in seen: continue
        seen.add(did)
        batch.append((did, rec.get("type"), rec.get("title"), rec.get("card_subtitle"),
                      rec.get("year"), rec.get("countries"), rec.get("genres"), rec.get("directors"),
                      rec.get("actors"), rec.get("rating"), rec.get("votes"),
                      " | ".join(rec.get("tags") or [])[:500], " | ".join(rec.get("honors") or [])[:300],
                      rec.get("pic"), rec.get("source_list"),
                      __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        if len(batch) >= 500:
            _flush(conn, batch); total += len(batch); batch = []
    if batch:
        _flush(conn, batch); total += len(batch)
    print("[import-douban] jsonl unique =", len(seen), "processed =", total, flush=True)
    print("[import-douban] table rows =", conn.execute("select count(*) from douban_item").fetchone()[0], flush=True)
    conn.close()

def _flush(conn, batch):
    sql = """INSERT INTO douban_item(douban_id,type,title,card_subtitle,year,countries,genres,directors,
             actors,rating,votes,tags,honors,pic,source_list,updated_at)
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
             ON CONFLICT(douban_id) DO UPDATE SET
               type=excluded.type, title=excluded.title, card_subtitle=excluded.card_subtitle,
               year=COALESCE(excluded.year,year), countries=COALESCE(NULLIF(excluded.countries,''),countries),
               genres=COALESCE(NULLIF(excluded.genres,''),genres),
               directors=COALESCE(NULLIF(excluded.directors,''),directors),
               actors=COALESCE(NULLIF(excluded.actors,''),actors),
               rating=COALESCE(excluded.rating,rating), votes=COALESCE(excluded.votes,votes),
               tags=CASE WHEN length(COALESCE(excluded.tags,''))>length(COALESCE(tags,'')) THEN excluded.tags ELSE tags END,
               honors=COALESCE(NULLIF(excluded.honors,''),honors),
               pic=COALESCE(NULLIF(excluded.pic,''),pic),
               source_list=CASE WHEN instr(COALESCE(source_list,''),COALESCE(excluded.source_list,''))>0
                                THEN source_list ELSE COALESCE(source_list,'')||','||COALESCE(excluded.source_list,'') END,
               updated_at=excluded.updated_at"""
    for _ in range(6):
        try:
            conn.executemany(sql, batch); conn.commit(); return
        except sqlite3.OperationalError as e:
            if "locked" in str(e) or "busy" in str(e):
                import time; time.sleep(2)
            else:
                raise

if __name__ == "__main__":
    main()
