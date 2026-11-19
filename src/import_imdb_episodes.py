# -*- coding: utf-8 -*-
"""导入 IMDb title.episode + title.basics → title_episodes（全量分集，含季/集号与标题）"""
import os, sys, gzip, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")
IMDB = os.path.join(ROOT, "data", "imdb")
EPF = os.path.join(IMDB, "title.episode.tsv.gz")
BAS = os.path.join(IMDB, "title.basics.tsv.gz")
RAT = os.path.join(IMDB, "title.ratings.tsv.gz")


def main():
    conn = sqlite3.connect(DB, timeout=1800, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=1800000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-400000")
    t0 = time.time()

    print("[1] 载入剧集 imdb_id → titles.id", flush=True)
    tid_map = {}
    for iid, tid in conn.execute("SELECT imdb_id, id FROM titles WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        tid_map[iid] = tid
    print("    映射条数:", len(tid_map), "%.0fs" % (time.time() - t0), flush=True)

    print("[2] 读取 title.episode", flush=True)
    rel = []
    ep_set = set()
    with gzip.open(EPF, "rt", encoding="utf-8", errors="ignore") as f:
        next(f, None)
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 4:
                continue
            pid = tid_map.get(p[1])
            if pid is None:
                continue
            if not p[2].isdigit() or not p[3].isdigit():
                continue
            rel.append((p[0], pid, int(p[2]), int(p[3])))
            ep_set.add(p[0])
            if len(rel) % 500000 == 0:
                print("    命中分集", len(rel), "%.0fs" % (time.time() - t0), flush=True)
    print("    命中分集:", len(rel), "%.0fs" % (time.time() - t0), flush=True)

    print("[3] 读取 title.basics 取分集标题", flush=True)
    meta = {}
    with gzip.open(BAS, "rt", encoding="utf-8", errors="ignore") as f:
        next(f, None)
        n = 0
        for line in f:
            n += 1
            p = line.rstrip("\n").split("\t")
            if len(p) < 8 or p[0] not in ep_set:
                continue
            y = p[5] if p[5].isdigit() else None
            rt = p[7] if p[7].isdigit() else None
            meta[p[0]] = (p[2], y, rt)
            if len(meta) % 500000 == 0:
                print("    标题收集", len(meta), "%.0fs" % (time.time() - t0), flush=True)
    print("    标题收集:", len(meta), "%.0fs" % (time.time() - t0), flush=True)

    print("[4] 读取 title.ratings 取分集评分", flush=True)
    rat = {}
    with gzip.open(RAT, "rt", encoding="utf-8", errors="ignore") as f:
        next(f, None)
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 3 or p[0] not in ep_set:
                continue
            rat[p[0]] = (float(p[1]) if p[1] not in ("\\N", "") else None, int(p[2]) if p[2].isdigit() else None)
    print("    评分收集:", len(rat), "%.0fs" % (time.time() - t0), flush=True)

    print("[5] 写入 title_episodes", flush=True)
    conn.execute("DELETE FROM title_episodes WHERE source='imdb'")
    buf, total = [], 0
    for iid, pid, s, e in rel:
        nm, y, rt = meta.get(iid, (None, None, None))
        sc, votes = rat.get(iid, (None, None))
        buf.append((pid, "imdb", s, e, nm, ("%s-01-01" % y) if y else None, rt, sc, votes))
        if len(buf) >= 50000:
            conn.execute("BEGIN")
            conn.executemany("""INSERT OR IGNORE INTO title_episodes
                (title_id, source, season_no, episode_no, name, air_date, runtime, rating, image, summary)
                VALUES(?,?,?,?,?,?,?,?,NULL,?)""", [(a, b, c, d, e2, f2, g2, h2, (str(v) if v else None)) for a, b, c, d, e2, f2, g2, h2, v in buf])
            conn.execute("COMMIT")
            total += len(buf)
            buf = []
            if total % 500000 == 0:
                print("    写入", total, "%.0fs" % (time.time() - t0), flush=True)
    if buf:
        conn.execute("BEGIN")
        conn.executemany("""INSERT OR IGNORE INTO title_episodes
            (title_id, source, season_no, episode_no, name, air_date, runtime, rating, image, summary)
            VALUES(?,?,?,?,?,?,?,?,NULL,?)""", [(a, b, c, d, e2, f2, g2, h2, (str(v) if v else None)) for a, b, c, d, e2, f2, g2, h2, v in buf])
        conn.execute("COMMIT")
        total += len(buf)
    print("[done] title_episodes 写入:", total, "库内:", conn.execute("SELECT count(*) FROM title_episodes").fetchone()[0],
          "覆盖剧集:", conn.execute("SELECT count(distinct title_id) FROM title_episodes").fetchone()[0],
          "%.0fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
