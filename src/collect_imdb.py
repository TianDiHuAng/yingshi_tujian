# -*- coding: utf-8 -*-
"""IMDb 官方公开数据集采集器
标题/评分/演职员/人名 数据集流式解析，与库内作品匹配并回填
数据集源：https://datasets.imdbws.com/
"""
import os, sys, gzip, io, re, json, time, argparse, sqlite3, unicodedata
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, get_conn
from config import ROOT

IMDB_DIR = os.path.join(ROOT, "data", "imdb")
BASE = "https://datasets.imdbws.com/"
FILES = {
    "title.basics.tsv.gz": 220,
    "title.ratings.tsv.gz": 8,
    "title.crew.tsv.gz": 62,
    "name.basics.tsv.gz": 265,
}
S = make_session(pool=4)

def download(name, retry=3):
    os.makedirs(IMDB_DIR, exist_ok=True)
    path = os.path.join(IMDB_DIR, name)
    if os.path.exists(path) and os.path.getsize(path) > 1024:
        print(f"  [skip] {name} exists {os.path.getsize(path)/1048576:.0f}MB", flush=True)
        return path
    for i in range(retry):
        try:
            t0 = time.time()
            with S.get(BASE + name, stream=True, timeout=120) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length", 0))
                done = 0
                tmp = path + ".part"
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1024 * 512):
                        if not chunk: continue
                        f.write(chunk); done += len(chunk)
                        if total and done % (20 * 1024 * 1024) < 1024 * 512:
                            speed = done / max(time.time() - t0, 0.1) / 1048576
                            print(f"    {name}: {done/1048576:.0f}/{total/1048576:.0f}MB  {speed:.1f}MB/s", flush=True)
                os.replace(tmp, path)
            print(f"  [ok] {name} {os.path.getsize(path)/1048576:.0f}MB", flush=True)
            return path
        except Exception as e:
            print(f"  [retry {i}] {name}: {type(e).__name__} {e}", flush=True)
            time.sleep(3 * (i + 1))
    return None

def norm(s):
    if not s: return ""
    s = unicodedata.normalize("NFKC", str(s)).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s

def iter_tsv(path, cols=None):
    """流式读取 IMDb TSV（gzip）"""
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f:
        header = f.readline().rstrip("\n").split("\t")
        idx = {c: i for i, c in enumerate(header)}
        buf = []
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(header):
                parts += [""] * (len(header) - len(parts))
            yield parts, idx

def build_match_index(conn):
    """构建库内匹配索引"""
    cur = conn.cursor()
    by_imdb = {}
    by_title = defaultdict(list)
    for tid, imdb_id, title, en, orig, year, mt in cur.execute(
            "select id, imdb_id, title, english_title, original_title, year, media_type from titles"):
        if imdb_id:
            by_imdb[imdb_id.strip()] = tid
        for nm in (title, en, orig):
            k = norm(nm)
            if k and len(k) >= 2:
                by_title[(k, year)].append(tid)
                if year:
                    for dy in (1, -1):
                        by_title[(k, year + dy)].append(tid)
    print(f"  index: imdb_ids={len(by_imdb)} titles={len(by_title)}", flush=True)
    return by_imdb, by_title

