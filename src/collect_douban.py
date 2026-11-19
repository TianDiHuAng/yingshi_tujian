# -*- coding: utf-8 -*-
"""豆瓣采集器（基于 m.douban.com rexxar 移动端 API）
作用：补中文评分、豆瓣 ID、导演/演员、类型标签、别名、IMDb 链接
"""
import os, sys, json, time, argparse, re, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn_safe as get_conn, progress_set

BASE = "https://m.douban.com/rexxar/api/v2"
S = make_session(pool=4, retries=1)
LIMITER = RateLimiter(qps=1.2)
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})

def api(path, retry=3):
    for i in range(retry):
        LIMITER.wait()
        try:
            r = S.get(BASE + path, timeout=25)
            if r.status_code == 200:
                try:
                    return r.json()
                except Exception:
                    return None
            if r.status_code == 404:
                return None
            if r.status_code in (403, 429):
                time.sleep(8 + i * 8); continue
            time.sleep(2 * (i + 1))
        except Exception:
            time.sleep(2 + i * 2)
    return None

def norm(s):
    if not s: return ""
    s = str(s).lower()
    return re.sub(r"[\s\W_]+", "", s)

def search(q, kind):
    import urllib.parse
    d = api(f"/search/subjects?q={urllib.parse.quote(q)}&type={kind}&count=8&start=0")
    if not d: return []
    items = ((d.get("subjects") or {}) or {}).get("items") or []
    out = []
    for it in items:
        tgt = it.get("target") or {}
        rt = tgt.get("rating")
        out.append({
            "id": str(tgt.get("id") or ""),
            "title": tgt.get("title"),
            "year": (tgt.get("year") or ""),
            "type": tgt.get("type") or kind,
            "card_subtitle": tgt.get("card_subtitle") or "",
            "rating": (rt.get("value") if isinstance(rt, dict) else None),
        })
    return out

def detail(kind, did):
    return api(f"/{kind}/{did}")

def pick(cands, name, year, media_type):
    best = None; best_score = 0
    n0 = norm(name)
    for c in cands:
        if not c["id"]: continue
        ct = (c.get("type") or "").lower()
        if ct and ct not in ("movie", "tv", "anime"):
            continue
        sc = 0.5
        if norm(c.get("title")) == n0: sc += 0.3
        elif n0 and n0 in norm(c.get("title")): sc += 0.15
        cy = str(c.get("year") or "")
        if year and cy.isdigit():
            d = abs(int(cy) - int(year))
            if d == 0: sc += 0.2
            elif d <= 1: sc += 0.1
            elif d > 3: sc -= 0.35
        if sc > best_score:
            best_score = sc; best = c
    return best, best_score

def ensure_cols(conn):
    cur = conn.cursor()
    ex = {r[1] for r in cur.execute("PRAGMA table_info(titles)")}
    for c, t in [("douban_id", "TEXT"), ("douban_score", "REAL"), ("douban_votes", "INTEGER"),
                 ("douban_url", "TEXT"), ("douban_fetched", "TEXT")]:
        if c not in ex:
            try: cur.execute(f"ALTER TABLE titles ADD COLUMN {c} {t}")
            except Exception: pass
    conn.commit()

def add_rating(conn, tid, score, votes, url):
    if not score: return
    try: s10 = round(float(score), 2)
    except Exception: return
    conn.execute("INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,url,updated_at) "
                 "VALUES(?,?,?,?,?,?,?,datetime('now','localtime')) "
                 "ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score,raw_score=excluded.raw_score,"
                 "vote_count=excluded.vote_count,updated_at=datetime('now','localtime')",
                 (tid, "douban", s10, float(score), 10.0, votes, url))

