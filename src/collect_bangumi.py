# -*- coding: utf-8 -*-
"""Bangumi 采集器
阶段A 列表全量(type=2 动画) -> bangumi_item 暂存
阶段B 详情+角色声优+制作组+关联 -> 写库
"""
import os, sys, json, time, argparse, threading, re
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn_safe as get_conn, progress_set, progress_get

B = "https://api.bgm.tv"
S = make_session(pool=24)
LIMITER = RateLimiter(qps=8.0)
LOCK = threading.Lock()

DDL = """
CREATE TABLE IF NOT EXISTS bangumi_item (
    bgm_id INTEGER PRIMARY KEY,
    name TEXT, name_cn TEXT, date TEXT, platform TEXT,
    rating REAL, rank_no INTEGER, votes INTEGER,
    summary TEXT, images TEXT, eps INTEGER, total_eps INTEGER,
    collection_wish INTEGER, collection_done INTEGER,
    tags_json TEXT, infobox_json TEXT, raw_json TEXT,
    detail_fetched INTEGER DEFAULT 0,
    title_id INTEGER,
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_bi_title ON bangumi_item(title_id);
CREATE INDEX IF NOT EXISTS idx_bi_rank ON bangumi_item(rank_no);
"""

def bgm_get(path, params=None, timeout=25):
    LIMITER.wait()
    for attempt in range(3):
        try:
            r = S.get(B + path, params=params, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code in (429, 503):
                time.sleep(2 * (attempt + 1)); continue
            time.sleep(1); 
        except Exception:
            time.sleep(1 + attempt)
    return None

def parse_eps(x):
    try:
        return int(str(x).strip())
    except Exception:
        return None

# ---------- 阶段A：列表 ----------
def fetch_list(conn, max_offset=30000, limit=50, workers=8):
    def one(off):
        return off, bgm_get("/v0/subjects", {"type": 2, "limit": limit, "offset": off})
    offsets = list(range(0, max_offset, limit))
    done = 0; total_items = 0
    cur = conn.cursor()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(one, o): o for o in offsets}
        for f in as_completed(futs):
            off, d = f.result()
            done += 1
            if not d or "data" not in d:
                continue
            rows = []
            for it in d["data"]:
                rows.append((
                    it.get("id"), it.get("name"), it.get("name_cn"), it.get("date"),
                    it.get("platform"), (it.get("rating") or {}).get("score"),
                    (it.get("rating") or {}).get("rank"), (it.get("rating") or {}).get("total"),
                    it.get("summary"), json.dumps(it.get("images") or {}, ensure_ascii=False),
                    parse_eps(it.get("eps")), parse_eps(it.get("total_episodes")),
                    (it.get("collection") or {}).get("wish"), (it.get("collection") or {}).get("collect"),
                    json.dumps(it.get("tags") or [], ensure_ascii=False),
                    json.dumps(it.get("infobox") or [], ensure_ascii=False),
                    json.dumps(it, ensure_ascii=False),
                ))
            with LOCK:
                cur.executemany(
                    "INSERT INTO bangumi_item(bgm_id,name,name_cn,date,platform,rating,rank_no,votes,summary,images,eps,total_eps,"
                    "collection_wish,collection_done,tags_json,infobox_json,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(bgm_id) DO UPDATE SET name=excluded.name,name_cn=excluded.name_cn,date=excluded.date,"
                    "platform=excluded.platform,rating=excluded.rating,rank_no=excluded.rank_no,votes=excluded.votes,"
                    "summary=excluded.summary,images=excluded.images,eps=excluded.eps,total_eps=excluded.total_eps,"
                    "collection_wish=excluded.collection_wish,collection_done=excluded.collection_done,"
                    "tags_json=excluded.tags_json,infobox_json=excluded.infobox_json,raw_json=excluded.raw_json",
                    rows)
                total_items += len(rows)
                if done % 20 == 0:
                    conn.commit()
                    progress_set(conn, "bgm_list", page_done=done, status="running", item_count=total_items)
                    print(f"  [list] {done}/{len(offsets)} offsets, items={total_items}", flush=True)
    conn.commit()
    progress_set(conn, "bgm_list", page_done=len(offsets), status="done", item_count=total_items)
    print(f"[list] DONE items={total_items}", flush=True)

