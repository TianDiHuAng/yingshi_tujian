# -*- coding: utf-8 -*-
import sqlite3, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
c = sqlite3.connect(r'E:\ai_project\marvis_project\影视\data\media.db', timeout=120)
c.execute('PRAGMA busy_timeout=120000')
q = lambda s: c.execute(s).fetchone()[0]
print("已机翻入库", q("SELECT COUNT(*) FROM titles WHERE overview_zh_src='mt:google'"))
print("含HTML残留的机翻条数", q("SELECT COUNT(*) FROM titles WHERE overview_zh_src='mt:google' AND overview_zh LIKE '%<%'"))
ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
base = "FROM titles WHERE is_anime=1 AND is_stub=0"
n = q("SELECT COUNT(*) " + base)
print("动漫有效", n)
print("  有海报", q("SELECT COUNT(*) " + base + " AND COALESCE(NULLIF(poster_path,''),'')<>''"))
print("  有中文名", q("SELECT COUNT(*) " + base + " AND " + ZH + " IS NOT NULL"))
print("  有中文简介", q("SELECT COUNT(*) " + base + " AND COALESCE(NULLIF(overview_zh,''),'')<>''"))
c.close()
