# -*- coding: utf-8 -*-
"""按新口径统计各 scope 待回查量，用于给出完成时间估算"""
import io, sys, sqlite3
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from config import DB_PATH

c = sqlite3.connect(DB_PATH, timeout=180)
c.execute('PRAGMA busy_timeout=180000')
ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
NEED = f"({ZH} IS NULL OR COALESCE(NULLIF(poster_path,''),'')='')"


def n(extra):
    s = f"SELECT COUNT(*) FROM titles WHERE COALESCE(NULLIF(tmdb_id,''),'')<>'' AND {NEED} AND {extra}"
    return c.execute(s).fetchone()[0]


V = "is_stub=0"
mv = n(f"{V} AND is_anime=0 AND media_type='movie'")
tv = n(f"{V} AND is_anime=0 AND media_type='tv'")
an = n(f"is_anime=1 AND {V}")
tot = n(V)
print(f"movie 待回查 {mv}")
print(f"tv    待回查 {tv}")
print(f"anime 待回查 {an}")
print(f"全库  待回查 {tot}")
for rate in (15, 21):
    h = tot / rate / 3600
    print(f"  按 {rate} 条/秒 -> {h:.1f} 小时")
c.close()
