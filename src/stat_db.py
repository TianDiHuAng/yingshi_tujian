import sqlite3, os
db = r"D:\Users\Administrator\AppData\Roaming\Tencent\Marvis\User\3ADEED6C492EB53F77956396BC66C875\workspace\conv_7c4de50dd318492e9780a5ab6a868fb5\output\影视图鉴\data\media.db"
c = sqlite3.connect(db)
tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print("=== tables ===")
for t in tabs:
    try:
        n = c.execute(f"select count(*) from {t}").fetchone()[0]
        print(f"{t:24s} {n}")
    except Exception as e:
        print(t, "ERR", e)
print("=== titles 分布 ===")
try:
    for row in c.execute("select media_type, category, count(*) from titles group by 1,2 order by 3 desc limit 15"):
        print(row)
    print("有 imdb_id:", c.execute("select count(*) from titles where imdb_id is not null and imdb_id<>''").fetchone()[0])
    print("有 douban_id:", c.execute("select count(*) from titles where douban_id is not null and douban_id<>''").fetchone()[0])
    print("有 tmdb_id:", c.execute("select count(*) from titles where tmdb_id is not null").fetchone()[0])
    print("有海报:", c.execute("select count(*) from titles where poster_path is not null and poster_path<>''").fetchone()[0])
except Exception as e:
    print("ERR", e)