def stage_index(conn):
    """解析 basics + ratings，只保留命中记录"""
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS imdb_title (
        tconst TEXT PRIMARY KEY,
        title_type TEXT, primary_title TEXT, original_title TEXT,
        is_adult INTEGER, start_year INTEGER, end_year INTEGER,
        runtime INTEGER, genres TEXT,
        avg_rating REAL, num_votes INTEGER,
        title_id INTEGER,
        match_type TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_imdb_tid ON imdb_title(title_id);
    """)
    conn.commit()
    by_imdb, by_title = build_match_index(conn)
    cur = conn.cursor()

    # 1) basics
    path = os.path.join(IMDB_DIR, "title.basics.tsv.gz")
    matched, scanned = 0, 0
    rows = []
    for parts, ix in iter_tsv(path):
        scanned += 1
        tconst = parts[ix["tconst"]]
        tid = by_imdb.get(tconst)
        mt = "imdb_id"
        if not tid:
            ty = parts[ix["startYear"]]
            y = int(ty) if ty.isdigit() else None
            for nm in (parts[ix["primaryTitle"]], parts[ix["originalTitle"]]):
                k = norm(nm)
                if not k: continue
                cand = by_title.get((k, y))
                if cand:
                    tid = cand[0]; mt = "title_year"; break
        if not tid:
            continue
        matched += 1
        sy = parts[ix["startYear"]]
        ey = parts[ix["endYear"]]
        rt = parts[ix["runtimeMinutes"]]
        rows.append((tconst, parts[ix["titleType"]], parts[ix["primaryTitle"]], parts[ix["originalTitle"]],
                     1 if parts[ix["isAdult"]] == "1" else 0,
                     int(sy) if sy.isdigit() else None, int(ey) if ey.isdigit() else None,
                     int(rt) if rt.isdigit() else None, parts[ix["genres"]], tid, mt))
        if len(rows) >= 5000:
            cur.executemany("INSERT OR REPLACE INTO imdb_title(tconst,title_type,primary_title,original_title,is_adult,"
                            "start_year,end_year,runtime,genres,title_id,match_type) VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
            conn.commit(); rows = []
        if scanned % 2000000 == 0:
            print(f"    basics scanned={scanned/1e6:.1f}M matched={matched}", flush=True)
    if rows:
        cur.executemany("INSERT OR REPLACE INTO imdb_title(tconst,title_type,primary_title,original_title,is_adult,"
                        "start_year,end_year,runtime,genres,title_id,match_type) VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    print(f"  basics DONE scanned={scanned} matched={matched}", flush=True)

    # 2) ratings
    path = os.path.join(IMDB_DIR, "title.ratings.tsv.gz")
    hit = {r[0] for r in cur.execute("select tconst from imdb_title")}
    print(f"    ratings hit-set={len(hit)}", flush=True)
    n = 0; rows = []
    for parts, ix in iter_tsv(path):
        tconst = parts[ix["tconst"]]
        if tconst not in hit:
            continue
        try:
            avg = float(parts[ix["averageRating"]]); votes = int(parts[ix["numVotes"]])
        except Exception:
            continue
        rows.append((avg, votes, tconst)); n += 1
        if len(rows) >= 10000:
            cur.executemany("update imdb_title set avg_rating=?, num_votes=? where tconst=?", rows)
            conn.commit(); rows = []
    if rows:
        cur.executemany("update imdb_title set avg_rating=?, num_votes=? where tconst=?", rows)
    conn.commit()
    print(f"  ratings DONE matched={n}", flush=True)


def stage_writeback(conn):
    """把 IMDb 数据回填到 titles / 多源表"""
    cur = conn.cursor()
    n = 0
    for (tid, tconst, avg, votes, runtime, genres, mtype) in cur.execute(
            "select title_id,tconst,avg_rating,num_votes,runtime,genres,match_type from imdb_title where title_id is not null"):
        if not tid: continue
        cur.execute("update titles set imdb_id=COALESCE(imdb_id,?), imdb_rating=?, imdb_votes=?, "
                    "runtime=COALESCE(runtime,?) where id=?", (tconst, avg, votes, runtime, tid))
        cur.execute("INSERT OR IGNORE INTO title_sources(title_id,source,source_id,url,match_type,confidence) "
                    "VALUES(?,?,?,?,?,?)",
                    (tid, "imdb", tconst, f"https://www.imdb.com/title/{tconst}/", mtype or "auto",
                     1.0 if mtype == "imdb_id" else 0.75))
        if avg:
            cur.execute("INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,url,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,datetime('now','localtime')) "
                        "ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score,raw_score=excluded.raw_score,"
                        "vote_count=excluded.vote_count,updated_at=datetime('now','localtime')",
                        (tid, "imdb", float(avg), float(avg), 10, votes, f"https://www.imdb.com/title/{tconst}/"))
        if genres:
            for g in genres.split(","):
                if g and g != "\\N":
                    cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)",
                                (tid, g, "imdb", 0))
        n += 1
        if n % 3000 == 0:
            conn.commit()
            print(f"    writeback {n}", flush=True)
    conn.commit()
    print(f"  writeback DONE {n}", flush=True)


def stage_crew(conn):
    """导演/编剧 数据集"""
    path = os.path.join(IMDB_DIR, "title.crew.tsv.gz")
    if not os.path.exists(path):
        print("  crew dataset missing, skip", flush=True); return
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS imdb_crew (
        tconst TEXT, nconst TEXT, job TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_icrew_t ON imdb_crew(tconst);
    """)
    conn.commit()
    cur = conn.cursor()
    hit = {r[0] for r in cur.execute("select tconst from imdb_title where title_id is not null")}
    rows = []; n = 0
    for parts, ix in iter_tsv(path):
        tconst = parts[ix["tconst"]]
        if tconst not in hit: continue
        for d in (parts[ix["directors"]] or "").split(","):
            if d and d != "\\N":
                rows.append((tconst, d, "director")); n += 1
        for w in (parts[ix["writers"]] or "").split(","):
            if w and w != "\\N":
                rows.append((tconst, w, "writer")); n += 1
        if len(rows) >= 10000:
            cur.executemany("insert into imdb_crew values(?,?,?)", rows); conn.commit(); rows = []
    if rows:
        cur.executemany("insert into imdb_crew values(?,?,?)", rows)
    conn.commit()
    print(f"  crew DONE rows={n}", flush=True)