# ---------- 阶段B：详情 ----------
REL_MAP = {
    "前传": "prequel", "续集": "sequel", "动画": "main", "主线": "main",
    "同系列": "same_setting", "相同世界观": "same_setting", "外传": "side_story",
    "番外篇": "side_story", "总集篇": "summary", "其他": "other", "角色出演": "crossover",
    "不同世界观": "different", "联动": "crossover",
}

def fetch_detail(bgm_id):
    d = bgm_get(f"/v0/subjects/{bgm_id}")
    if not d:
        return bgm_id, None, None, None, None
    chars = bgm_get(f"/v0/subjects/{bgm_id}/characters") or []
    persons = bgm_get(f"/v0/subjects/{bgm_id}/persons") or []
    rels = bgm_get(f"/v0/subjects/{bgm_id}/subjects") or []
    return bgm_id, d, chars, persons, rels

def infobox_get(infobox, *keys):
    for it in infobox or []:
        if it.get("key") in keys:
            v = it.get("value")
            if isinstance(v, list):
                return [x.get("v") for x in v if isinstance(x, dict)]
            return [v] if v else []
    return []

def write_detail(conn, bgm_id, d, chars, persons, rels):
    cur = conn.cursor()
    rating = d.get("rating") or {}
    tags = d.get("tags") or []
    infobox = d.get("infobox") or []
    cur.execute(
        "UPDATE bangumi_item SET name=?,name_cn=?,date=?,platform=?,rating=?,rank_no=?,votes=?,summary=?,images=?,"
        "eps=?,total_eps=?,collection_wish=?,collection_done=?,tags_json=?,infobox_json=?,raw_json=?,detail_fetched=1,"
        "updated_at=datetime('now','localtime') WHERE bgm_id=?",
        (d.get("name"), d.get("name_cn"), d.get("date"), d.get("platform"), rating.get("score"), rating.get("rank"),
         rating.get("total"), d.get("summary"), json.dumps(d.get("images") or {}, ensure_ascii=False),
         parse_eps(d.get("eps")), parse_eps(d.get("total_episodes")),
         (d.get("collection") or {}).get("wish"), (d.get("collection") or {}).get("collect"),
         json.dumps(tags, ensure_ascii=False), json.dumps(infobox, ensure_ascii=False),
         json.dumps(d, ensure_ascii=False), bgm_id))
    # 关联最终 title
    row = cur.execute("select title_id from bangumi_item where bgm_id=?", (bgm_id,)).fetchone()
    tid = row[0] if row else None
    if tid:
        # 标签
        for t in tags[:40]:
            if t.get("name"):
                cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)",
                            (tid, t.get("name"), "bangumi", t.get("count") or 0))
        # 评分
        if rating.get("score"):
            cur.execute("INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,url,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,datetime('now','localtime')) "
                        "ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score,raw_score=excluded.raw_score,"
                        "vote_count=excluded.vote_count,rank_no=excluded.rank_no,updated_at=datetime('now','localtime')",
                        (tid, "bangumi", float(rating["score"]), float(rating["score"]), 10,
                         rating.get("total"), rating.get("rank"), f"https://bgm.tv/subject/{bgm_id}"))
        cur.execute("UPDATE titles SET bangumi_id=?,bangumi_score=?,bangumi_rank=? WHERE id=?",
                    (bgm_id, rating.get("score"), rating.get("rank"), tid))
        # 源映射
        cur.execute("INSERT OR IGNORE INTO title_sources(title_id,source,source_id,url,match_type,confidence) "
                    "VALUES(?,?,?,?,?,?)", (tid, "bangumi", str(bgm_id), f"https://bgm.tv/subject/{bgm_id}", "auto", 0.9))
        # 声优
        for c in chars or []:
            cname = c.get("name")
            for a in c.get("actors") or []:
                cur.execute("INSERT OR IGNORE INTO voice_credits(title_id,source,character,person_name,language,source_person_id) "
                            "VALUES(?,?,?,?,?,?)",
                            (tid, "bangumi", cname, a.get("name"), "ja", str(a.get("id"))))
        # 制作人员
        for p in persons or []:
            rel = p.get("relation") or ""
            cur.execute("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                        "VALUES(?,?,?,?,?,?)",
                        (tid, "bangumi", "production", rel, p.get("name"), str(p.get("id"))))
            if rel in ("动画制作", "制作", "製作"):
                cur.execute("INSERT OR IGNORE INTO title_studios(title_id,source,studio_id,name,role) VALUES(?,?,?,?,?)",
                            (tid, "bangumi", str(p.get("id")), p.get("name"), "animation"))
        # 制作公司 from infobox
        for key in ("动画制作", "製作", "制作", "配給"):
            for v in infobox_get(infobox, key):
                if v:
                    cur.execute("INSERT OR IGNORE INTO title_studios(title_id,source,name,role) VALUES(?,?,?,?)",
                                (tid, "bangumi", str(v), "production"))
                    cur.execute("UPDATE titles SET studio_main=COALESCE(studio_main,?) WHERE id=?", (str(v), tid))
        # 关联
        for r in rels or []:
            rt = REL_MAP.get(r.get("relation"), "related")
            cur.execute("INSERT OR IGNORE INTO title_relations(title_id,relation_type,related_source,related_id,related_title,related_year) "
                        "VALUES(?,?,?,?,?,?)",
                        (tid, rt, "bangumi", str(r.get("id")), r.get("name_cn") or r.get("name"),
                         int(str(r.get("date") or "0")[:4]) if str(r.get("date") or "")[:4].isdigit() else None))
        # 扩展字段
        for it in infobox:
            k = it.get("key")
            v = it.get("value")
            if isinstance(v, list):
                v = " / ".join(str(x.get("v")) for x in v if isinstance(x, dict) and x.get("v"))
            if k and v:
                cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)", (tid, k, str(v), "bangumi"))

