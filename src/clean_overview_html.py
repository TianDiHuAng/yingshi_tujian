# -*- coding: utf-8 -*-
"""清洗 overview_zh 中残留的 HTML 标签/实体"""
import io, sys, re, sqlite3
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from config import DB_PATH

TAG = re.compile(r'<[^>]{1,80}>')


def clean(t):
    t = TAG.sub(' ', t)
    t = (t.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&quot;', '"')
          .replace('&#39;', "'").replace('&lt;', '<').replace('&gt;', '>'))
    return re.sub(r'\s{2,}', ' ', t).strip()


c = sqlite3.connect(DB_PATH, timeout=600, isolation_level=None)
c.execute('PRAGMA busy_timeout=600000')
c.execute('PRAGMA journal_mode=WAL')
rows = c.execute("SELECT id, overview_zh FROM titles WHERE overview_zh LIKE '%<%'").fetchall()
print("待清洗", len(rows))
upd = [(clean(t), i) for i, t in rows if clean(t) != (t or '')]
if upd:
    c.execute('BEGIN IMMEDIATE')
    c.executemany("UPDATE titles SET overview_zh=? WHERE id=?", upd)
    c.execute('COMMIT')
print("已清洗", len(upd))
print("剩余含HTML", c.execute("SELECT COUNT(*) FROM titles WHERE overview_zh LIKE '%<%'").fetchone()[0])
c.close()
