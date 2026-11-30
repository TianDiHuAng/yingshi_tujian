# -*- coding: utf-8 -*-
"""数据一致性体检：海报路径格式、中文名字段、简介字段的异常分布"""
import io, sys, sqlite3
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from config import DB_PATH

c = sqlite3.connect(DB_PATH, timeout=120)
c.execute('PRAGMA busy_timeout=120000')
q = lambda s: c.execute(s).fetchone()[0]

print("=== 海报路径格式（有效条目）===")
V = "is_stub=0"
print("总有效", q(f"SELECT COUNT(*) FROM titles WHERE {V}"))
print("  以 / 开头", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND poster_path LIKE '/%'"))
print("  以 http 开头", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND poster_path LIKE 'http%'"))
print("  其它非空", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(poster_path,''),'')<>'' AND poster_path NOT LIKE '/%' AND poster_path NOT LIKE 'http%'"))
print("  空", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(poster_path,''),'')=''"))
for r in c.execute(f"SELECT poster_path FROM titles WHERE {V} AND COALESCE(NULLIF(poster_path,''),'')<>'' AND poster_path NOT LIKE '/%' LIMIT 5"):
    print("   样例:", r[0][:90])

print("=== 中文名字段覆盖 ===")
print("  title_zh", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(title_zh,''),'')<>''"))
print("  title_zh_s", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(title_zh_s,''),'')<>''"))
print("  zb_aliases", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(zb_aliases,''),'')<>''"))

print("=== 简介 ===")
print("  overview 原文", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(overview,''),'')<>''"))
print("  overview_zh", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND COALESCE(NULLIF(overview_zh,''),'')<>''"))
print("  overview_zh 含HTML标签", q(f"SELECT COUNT(*) FROM titles WHERE {V} AND overview_zh LIKE '%<%'"))

print("=== 按媒体类型三缺（有效条目）===")
for mt in ('movie', 'tv'):
    b = f"{V} AND media_type='{mt}'"
    n = q(f"SELECT COUNT(*) FROM titles WHERE {b}")
    no_poster = q(f"SELECT COUNT(*) FROM titles WHERE {b} AND COALESCE(poster_path,'')=''")
    no_zh = q(f"SELECT COUNT(*) FROM titles WHERE {b} AND COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,'')) IS NULL")
    no_ov = q(f"SELECT COUNT(*) FROM titles WHERE {b} AND COALESCE(overview_zh,'')=''")
    print(f"  {mt} 共{n}: 缺海报 {no_poster}, 缺中文名 {no_zh}, 缺中文简介 {no_ov}")
c.close()
