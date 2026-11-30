# -*- coding: utf-8 -*-
"""隔离空壳条目：is_stub=1 表示无海报+无中文名+无原简介的死条目。可重复执行（幂等重算）。
仅对 is_anime=1 生效，不改动非动漫条目。"""
import sqlite3, time, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
DB = r'E:\ai_project\marvis_project\影视\data\media.db'

ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
STUB = f"""is_anime=1 AND COALESCE(NULLIF(poster_path,''),'')='' AND {ZH} IS NULL
          AND COALESCE(NULLIF(overview_zh,''),NULLIF(overview,''),'')=''"""

conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA busy_timeout=3600000")
conn.execute("PRAGMA synchronous=NORMAL")
cols = [r[1] for r in conn.execute("PRAGMA table_info(titles)")]
if 'is_stub' not in cols:
    conn.execute("ALTER TABLE titles ADD COLUMN is_stub INTEGER DEFAULT 0")
    print("加列 is_stub", flush=True)

t0 = time.time()
conn.execute("BEGIN IMMEDIATE")
n1 = conn.execute(f"UPDATE titles SET is_stub=1 WHERE {STUB}").rowcount
conn.execute("COMMIT")
print(f"标记空壳 +{n1}  %.1fs" % (time.time()-t0), flush=True)

conn.execute("BEGIN IMMEDIATE")
n2 = conn.execute(f"UPDATE titles SET is_stub=0 WHERE is_stub=1 AND NOT({STUB})").rowcount
conn.execute("COMMIT")
print(f"撤销标记 -{n2}", flush=True)

try:
    conn.execute("CREATE INDEX IF NOT EXISTS idx_titles_stub ON titles(is_anime,is_stub)")
except Exception as e:
    print("索引跳过", e, flush=True)

q = lambda s: conn.execute(s).fetchone()[0]
print("--- 结果 ---")
print("动漫总数", q("SELECT COUNT(*) FROM titles WHERE is_anime=1"))
print("动漫空壳(is_stub=1)", q("SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=1"))
print("动漫有效(is_stub=0)", q("SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0"))
print("动漫区国分布(有效):")
for r in conn.execute("""SELECT COALESCE(NULLIF(origin_country,''),'未知') c, COUNT(*) n FROM titles
    WHERE is_anime=1 AND is_stub=0 GROUP BY c ORDER BY n DESC LIMIT 8"""):
    print(f"   {r[0]:6s} {r[1]}")
conn.close()
