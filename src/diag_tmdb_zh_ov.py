# -*- coding: utf-8 -*-
"""诊断：抽样打印 TMDB zh-CN 实际返回，判断中文简介是否源端缺失"""
import io, sys, os, sqlite3
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'E:\ai_project\marvis_project\影视\src')
from config import API_KEY, DB_PATH
import requests

P = {'http': 'socks5h://127.0.0.1:10808', 'https': 'socks5h://127.0.0.1:10808'}
c = sqlite3.connect(DB_PATH, timeout=60)
rows = c.execute("""SELECT id,tmdb_id,media_type,title,title_zh,tmdb_raw_zh_fetched,douban_id
    FROM titles WHERE is_anime=1 AND is_stub=0 AND COALESCE(NULLIF(tmdb_id,''),'')<>''
    AND COALESCE(NULLIF(overview_zh,''),'')='' ORDER BY popularity DESC LIMIT 8""").fetchall()
print("已做过zh回查标记(tmdb_raw_zh_fetched=1)的动漫有效条数:",
      c.execute("SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND tmdb_raw_zh_fetched=1").fetchone()[0])
print("总动漫有效:", c.execute("SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0").fetchone()[0])
print()
s = requests.Session(); s.proxies = dict(P); s.timeout = 25
for tid, tmid, kind, t, tz, fetched, dbd in rows:
    try:
        r = s.get(f'https://api.themoviedb.org/3/{kind}/{tmid}', params={'api_key': API_KEY, 'language': 'zh-CN'})
        d = r.json()
        th = d.get('title') or d.get('name')
        ov = d.get('overview') or ''
        ol = d.get('original_language')
        print(f"id={tid} {kind}/{tmid} cn_flag={fetched} db={dbd} orig={ol}")
        print(f"   title={th!r} | overview(len={len(ov)})={ov[:80]!r}")
    except Exception as e:
        print(f"id={tid} ERR {e}")
c.close()
