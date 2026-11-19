# -*- coding: utf-8 -*-
"""AniList 采集器（年份分段版）
AniList Page 对 sort:ID 有约 9000 条翻页上限且无 id_greater 参数，
改用 seasonYear 逐年切分，每年数据量远小于上限，可完整覆盖。
"""
import os, sys, json, time, argparse, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn_safe as get_conn, progress_set

API = "https://graphql.anilist.co"
S = make_session(pool=8)
LIMITER = RateLimiter(qps=2.5)

Q = """
query($year:Int,$page:Int,$perPage:Int){
  Page(page:$page, perPage:$perPage){
    pageInfo{ total currentPage lastPage }
    media(type:ANIME, seasonYear:$year, sort:ID){
      id idMal
      title{ romaji english native }
      synonyms
      description(asHtml:false)
      startDate{ year month day } endDate{ year month day }
      season seasonYear format status episodes duration countryOfOrigin source
      averageScore meanScore popularity favourites isAdult
      genres
      tags{ name rank isMediaSpoiler }
      coverImage{ extraLarge large color } bannerImage
      studios(isMain:false){ edges{ isMain node{ id name } } }
      staff(perPage:25, sort:RELEVANCE){ edges{ role node{ id name{ full native } } } }
      characters(perPage:25, sort:ROLE){
        edges{ role node{ id name{ full native } } voiceActors(language:JAPANESE){ id name{ full native } } }
      }
      externalLinks{ id url site type }
      relations{ edges{ relationType node{ id type title{ romaji native } startDate{ year } } } }
      rankings{ rank type allTime year season }
    }
  }
}
"""

def gql(year, page, per_page=50, retry=6):
    last = None
    for i in range(retry):
        LIMITER.wait()
        try:
            r = S.post(API, json={"query": Q, "variables": {"year": year, "page": page, "perPage": per_page}}, timeout=60)
            if r.status_code == 200:
                d = r.json()
                if d.get("errors"):
                    last = str(d["errors"])[:200]
                    if "Not Found" in last:
                        return {"media": [], "pageInfo": {"lastPage": page}}
                    time.sleep(2 * (i + 1)); continue
                pg = (d.get("data") or {}).get("Page") or {}
                return {"media": pg.get("media") or [], "pageInfo": pg.get("pageInfo") or {}}
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", 20)) + 2); continue
            if r.status_code in (500, 502, 503, 504):
                time.sleep(3 * (i + 1)); continue
            last = f"HTTP{r.status_code}"
            time.sleep(2 * (i + 1))
        except Exception as e:
            last = str(e)[:100]
            time.sleep(2 + i * 2)
    print(f"  [warn] year={year} page={page} failed: {last}", flush=True)
    return None

def ds(d):
    if not d: return None
    y, m, dd = d.get("year"), d.get("month"), d.get("day")
    if y and m and dd: return f"{y:04d}-{m:02d}-{dd:02d}"
    return str(y) if y else None

