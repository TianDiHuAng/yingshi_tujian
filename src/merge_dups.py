# -*- coding: utf-8 -*-
"""合并 imdb_id 重复条目：TMDB 行(有海报) + IMDb 行(有评分) 合为一条
分批执行，尽量小事务，避免长时间锁库影响后台 backfill。
"""
import os, sys, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")
BATCH = 800

# 需要做“空值补齐”的字段（主表）
MERGE_COLS = [
    "title_zh", "title_en", "english_title", "original_title", "overview", "overview_zh", "overview_en",
    "tagline", "year", "release_date", "runtime", "country_name", "origin_country", "status",
    "category", "media_type", "poster_path", "backdrop_path", "vote_average", "vote_count", "popularity",
    "imdb_id", "imdb_rating", "imdb_votes", "douban_id", "douban_score", "douban_votes",
    "bangumi_id", "bangumi_score", "bangumi_rank", "anilist_id", "anilist_score",
    "season_count", "episode_count", "is_anime", "tags", "adult", "updated_at",
]
CHILD_TABLES = [
    "title_genres", "credits", "title_ratings", "title_keywords", "title_tags",
    "title_ext", "title_crew_ext", "title_sources", "seasons", "title_episodes",
    "title_studios", "title_relations", "voice_credits",
]


def cols_of(conn, table):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def build_map(conn):
    conn.execute("DROP TABLE IF EXISTS temp_ranked")
    conn.execute("DROP TABLE IF EXISTS temp_dupmap")
    conn.execute("""CREATE TEMP TABLE temp_ranked AS
        SELECT id, imdb_id, ROW_NUMBER() OVER (
            PARTITION BY imdb_id
            ORDER BY (tmdb_id > 0) DESC, COALESCE(source_count, 0) DESC,
                     (COALESCE(poster_path,'') <> '') DESC, id) rn
        FROM titles WHERE imdb_id IS NOT NULL AND imdb_id <> ''""")
    conn.execute("""CREATE TEMP TABLE temp_dupmap AS
        SELECT r.id del_id, k.id keep_id
        FROM temp_ranked r JOIN temp_ranked k ON k.imdb_id = r.imdb_id AND k.rn = 1
        WHERE r.rn > 1""")
    conn.execute("CREATE INDEX temp_dupmap_keep ON temp_dupmap(keep_id)")
    n = conn.execute("SELECT count(*) FROM temp_dupmap").fetchone()[0]
    print("[map] 待合并副行:", n, flush=True)
    return n


