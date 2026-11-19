import sqlite3, os, requests, time
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "media.db")
c = sqlite3.connect(p, timeout=60)
c.execute("PRAGMA busy_timeout=30000")
def n(q):
    try: return c.execute(q).fetchone()[0]
    except Exception as e: return f"ERR {e}"
print("titles      ", n("select count(*) from titles"))
print("anilist     ", n("select count(*) from anilist_item"))
print("tvmaze      ", n("select count(*) from tvmaze_show"))
print("bangumi det ", n("select count(*) from bangumi_item where detail_fetched=1"))
print("titles tv   ", n("select count(*) from titles where media_type='tv'"))
print("sources     ", n("select count(*) from title_sources"))
print("ratings     ", n("select count(*) from title_ratings"))
for r in c.execute("select task_key,page_done,status,item_count from collect_progress order by task_key"):
    print("  prog", r)

t0 = time.time()
try:
    r = requests.get("https://api.tvmaze.com/shows?page=0", timeout=45,
                     headers={"User-Agent": "MovieEncyclopedia/1.0"})
    print("tvmaze http", r.status_code, "len", len(r.text), "t", round(time.time()-t0, 1))
except Exception as e:
    print("tvmaze FAIL", str(e)[:200], round(time.time()-t0, 1))
