# -*- coding: utf-8 -*-
"""数据库优化：WAL 模式 + 索引（多进程并发写必需）"""
import sqlite3, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "media.db")
c = sqlite3.connect(DB, timeout=180)
c.execute("PRAGMA journal_mode=WAL")
c.execute("PRAGMA synchronous=NORMAL")
c.execute("PRAGMA cache_size=-64000")
c.execute("PRAGMA temp_store=MEMORY")
print("journal_mode =", c.execute("PRAGMA journal_mode").fetchone()[0])
idx = [
    "CREATE INDEX IF NOT EXISTS idx_titles_year ON titles(year)",
    "CREATE INDEX IF NOT EXISTS idx_titles_media ON titles(media_type, category)",
    "CREATE INDEX IF NOT EXISTS idx_titles_vote ON titles(vote_average DESC)",
    "CREATE INDEX IF NOT EXISTS idx_titles_pop ON titles(popularity DESC)",
    "CREATE INDEX IF NOT EXISTS idx_titles_imdb ON titles(imdb_id)",
    "CREATE INDEX IF NOT EXISTS idx_titles_bgm ON titles(bangumi_id)",
    "CREATE INDEX IF NOT EXISTS idx_titles_al ON titles(anilist_id)",
    "CREATE INDEX IF NOT EXISTS idx_titles_country ON titles(origin_country)",
    "CREATE INDEX IF NOT EXISTS idx_titles_douban ON titles(douban_id)",
    "CREATE INDEX IF NOT EXISTS idx_credits_person ON credits(person_id)",
    "CREATE INDEX IF NOT EXISTS idx_credits_title ON credits(title_id)",
    "CREATE INDEX IF NOT EXISTS idx_genres_title ON genres(title_id)",
]
for s in idx:
    try:
        c.execute(s)
    except Exception as e:
        print("skip", s[:50], str(e)[:60])
c.commit()
print("tables:", c.execute("select count(*) from sqlite_master where type='table'").fetchone()[0])
print("titles:", c.execute("select count(*) from titles").fetchone()[0])
c.close()