def merge_batch(conn, keep_cols, child_cols):
    # 1) 主表字段补齐
    sets = []
    for col in keep_cols:
        if col in ("id", "tmdb_id", "source_count", "sources", "created_at"):
            continue
        sets.append("%s = COALESCE(NULLIF(titles.%s,''), d.%s)" % (col, col, col))
    if sets:
        conn.execute("""UPDATE titles SET %s
            FROM (SELECT m.keep_id, dd.* FROM temp_dupmap m JOIN titles dd ON dd.id = m.del_id
                  WHERE m.del_id IN (SELECT value FROM temp_batch)) d
            WHERE titles.id = d.keep_id""" % ", ".join(sets))
    # 2) sources / source_count 合并
    conn.execute("""UPDATE titles SET
            sources = (SELECT group_concat(x, ',') FROM (
                SELECT DISTINCT trim(v) x FROM (
                    SELECT 1 k, value v FROM (
                        SELECT value FROM json_each('["' || replace(COALESCE((SELECT sources FROM titles t2 WHERE t2.id=titles.id),''), ',', '","') || '"]')
                    ) UNION ALL
                    SELECT 1, value FROM (
                        SELECT value FROM json_each('["' || replace(COALESCE((SELECT group_concat(sources, ',') FROM titles dd JOIN temp_dupmap m ON m.del_id=dd.id WHERE m.keep_id=titles.id),''), ',', '","') || '"]')
                    )
                ) WHERE trim(v) <> '' ORDER BY v
            )),
            source_count = (SELECT count(DISTINCT trim(v)) FROM (
                SELECT value v FROM json_each('["' || replace(COALESCE((SELECT sources FROM titles t2 WHERE t2.id=titles.id),''), ',', '","') || '"]')
                UNION ALL
                SELECT value FROM json_each('["' || replace(COALESCE((SELECT group_concat(sources, ',') FROM titles dd JOIN temp_dupmap m ON m.del_id=dd.id WHERE m.keep_id=titles.id),''), ',', '","') || '"]')
            ) WHERE trim(v) <> '')
        WHERE titles.id IN (SELECT keep_id FROM temp_dupmap WHERE del_id IN (SELECT value FROM temp_batch))""")
    # 3) 子表迁移
    for t, col in child_cols.items():
        conn.execute("""INSERT OR IGNORE INTO %s (title_id%s)
            SELECT m.keep_id%s FROM %s c JOIN temp_dupmap m ON m.del_id = c.title_id
            WHERE m.del_id IN (SELECT value FROM temp_batch)""" % (
            t, ("," + col) if col else "", (", c." + col) if col else "", t))
    # 4) 删除旧子表行与副行
    for t in child_cols:
        conn.execute("DELETE FROM %s WHERE title_id IN (SELECT del_id FROM temp_dupmap WHERE del_id IN (SELECT value FROM temp_batch))" % t)
    conn.execute("DELETE FROM titles WHERE id IN (SELECT del_id FROM temp_dupmap WHERE del_id IN (SELECT value FROM temp_batch))")


