# -*- coding: utf-8 -*-
"""合并 imdb_id 重复条目：TMDB 行(海报) + IMDb 行(评分) 合成一条
分批小事务，避免长时间锁库影响后台 backfill。
"""
import os, sys, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")
BATCH = 500

FILL_COLS = ["title_zh", "title_en", "english_title", "original_title", "overview", "overview_zh",
             "overview_en", "tagline", "year", "release_date", "runtime", "country_name",
             "origin_country", "status", "category", "media_type", "poster_path", "backdrop_path",
             "vote_average", "vote_count", "popularity", "imdb_id", "imdb_rating", "imdb_votes",
             "douban_id", "douban_score", "douban_votes", "bangumi_id", "bangumi_score",
             "bangumi_rank", "anilist_id", "anilist_score", "season_count", "episode_count",
             "is_anime", "tags", "adult"]

CHILD_SPECIAL = {"credits": ["person_id", "department", "job", "role_type", "character", "cast_order", "episode_count"]}


def cols_of(conn, t):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % t)]


def build_map(conn):
    conn.execute("DROP TABLE IF EXISTS temp_ranked")
    conn.execute("DROP TABLE IF EXISTS temp_dupmap")
    conn.execute("""CREATE TEMP TABLE temp_ranked AS
        SELECT id, imdb_id, ROW_NUMBER() OVER (
            PARTITION BY imdb_id
            ORDER BY (tmdb_id > 0) DESC, COALESCE(source_count,0) DESC,
                     (COALESCE(poster_path,'') <> '') DESC, id) rn
        FROM titles WHERE imdb_id IS NOT NULL AND imdb_id <> ''""")
    conn.execute("""CREATE TEMP TABLE temp_dupmap AS
        SELECT r.id del_id, k.id keep_id FROM temp_ranked r
        JOIN temp_ranked k ON k.imdb_id = r.imdb_id AND k.rn = 1
        WHERE r.rn > 1""")
    conn.execute("CREATE INDEX temp_dupmap_keep ON temp_dupmap(keep_id)")
    return conn.execute("SELECT count(*) FROM temp_dupmap").fetchone()[0]


def main():
    conn = sqlite3.connect(DB, timeout=900, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=600000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-200000")

    total = build_map(conn)
    print("[map] 待合并副行:", total, flush=True)

    all_cols = cols_of(conn, "titles")
    fill_cols = [c for c in FILL_COLS if c in all_cols]
    children = {}
    for t in ["title_genres", "credits", "title_ratings", "title_keywords", "title_tags",
              "title_ext", "title_crew_ext", "title_sources", "seasons", "title_episodes",
              "title_studios", "title_relations", "voice_credits"]:
        try:
            cs = cols_of(conn, t)
        except Exception:
            continue
        if "title_id" not in cs:
            continue
        extra = CHILD_SPECIAL.get(t) or [c for c in cs if c != "title_id"]
        if extra:
            children[t] = extra
    print("[map] 子表:", {k: len(v) for k, v in children.items()}, flush=True)

    limit = int(os.environ.get("MERGE_LIMIT", "0") or 0) or 10 ** 12
    done, t0 = 0, time.time()
    while done < limit:
        pairs = conn.execute("SELECT del_id, keep_id FROM temp_dupmap LIMIT ?", (BATCH,)).fetchall()
        if not pairs:
            break
        del_ids = [p[0] for p in pairs]
        keep_ids = sorted({p[1] for p in pairs})
        q = ",".join("?" * len(del_ids))
        qk = ",".join("?" * len(keep_ids))
        conn.execute("BEGIN IMMEDIATE")
        try:
            # 1) 逐列空值补齐
            for col in fill_cols:
                conn.execute("""UPDATE titles SET {c} = COALESCE(NULLIF(titles.{c},''), d.{c})
                    FROM (SELECT m.keep_id, dd.{c} FROM temp_dupmap m JOIN titles dd ON dd.id=m.del_id
                          WHERE m.del_id IN ({q})) d
                    WHERE titles.id = d.keep_id""".format(c=col, q=q), del_ids)
            # 2) sources 合并（Python 侧计算）
            cur = {r[0]: r[1] for r in conn.execute(
                "SELECT id, COALESCE(sources,'') FROM titles WHERE id IN (%s)" % qk, keep_ids)}
            add = {}
            for src, kid in conn.execute(
                    "SELECT COALESCE(sources,''), m.keep_id FROM temp_dupmap m JOIN titles dd ON dd.id=m.del_id WHERE m.del_id IN (%s)" % q, del_ids):
                add.setdefault(kid, []).append(src)
            upd = []
            for kid, extra_list in add.items():
                parts = set(x for x in cur.get(kid, "").split(",") if x)
                for s in extra_list:
                    parts.update(x for x in s.split(",") if x)
                upd.append((",".join(sorted(parts)), len(parts), kid))
            if upd:
                conn.executemany("UPDATE titles SET sources=?, source_count=? WHERE id=?", upd)
            # 3) 子表迁移
            for t, extra in children.items():
                conn.execute("""INSERT OR IGNORE INTO {t} (title_id, {cols})
                    SELECT m.keep_id, {sel} FROM {t} c JOIN temp_dupmap m ON m.del_id=c.title_id
                    WHERE m.del_id IN ({q})""".format(
                    t=t, cols=", ".join(extra), sel=", ".join("c." + x for x in extra), q=q), del_ids)
                conn.execute("DELETE FROM %s WHERE title_id IN (%s)" % (t, q), del_ids)
            conn.execute("DELETE FROM titles WHERE id IN (%s)" % q, del_ids)
            conn.execute("DELETE FROM temp_dupmap WHERE del_id IN (%s)" % q, del_ids)
            conn.execute("COMMIT")
        except Exception as e:
            conn.execute("ROLLBACK")
            print("[err]", e, flush=True)
            raise
        done += len(pairs)
        if done % 5000 < BATCH or done >= total:
            el = time.time() - t0
            print("[merge] %d/%d %.1f/s %.0fs" % (done, total, done / max(el, 1), el), flush=True)

    print("[done] 合并完成，titles 剩余:", conn.execute("SELECT count(*) FROM titles").fetchone()[0], flush=True)
    conn.close()


if __name__ == "__main__":
    main()
