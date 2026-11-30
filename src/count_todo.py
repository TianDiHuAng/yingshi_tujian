# -*- coding: utf-8 -*-
"""统计豆瓣扩量剩余待做量（与 douban_expand.py 的 build_sql 口径一致）"""
import sqlite3, sys
sys.path.insert(0, r'E:\ai_project\marvis_project\影视\src')
DB = r'E:\ai_project\marvis_project\影视\data/media.db'

c = sqlite3.connect(DB, timeout=60)
c.execute('PRAGMA busy_timeout=60000')

try:
    from douban_expand import build_sql
    for scope in ('cn', 'anime'):
        sql = build_sql(scope, False)
        n = c.execute(f'SELECT count(*) FROM ({sql})').fetchone()[0]
        print(f'{scope} 待做: {n}')
except Exception as e:
    print('调用 build_sql 失败，改用内置口径:', e)
    q = """SELECT count(*) FROM titles
           WHERE douban_fetched IS NULL
             AND (origin_country LIKE '%中国%' OR origin_country LIKE '%大陆%'
                  OR origin_country LIKE '%香港%' OR origin_country LIKE '%台湾%')"""
    print('cn 待做(近似):', c.execute(q).fetchone()[0])

print('已标记成功:', c.execute("SELECT count(*) FROM titles WHERE douban_fetched='1'").fetchone()[0])
print('已标记未匹配:', c.execute("SELECT count(*) FROM titles WHERE douban_fetched='-1'").fetchone()[0])
c.close()
