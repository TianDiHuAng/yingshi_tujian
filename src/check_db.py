# -*- coding: utf-8 -*-
import sqlite3, os, sys
DB = r'E:\ai_project\marvis_project\影视\data/media.db'
c = sqlite3.connect(DB, timeout=60)
print('titles:', c.execute('SELECT count(*) FROM titles').fetchone()[0])
print('overview_zh非空:', c.execute("SELECT count(*) FROM titles WHERE overview_zh IS NOT NULL AND overview_zh<>''").fetchone()[0])
print('douban_fetched=1:', c.execute("SELECT count(*) FROM titles WHERE douban_fetched='1'").fetchone()[0])
c.close()