def main():
    conn = sqlite3.connect(DB, timeout=900, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=600000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-200000")
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS temp_batch(value INTEGER PRIMARY KEY)")
    total = build_map(conn)
    all_cols = cols_of(conn, "titles")
    keep_cols = [c for c in all_cols if c in MERGE_COLS or c not in ("id", "tmdb_id", "sources", "source_count", "created_at")]
    child_cols = {}
    for t in CHILD_TABLES:
        try:
            cs = cols_of(conn, t)
        except Exception:
            continue
        if "title_id" in cs:
            child_cols[t] = None
    # 子表里除 title_id 外的列名（用于 INSERT SELECT）
    child_extra = {}
    for t in list(child_cols):
        cs = [c for c in cols_of(conn, t) if c != "title_id"]
        child_extra[t] = cs
    done = 0
    t0 = time.time()
    while True:
        ids = [r[0] for r in conn.execute("SELECT del_id FROM temp_dupmap LIMIT %d" % BATCH)]
        if not ids:
            break
        conn.execute("DELETE FROM temp_batch")
        conn.executemany("INSERT OR IGNORE INTO temp_batch(value) VALUES(?)", [(i,) for i in ids])
        conn.execute("BEGIN IMMEDIATE")
        try:
            # 主表补齐：逐列(避免动态列拼接出错)
            for col in ["title_zh", "title_en", "english_title", "original_title", "overview", "overview_zh",
                        "overview_en", "tagline", "year", "release_date", "runtime", "country_name",
                        "origin_country", "status", "category", "media_type", "poster_path", "backdrop_path",
                        "vote_average", "vote_count", "popularity", "imdb_id", "imdb_rating", "imdb_votes",
                        "douban_id", "douban_score", "douban_votes", "bangumi_id", "bangumi_score",
                        "bangumi_rank", "anilist_id", "anilist_score", "season_count", "episode_count",
                        "is_anime", "tags", "adult"]:
                if col not in all_cols:
                    continue
                conn.execute("""UPDATE titles SET %s = COALESCE(NULLIF(titles.%s,''), d.%s)
                    FROM (SELECT m.keep_id, dd.%s FROM temp_dupmap m JOIN titles dd ON dd.id=m.del_id
                          WHERE m.del_id IN (SELECT value FROM temp_batch)) d
                    WHERE titles.id = d.keep_id""" % (col, col, col, col))
            # sources 合并
            conn.execute("""UPDATE titles SET sources = (
                    SELECT group_concat(x, ',') FROM (SELECT DISTINCT trim(v) x FROM (
                        {A} UNION ALL {B}) WHERE trim(v) <> '' ORDER BY trim(v)))
                FROM (SELECT keep_id kid, group_concat(sources, ',') srcs FROM temp_dupmap m
                      JOIN titles dd ON dd.id=m.del_id WHERE m.del_id IN (SELECT value FROM temp_batch)
                      GROUP BY m.keep_id) g
                WHERE titles.id = g.kid""".replace(
                "{A}", "SELECT value v FROM json_each('[\"' || replace(COALESCE(titles.sources,''), ',', '\",\"') || '\"]')").replace(
                "{B}", "SELECT value v FROM json_each('[\"' || replace(g.srcs, ',', '\",\"') || '\"]')"))
            conn.execute("""UPDATE titles SET source_count = (
                    SELECT count(DISTINCT trim(v)) FROM (
                        {A} UNION ALL {B}) WHERE trim(v) <> '')
                FROM (SELECT keep_id kid, group_concat(sources, ',') srcs FROM temp_dupmap m
                      JOIN titles dd ON dd.id=m.del_id WHERE m.del_id IN (SELECT value FROM temp_batch)
                      GROUP BY m.keep_id) g
                WHERE titles.id = g.kid""".replace(
                "{A}", "SELECT value v FROM json_each('[\"' || replace(COALESCE(titles.sources,''), ',', '\",\"') || '\"]')").replace(
                "{B}", "SELECT value v FROM json_each('[\"' || replace(g.srcs, ',', '\",\"') || '\"]')"))
            # 子表迁移与清理
            for t in list(child_cols):
                if t == "credits":
                    conn.execute("""INSERT OR IGNORE INTO credits(title_id, person_id, role, character, order_no)
                        SELECT m.keep_id, c.person_id, c.role, c.character, c.order_no
                        FROM credits c JOIN temp_dupmap m ON m.del_id=c.title_id
                        WHERE m.del_id IN (SELECT value FROM temp_batch)""")
                else:
                    conn.execute("""INSERT OR IGNORE INTO %s (title_id, %s)
                        SELECT m.keep_id, c.%s FROM %s c JOIN temp_dupmap m ON m.del_id=c.title_id
                        WHERE m.del_id IN (SELECT value FROM temp_batch)""" % (
                        t, ", ".join(child_extra[t]), ", c.".join([""] + [""]), t) if False else
                        """INSERT OR IGNORE INTO %s (title_id, %s)
                        SELECT m.keep_id, %s FROM %s c JOIN temp_dupmap m ON m.del_id=c.title_id
                        WHERE m.del_id IN (SELECT value FROM temp_batch)""" % (
                        t, ", ".join(child_extra[t]), ", ".join("c." + x for x in child_extra[t]), t))
                conn.execute("DELETE FROM %s WHERE title_id IN (SELECT del_id FROM temp_dupmap WHERE del_id IN (SELECT value FROM temp_batch))" % t)
            conn.execute("DELETE FROM titles WHERE id IN (SELECT del_id FROM temp_dupmap WHERE del_id IN (SELECT value FROM temp_batch))")
            conn.execute("DELETE FROM temp_dupmap WHERE del_id IN (SELECT value FROM temp_batch)")
            conn.execute("COMMIT")
        except Exception as e:
            conn.execute("ROLLBACK")
            print("[err]", e, flush=True)
            raise
        done += len(ids)
        if done % 8000 == 0 or done >= total:
            el = time.time() - t0
            print("[merge] %d/%d %.1f/s 用时%.0fs" % (done, total, done / max(el, 1), el), flush=True)
    print("[done] 合并完成，titles 剩余:", conn.execute("SELECT count(*) FROM titles").fetchone()[0], flush=True)
    conn.close()


if __name__ == "__main__":
    main()