def fetch_details(conn, workers=10, limit_n=None, only_top=False):
    cur = conn.cursor()
    if only_top:
        ids = [r[0] for r in cur.execute(
            "select bgm_id from bangumi_item where detail_fetched=0 order by collection_done desc, votes desc")]
    else:
        ids = [r[0] for r in cur.execute("select bgm_id from bangumi_item where detail_fetched=0 order by bgm_id")]
    if limit_n:
        ids = ids[:limit_n]
    print(f"[detail] pending={len(ids)}", flush=True)
    done = 0; written = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_detail, i): i for i in ids}
        for f in as_completed(futs):
            try:
                bgm_id, d, chars, persons, rels = f.result()
            except Exception:
                continue
            done += 1
            if d:
                with LOCK:
                    try:
                        write_detail(conn, bgm_id, d, chars, persons, rels)
                        written += 1
                    except Exception as e:
                        conn.rollback()
                        print("  write err", bgm_id, type(e).__name__, e, flush=True)
                    if written % 100 == 0:
                        conn.commit()
                        progress_set(conn, "bgm_detail", page_done=done, status="running", item_count=written)
                        print(f"  [detail] {done}/{len(ids)} written={written}", flush=True)
            else:
                with LOCK:
                    cur.execute("UPDATE bangumi_item SET detail_fetched=-1 WHERE bgm_id=?", (bgm_id,))
    conn.commit()
    progress_set(conn, "bgm_detail", page_done=done, status="done", item_count=written)
    print(f"[detail] DONE written={written}", flush=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["init", "list", "detail", "all"])
    ap.add_argument("--max-offset", type=int, default=30000)
    ap.add_argument("--limit-n", type=int, default=0)
    ap.add_argument("--top-only", action="store_true")
    ap.add_argument("--workers", type=int, default=10)
    a = ap.parse_args()
    conn = get_conn()
    conn.executescript(DDL); conn.commit()
    if a.stage in ("init", "list", "all"):
        fetch_list(conn, max_offset=a.max_offset)
    if a.stage in ("detail", "all"):
        fetch_details(conn, workers=a.workers, limit_n=a.limit_n or None, only_top=a.top_only)
    n = conn.execute("select count(*) from bangumi_item").fetchone()[0]
    print("bangumi_item total:", n)
    conn.close()

if __name__ == "__main__":
    main()
