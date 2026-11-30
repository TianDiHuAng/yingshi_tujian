# 影视图鉴 PROJECT.md

> 多源融合影视资料图鉴 · 本地 SQLite + 只读 FastAPI + 单文件前端
> 文档核实基准：仓库 `main` 分支 `fbaf32b`（2026-11-30）、`data/media.db` 实际结构与 `src/api2.py` 实际路由。
> 本文所有数字均来自 2026-11-30 现场实测，与 README 中的历史快照存在差异时会单独标注。

---

## 目录

- [1. 项目定位与设计目标](#1-项目定位与设计目标)
- [2. 数据规模](#2-数据规模)
- [3. 核心功能](#3-核心功能)
- [4. 系统架构与数据流](#4-系统架构与数据流)
- [5. 技术栈与依赖](#5-技术栈与依赖)
- [6. 目录结构](#6-目录结构)
- [7. HTTP 接口清单](#7-http-接口清单)
- [8. 启动方式](#8-启动方式)
- [9. 性能特征](#9-性能特征)
- [10. 已知限制](#10-已知限制)
- [11. 免责声明](#11-免责声明)
- [12. 待确认事项](#12-待确认事项)

---

## 1. 项目定位与设计目标

**定位**：把散落在 TMDB / IMDb / 豆瓣 / Bangumi / AniList / TVmaze 六个数据源的影视条目，融合成一份**单机可查的完整图鉴**，用一份 SQLite 文件承载全部检索需求，以只读 HTTP API + 零构建前端对外提供浏览与筛选。

**设计目标**

| 目标 | 落地方式 |
|---|---|
| 单文件交付、零外部依赖 | 全部数据收敛到 `data/media.db` 一个 SQLite 文件（WAL 模式） |
| 只读服务、绝不写库 | API 侧连接固定 `mode=ro` + `PRAGMA query_only=1` |
| 组合检索要快 | B-Tree 索引 + 拼音列 + FTS5 三层索引，热查询走 FTS 前缀匹配 |
| 多源交叉对齐 | `fusion.py` / `match_sources.py` 按 IMDb ID、标题+年份、别名等规则归一 |
| 前端零构建 | `web/index2.html` 单文件，内联 CSS/JS，无 CDN、无打包 |
| 可增量维护 | `incremental_index.py` 用 `fts_dirty` 队列 + 触发器只重建受影响行的索引 |

**非目标（明确不做）**

- 不提供任何影视资源、磁力、播放地址或下载链接，仅展示元数据。
- 不做用户体系、收藏、评论、评分写入（服务端只读）。
- 不做在线实时抓取，采集全部离线批处理完成。

---

## 2. 数据规模

以下为 2026-11-30 对 `data/media.db` 的现场统计（`PRAGMA query_only=1` 只读连接执行）。

**核心表行数**

| 表 | 行数 | 说明 |
|---|---:|---|
| `titles` | 1,490,313 | 影视条目主表（含空壳条目 30,373 条，有效 1,459,940 条） |
| `persons` | 3,927,831 | 人物（演员 / 导演 / 编剧 / 声优等） |
| `credits` | 14,171,824 | 作品 × 人物关联（含职务、角色、番位） |
| `title_episodes` | 7,960,292 | 剧集分集 |
| `title_genres` | 2,192,901 | 作品 × 类型关联 |
| `title_ratings` | 638,484 | 分源评分明细（含原始分、量纲、排名、来源 URL） |
| `seasons` | 142,040 | 季 |
| `genres` | 35 | 类型字典 |

> README 中记录为「149 万 titles / 412 万 persons / 1538 万 credits / 785 万 episodes」，与当前实测存在差异：`titles` 基本持平，`persons`（392.8 万）、`credits`（1417 万）、`episodes`（796 万）已随 2026-11-30 的重复合并与清洗发生变化。**以本文实测数字为准。**

**分类与类型分布**（口径：`COALESCE(is_stub,0)=0`）

| 维度 | 明细 |
|---|---|
| `category` | 电影 1,019,509 / 电视剧 401,353 / 动漫动画 39,078 |
| `media_type` | movie 1,044,851 / tv 415,089（该口径包含 stub，与 `category` 不同源，不可直接相加对比） |
| 年份范围 | 1900 – 2026 |
| 空壳条目 `is_stub=1` | 30,373（默认被 `/api/stats`、`/api/filters`、`/api/titles` 屏蔽，需 `include_stub=true` 才可见） |

**字段覆盖度（有效条目 1,459,940 为分母）**

| 字段 | 有值条数 | 覆盖率 |
|---|---:|---:|
| 海报 `poster_path` | 509,035 | 34.9% |
| 中文名 `title_zh` | 517,604 | 35.5% |
| 拼音（`title_py1` 首字母） | 520,964 | 35.7% |
| IMDb 评分 | 712,075 | 48.8% |
| TMDB 评分 `vote_average` | 581,036 | 39.8% |
| Bangumi 评分 | 11,010 | 0.8% |
| 豆瓣评分 | 7,250 | 0.5% |
| AniList 评分 | 6,164 | 0.4% |

**分源评分明细**（`title_ratings` 按来源）

| source | 行数 |
|---|---:|
| imdb | 607,798 |
| bangumi | 10,882 |
| douban | 7,250 |
| anilist | 6,337 |
| tvmaze | 6,217 |

**磁盘占用**

| 路径 | 体积 | 说明 |
|---|---:|---|
| `data/media.db` | 6.25 GB（6,707,421,184 字节） | 主库 |
| `data/media.db-wal` | 约 54 MB | WAL 日志，随写入增长，checkpoint 后回落 |
| `data/media.db-shm` | 约 32 KB | 共享内存索引文件 |
| `data/` 总计 | 42.07 GB | 含原始转储：`imdb_principals.jsonl` 12.56 GB、`imdb_akas.jsonl` 7.49 GB、`imdb/` 1.87 GB、`imdb_episode.jsonl` 0.80 GB、`akas_zh.jsonl` 0.12 GB、`backup/` 12.61 GB、`cache/` 0.31 GB |

---

## 3. 核心功能

| 功能 | 入口 | 说明 |
|---|---|---|
| 关键词搜索 | `/api/titles?q=` | 中文按字 FTS（`titles_fts_zh`）、英文/拼音按 token 前缀 FTS（`titles_fts`，trigram），零命中自动回退 `LIKE` 子串匹配；支持全拼与首字母（如 `bwbj` → 霸王别姬） |
| 组合筛选 | `/api/titles` + `/api/filters` | 类型、国家/地区、年份区间、四种评分区间（IMDb / 豆瓣 / Bangumi / TMDB）、标签（`tags_mode=any`）、来源、是否有海报，全部可叠加分页 |
| 标签多选面板 | `/api/tags` | 从 `titles.tags` 聚合高频标签，进程内缓存 10 分钟 |
| 作品详情 | `/api/title/{tid}` | 主表全字段 + 类型、分源评分、演职人员（上限 40 人，含中文职务名）、季列表、分集汇总与首季分集 |
| 分集浏览 | `/api/title/{tid}/episodes` | 按季拉取分集，支持 `limit`（≤500）/`offset` |
| 人物检索 | `/api/persons` | 空查询按姓名顺序浏览（避免全库 JOIN），有关键词时按姓名/英文名/中文名模糊匹配，可按作品数、热度、姓名排序 |
| 人物详情 | `/api/person/{pid}` | 人物信息 + 代表作列表（默认 120 条，上限 400） |
| 排行榜 | `/api/ratings/top` | 按 IMDb / 豆瓣 / Bangumi 评分取 Top N |
| 海报代理 | `/img/douban?u=` | 服务端带 Referer 拉取豆瓣图床（豆瓣对外链直连返回 HTTP 418），落盘缓存后回传，`Cache-Control: 30 天` |
| 统计概览 | `/api/stats` | 总量、电影/剧集/动画数、海报与中文名覆盖、各源评分覆盖、年份跨度 |
| 单页前端 | `/` | `web/index2.html`，深色中文界面，含搜索、筛选面板、详情页、人物页、分集列表 |

---

## 4. 系统架构与数据流

```
┌──────────────────────────── 六源采集（离线批处理） ────────────────────────────┐
│  TMDB          IMDb          豆瓣          Bangumi        AniList      TVmaze  │
│  collect_*     import_*      collect_/     collect_       collect_     collect_│
│  tmdb_zh       imdb_*        douban_*      bangumi*       anilist*     tvmaze  │
└───────────────────────────────────┬────────────────────────────────────────────┘
                                    │ data/*.jsonl、data/imdb/、data/cache/
                                    ▼
┌──────────────────────────── 融合与归一 ────────────────────────────────────────┐
│  fusion.py / fusion_anime_sources.py   多源条目对齐（IMDb ID、标题+年份、别名） │
│  match_sources.py / match_douban_tmdb.py / rematch_anime_strict.py  匹配修正   │
│  merge_dups.py / merge_dups2.py / repair_douban_dupes.py   重复条目合并        │
│  enrich_tmdb_detail.py --tier p1..p4   封面/中英文简介/评分回填               │
│  translate_robust.py / translate_guard.py   机器翻译补中文简介（限速+断点）    │
│  mark_stub.py   标记空壳条目（is_stub=1，默认不对外展示）                      │
└───────────────────────────────────┬────────────────────────────────────────────┘
                                    ▼
┌──────────────────────────── SQLite 三层索引 ───────────────────────────────────┐
│  第 1 层  B-Tree 索引：idx_titles_imdb/douban/bgm/year/country/media/pop 等    │
│  第 2 层  拼音列：title_py（全拼）、title_py1（首字母），由 build_pinyin* 生成 │
│  第 3 层  FTS5：titles_fts（external content，trigram）+ titles_fts_zh（按字） │
│  增量维护：fts_dirty 队列 + trg_fts_ai/au/ad 三个触发器 → incremental_index.py │
└───────────────────────────────────┬────────────────────────────────────────────┘
                                    ▼
┌──────────────────────── 只读 FastAPI（127.0.0.1:8778）────────────────────────┐
│  src/api2.py   连接固定 mode=ro + PRAGMA query_only=1，CORS 全开，OpenCC t2s   │
│  11 个端点：stats / filters / titles / tags / title / episodes / persons /    │
│             person / ratings-top / img-douban / 首页                          │
└───────────────────────────────────┬────────────────────────────────────────────┘
                                    ▼
┌──────────────────────── 单文件前端 web/index2.html ───────────────────────────┐
│  内联 CSS/JS，无构建、无 CDN；通过 fetch 调用 /api/*，海报走 /img/douban 代理  │
└───────────────────────────────────────────────────────────────────────────────┘
```

**关键设计取舍**

1. **只读隔离**：采集脚本与 API 彻底分离。API 进程永不加写锁，避免与后台 backfill 争抢，也避免误写入。
2. **三层索引按查询形态分工**：属性筛选吃 B-Tree；拼音首字母吃 `title_py1` 索引与 FTS 前缀；中文子串吃 `titles_fts_zh` 按字 FTS；FTS 零命中再回退 `LIKE`（覆盖无限定前缀的子串场景）。
3. **FTS 增量而非全量重建**：`titles` 上的三个触发器只登记"哪一行变了 + 旧值"，`incremental_index.py --run` 按批消费，写放大量与变更量成正比。
4. **图床代理落盘**：豆瓣图床校验 Referer，浏览器直连 418；服务端代理后按 `hash(host)+扩展名` 缓存在 `data/cache/`，命中直接 `FileResponse`。

---

## 5. 技术栈与依赖

| 层 | 选型 | 版本 |
|---|---|---|
| 运行时 | Python | 3.12（Docker 基础镜像 `python:3.12-slim`；本机解释器 `D:\Anaconda\envs\any-auto-register\python.exe`） |
| Web 框架 | FastAPI / Starlette | 0.135.3 / 1.0.0 |
| ASGI 服务器 | Uvicorn | 0.44.0 |
| 数据校验 | Pydantic | 2.12.5 |
| 存储 | SQLite（含 FTS5、WAL） | 随 Python 3.12 自带 `sqlite3` |
| 拼音 | pypinyin | 0.55.0 |
| 简繁转换 | opencc-python-reimplemented | 0.1.7 |
| HTTP 客户端（采集） | requests / urllib3 / certifi | 2.33.1 / 2.6.3 / 2026.2.25 |
| 前端 | 原生 HTML/CSS/JS 单文件 | 无框架、无构建 |
| 容器 | Docker / Docker Compose | `marvis-tv-atlas:1.0`、compose 项目名 `tv-atlas` |

`requirements.txt` 完整内容见仓库根目录；采集类依赖（requests 系）与查询类依赖（fastapi 系）在文件中分区标注。

---

## 6. 目录结构

```
E:\ai_project\marvis_project\影视\
├─ README.md                  项目说明（含在线预览、目录结构、接口清单）
├─ PROJECT.md                 本文档
├─ HANDOVER.md                交接文档
├─ Dockerfile                 查询镜像（python:3.12-slim，暴露 8778）
├─ docker-compose.yml         一键启动（named volume + healthcheck + 2G 内存上限）
├─ requirements.txt           依赖锁定
├─ .gitignore                 data/、logs/、*.db 等不入库
├─ .dockerignore
├─ run_chain.bat              链式调度入口（watch_chain.py，分离进程）
├─ run_douban_cn.bat          豆瓣中文扩量入口
├─ 启动影视图鉴.bat            旧版一键启动（启动 api.py，端口 8777）
├─ src\                       全部服务端与批处理脚本（约 95 个 .py）
├─ web\                       index2.html（当前主前端）、index.html（旧版）、index2.html.bak
├─ docs\                      GitHub Pages 静态演示站（index.html + .nojekyll + screenshots/）
├─ data\                      数据库、原始转储、缓存、备份（不入库）
├─ logs\                      运行日志（不入库）
└─ _archive\                  归档区：探测脚本、历史备份、旧截图（不入库）
```

**`src/` 脚本分组**（按职责，非按文件名全列）

| 分组 | 代表文件 | 职责 |
|---|---|---|
| 服务与启动 | `api2.py`（27.4 KB，当前服务）、`api.py`（旧版）、`start_api2.py`、`launch.py`、`start_single.py`、`start_dual.py`、`start_chain2.py`、`watch_chain.py`、`watch_p3_to_p4.py`、`stop_proc.py` | API 服务、分离启动、链式调度、进程管理 |
| 配置与库 | `config.py`（本地配置，**不入库**）、`config.example.py`（模板）、`db.py`（SCHEMA 与连接管理）、`schema_ext.py`、`tables.py`、`ddl.py`、`dump_schema.py` | 全局配置、表结构定义 |
| TMDB 采集 | `collector.py`、`collect_tmdb_zh.py`、`collect_tmdb_global.py`、`enrich_tmdb_detail.py`、`backfill_tmdb_meta.py`、`backfill_tmdb_zh.py`、`tmdb_find_backfill*.py` | 条目采集、详情/封面/简介回填（`--tier p1..p4`） |
| IMDb 采集导入 | `collect_imdb.py`、`collect_imdb_ext.py`、`imdb_import_v2.py`、`imdb_import_v3.py`、`import_imdb_full.py`、`import_imdb_crew.py`、`import_imdb_principals.py`、`import_imdb_episodes.py`、`import_akas_zh.py`、`extract_akas_zh.py` | IMDb 官方数据集导入、演职员与分集入库 |
| 豆瓣 | `collect_douban*.py`、`import_douban.py`、`douban_expand.py`、`match_douban_tmdb.py`、`repair_douban_dupes.py`、`bench_douban.py` | 豆瓣列表/详情抓取、定向扩量（含限速与断点）、匹配去重 |
| Bangumi | `collect_bangumi.py`、`collect_bangumi_search.py`、`bangumi_expand.py`、`bgm_dump_enrich.py`、`bgm_dump_match.py`、`bgm_item_backfill.py` | 番组计划数据导入与补全 |
| AniList / TVmaze | `collect_anilist.py`、`collect_anilist_cursor.py`、`collect_tvmaze.py` | 动漫评分、剧集播出信息 |
| 融合与去重 | `fusion.py`、`fusion_anime_sources.py`、`match_sources.py`、`rematch_anime_strict.py`、`merge_dups.py`、`merge_dups2.py` | 多源归一、重复合并 |
| 索引构建 | `build_fts.py`、`build_fts_trigram.py`、`build_fts_zh.py`、`build_fts_zh_alias.py`、`build_pinyin.py`、`build_pinyin_inc.py`、`incremental_index.py`、`db_optimize.py` | 拼音列、FTS5、增量索引、库优化 |
| 翻译 | `translate_robust.py`、`translate_guard.py`、`translate_overview.py`、`translate_local.py`、`clean_overview_html.py`、`convert_zh_s.py` | 简介机翻（令牌桶限速 + 指数退避 + 断点续跑）、繁简转换 |
| 统计与体检 | `stat_*.py`（覆盖度、进度、待办、源 ID 等 8 个）、`check_consistency.py`、`check_db.py`、`chk.py`、`chk2.py`、`count_todo.py`、`diag_tmdb_zh_ov.py`、`bench2.py`、`mark_stub.py` | 数据体检、覆盖率统计、空壳标记 |

> 说明：`p1_merge.py`、`p2_prewarm.py` 在本仓库中**不存在**。经核实，`p1`–`p4` 是 `enrich_tmdb_detail.py` 的 `--tier` 分层代号（p1 中国相关、p2 动漫、p3 海外有热度且缺封面、p4 其余冷门），不是脚本名；重复合并的实际脚本是 `merge_dups.py` / `merge_dups2.py`。详见 [12. 待确认事项](#12-待确认事项)。

---

## 7. HTTP 接口清单

服务基址：`http://127.0.0.1:8778`（Docker 容器内监听 `0.0.0.0:8778`）。全部为只读 GET，CORS 全开。

| # | 方法与路径 | 用途 | 关键参数 |
|---:|---|---|---|
| 1 | `GET /api/stats` | 全库统计 | 无 |
| 2 | `GET /api/filters` | 筛选面板字典 | 无 |
| 3 | `GET /api/titles` | 条目检索（主接口） | 见下 |
| 4 | `GET /api/tags` | 高频标签 | `limit`（默认 60，1–300） |
| 5 | `GET /api/title/{tid}` | 作品详情 | 路径参数 `tid` |
| 6 | `GET /api/title/{tid}/episodes` | 分集列表 | `season`（**必填**）、`limit`（默认 300，≤500）、`offset` |
| 7 | `GET /api/persons` | 人物检索 | `q`、`page`、`size`（默认 24，≤60）、`sort` |
| 8 | `GET /api/person/{pid}` | 人物详情 + 代表作 | `pid`、`limit`（默认 120，≤400） |
| 9 | `GET /api/ratings/top` | 评分榜 | `source`（`imdb`/`douban`/`bangumi`/`bgm`）、`limit`（默认 50） |
| 10 | `GET /img/douban` | 豆瓣图床服务端代理 | `u`（URL 编码的图片地址） |
| 11 | `GET /` | 前端页面 | 返回 `web/index2.html`，缺失时回落 `web/index.html` |

### 7.1 `GET /api/stats`

无参数。返回字段：`total`、`movies`、`tvs`、`animes`、`posters`、`zh_titles`、`imdb_rated`、`douban_rated`、`bgm_rated`、`al_rated`、`ymin`、`ymax`、`stub_hidden`（被屏蔽的空壳条目数）、`persons`、`credits`。
口径：除 `stub_hidden` 外，统计均排除 `is_stub=1`。

### 7.2 `GET /api/filters`

返回 `genres[{genre_id,name,cnt}]`、`countries[{name,cnt}]`（仅取 Top 80）、`years{min,max}`、`categories[{category,cnt}]`。
当前**无缓存**，每次请求都做全库聚合，是已知性能瓶颈（见第 9 节）。

### 7.3 `GET /api/titles`（主检索接口）

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `q` | str | 空 | 关键词；走 FTS 快路径，零命中回退 `LIKE`（覆盖 `title`/`original_title`/`english_title`/`title_py`/`title_py1`） |
| `category` | str | — | `电影` / `电视剧` / `动漫动画` |
| `media_type` | str | — | `movie` / `tv` |
| `country` | str | — | 匹配 `country_name` 或 `origin_country` |
| `genre` | str | — | 类型 ID，逗号分隔多值（对应 `/api/filters.genres[].genre_id`） |
| `year_from` / `year_to` | int | — | 年份闭区间 |
| `min_imdb` / `max_imdb` | float | — | IMDb 评分区间 |
| `min_douban` / `max_douban` | float | — | 豆瓣评分区间 |
| `min_bgm` / `max_bgm` | float | — | Bangumi 评分区间 |
| `min_tmdb` / `max_tmdb` | float | — | TMDB `vote_average` 区间 |
| `tags` | str | — | 标签，逗号分隔 |
| `tags_mode` | str | `any` | `any` / `all` |
| `source` | str | — | 来源子串匹配 `titles.sources`（如 `imdb`、`douban`） |
| `has_poster` | bool | `false` | 仅返回有海报的条目 |
| `include_stub` | bool | `false` | 是否包含空壳条目 |
| `sort` | str | `hot` | 见下 |
| `order` | str | `desc` | `asc` / `desc` |
| `page` | int | 1 | 页码 |
| `size` | int | 30 | 每页条数，上限 100 |

`sort` 取值：`hot`（默认热度排序）、`relevance`（关键词相关度）、以及 `SORT_FIELDS` 中定义的字段排序（`imdb` / `douban` / `bgm` 等评分源排序会附加"该评分非空"约束）；非法值统一回落 `hot` 并回显生效值。

返回：`{total, page, size, sort, order, applied, items[]}`。`applied` 回显实际生效的筛选条件（未生效的 `tags_mode` 不显示）；`items[]` 为 `titles` 行字段 + `poster` / `backdrop`（已改写为 `/img/douban?u=...` 代理路径）。

### 7.4 `GET /api/tags`

参数 `limit`（默认 60，钳制 1–300）。返回 `{tags:[{tag,cnt}], sampled}`，`sampled` 为参与统计的非空 `tags` 行数。进程内缓存 600 秒。

### 7.5 `GET /api/title/{tid}`

返回 `titles` 全字段 + `poster`、`backdrop`、`genres[]`、`ratings[]`（`source/score/raw_score/scale/vote_count/rank_no/url`）、`cast[]`（`person_id/name/name_raw/role/job/character/order_no/profile/role_cn`，去重后上限 40 人）、`seasons[]`、`episode_seasons[{season,count}]`、`episode_total`、`episodes[]`（首季，上限 200 条）。条目不存在返回 `404 {"detail":"not found"}`。

### 7.6 `GET /api/title/{tid}/episodes`

必须显式给出 `season`。返回 `{season, items[]}`，`items` 含 `season_no/episode_no/name/air_date/year/runtime/rating/vote_count/image/summary`，`image` 已改写为代理路径。

### 7.7 `GET /api/persons`

| 参数 | 默认 | 说明 |
|---|---|---|
| `q` | 空 | 空查询时按姓名顺序浏览（不做全库 JOIN，避免慢查询）；非空时对 `name` / `name_en` / `name_cn` 模糊匹配 |
| `page` | 1 | 页码 |
| `size` | 24 | 上限 60 |
| `sort` | `works` | `works`（作品数降序）/ `popularity`（热度）/ `name`（姓名升序） |

返回 `{total, page, size, items[]}`，`items` 含 `id/name/name_raw/name_en/gender/department/works/popularity/profile`。

### 7.8 `GET /api/person/{pid}`

`limit` 默认 120、上限 400，按热度降序、番位升序取前 N 部代表作。

### 7.9 `GET /api/ratings/top`

`source` 取 `imdb`（按 `imdb_rating`、`imdb_votes` 降序）、`douban`（按 `douban_score`、`douban_votes` 降序）、`bangumi`/`bgm`（按 `bangumi_score`、`bangumi_rank` 降序）；`limit` 默认 50。

### 7.10 `GET /img/douban`

> **注意**：口头/历史描述中的 `/api/douban` 并非真实路径，实测 `GET /api/douban` 返回 404。真实端点为 `GET /img/douban?u=<urlencode(图片URL)>`。

- 仅允许 `http(s)` 开头且 host 含 `_douban` 域名的地址；扩展名强制限定 `jpg/jpeg/png/webp/gif`。
- 请求头带 Chrome UA 与 `Referer: https://movie.douban.com/`（豆瓣图床对外链直连返回 HTTP 418）。
- 缓存文件名为「服务器哈希 + 扩展名」，落在 `data/cache/`；命中直接 `FileResponse`，响应头 `Cache-Control: public, max-age=2592000`。
- 实测示例：`GET /img/douban?u=https%3A%2F%2Fimg1.doubanio.com%2F...jpg` → `200`，16,637 字节。

### 7.11 前端实际调用面

`web/index2.html` 中出现的接口为：`/api/stats`、`/api/filters`、`/api/titles`、`/api/tags`、`/api/title/`、`/api/person/`、`/api/persons`。
即人物检索与人物详情**已接入前端**（README 中"人物页未接入前端"的描述已过时）。`/api/ratings/top` 与 `/api/title/{tid}/episodes` 由前端按需拼接调用或暂未使用，改造前请以浏览器网络面板实测为准。

---

## 8. 启动方式

### 8.1 本地（Windows，推荐）

**前置条件**

1. 已安装 Python 3.12，并装好 `requirements.txt` 依赖（本机使用 `D:\Anaconda\envs\any-auto-register\python.exe`）。
2. `data/media.db` 已就位（约 6.25 GB，随附 `-wal` / `-shm`）。
3. `src/config.py` 存在（可由 `src/config.example.py` 复制）。

**启动主服务（端口 8778）**

```powershell
cd E:\ai_project\marvis_project\影视
D:\Anaconda\envs\any-auto-register\python.exe src\start_api2.py
```

`start_api2.py` 的行为：

1. 扫描 `netstat -ano`，杀掉占用 `8778` 的旧进程；
2. 以 `DETACHED_PROCESS` 方式拉起 `src/api2.py`，工作目录为项目根；
3. 标准输出重定向到 `logs\api2.log`，错误到 `logs\api2.err.log`；
4. 打印 `started pid <PID>`。

**直接前台启动（便于看 traceback）**

```powershell
cd E:\ai_project\marvis_project\影视
D:\Anaconda\envs\any-auto-register\python.exe src\api2.py
# 或
D:\Anaconda\envs\any-auto-register\python.exe -m uvicorn api2:app --host 127.0.0.1 --port 8778 --log-level warning
```

启动后访问 `http://127.0.0.1:8778/`。健康检查：`http://127.0.0.1:8778/api/stats`。

**注意两套入口**

| 入口 | 端口 | 代码 | 状态 |
|---|---:|---|---|
| `启动影视图鉴.bat` | 8777 | `src/api.py` | 旧版入口，仅供回退对照 |
| `src/start_api2.py` | 8778 | `src/api2.py` | **当前生产入口** |

### 8.2 Docker

```bash
# 构建并启动
docker compose up -d --build

# 首次导入数据库（宿主机已有 data/media.db）
docker cp data/media.db tv-atlas-api:/app/data/media.db
docker compose restart

# 查看日志 / 停止
docker compose logs -f
docker compose down
```

**必须使用 named volume**：`docker-compose.yml` 把数据库卷挂到 `tv-atlas-data:/app/data`。原因是 SQLite 的 WAL 模式依赖共享内存与 mmap，经 Windows / macOS 的 bind mount（Docker Desktop 文件共享层）访问会直接报 `sqlite3.OperationalError: disk I/O error`；实测 named volume 正常、bind mount 必然失败。`logs/` 采用 bind mount 无妨（仅追加写）。

容器配置要点：`container_name: tv-atlas-api`、`restart: unless-stopped`、`ports: 8778:8778`、`memory: 2G` 上限、healthcheck 为 `GET /api/stats`（30s 间隔 / 5s 超时 / 3 次重试 / 25s 启动宽限）、启动命令 `uvicorn api2:app --host 0.0.0.0 --port 8778 --workers 1`。

---

## 9. 性能特征

**实测数据**（2026-11-30，本机 API 进程常驻、库缓存已热，单位秒）

| 端点 | 首次 | 二次 | 说明 |
|---|---:|---:|---|
| `/api/stats` | 2.82 | — | 三次全表 `count(*)` + `persons` / `credits` 计数，无法走索引裁剪 |
| `/api/filters` | 6.91 | 6.94 | **无缓存**，每次全库 `GROUP BY`（类型 × 作品关联表、国家、分类） |
| `/api/tags?limit=20` | 2.18 | 命中缓存后毫秒级 | 首次需扫描全部非空 `tags`，之后 600 秒内走进程内缓存 |
| `/api/titles?q=教父` | 0.01 | — | FTS 命中，`LIMIT` 提前终止 |
| `/api/titles?q=bwbj`（拼音首字母） | 0.02 | — | `title_py1` 索引 + FTS 前缀 |
| `/api/persons?size=3` | < 0.5 | — | 空查询走姓名索引顺序扫描 |

> 关于 `/api/filters` 约 27 秒的历史观测：该数字来自库冷启动或页缓存未热的场景。当前热缓存下为 **6.9 秒左右**，仍然偏慢，属确认存在的性能问题，优化建议见 HANDOVER.md 遗留问题 P1-1。

**已生效的性能手段**

1. `titles` 上 13 个单列/复合索引 + 关联表外键索引（共约 40 个 B-Tree 索引）。
2. FTS5 双层：`titles_fts`（trigram，覆盖英文/拼音）+ `titles_fts_zh`（按字，覆盖中文子串）；零命中才回退 `LIKE`。
3. `/api/tags` 进程内 600 秒缓存。
4. `/api/persons` 空查询分支刻意避免全库 JOIN（只按 `persons.name` 顺序翻页）。
5. `/api/titles` 评分源排序时附加 `column IS NOT NULL` 前置条件，避免 NULL 行参与排序扫描。
6. 只读连接 + `PRAGMA query_only=1`，避免写锁与 WAL 抖动。

---

## 10. 已知限制

| 类别 | 限制 | 影响 |
|---|---|---|
| 数据覆盖 | 豆瓣评分仅 7,250 条（0.5%）、Bangumi 11,010 条、AniList 6,164 条 | 豆瓣/番组评分筛选结果稀疏，不能当作全库口径 |
| 数据覆盖 | 海报 34.9%、中文名 35.5% | 约三分之二条目为纯英文/原文展示 |
| 数据质量 | 存在 30,373 条空壳条目（`is_stub=1`），已默认屏蔽 | 需 `include_stub=true` 才能看到，前端不暴露 |
| 数据质量 | 同一作品的多源条目仍可能有残留重复 | 已执行 `merge_dups.py` 合并，未做全量校验 |
| 接口 | `/api/filters` 无缓存，热请求 6.9 秒 | 首屏筛选面板加载慢 |
| 接口 | `/api/stats` 每次 2.8 秒 | 页面顶部统计卡加载偏慢 |
| 接口 | `/api/person/{pid}` 作品无真分页（一次取 ≤400） | 高产人物作品列表被截断 |
| 接口 | 前端未接入 `/api/ratings/top` | 排行榜能力存在但页面无入口 |
| 前端 | 单文件 `index2.html`（676 行），无构建链、无组件化 | 可维护性差，多人协作易冲突 |
| 存储 | SQLite 单写者模型 | 采集脚本与索引重建不能并发写，运维需排期 |
| 部署 | 无鉴权、CORS 全开、无 HTTPS | 仅适合本机/内网，公网暴露需前置反向代理与访问控制 |
| 工程 | 无自动化测试、无 CI、无 linter 配置 | 回归依赖人工点测 |
| 演示站 | GitHub Pages 仅静态页，无搜索/筛选/详情交互 | 仅作门面展示 |

---

## 11. 免责声明

1. 本仓库为**影视元数据图鉴**，仅用于信息检索与展示，**不提供、不存储、不索引任何影视资源文件**，不含下载、磁力、在线播放或网盘链接。
2. 所有数据来自各平台公开 API 与公开数据集（TMDB、IMDb、豆瓣、Bangumi、AniList、TVmaze），版权归原权利方所有；评分、简介、海报等内容的准确性与时效性由数据源决定，本项目不作担保。
3. 豆瓣相关数据受其服务条款约束，请勿将本项目的采集脚本用于大规模抓取或商业用途；海报代理仅为解决外链防盗链问题，不改变图片版权归属。
4. 使用者应自行遵守所在地区的法律法规。因使用本项目产生的任何法律与经济后果，由使用者自行承担。
5. 本项目为个人学习与自用工具，不提供任何形式的商业支持或可用性承诺。

---

## 12. 待确认事项

以下三项在本次文档核实中与既有描述不一致，已在文中按实际实现记录，仍需项目负责人最终确认口径：

| # | 事项 | 实测结论 | 待确认内容 |
|---:|---|---|---|
| 1 | `p1_merge.py` / `p2_prewarm.py` | 仓库内不存在；重复合并实为 `src/merge_dups.py`、`src/merge_dups2.py`；`p1`–`p4` 是 `enrich_tmdb_detail.py --tier` 的分层代号 | 是否存在仓库外未提交的版本；如曾存在，其与 `merge_dups.py` / `enrich_tmdb_detail.py --tier p2` 的对应关系 |
| 2 | 豆瓣海报端点 | 实际为 `GET /img/douban?u=`；`GET /api/douban` 实测 404 | 是否需要新增 `/api/douban` 别名以兼容旧调用 |
| 3 | 数据规模数字 | README 记录 412 万 persons / 1538 万 credits / 785 万 episodes；本次实测 392.8 万 / 1417 万 / 796 万 | 是否以 README 记录为准（历史快照）还是同步更新 README 为新实测值 |

---

*文档版本：2026-11-30 · 核实基准 commit `fbaf32b` · 配套交接文档见 [HANDOVER.md](HANDOVER.md)*
