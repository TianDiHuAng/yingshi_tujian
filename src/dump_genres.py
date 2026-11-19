import sqlite3
db = r"D:\Users\Administrator\AppData\Roaming\Tencent\Marvis\User\3ADEED6C492EB53F77956396BC66C875\workspace\conv_7c4de50dd318492e9780a5ab6a868fb5\output\影视图鉴\data\media.db"
c = sqlite3.connect(db)
for t in ("genres", "title_genres"):
    print("===", t)
    for r in c.execute(f"PRAGMA table_info({t})"):
        print("  ", r[1], r[2])
print(list(c.execute("select * from genres limit 5")))
