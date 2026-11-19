# -*- coding: utf-8 -*-
"""导入 IMDb title.principals → credits（每片前 N 位主要演员）"""
import os, sys, gzip, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")
IMDB = os.path.join(ROOT, "data", "imdb")
PRI = os.path.join(IMDB, "title.principals.tsv.gz")
NAMES = os.path.join(IMDB, "name.basics.tsv.gz")
TOPN = 10
KEEP_CAT = {"actor", "actress", "self"}


def main():
    conn = sqlite3.connect(DB, timeout=1800, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=1800000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-400000")
    t0 = time.time()

    print("[1] 载入 imdb_id → titles.id", flush=True)
    tid_map = {}
    for iid, tid in conn.execute("SELECT imdb_id, id FROM titles WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        tid_map[iid] = tid
    print("    ", len(tid_map), "%.0fs" % (time.time() - t0), flush=True)

    print("[2] 扫描 title.principals（每片前 %d 位演员）" % TOPN, flush=True)
    rows = []           # (title_id, nconst, character, ordering)
    nconsts = set()
    cur_t, cnt = None, 0
    n = 0
    with gzip.open(PRI, "rt", encoding="utf-8", errors="ignore") as f:
        next(f, None)
        for line in f:
            n += 1
            p = line.rstrip("\n").split("\t")
            if len(p) < 6:
                continue
            tid = tid_map.get(p[0])
            if tid is None:
                continue
            if p[0] != cur_t:
                cur_t, cnt = p[0], 0
            if p[3] not in KEEP_CAT:
                continue
            cnt += 1
            if cnt > TOPN:
                continue
            ch = p[5] if p[5] != "\\N" else None
            rows.append((tid, p[2], ch, cnt))
            nconsts.add(p[2])
            if len(rows) % 1000000 == 0:
                print("    命中", len(rows), "扫描行", n, "%.0fs" % (time.time() - t0), flush=True)
    print("    命中演员记录:", len(rows), "涉及人物:", len(nconsts), "扫描", n, "%.0fs" % (time.time() - t0), flush=True)

    print("[3] 补齐 persons", flush=True)
    pmap = {}
    for iid, pid in conn.execute("SELECT imdb_id, id FROM persons WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        pmap[iid] = pid
    todo = nconsts - set(pmap)
    print("    已有", len(pmap), "待补", len(todo), flush=True)
    mn = conn.execute("SELECT min(tmdb_id) FROM persons").fetchone()[0] or 0
    neg = min(-1, mn - 1)
    buf = []
    if todo:
        with gzip.open(NAMES, "rt", encoding="utf-8", errors="ignore") as f:
            next(f, None)
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 6 or p[0] not in todo:
                    continue
                neg -= 1
                buf.append((neg, p[0], p[1], int(p[2]) if p[2].isdigit() else None, "Acting"))
                if len(buf) >= 200000:
                    conn.execute("BEGIN")
                    conn.executemany("INSERT INTO persons(tmdb_id, imdb_id, name, birthday, department, updated_at) VALUES(?,?,?,?,?,datetime('now','localtime'))", buf)
                    conn.execute("COMMIT")
                    print("    插入人物", len(buf), "%.0fs" % (time.time() - t0), flush=True)
                    buf = []
        if buf:
            conn.execute("BEGIN")
            conn.executemany("INSERT INTO persons(tmdb_id, imdb_id, name, birthday, department, updated_at) VALUES(?,?,?,?,?,datetime('now','localtime'))", buf)
            conn.execute("COMMIT")
            print("    插入人物", len(buf), flush=True)
            buf = []
        pmap = {}
        for iid, pid in conn.execute("SELECT imdb_id, id FROM persons WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
            pmap[iid] = pid

    print("[4] 写入 credits", flush=True)
    out, total = [], 0
    for tid, nid, ch, order in rows:
        pid = pmap.get(nid)
        if not pid:
            continue
        out.append((tid, pid, "Acting", "Actor", "actor", ch, order))
        if len(out) >= 100000:
            conn.execute("BEGIN")
            conn.executemany("INSERT OR IGNORE INTO credits(title_id, person_id, department, job, role_type, character, cast_order) VALUES(?,?,?,?,?,?,?)", out)
            conn.execute("COMMIT")
            total += len(out)
            if total % 1000000 == 0:
                print("    写入", total, "%.0fs" % (time.time() - t0), flush=True)
            out = []
    if out:
        conn.execute("BEGIN")
        conn.executemany("INSERT OR IGNORE INTO credits(title_id, person_id, department, job, role_type, character, cast_order) VALUES(?,?,?,?,?,?,?)", out)
        conn.execute("COMMIT")
        total += len(out)
    print("[done] credits 写入", total, "库内 credits:", conn.execute("SELECT count(*) FROM credits").fetchone()[0],
          "persons:", conn.execute("SELECT count(*) FROM persons").fetchone()[0], "%.0fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