def stage_names(conn):
    """人物补充：把 imdb_crew 中的 nconst 映射姓名并写入 credits/title_crew_ext"""
    path = os.path.join(IMDB_DIR, "name.basics.tsv.gz")
    if not os.path.exists(path):
        print("  name.basics missing, skip", flush=True); return
    cur = conn.cursor()
    need = {r[0] for r in cur.execute("select distinct nconst from imdb_crew")}
    print(f"  need nconst={len(need)}", flush=True)
    info = {}
    for parts, ix in iter_tsv(path):
        nc = parts[ix["nconst"]]
        if nc in need:
            info[nc] = (parts[ix["primaryName"]], parts[ix["birthYear"]], parts[ix["deathYear"]],
                        parts[ix["primaryProfession"]])
            if len(info) >= len(need):
                break
    print(f"  names found={len(info)}", flush=True)
    rows = []
    for (tconst, nconst, job) in cur.execute("select tconst,nconst,job from imdb_crew"):
        p = info.get(nconst)
        if not p: continue
        tid_row = cur.execute("select title_id from imdb_title where tconst=? limit 1", (tconst,)).fetchone()
        if not tid_row or not tid_row[0]: continue
        rows.append((tid_row[0], "imdb", "production", job, p[0], nconst))
        if len(rows) >= 5000:
            cur.executemany("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", rows); conn.commit(); rows = []
    if rows:
        cur.executemany("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                        "VALUES(?,?,?,?,?,?)", rows)
    conn.commit()
    print("  names DONE", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all")
    a = ap.parse_args()
    os.makedirs(IMDB_DIR, exist_ok=True)
    if a.stage in ("all", "download"):
        for f in FILES:
            download(f)
    conn = get_conn()
    if a.stage in ("all", "index"):
        stage_index(conn)
    if a.stage in ("all", "writeback"):
        stage_writeback(conn)
    if a.stage in ("all", "crew"):
        stage_crew(conn)
    if a.stage in ("all", "names"):
        stage_names(conn)
    for t in ("imdb_title", "imdb_crew"):
        try:
            print(t, conn.execute(f"select count(*) from {t}").fetchone()[0])
        except Exception:
            pass
    conn.close()

if __name__ == "__main__":
    main()
