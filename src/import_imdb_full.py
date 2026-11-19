# -*- coding: utf-8 -*-
"""IMDb 鍏ㄩ噺鎺ュ叆锛歵itle.basics + title.ratings 鈫?titles
鍙彇褰辫绫伙紙movie/tvMovie/tvSeries/tvMiniSeries锛夛紝鎴愪汉鍐呭鎺掗櫎锛屽勾浠?1900-2026
宸叉湁 imdb_id 鐨勫仛瀛楁琛ュ叏锛屽叾浣欐柊澧烇紙tmdb_id 鐢ㄨ礋鍊煎崰浣嶏紝涓嶄笌璞嗙摚鍗犱綅鍐茬獊锛?鐢ㄦ硶锛歱ython import_imdb_full.py
"""
import os, sys, gzip, csv, sqlite3, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
RAW = os.path.join(ROOT, "data", "imdb")
KEEP_TYPES = {"movie", "tvMovie", "tvSeries", "tvMiniSeries", "tvShort", "short"}
VIDEO_TYPES = {"movie", "tvMovie", "short", "tvShort"}
MIN_VOTES = 5

def main():
    conn = sqlite3.connect(DB, timeout=300, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA busy_timeout=300000")
    conn.execute("PRAGMA synchronous=NORMAL")

    # ---- 1. ratings ----
    ratings = {}
    rp = os.path.join(RAW, "title.ratings.tsv.gz")
    t0 = time.time()
    with gzip.open(rp, "rt", encoding="utf-8", newline="") as f:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(rd, None)
        for row in rd:
            if len(row) < 3: continue
            try: ratings[row[0]] = (float(row[1]), int(row[2]))
            except Exception: pass
    print(f"[imdb] ratings loaded {len(ratings)} in {time.time()-t0:.1f}s", flush=True)

    # ---- 2. 鐜版湁 imdb 鏄犲皠 ----
    exist = {}
    for tid, imdb in conn.execute("SELECT id, imdb_id FROM titles WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        exist[imdb] = tid
    print(f"[imdb] existing titles with imdb_id = {len(exist)}", flush=True)
    min_neg = conn.execute("SELECT MIN(tmdb_id) FROM titles WHERE tmdb_id < 0").fetchone()[0]
    seq = (min_neg if min_neg else 0) - 1
    print(f"[imdb] negative tmdb_id base = {seq}", flush=True)

    # ---- 3. genres 鏄犲皠 ----
    gmap = {}
    for gid, gname in conn.execute("SELECT id, name FROM genres"):
        gmap[gname.lower()] = gid
    def genre_ids(gs):
        out = []
        for name in (gs or "").split(","):
            n = name.strip().lower()
            if not n or n == "\\N": continue
            gid = gmap.get(n)
            if gid is None:
                cur = conn.execute("INSERT INTO genres(name) VALUES(?)", (name.strip(),))
                gid = cur.lastrowid; gmap[n] = gid
            out.append(gid)
        return out

    # ---- 4. 娴佸紡 basics ----
    bp = os.path.join(RAW, "title.basics.tsv.gz")
    ins = 0; upd = 0; skip = 0; n = 0
    t0 = time.time()
    conn.execute("BEGIN")
    with gzip.open(bp, "rt", encoding="utf-8", newline="") as f:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(rd, None)
        for row in rd:
            n += 1
            if len(row) < 9: continue
            tconst, ttype, primary, original, adult, sy, ey, runtime, genres = row[:9]
            if ttype not in KEEP_TYPES: continue
            if adult == "1": continue
            year = int(sy) if sy.isdigit() else None
            if year and (year < 1900 or year > 2026): continue
            if not year and ttype not in ("tvSeries", "tvMiniSeries"): 
                skip += 1; continue
            rt, vt = ratings.get(tconst, (None, None))
            if (vt or 0) < MIN_VOTES and ttype in ("short", "tvShort"):
                skip += 1; continue
            media_type = "movie" if ttype in VIDEO_TYPES else "tv"
            gids = genre_ids(genres)
            is_anime = 1 if "animation" in (genres or "").lower() else 0
            category = "鍔ㄦ极鍔ㄧ敾" if is_anime else ("鐢靛奖" if media_type == "movie" else "鐢佃鍓?)

            if tconst in exist:
                tid = exist[tconst]
                conn.execute("""UPDATE titles SET imdb_rating=COALESCE(?,imdb_rating), imdb_votes=COALESCE(?,imdb_votes),
                                english_title=COALESCE(NULLIF(english_title,''),?), runtime=COALESCE(runtime,?),
                                is_anime=COALESCE(is_anime,?) WHERE id=?""",
                             (rt, vt, primary if original == primary else original, 
                              int(runtime) if runtime.isdigit() else None, is_anime, tid))
                upd += 1
            else:
                seq -= 1
                endy = int(ey) if ey.isdigit() else None
                cur = conn.execute("""INSERT INTO titles(tmdb_id, media_type, category, title, original_title,
                        english_title, year, end_date, runtime, imdb_id, imdb_rating, imdb_votes, is_anime,
                        source_count, sources, created_at, updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1,'imdb',datetime('now','localtime'),datetime('now','localtime'))""",
                        (seq, media_type, category, primary, original,
                         original if original != primary else None,
                         year, str(endy) if endy else None,
                         int(runtime) if runtime.isdigit() else None,
                         tconst, rt, vt, is_anime))
                tid = cur.lastrowid; exist[tconst] = tid; ins += 1
                conn.execute("""INSERT OR REPLACE INTO imdb_title(tconst,title_type,primary_title,original_title,
                                is_adult,start_year,end_year,runtime,genres,avg_rating,num_votes,title_id,match_type)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'imdb_new')""",
                             (tconst, ttype, primary, original, int(adult or 0), year,
                              int(ey) if ey.isdigit() else None,
                              int(runtime) if runtime.isdigit() else None, genres, rt, vt, tid))
            for gid in gids:
                conn.execute("INSERT OR IGNORE INTO title_genres(title_id, genre_id) VALUES(?,?)", (tid, gid))
            if rt is not None:
                conn.execute("""INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,updated_at)
                                VALUES(?,'imdb',?,?,10,?,datetime('now','localtime'))
                                ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score,
                                vote_count=excluded.vote_count, updated_at=excluded.updated_at""",
                             (tid, rt, rt, vt))
            if n % 200000 == 0:
                conn.execute("COMMIT"); conn.execute("BEGIN")
                print(f"  [imdb] scanned={n} new={ins} upd={upd} {time.time()-t0:.0f}s", flush=True)
    conn.execute("COMMIT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_titles_imdb ON titles(imdb_id)")
    print(f"[imdb] DONE scanned={n} new={ins} updated={upd} skipped={skip} elapsed={time.time()-t0:.0f}s", flush=True)
    print("[imdb] titles total =", conn.execute("SELECT count(*) FROM titles").fetchone()[0], flush=True)
    conn.close()

if __name__ == "__main__":
    main()

