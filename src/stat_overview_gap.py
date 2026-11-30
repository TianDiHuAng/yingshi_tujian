# -*- coding: utf-8 -*-
"""拆分简介缺口：有原文待翻译 vs 完全空白"""
import io, sys, re, sqlite3
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from config import DB_PATH

c = sqlite3.connect(DB_PATH, timeout=180)
c.execute('PRAGMA busy_timeout=180000')
CJK = re.compile(r'[\u4e00-\u9fff]')
V = "is_stub=0"


def one(sql):
    return c.execute(sql).fetchone()[0]


def breakdown(extra, label):
    base = f"FROM titles WHERE {V} AND {extra}"
    total = one("SELECT COUNT(*) " + base)
    zh = one("SELECT COUNT(*) " + base + " AND COALESCE(overview_zh,'')<>''")
    ov = one("SELECT COUNT(*) " + base + " AND COALESCE(overview,'')<>''")
    both_empty = one("SELECT COUNT(*) " + base + " AND COALESCE(overview,'')='' AND COALESCE(overview_zh,'')=''")
    only_zh = one("SELECT COUNT(*) " + base + " AND COALESCE(overview,'')='' AND COALESCE(overview_zh,'')<>''")
    print(f"\n[{label}] 共 {total}")
    print(f"  已有中文简介        {zh}")
    print(f"  有原文简介          {ov}  (其中缺中文 = {ov - (zh - only_zh)})")
    print(f"  原文与中文全空      {both_empty}")
    print(f"  仅中文有、原文空    {only_zh}")
    return total, ov, both_empty


breakdown("1=1", "全库有效")
breakdown("media_type='movie' AND is_anime=0", "电影")
breakdown("media_type='tv' AND is_anime=0", "电视剧")
breakdown("is_anime=1", "动漫")

print("\n=== 原文语种抽样（有原文但缺中文）===")
rows = c.execute(f"""SELECT id, COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''),original_title), overview
    FROM titles WHERE {V} AND COALESCE(overview,'')<>'' AND COALESCE(overview_zh,'')=''
    ORDER BY popularity DESC LIMIT 5""").fetchall()
for tid, name, ov in rows:
    han = len(CJK.findall(ov))
    lang = '中文' if han > len(ov) * 0.2 else ('日文含汉字' if han > 0 else '拉丁/其他')
    print(f"  {(name or '')[:24]:26} 长度{len(ov):4} 汉字{han:3} 判定={lang}")
    print(f"     {ov[:70].replace(chr(10),' ')}")
c.close()
