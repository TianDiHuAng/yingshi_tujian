# -*- coding: utf-8 -*-
"""导入 IMDb title.crew + name.basics → persons / credits（导演、编剧）"""
import os, sys, gzip, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")
IMDB = os.path.join(ROOT, "data", "imdb")
CREW = os.path.join(IMDB, "title.crew.tsv.gz")
NAMES = os.path.join(IMDB, "name.basics.tsv.gz")


def main():
    conn = sqlite3.connect(DB, timeout=1800, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=1800000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-300000")
    t0 = time.time()

    print("[1] 载入 imdb_id → titles.id", flush=True)
    tid_map = {}
    for iid, tid in conn.execute("SELECT imdb_id, id FROM titles WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        tid_map[iid] = tid
    print("    titles:", len(tid_map), "%.0fs" % (time.time() - t0), flush=True)

    print("[2] 读取 title.crew", flush=True)
    rows = []          # (title_id, dirs, writers)
    nconsts = set()
    n = 0
    with gzip.open(CREW, "rt", encoding="utf-8", errors="ignore") as f:
        next(f, None)
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 3:
                continue
            tid = tid_map.get(p[0])
            if tid is None:
                continue
            ds = [x for x in p[1].split(",") if x and x != "\\N"]
            ws = [x for x in p[2].split(",") if x and x != "\\N"]
            if not ds and not ws:
                continue
            rows.append((tid, ds, ws))
            nconsts.update(ds); nconsts.update(ws)
            n += 1
            if n % 200000 == 0:
                print("    crew 命中", n, "%.0fs" % (time.time() - t0), flush=True)
    print("    crew 命中:", len(rows), "涉及人物:", len(nconsts), "%.0fs" % (time.time() - t0), flush=True)

    print("[3] 建立 persons 映射", flush=True)
    exist = {}
    for iid, pid in conn.execute("SELECT imdb_id, id FROM persons WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        if iid in nconsts:
            exist[iid] = pid
    print("    已有 persons:", len(exist), flush=True)

    mn = conn.execute("SELECT min(tmdb_id) FROM persons").fetchone()[0] or 0
    neg = min(-1, mn - 1)
    print("[4] 读取 name.basics 补齐人物 (负 tmdb_id 起始 %d)" % neg, flush=True)
    todo = nconsts - set(exist)
    new_persons = []
    with gzip.open(NAMES, "rt", encoding="utf-8", errors="ignore") as f:
        next(f, None)
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 6:
                continue
            if p[0] not in todo:
                continue
            name = p[1]
            birth = int(p[2]) if p[2].isdigit() else None
            prof = p[4] if p[4] != "\\N" else ""
            dept = "Acting"
            if "director" in prof:
                dept = "Directing"
            elif "writer" in prof:
                dept = "Writing"
            neg -= 1
            new_persons.append((neg, p[0], name, birth, dept))
            if len(new_persons) >= 200000:
                conn.execute("BEGIN")
                conn.executemany("INSERT INTO persons(tmdb_id, imdb_id, name, birthday, department, updated_at) VALUES(?,?,?,?,?,datetime('now','localtime'))", new_persons)
                conn.execute("COMMIT")
                print("    插入人物", len(new_persons), flush=True)
                new_persons = []
    if new_persons:
        conn.execute("BEGIN")
        conn.executemany("INSERT INTO persons(tmdb_id, imdb_id, name, birthday, department, updated_at) VALUES(?,?,?,?,?,datetime('now','localtime'))", new_persons)
        conn.execute("COMMIT")
        print("    插入人物", len(new_persons), flush=True)

    pmap = {}
    for iid, pid in conn.execute("SELECT imdb_id, id FROM persons WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        pmap[iid] = pid
    print("    persons 映射:", len(pmap), "%.0fs" % (time.time() - t0), flush=True)

    print("[5] 写入 credits", flush=True)
    buf = []
    total = 0
    for tid, ds, ws in rows:
        for i, nid in enumerate(ds):
            pid = pmap.get(nid)
            if pid:
                buf.append((tid, pid, "Directing", "Director", "director", None, i))
        for i, nid in enumerate(ws):
            pid = pmap.get(nid)
            if pid:
                buf.append((tid, pid, "Writing", "Writer", "writer", None, i))
        if len(buf) >= 100000:
            conn.execute("BEGIN")
            conn.executemany("INSERT OR IGNORE INTO credits(title_id, person_id, department, job, role_type, character, cast_order) VALUES(?,?,?,?,?,?,?)", buf)
            conn.execute("COMMIT")
            total += len(buf); buf = []
    if buf:
        conn.execute("BEGIN")
        conn.executemany("INSERT OR IGNORE INTO credits(title_id, person_id, department, job, role_type, character, cast_order) VALUES(?,?,?,?,?,?,?)", buf)
        conn.execute("COMMIT")
        total += len(buf)
    print("[done] credits 写入:", total, "persons:", conn.execute("SELECT count(*) FROM persons").fetchone()[0],
          "credits:", conn.execute("SELECT count(*) FROM credits").fetchone()[0], "%.0fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
