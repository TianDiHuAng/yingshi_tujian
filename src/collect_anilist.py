# -*- coding: utf-8 -*-
"""AniList 采集器：游标分页全量 anime，含声优/工作室/标签/外部ID/关联"""
import os, sys, json, time, argparse, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn, progress_set

API = "https://graphql.anilist.co"
S = make_session(pool=8)
LIMITER = RateLimiter(qps=1.6)
LOCK = threading.Lock()

DDL = """
CREATE TABLE IF NOT EXISTS anilist_item (
    anilist_id INTEGER PRIMARY KEY,
    id_mal INTEGER,
    title_romaji TEXT, title_english TEXT, title_native TEXT, synonyms TEXT,
    format TEXT, status TEXT, season TEXT, season_year INTEGER,
    start_date TEXT, end_date TEXT,
    episodes INTEGER, duration INTEGER, country TEXT, source TEXT,
    average_score INTEGER, mean_score INTEGER, popularity INTEGER, favourites INTEGER,
    genres TEXT, tags_json TEXT, studios_json TEXT, staff_json TEXT,
    external_json TEXT, relations_json TEXT, rankings_json TEXT, description TEXT,
    cover TEXT, banner TEXT, is_adult INTEGER DEFAULT 0,
    raw_json TEXT, detail_fetched INTEGER DEFAULT 1,
    title_id INTEGER,
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_ai_title ON anilist_item(title_id);
CREATE INDEX IF NOT EXISTS idx_ai_score ON anilist_item(average_score);
"""

Q = """
query($page:Int,$perPage:Int){
  Page(page:$page, perPage:$perPage){
    pageInfo{ total currentPage lastPage hasNextPage }
    media(type:ANIME, sort:ID){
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
      externalLinks{ id url site type }
      relations{ edges{ relationType node{ id type title{ romaji native } startDate{ year } } } }
      rankings{ rank type allTime year season }
    }
  }
}
"""

def gql(page, per_page=50, retry=5):
    for i in range(retry):
        LIMITER.wait()
        try:
            r = S.post(API, json={"query": Q, "variables": {"page": page, "perPage": per_page}}, timeout=45)
            if r.status_code == 200:
                d = r.json()
                if "errors" in d:
                    print("  gql errors", str(d["errors"])[:150], flush=True)
                return d.get("data")
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 30))
                print(f"  429 wait {wait}s", flush=True); time.sleep(wait + 2); continue
            time.sleep(3 * (i + 1))
        except Exception as e:
            time.sleep(2 + i * 2)
    return None

def ds(d):
    if not d: return None
    y = d.get("year"); m = d.get("month"); dd = d.get("day")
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
        ext = [{"id": e.get("id"), "url": e.get("url"), "site": e.get("site")}
               for e in (m.get("externalLinks") or [])]
        rel = []
        for e in (m.get("relations") or {}).get("edges", []):
            n = e["node"]
            rel.append({"id": n["id"], "type": n.get("type"), "rel": e.get("relationType"),
                        "title": (n.get("title") or {}).get("native") or (n.get("title") or {}).get("romaji"),
                        "year": ((n.get("startDate") or {}) or {}).get("year")})
        rk = m.get("rankings") or []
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
            json.dumps(ext, ensure_ascii=False), json.dumps(rel, ensure_ascii=False),
            json.dumps(rk, ensure_ascii=False), m.get("description"),
            (m.get("coverImage") or {}).get("extraLarge") or (m.get("coverImage") or {}).get("large"),
            m.get("bannerImage"), 1 if m.get("isAdult") else 0,
            json.dumps(m, ensure_ascii=False),
        ))
    cur.executemany(
        "INSERT INTO anilist_item(anilist_id,id_mal,title_romaji,title_english,title_native,synonyms,format,status,"
        "season,season_year,start_date,end_date,episodes,duration,country,source,average_score,mean_score,popularity,"
        "favourites,genres,tags_json,studios_json,staff_json,external_json,relations_json,rankings_json,description,"
        "cover,banner,is_adult,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(anilist_id) DO UPDATE SET title_romaji=excluded.title_romaji,title_english=excluded.title_english,"
        "title_native=excluded.title_native,average_score=excluded.average_score,popularity=excluded.popularity,"
        "favourites=excluded.favourites,staff_json=excluded.staff_json,tags_json=excluded.tags_json,"
        "external_json=excluded.external_json,raw_json=excluded.raw_json,updated_at=datetime('now','localtime')",
        rows)

def run(conn, start_page=1, end_page=800, workers=3):
    page = start_page
    total = 0
    while page <= end_page:
        batch = list(range(page, min(page + workers, end_page + 1)))
        res = {}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(gql, p): p for p in batch}
            for f in as_completed(futs):
                res[futs[f]] = f.result()
        empty = 0
        for p in batch:
            d = res.get(p)
            if not d or not (d.get("Page") or {}).get("media"):
                empty += 1
                continue
            media = d["Page"]["media"]
            save_page(conn, media)
            total += len(media)
        conn.commit()
        progress_set(conn, "anilist_list", page_done=page + workers - 1, status="running", item_count=total)
        print(f"  [anilist] page {page+workers-1} items={total}", flush=True)
        if empty == len(batch):
            print("[anilist] all empty -> done", flush=True)
            break
        page += workers
    conn.commit()
    progress_set(conn, "anilist_list", page_done=page, status="done", item_count=total)
    print("[anilist] DONE", total, flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=800)
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    conn = get_conn(); conn.executescript(DDL); conn.commit()
    run(conn, a.start, a.end, a.workers)
    print("anilist_item:", conn.execute("select count(*) from anilist_item").fetchone()[0])
    conn.close()
