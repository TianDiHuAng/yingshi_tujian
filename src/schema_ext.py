# -*- coding: utf-8 -*-
"""多源扩展：Schema 升级
新增：多源ID映射、多源评分、制作公司、标签、作品关联、扩展字段、声优、采集日志
"""
import sqlite3, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DB_PATH

DDL = """
-- 1) 多源外部ID映射
CREATE TABLE IF NOT EXISTS title_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    source TEXT NOT NULL,           -- tmdb/imdb/bangumi/anilist/douban/tvdb/wikidata
    source_id TEXT NOT NULL,
    url TEXT,
    match_type TEXT DEFAULT 'auto', -- auto/exact/fuzzy/manual
    confidence REAL DEFAULT 1.0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_ts_title ON title_sources(title_id);
CREATE INDEX IF NOT EXISTS idx_ts_source ON title_sources(source, source_id);

-- 2) 多源评分
CREATE TABLE IF NOT EXISTS title_ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    source TEXT NOT NULL,           -- tmdb/imdb/bangumi/anilist/douban/metacritic/rt
    score REAL,                     -- 统一换算到 10 分制
    raw_score REAL,                 -- 原始分
    scale REAL DEFAULT 10,          -- 原始满分
    vote_count INTEGER,
    rank_no INTEGER,
    url TEXT,
    updated_at TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(title_id, source)
);
CREATE INDEX IF NOT EXISTS idx_tr_title ON title_ratings(title_id);
CREATE INDEX IF NOT EXISTS idx_tr_source ON title_ratings(source, score);

-- 3) 制作公司 / 出品方
CREATE TABLE IF NOT EXISTS title_studios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    source TEXT,
    studio_id TEXT,
    name TEXT NOT NULL,
    country TEXT,
    role TEXT,                      -- production/network/distributor/animation
    UNIQUE(title_id, name, role)
);
CREATE INDEX IF NOT EXISTS idx_tst_title ON title_studios(title_id);
CREATE INDEX IF NOT EXISTS idx_tst_name ON title_studios(name);

-- 4) 规范化标签（多源）
CREATE TABLE IF NOT EXISTS title_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    source TEXT,
    weight INTEGER DEFAULT 0,
    UNIQUE(title_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_tt_tag ON title_tags(tag);

-- 5) 作品关联（续集/前传/同系列/改编）
CREATE TABLE IF NOT EXISTS title_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    relation_type TEXT,             -- sequel/prequel/side_story/same_setting/adaptation/spin_off
    related_source TEXT,
    related_id TEXT,
    related_title TEXT,
    related_year INTEGER,
    related_title_id INTEGER        -- 若能映射到库内作品则回填
);
CREATE INDEX IF NOT EXISTS idx_trel_title ON title_relations(title_id);

-- 6) 弹性扩展字段（KV）
CREATE TABLE IF NOT EXISTS title_ext (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    k TEXT NOT NULL,
    v TEXT,
    source TEXT,
    UNIQUE(title_id, k, source)
);
CREATE INDEX IF NOT EXISTS idx_text_title ON title_ext(title_id);

-- 7) 声优（中文声优/日配/英配）
CREATE TABLE IF NOT EXISTS voice_credits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    source TEXT,
    character TEXT,
    person_name TEXT NOT NULL,
    person_name_cn TEXT,
    language TEXT,                  -- ja/zh/en
    person_id INTEGER,              -- 若能映射 persons
    source_person_id TEXT,
    UNIQUE(title_id, source, character, person_name)
);
CREATE INDEX IF NOT EXISTS idx_vc_title ON voice_credits(title_id);
CREATE INDEX IF NOT EXISTS idx_vc_person ON voice_credits(person_name);

-- 8) 扩展人员职务（摄影/音乐/美术等）
CREATE TABLE IF NOT EXISTS title_crew_ext (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    source TEXT,
    department TEXT,
    job TEXT,
    person_name TEXT NOT NULL,
    person_name_cn TEXT,
    source_person_id TEXT,
    UNIQUE(title_id, source, job, person_name)
);
CREATE INDEX IF NOT EXISTS idx_tce_title ON title_crew_ext(title_id);

-- 9) 数据获取审计
CREATE TABLE IF NOT EXISTS source_fetch_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    task_key TEXT,
    status TEXT,
    items INTEGER DEFAULT 0,
    note TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- 10) titles 增列
"""

def add_columns(conn):
    cur = conn.cursor()
    cols = {r[1] for r in cur.execute("PRAGMA table_info(titles)")}
    want = [
        ("imdb_rating", "REAL"), ("imdb_votes", "INTEGER"),
        ("rt_score", "REAL"), ("metacritic", "INTEGER"),
        ("douban_id", "TEXT"), ("douban_score", "REAL"), ("douban_votes", "INTEGER"),
        ("bangumi_id", "INTEGER"), ("bangumi_score", "REAL"), ("bangumi_rank", "INTEGER"),
        ("anilist_id", "INTEGER"), ("anilist_score", "REAL"),
        ("title_jp", "TEXT"), ("title_en", "TEXT"),
        ("studio_main", "TEXT"),
        ("awards", "TEXT"),
        ("budget", "INTEGER"), ("revenue", "INTEGER"),
        ("source_count", "INTEGER DEFAULT 0"),
        ("sources", "TEXT"),
    ]
    for name, typ in want:
        if name not in cols:
            cur.execute(f"ALTER TABLE titles ADD COLUMN {name} {typ}")
            print("  + titles." + name)
    # persons 增列
    pcols = {r[1] for r in cur.execute("PRAGMA table_info(persons)")}
    for name, typ in [("name_cn", "TEXT"), ("bangumi_id", "INTEGER"), ("anilist_id", "INTEGER"),
                      ("imdb_id", "TEXT"), ("homepage", "TEXT"), ("bio", "TEXT")]:
        if name not in pcols:
            cur.execute(f"ALTER TABLE persons ADD COLUMN {name} {typ}")
            print("  + persons." + name)

def main():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(DDL)
    add_columns(conn)
    conn.commit()
    cur = conn.cursor()
    tabs = [r[0] for r in cur.execute("select name from sqlite_master where type='table' and name not like 'sqlite%'")]
    print("tables:", len(tabs))
    for t in tabs:
        try:
            n = cur.execute(f"select count(*) from {t}").fetchone()[0]
            print(f"  {t}: {n}")
        except Exception as e:
            print(f"  {t}: (fts) {e}")
    conn.close()

if __name__ == "__main__":
    main()
