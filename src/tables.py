import sqlite3, os
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "media.db")
c = sqlite3.connect(p, timeout=60)
rows = c.execute("select name from sqlite_master where type='table' order by name").fetchall()
for (n,) in rows:
    try:
        cnt = c.execute("select count(*) from " + n).fetchone()[0]
    except Exception as e:
        cnt = "ERR"
    print(n, cnt)
