# -*- coding: utf-8 -*-
"""IMDb 全量接入 v3（genres 表为 name_cn/name_en）"""
import os, sys, gzip, csv, sqlite3, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
RAW = os.path.join(ROOT, "data", "imdb")
KEEP_TYPES = {"movie", "tvMovie", "tvSeries", "tvMiniSeries", "short", "tvShort"}
VIDEO_TYPES = {"movie", "tvMovie", "short", "tvShort"}
MIN_VOTES = 5

GENRE_CN = {
    "action": "动作", "adventure": "冒险", "animation": "动画", "biography": "传记",
    "comedy": "喜剧", "crime": "犯罪", "documentary": "纪录片", "drama": "剧情",
    "family": "家庭", "fantasy": "奇幻", "film-noir": "黑色电影", "game-show": "游戏节目",
    "history": "历史", "horror": "恐怖", "music": "音乐", "musical": "歌舞",
    "mystery": "悬疑", "news": "新闻", "reality-tv": "真人秀", "romance": "爱情",
    "sci-fi": "科幻", "science fiction": "科幻", "short": "短片", "sport": "运动",
    "talk-show": "脱口秀", "thriller": "惊悚", "war": "战争", "western": "西部",
    "adult": "成人", "kids": "儿童", "soap": "肥皂剧", "tv movie": "电视电影",
    "film noir": "黑色电影", "reality": "真人秀",
}

def main():
    conn = sqlite3.connect(DB, timeout=300, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA busy_timeout=300000")
    conn.execute("PRAGMA synchronous=NORMAL")

    ratings = {}
    t0 = time.time()
    with gzip.open(os.path.join(RAW, "title.ratings.tsv.gz"), "rt", encoding="utf-8", newline="") as f:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(rd, None)
        for row in rd:
            if len(row) < 3: continue
            try: ratings[row[0]] = (float(row[1]), int(row[2]))
            except Exception: pass
    print(f"[imdb] ratings {len(ratings)} in {time.time()-t0:.1f}s", flush=True)

    exist = {}
    for tid, imdb in conn.execute("SELECT id, imdb_id FROM titles WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        exist[imdb] = tid
    print(f"[imdb] existing imdb_id = {len(exist)}", flush=True)
    min_neg = conn.execute("SELECT MIN(tmdb_id) FROM titles WHERE tmdb_id < 0").fetchone()[0]
    seq = (min_neg if min_neg else 0) - 1
    print(f"[imdb] neg base = {seq}", flush=True)

    gmap = {}
    for gid, cn, en in conn.execute("SELECT id, name_cn, name_en FROM genres"):
        if cn: gmap[cn] = gid
        if en: gmap[en.lower()] = gid

    def gid_of(cn):
        gid = gmap.get(cn)
        if gid is None:
            cur = conn.execute("INSERT INTO genres(name_cn) VALUES(?)", (cn,))
            gid = cur.lastrowid; gmap[cn] = gid
        return gid

    def genre_ids(gs):
        out = []
        for name in (gs or "").split(","):
            n = name.strip().lower()
            if not n or n == "\\N": continue
            cn = GENRE_CN.get(n)
            if cn is None:
                continue
            out.append(gid_of(cn))
        return out

    ins = 0; upd = 0; skip = 0; n = 0
    t0 = time.time()
    conn.execute("BEGIN")
    with gzip.open(os.path.join(RAW, "title.basics.tsv.gz"), "rt", encoding="utf-8", newline="") as f:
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
            if is_anime:
                category = "\u52a8\u6f2b\u52a8\u753b"
            elif media_type == "movie":
                category = "\u7535\u5f71"
            else:
                category = "\u7535\u89c6\u5267"

            if tconst in exist:
                tid = exist[tconst]
                conn.execute("""UPDATE titles SET imdb_rating=COALESCE(?,imdb_rating), imdb_votes=COALESCE(?,imdb_votes),
                                english_title=COALESCE(NULLIF(english_title,''),?), runtime=COALESCE(runtime,?),
                                is_anime=COALESCE(is_anime,?) WHERE id=?""",
                             (rt, vt, original if original != primary else primary,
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
                              endy, int(runtime) if runtime.isdigit() else None, genres, rt, vt, tid))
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
    print(f"[imdb] DONE scanned={n} new={ins} updated={upd} skipped={skip} elapsed={time.time()-t0:.0f}s", flush=True)
    print("[imdb] titles total =", conn.execute("SELECT count(*) FROM titles").fetchone()[0], flush=True)
    conn.close()

if __name__ == "__main__":
    main()
