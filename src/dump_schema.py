import sqlite3
db = r"D:\Users\Administrator\AppData\Roaming\Tencent\Marvis\User\3ADEED6C492EB53F77956396BC66C875\workspace\conv_7c4de50dd318492e9780a5ab6a868fb5\output\影视图鉴\data\media.db"
c = sqlite3.connect(db)
for t in ("titles", "title_ratings", "title_sources", "imdb_title", "title_ext"):
    print(f"=== {t} ===")
    for r in c.execute(f"PRAGMA table_info({t})"):
        print(" ", r[1], r[2], "NOTNULL" if r[3] else "")
print("=== indexes ===")
for r in c.execute("select name, tbl_name, sql from sqlite_master where type='index' and sql is not null"):
    print(" ", r[0], "on", r[1])
