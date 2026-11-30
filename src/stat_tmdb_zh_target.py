# -*- coding: utf-8 -*-
"""统计 TMDB zh-CN 回查的目标集规模与结构"""
import sqlite3, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
DB = r'E:\ai_project\marvis_project\影视\data\media.db'
c = sqlite3.connect(DB, timeout=60); c.execute('PRAGMA busy_timeout=60000')
q = lambda s: c.execute(s).fetchone()[0]
ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
HAS_T = "COALESCE(NULLIF(tmdb_id,''),'')<>''"
NEED = f"""({ZH} IS NULL OR COALESCE(NULLIF(overview_zh,''),'')='' OR COALESCE(NULLIF(poster_path,''),'')='')"""

print("=== 有 tmdb_id 的条目 ===")
print("全库有tmdb_id", q(f"SELECT COUNT(*) FROM titles WHERE {HAS_T}"))
print("全库有tmdb_id且三缺其一", q(f"SELECT COUNT(*) FROM titles WHERE {HAS_T} AND {NEED}"))
print("动漫有tmdb_id", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND {HAS_T}"))
print("动漫有tmdb且三缺", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND {HAS_T} AND {NEED}"))
print()
print("=== 动漫按 is_stub 拆分 ===")
NO_OV = "COALESCE(NULLIF(overview_zh,''),'')=''"
NO_PS = "COALESCE(NULLIF(poster_path,''),'')=''"
for stub in (0, 1):
    base = "SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=" + str(stub)
    a = q(base)
    b = q(base + " AND " + HAS_T + " AND " + NEED)
    d = q(base + " AND " + ZH + " IS NULL")
    e = q(base + " AND " + NO_OV)
    f = q(base + " AND " + NO_PS)
    print(f"is_stub={stub}: 总数 {a} / 三缺 {b} / 缺中文名 {d} / 缺中文简介 {e} / 缺海报 {f}")
print()
print("=== 全库按类型 ===")
for r in c.execute(f"""SELECT media_type, COUNT(*) n,
       SUM(CASE WHEN {ZH} IS NULL THEN 1 ELSE 0 END) no_zh,
       SUM(CASE WHEN COALESCE(NULLIF(overview_zh,''),'')='' THEN 1 ELSE 0 END) no_ov,
       SUM(CASE WHEN COALESCE(NULLIF(poster_path,''),'')='' THEN 1 ELSE 0 END) no_poster
       FROM titles GROUP BY media_type ORDER BY n DESC LIMIT 6"""):
    print(f"{r[0]:10s} 总{r[1]:>8} 缺中文名{r[2]:>8} 缺简介{r[3]:>8} 缺海报{r[4]:>8}")
print()
print("=== 动漫三缺样本(popularity降序) ===")
for r in c.execute(f"""SELECT id,tmdb_id,media_type,title,title_zh,popularity FROM titles
    WHERE is_anime=1 AND is_stub=0 AND {HAS_T} AND {NEED} ORDER BY popularity DESC LIMIT 6"""):
    print("  ", r)
c.close()
