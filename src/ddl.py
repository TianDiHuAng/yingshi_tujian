import sqlite3, os, json
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "media.db")
c = sqlite3.connect(p, timeout=60)
for t in ["titles", "title_ratings", "title_tags", "title_sources", "title_crew_ext", "title_ext", "people", "title_people"]:
    r = c.execute("select sql from sqlite_master where name=?", (t,)).fetchone()
    print("====", t, "====")
    print(r[0] if r else "NOT EXIST")
    if r:
        try:
            print("  rows:", c.execute(f"select count(*) from {t}").fetchone()[0])
        except Exception as e:
            print("  err", e)
