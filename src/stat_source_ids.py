# -*- coding: utf-8 -*-
"""统计：已有外部 ID（bangumi/douban/anilist）但缺中文简介/中文名的条目，评估精准补全空间"""
import sqlite3, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
DB = r'E:\ai_project\marvis_project\影视\data\media.db'
c = sqlite3.connect(DB, timeout=60); c.execute('PRAGMA busy_timeout=60000')
q = lambda s: c.execute(s).fetchone()[0]
ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
NOOV = "COALESCE(NULLIF(overview_zh,''),'')=''"
has = lambda col: f"COALESCE(NULLIF({col},''),'')<>''"
nz = lambda col: f"COALESCE({col},0)<>0"

print("=== 动漫有效(39222) 外部ID覆盖 ===")
for col in ('bangumi_id', 'douban_id', 'anilist_id', 'imdb_id'):
    try:
        print(f"{col:12s} 非空 {q(f'SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {has(col)}')}"
              f" / 其中缺中文简介 {q(f'SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {has(col)} AND {NOOV}')}"
              f" / 缺中文名 {q(f'SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {has(col)} AND {ZH} IS NULL')}")
    except Exception as e:
        print(col, 'ERR', e)
print()
print("=== 动漫有效 缺中文简介的分层 ===")
print("缺中文简介总数", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {NOOV}"))
print("  其中 overview(原) 有值", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {NOOV} AND COALESCE(NULLIF(overview,''),'')<>''"))
print("  其中 overview_en 有值", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {NOOV} AND COALESCE(NULLIF(overview_en,''),'')<>''"))
print("  其中完全无任何简介", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {NOOV} AND COALESCE(NULLIF(overview,''),'')='' AND COALESCE(NULLIF(overview_en,''),'')=''"))
print()
print("=== 动漫有效 缺中文名 ===")
print("缺中文名总数", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {ZH} IS NULL"))
print("  有 bangumi_id", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {ZH} IS NULL AND {has('bangumi_id')}"))
print("  有 douban_id", q(f"SELECT COUNT(*) FROM titles WHERE is_anime=1 AND is_stub=0 AND {ZH} IS NULL AND {has('douban_id')}"))
print()
print("=== 全库外部ID覆盖(补中文简介的潜在池) ===")
for col in ('bangumi_id', 'douban_id', 'anilist_id'):
    try:
        print(f"{col:12s} 非空 {q(f'SELECT COUNT(*) FROM titles WHERE is_anime=1 AND {has(col)}')}")
    except Exception as e:
        print(col, 'ERR', e)
print()
print("=== bangumi 相关字段样本 ===")
for r in c.execute(f"""SELECT id,title,title_zh,bangumi_id,bangumi_score,bangumi_fetched,overview_zh FROM titles
    WHERE is_anime=1 AND is_stub=0 AND {has('bangumi_id')} AND {NOOV} LIMIT 5"""):
    print("  ", r)
c.close()
