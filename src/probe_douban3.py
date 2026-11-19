import sqlite3, os, json, urllib.parse
from collect_douban import search, detail
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "media.db")
c = sqlite3.connect(p, timeout=60)
print("total", c.execute("select count(*) from titles").fetchone()[0])
print("zh title", c.execute("select count(*) from titles where title_zh is not null and title_zh!=''").fetchone()[0])
print("glob cn", c.execute("select count(*) from titles where title glob '*[^ -~]*'").fetchone()[0])
rows = c.execute("select id,title,title_zh,year,media_type,popularity from titles order by popularity desc limit 6").fetchall()
for r in rows: print("row", r)
for r in rows[:3]:
    nm = r[2] or r[1]
    print("\n=== search:", nm, r[4])
    cs = search(nm, "movie" if r[4]=="movie" else "tv")
    print("cands", json.dumps(cs[:3], ensure_ascii=False))
    if cs:
        d = detail("movie" if r[4]=="movie" else "tv", cs[0]["id"])
        if d:
            print("detail keys", [k for k in d.keys()][:20])
            print("rating", d.get("rating"), "genres", d.get("genres"), "aka", (d.get("aka") or [])[:3])
            print("directors", [(x.get("name"), x.get("id")) for x in (d.get("directors") or [])[:3]])
            print("actors", [(x.get("name"), x.get("id")) for x in (d.get("actors") or [])[:3]])
