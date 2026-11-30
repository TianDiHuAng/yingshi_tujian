# -*- coding: utf-8 -*-
import sqlite3, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
c = sqlite3.connect(r'E:\ai_project\marvis_project\影视\data\media.db', timeout=60)
c.execute('PRAGMA busy_timeout=60000')
q = lambda s: c.execute(s).fetchone()[0]

print("=== 机翻样本 ===")
for r in c.execute("SELECT title, substr(overview,1,70), substr(overview_zh,1,80) FROM titles WHERE overview_zh_src='mt:google' LIMIT 5"):
    print("EN:", r[1])
    print("ZH:", r[2])
    print()

ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
NO_PS = "COALESCE(NULLIF(poster_path,''),'')=''"
NO_OV = "COALESCE(NULLIF(overview_zh,''),'')=''"
base = "FROM titles WHERE is_anime=1 AND is_stub=0"
print("=== 动漫有效覆盖现状 ===")
n = q("SELECT COUNT(*) " + base)
for label, cond in (("海报", NO_PS), ("中文名", ZH + " IS NULL"), ("中文简介", NO_OV), ("区国", "COALESCE(NULLIF(origin_country,''),'')=''")):
    miss = q("SELECT COUNT(*) " + base + " AND " + cond)
    print(f"{label}: 覆盖 {n-miss}/{n} = {(n-miss)/n*100:.1f}%  缺 {miss}")
print()
print("=== 待翻译量 ===")
print("动漫有效可翻译(有原文无中文)", q(f"SELECT COUNT(*) {base} AND {NO_OV} AND COALESCE(NULLIF(overview,''),'')<>'' AND COALESCE(overview_zh_src,'')=''"))
c.close()