def write_detail(conn, tid, kind, did, d):
    cur = conn.cursor()
    rating = d.get("rating") or {}
    score = rating.get("value")
    votes = rating.get("count")
    url = d.get("url") or f"https://movie.douban.com/subject/{did}/"
    cur.execute("update titles set douban_id=?, douban_score=?, douban_votes=?, douban_url=?, douban_fetched='1' where id=?",
                (str(did), score, votes, url, tid))
    add_rating(conn, tid, score, votes, url)
    conn.execute("INSERT OR IGNORE INTO title_sources(title_id,source,source_id,url,match_type,confidence) "
                 "VALUES(?,?,?,?,?,?)", (tid, "douban", str(did), url, "title_year", 0.85))
    # 类型
    for g in d.get("genres") or []:
        cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)", (tid, g, "douban", 0))
    for c in ((d.get("tags") or []) or [])[:15]:
        nm = c.get("name") if isinstance(c, dict) else None
        if nm:
            cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)", (tid, nm, "douban", 0))
    # 导演/演员/编剧
    for key, job in (("directors", "director"), ("actors", "actor")):
        for p in (d.get(key) or [])[:30]:
            if p.get("name"):
                cur.execute("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", (tid, "douban", "crew", job, p["name"], str(p.get("id"))))
    # 别名/国家/语言/片长/IMDb
    for a in (d.get("aka") or [])[:15]:
        if a:
            cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)", (tid, "别名", a, "douban"))
    for c in (d.get("countries") or [])[:5]:
        cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)", (tid, "制片国家", c, "douban"))
    if d.get("pubdate"):
        cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)", (tid, "首播/上映", str(d["pubdate"]), "douban"))
    if d.get("durations"):
        for du in d["durations"][:3]:
            cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)", (tid, "片长", du, "douban"))
    imdb = d.get("imdb_id") or ((d.get("vendor") or []) or [{}])[0].get("url")
    if d.get("imdb"):
        cur.execute("update titles set imdb_id=COALESCE(imdb_id,?) where id=?", (d["imdb"], tid))
    if d.get("intro") and not d.get("_no_intro"):
        pass
    cur.execute("update titles set overview_zh=COALESCE(NULLIF(overview_zh,''),?) where id=?", (d.get("intro"), tid))

def run(conn, limit=0, workers=2, only_cn=True):
    ensure_cols(conn)
    cur = conn.cursor()
    q = ("select id, title, title_zh, year, media_type, category from titles "
         "where douban_fetched is null and year is not null and year between 1900 and 2026")
    if only_cn:
        q += " and (title_zh is not null and title_zh!='' or title glob '*[^ -~]*')"
    q += " order by popularity desc"
    rows = cur.execute(q).fetchall()
    if limit: rows = rows[:limit]
    print(f"[douban] pending={len(rows)}", flush=True)
    done = 0; hit = 0
    for (tid, title, title_zh, year, mt, cat) in rows:
        name = (title_zh or title or "").strip()
        if not name: continue
        kind = "movie" if mt == "movie" else "tv"
        cands = search(name, kind)
        best, sc = pick(cands, name, year, mt)
        if not best or sc < 0.75:
            cur2 = conn.cursor()
            cur2.execute("update titles set douban_fetched='-1' where id=?", (tid,))
            conn.commit(); done += 1
            continue
        d = detail(kind, best["id"])
        if d:
            write_detail(conn, tid, kind, best["id"], d)
            hit += 1
        else:
            conn.execute("update titles set douban_fetched='-1' where id=?", (tid,))
        done += 1
        if done % 100 == 0:
            conn.commit()
            progress_set(conn, "douban", page_done=done, status="running", item_count=hit)
            print(f"  [douban] {done}/{len(rows)} hit={hit}", flush=True)
    conn.commit()
    progress_set(conn, "douban", page_done=done, status="done", item_count=hit)
    print(f"[douban] DONE scanned={done} hit={hit}", flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    conn = get_conn()
    run(conn, a.limit, a.workers, only_cn=not a.all)
    cur = conn.cursor()
    print("douban hit:", cur.execute("select count(*) from titles where douban_id is not null").fetchone()[0])
    conn.close()