def save_page(conn, media):
    cur = conn.cursor()
    rows = []
    for m in media:
        t = m.get("title") or {}
        studios = [{"id": e["node"]["id"], "name": e["node"]["name"], "main": e["isMain"]}
                   for e in (m.get("studios") or {}).get("edges", [])]
        staff = [{"id": e["node"]["id"], "name": (e["node"]["name"] or {}).get("full"),
                  "native": (e["node"]["name"] or {}).get("native"), "role": e.get("role")}
                 for e in (m.get("staff") or {}).get("edges", [])]
        chars = []
        for e in (m.get("characters") or {}).get("edges", []):
            va = e.get("voiceActors") or []
            chars.append({"role": e.get("role"),
                          "char": (e["node"].get("name") or {}).get("full"),
                          "char_native": (e["node"].get("name") or {}).get("native"),
                          "char_id": e["node"].get("id"),
                          "va": [{"id": v.get("id"), "name": (v.get("name") or {}).get("full")} for v in va]})
        ext = [{"id": e.get("id"), "url": e.get("url"), "site": e.get("site")}
               for e in (m.get("externalLinks") or [])]
        rel = []
        for e in (m.get("relations") or {}).get("edges", []):
            n = e["node"]
            rel.append({"id": n["id"], "type": n.get("type"), "rel": e.get("relationType"),
                        "title": (n.get("title") or {}).get("native") or (n.get("title") or {}).get("romaji"),
                        "year": ((n.get("startDate") or {}) or {}).get("year")})
        rows.append((
            m.get("id"), m.get("idMal"), t.get("romaji"), t.get("english"), t.get("native"),
            " | ".join(m.get("synonyms") or []), m.get("format"), m.get("status"), m.get("season"),
            m.get("seasonYear"), ds(m.get("startDate")), ds(m.get("endDate")),
            m.get("episodes"), m.get("duration"), m.get("countryOfOrigin"), m.get("source"),
            m.get("averageScore"), m.get("meanScore"), m.get("popularity"), m.get("favourites"),
            " | ".join(m.get("genres") or []),
            json.dumps([{"name": x["name"], "rank": x.get("rank"), "spoiler": x.get("isMediaSpoiler")}
                        for x in (m.get("tags") or [])], ensure_ascii=False),
            json.dumps(studios, ensure_ascii=False), json.dumps(staff, ensure_ascii=False),
            json.dumps(chars, ensure_ascii=False),
            json.dumps(ext, ensure_ascii=False), json.dumps(rel, ensure_ascii=False),
            json.dumps(m.get("rankings") or [], ensure_ascii=False), m.get("description"),
            (m.get("coverImage") or {}).get("extraLarge") or (m.get("coverImage") or {}).get("large"),
            m.get("bannerImage"), 1 if m.get("isAdult") else 0,
            json.dumps(m, ensure_ascii=False),
        ))
    cur.executemany(
        "INSERT INTO anilist_item(anilist_id,id_mal,title_romaji,title_english,title_native,synonyms,format,status,"
        "season,season_year,start_date,end_date,episodes,duration,country,source,average_score,mean_score,popularity,"
        "favourites,genres,tags_json,studios_json,staff_json,characters_json,external_json,relations_json,rankings_json,"
        "description,cover,banner,is_adult,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(anilist_id) DO UPDATE SET average_score=excluded.average_score,popularity=excluded.popularity,"
        "favourites=excluded.favourites,staff_json=excluded.staff_json,characters_json=excluded.characters_json,"
        "tags_json=excluded.tags_json,external_json=excluded.external_json,raw_json=excluded.raw_json,"
        "updated_at=datetime('now','localtime')", rows)
    return len(rows)

def ensure_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS anilist_item (
        anilist_id INTEGER PRIMARY KEY, id_mal INTEGER,
        title_romaji TEXT, title_english TEXT, title_native TEXT, synonyms TEXT,
        format TEXT, status TEXT, season TEXT, season_year INTEGER,
        start_date TEXT, end_date TEXT, episodes INTEGER, duration INTEGER, country TEXT, source TEXT,
        average_score INTEGER, mean_score INTEGER, popularity INTEGER, favourites INTEGER,
        genres TEXT, tags_json TEXT, studios_json TEXT, staff_json TEXT, characters_json TEXT,
        external_json TEXT, relations_json TEXT, rankings_json TEXT, description TEXT,
        cover TEXT, banner TEXT, is_adult INTEGER DEFAULT 0,
        raw_json TEXT, detail_fetched INTEGER DEFAULT 1, title_id INTEGER,
        updated_at TEXT DEFAULT (datetime('now','localtime')))""")
    try:
        conn.execute("ALTER TABLE anilist_item ADD COLUMN characters_json TEXT")
    except Exception:
        pass
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_title ON anilist_item(title_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_year ON anilist_item(season_year)")
    conn.commit()

def run(conn, start_year=1940, end_year=2027, per_page=50):
    ensure_table(conn)
    cur = conn.cursor()
    total = 0
    for year in range(start_year, end_year + 1):
        done_key = f"anilist_year_{year}"
        row = cur.execute("select status from collect_progress where task_key=?", (done_key,)).fetchone()
        if row and row[0] == "done":
            continue
        page = 1
        last_page = 1
        got = 0
        while page <= last_page:
            d = gql(year, page, per_page)
            if d is None:
                print(f"  [fail] year={year} page={page} -> retry later", flush=True)
                break
            media = d["media"]
            if not media:
                break
            got += save_page(conn, media)
            conn.commit()
            last_page = int(d["pageInfo"].get("lastPage") or page)
            if last_page > 60:  # 安全阀
                last_page = 60
            page += 1
        total += got
        progress_set(conn, done_key, page_done=page - 1, status="done", item_count=got)
        print(f"[anilist] {year} pages={page-1} items={got} cumulative={total}", flush=True)
    progress_set(conn, "anilist_cursor", page_done=end_year - start_year + 1, status="done", item_count=total)
    print(f"[anilist] ALL DONE new={total}", flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-year", type=int, default=1940)
    ap.add_argument("--end-year", type=int, default=2027)
    ap.add_argument("--per-page", type=int, default=50)
    a = ap.parse_args()
    conn = get_conn()
    run(conn, a.start_year, a.end_year, a.per_page)
    print("anilist_item:", conn.execute("select count(*) from anilist_item").fetchone()[0])
    conn.close()
