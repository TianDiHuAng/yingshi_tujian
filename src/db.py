# -*- coding: utf-8 -*-
"""数据库 Schema 与连接管理

设计目标：支持按 演员/声优/导演/编剧/年份/国家/类型/评分 任意组合检索。
"""
import os
import sqlite3

from config import DB_PATH

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- ========== 作品主表 ==========
CREATE TABLE IF NOT EXISTS titles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tmdb_id         INTEGER NOT NULL,
    media_type      TEXT NOT NULL CHECK(media_type IN ('movie','tv')),   -- 电影 / 剧集
    category        TEXT,          -- 三大类：电影 / 电视剧 / 动漫动画
    title           TEXT NOT NULL, -- 中文名（缺则原文）
    original_title  TEXT,
    english_title   TEXT,
    year            INTEGER,
    release_date    TEXT,
    end_date        TEXT,          -- 剧集完结日期
    origin_country  TEXT,          -- 出品国家，逗号分隔 ISO 码
    country_name    TEXT,          -- 中文国家名
    original_language TEXT,
    spoken_languages TEXT,
    runtime         INTEGER,       -- 电影分钟数 / 剧集单集分钟数
    season_count    INTEGER,
    episode_count   INTEGER,
    status          TEXT,          -- Released / Returning Series 等
    tagline         TEXT,
    overview        TEXT,          -- 中文简介
    overview_en     TEXT,          -- 英文简介（兜底）
    poster_path     TEXT,
    backdrop_path   TEXT,
    vote_average    REAL,
    vote_count      INTEGER,
    popularity      REAL,
    adult           INTEGER DEFAULT 0,
    homepage        TEXT,
    imdb_id         TEXT,
    is_anime        INTEGER DEFAULT 0,   -- 是否归入动漫动画
    tags            TEXT,                -- 增强标签，逗号分隔
    detail_fetched  INTEGER DEFAULT 0,   -- 详情是否已拉取
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    updated_at      TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(tmdb_id, media_type)
);
CREATE INDEX IF NOT EXISTS idx_t_year ON titles(year);
CREATE INDEX IF NOT EXISTS idx_t_cat ON titles(category);
CREATE INDEX IF NOT EXISTS idx_t_country ON titles(origin_country);
CREATE INDEX IF NOT EXISTS idx_t_vote ON titles(vote_average);
CREATE INDEX IF NOT EXISTS idx_t_pop ON titles(popularity);

-- ========== 类型（悬疑/喜剧/战争…） ==========
CREATE TABLE IF NOT EXISTS genres (
    id      INTEGER PRIMARY KEY,
    name_cn TEXT,
    name_en TEXT
);

CREATE TABLE IF NOT EXISTS title_genres (
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    genre_id INTEGER NOT NULL,
    PRIMARY KEY (title_id, genre_id)
);
CREATE INDEX IF NOT EXISTS idx_tg_genre ON title_genres(genre_id);

-- ========== 关键词（用于生成"烧脑""爽片"等增强标签） ==========
CREATE TABLE IF NOT EXISTS keywords (
    id      INTEGER PRIMARY KEY,
    name    TEXT
);

CREATE TABLE IF NOT EXISTS title_keywords (
    title_id   INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    keyword_id INTEGER NOT NULL,
    PRIMARY KEY (title_id, keyword_id)
);
CREATE INDEX IF NOT EXISTS idx_tk_kw ON title_keywords(keyword_id);

-- ========== 人物（演员/导演/编剧/声优） ==========
CREATE TABLE IF NOT EXISTS persons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tmdb_id     INTEGER NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    name_en     TEXT,
    gender      INTEGER,          -- 1=女 2=男 0=未知
    profile_path TEXT,
    department  TEXT,             -- Acting / Directing / Writing
    birthday    TEXT,
    place_of_birth TEXT,
    popularity  REAL,
    updated_at  TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_p_name ON persons(name);

-- ========== 演职员关系（核心检索表） ==========
CREATE TABLE IF NOT EXISTS credits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id   INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    person_id  INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    department TEXT,      -- Acting / Directing / Writing / Production / Sound
    job        TEXT,      -- Director / Screenplay / Original Story / Novel / Producer ...
    role_type  TEXT,      -- actor / director / writer / author / voice_actor / producer
    character  TEXT,      -- 角色名
    cast_order INTEGER,
    episode_count INTEGER,
    UNIQUE(title_id, person_id, job, character)
);
CREATE INDEX IF NOT EXISTS idx_c_title ON credits(title_id);
CREATE INDEX IF NOT EXISTS idx_c_person ON credits(person_id);
CREATE INDEX IF NOT EXISTS idx_c_role ON credits(role_type);

-- ========== 剧集分季 ==========
CREATE TABLE IF NOT EXISTS seasons (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id     INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    season_number INTEGER,
    name         TEXT,
    air_date     TEXT,
    episode_count INTEGER,
    overview     TEXT,
    poster_path  TEXT,
    UNIQUE(title_id, season_number)
);

-- ========== 采集进度（断点续传） ==========
CREATE TABLE IF NOT EXISTS collect_progress (
    task_key   TEXT PRIMARY KEY,   -- 如 movie_CN_2020
    page_done  INTEGER DEFAULT 0,
    total_pages INTEGER,
    item_count INTEGER DEFAULT 0,
    status     TEXT,               -- pending/running/done/failed
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

-- ========== 全文检索 ==========
CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts USING fts5(
    title, original_title, overview, tags,
    content='titles', content_rowid='id'
);
"""


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print("DB initialized:", DB_PATH)
