# -*- coding: utf-8 -*-
"""增量补拼音：只处理 title_py 为空且有中文名的条目（全库，含动漫 7173 条）"""
import os, sys, sqlite3, time, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'E:\ai_project\marvis_project\影视\src')
DB = r'E:\ai_project\marvis_project\影视\data\media.db'

from pypinyin import lazy_pinyin, Style

conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA busy_timeout=3600000")
conn.execute("PRAGMA synchronous=NORMAL")

rows = conn.execute("""SELECT id, COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,'')) AS zh FROM titles
    WHERE COALESCE(NULLIF(title_py,''),'')=''
      AND COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,'')) IS NOT NULL""").fetchall()
print("待补拼音", len(rows), flush=True)

t0 = time.time(); buf = []; n = 0
for tid, zh in rows:
    py = "".join(lazy_pinyin(zh)).lower()
    p1 = "".join(lazy_pinyin(zh, style=Style.FIRST_LETTER)).lower()
    buf.append((py, p1, tid)); n += 1
    if len(buf) >= 10000:
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("UPDATE titles SET title_py=?, title_py1=? WHERE id=?", buf)
        conn.execute("COMMIT")
        buf = []; print("  ", n, "%.1fs" % (time.time()-t0), flush=True)
if buf:
    conn.execute("BEGIN IMMEDIATE")
    conn.executemany("UPDATE titles SET title_py=?, title_py1=? WHERE id=?", buf)
    conn.execute("COMMIT")

print("[pinyin done]", n, "%.1fs" % (time.time()-t0), flush=True)
print("剩余动漫缺拼音", conn.execute("""SELECT COUNT(*) FROM titles WHERE is_anime=1
  AND COALESCE(NULLIF(title_py,''),'')=''
  AND COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,'')) IS NOT NULL""").fetchone()[0], flush=True)
print("剩余全库缺拼音", conn.execute("""SELECT COUNT(*) FROM titles
  AND_PLACEHOLDER""").fetchone()[0] if False else "", flush=True)
conn.close()
