import sqlite3, os
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "media.db")
c = sqlite3.connect(p)
print(c.execute("select sql from sqlite_master where name='titles'").fetchone()[0])
print("---")
print(c.execute("select count(*) from titles").fetchone()[0])
print("--- progress ---")
for r in c.execute("select task_key,page_done,status,item_count from collect_progress where task_key like '%bgm%' or task_key like '%anilist%'"):
    print(r)
print("--- anilist ---", c.execute("select count(*) from anilist_item").fetchone()[0])
print("--- bgm detail ---", c.execute("select sum(detail_fetched=1), count(*) from bangumi_item").fetchone())
