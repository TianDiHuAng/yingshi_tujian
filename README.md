---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: 85619cd5995234b3d1364a6e82d89574_e7fb213de41a11f19be552540024e231
    ReservedCode1: 1Y7aao+kcfTpf67dW7hbdFIZ1Wigso7Pnpnsjxq6TfqwiyG9f81S6YvB88bC7gvb0lWqScC0fjxY2SXSCTvHNyBxLte1ki4DcCCekMYwtoAg9E/z45eGhVSeRBib/KafcRQrrR6KW3yRImZdWR2gr8zVmEOOZ4It4t170S+uwMr/bSwETZUC92lXl9w=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: 85619cd5995234b3d1364a6e82d89574_e7fb213de41a11f19be552540024e231
    ReservedCode2: 1Y7aao+kcfTpf67dW7hbdFIZ1Wigso7Pnpnsjxq6TfqwiyG9f81S6YvB88bC7gvb0lWqScC0fjxY2SXSCTvHNyBxLte1ki4DcCCekMYwtoAg9E/z45eGhVSeRBib/KafcRQrrR6KW3yRImZdWR2gr8zVmEOOZ4It4t170S+uwMr/bSwETZUC92lXl9w=
---

# 影视图鉴 · 全网影视动漫检索图鉴

把 **TMDB、IMDb、豆瓣、Bangumi、AniList、TVmaze** 六个数据源的作品、人物、演职员、分集与评分，融合进一个本地 SQLite 库，再用只读的 FastAPI 服务和单页前端做**中文优先**的秒级检索。

> **声明**：本库仅用于影视信息的图鉴展示（片名、评分、海报、演职员等元数据的检索），不提供任何影视资源的下载、播放与存储；所有封面图均取自各源公开 API 返回的图片元数据，仅作展示用途。

## 在线预览

**GitHub Pages 演示站**：<https://tiandihuang.github.io/yingshi_tujian/>

- 该页面是一个**静态展示站**，用于在仓库之外直接浏览本项目的界面与说明，无需本地环境；
- 页面中的界面截图取自**真实运行实例**（视口宽度 1440px、连接全量库），并非设计稿或示意图；
- 静态站**只做展示**，不含任何可交互检索功能（搜索、筛选、详情、分集均不可点击），也没有后端服务与数据库支撑；
- 需要完整检索能力，请按下文「八、快速开始」通过 Python 脚本本地启动，或使用其中的「Docker 部署」方式启动只读服务。

---

## 一、项目定位

这是一个**中国优先的全网影视 / 动漫检索图鉴**，解决的问题是：

- 中文片名散落在豆瓣、Bangumi，评分散落在 IMDb、豆瓣、Bangumi、AniList，没有一个地方能并排看全；
- 商业数据库（IMDb、TMDB）的检索是英文优先的，中文用户搜「霸王别姬」「进击的巨人」经常搜不准；
- 想按「国家 + 年份 + 类型 + 多源评分 + 有海报」这类组合条件筛选，网页端几乎做不到。

因此本项目做了三件事：

1. **多源融合**：以 TMDB 为主干，用多源匹配引擎把 IMDb / 豆瓣 / Bangumi / AniList / TVmaze 的 ID、评分、标签、声优、制作组、关联作品回填到同一条作品记录上；
2. **中文优先检索**：简体、繁体、原名、英文名、别名全部建索引，并额外支持**拼音全拼与首字母**；
3. **本地只读服务**：数据库与采集进程解耦，API 以 `mode=ro` + `query_only=1` 打开，采集写入与在线检索可以同时进行。

---

## 二、核心功能

| 功能 | 说明 |
|---|---|
| 中文优先搜索 | 输入中文按字切分走单字索引，1–3 字即可命中；输入英文 / 拼音走 trigram 与拼音列；简体 / 繁体自动归一（OpenCC `t2s`） |
| 拼音检索 | 全拼（`bawangbieji`）与首字母（`bwbj`）均可命中中文片名 |
| 六源评分并排 | 同一条作品下同时展示 TMDB 评分、IMDb 评分与票数、豆瓣评分与人数、Bangumi 评分与排名、AniList 评分；列表页可按任一源排序 |
| 多维筛选 | 分类（电影 / 剧集 / 动漫动画）、`media_type`、国家地区、类型标签、年份区间、IMDb / 豆瓣 / Bangumi 最低分、数据源、是否有海报 |
| 作品详情 | 海报与背景图、类型、多源评分、演职员（导演 / 编剧 / 演员 / 配音，最多 40 人）、分季概览、分集列表（含单集标题、播出日期、时长、评分） |
| 分集浏览 | 按季分页拉取分集，单集最多 500 条 |
| 人物检索 | 按姓名模糊检索人物，按参演作品数降序；人物详情接口返回其作品列表（按热度，最多 200 条） |
| 评分榜 | 按 IMDb / 豆瓣 / Bangumi 三个源分别取 TOP 榜 |
| 只读并发 | 所有接口走只读连接，后台采集脚本可同时写库（WAL 模式） |

---

## 三、数据规模

| 表 / 文件 | 规模（约） | 说明 |
|---|---|---|
| `titles` | **149 万** | 作品主表：电影 / 剧集 / 动漫动画，含中文名、简体名、原名、英文名、年份、国家、时长、集数、海报、简介、多源 ID 与多源评分。其中 3.0 万条为无海报 / 无中文名 / 无简介的空壳条目，标记 `is_stub=1`，接口与前端默认屏蔽（`include_stub=true` 可查看） |
| `persons` | **412 万** | 人物表：姓名、中文名、性别、头像、部门、简介、各源人物 ID |
| `credits` | **1538 万** | 演职员关系：演员 / 配音 / 导演 / 编剧 / 原著 / 制片，含角色名与排序 |
| `title_episodes` | **785 万** | 分集表：季号、集号、单集名、播出日期、时长、评分、剧照、简介 |
| `title_ratings` | **63 万** | 多源评分明细：来源、分数、原始分、分值刻度、评分人数、排名、来源链接 |
| `data/media.db` | 约 **5.7 GB** | 上述全部结构化数据的 SQLite 主库（WAL 模式） |
| `data/*.jsonl` | 约 **21 GB** | IMDb 官方数据集与豆瓣、中文别名的原始转储，用于重建与回溯 |
| `data/` 合计 | 约 **36 GB** | 实测 36.4 GB（含 media.db 5.7 GB + WAL 1.5 GB + 采集 jsonl），**全部不入库**（见 `.gitignore`） |

> 数据不入 Git 仓库。仓库只包含代码、前端与截图。

---

## 四、多数据源

| 数据源 | 采集脚本 | 取数方式 | 主要贡献字段 |
|---|---|---|---|
| **TMDB** | `src/collector.py`、`src/collect_tmdb_zh.py`、`src/collect_tmdb_global.py` | 官方 v3 API，zh-CN 优先、缺失回落 en-US；按「媒体类型 × 国家 × 年份」切片突破 20001 条上限，支持断点续传 | 作品主干、中文标题、海报 / 背景图、简介、类型、季与集数、演职员、关键词 |
| **IMDb** | `src/collect_imdb.py`、`src/import_imdb_full.py`、`src/import_imdb_principals.py`、`src/import_imdb_crew.py`、`src/import_imdb_episodes.py`、`src/import_akas_zh.py` | 官方公开数据集 `datasets.imdbws.com`，流式解析标题 / 评分 / 演职员 / 人物 / 分集 / 别名 | IMDb 评分与票数、演职员明细、分集信息、中文别名 |
| **豆瓣** | `src/collect_douban.py`、`src/collect_douban_list.py`、`src/collect_douban_detail.py`、`src/import_douban.py` | `m.douban.com` rexxar 移动端 API，列表 + 详情两阶段 | 豆瓣评分与评分人数、豆瓣 ID、导演演员、类型标签、别名、IMDb 链接 |
| **Bangumi** | `src/collect_bangumi.py`、`src/collect_bangumi_search.py`、`src/bgm_dump_match.py` | 阶段 A 全量动画列表（`type=2`）→ 阶段 B 详情 + 角色声优 + 制作组 + 关联作品 | Bangumi 评分与排名、日本动画中文名、声优、制作公司、关联作品 |
| **AniList** | `src/collect_anilist.py`、`src/collect_anilist_cursor.py` | GraphQL `https://graphql.anilist.co` 游标分页全量 anime | AniList 评分、声优、工作室、标签、外部 ID、关联作品 |
| **TVmaze** | `src/collect_tvmaze.py` | 免费无 Key，两阶段 list → detail | 全球电视剧分集与排期补充 |

多源融合由 `src/fusion.py`（幂等融合引擎，未匹配且满足质量门槛时新建条目）与 `src/match_sources.py`（跨源匹配、Bangumi / AniList 关联、回填评分 / 标签 / 声优 / 制作组 / 关联 / 多源 ID）负责；重复条目由 `src/merge_dups.py`、`src/merge_dups2.py`、`src/repair_douban_dupes.py` 合并清理。

---

## 五、技术架构

```
                      ┌──────────────────────────┐
  TMDB / IMDb / 豆瓣   │  src/collect_*.py        │  采集层（并发 + 断点续传）
  Bangumi / AniList   │  src/import_*.py         │
  TVmaze              └───────────┬──────────────┘
                                  │ 原始转储 data/*.jsonl
                      ┌───────────▼──────────────┐
                      │  src/fusion.py           │  融合层（匹配 / 去重 / 回填）
                      │  src/match_sources.py    │
                      └───────────┬──────────────┘
                                  │
                      ┌───────────▼──────────────┐
                      │  data/media.db (SQLite)  │  WAL 模式，约 5.6 GB
                      │  + titles_fts (trigram)  │  索引层：三层检索索引
                      │  + titles_fts_zh (按字)   │
                      │  + title_py / title_py1  │
                      └───────────┬──────────────┘
                                  │ mode=ro / query_only=1
                      ┌───────────▼──────────────┐
                      │  src/api2.py (FastAPI)   │  服务层 127.0.0.1:8778
                      └───────────┬──────────────┘
                                  │ JSON
                      ┌───────────▼──────────────┐
                      │  web/index2.html         │  前端：单文件，无构建
                      └──────────────────────────┘
```

**要点：**

- **服务层**：FastAPI + uvicorn，全部接口只读。连接串为 `file:{DB_PATH}?mode=ro`，并设置 `PRAGMA query_only=1`，保证在线检索不会误写库；CORS 全开，便于本地二次开发。
- **存储层**：单文件 SQLite，`journal_mode=WAL`。采集脚本以 `BEGIN IMMEDIATE` 分批提交，避免长事务阻塞；检索侧走只读连接，可与采集并行。
- **检索层（三层索引）**：
  1. `titles_fts_zh`：FTS5 `unicode61` 分词，写入时把中文标题**按字拆开**（`" ".join(list(zh))`），支持 **1–3 个汉字**的快速检索；
  2. `titles_fts`：FTS5 `trigram` 分词，`content='titles'` 外部内容表，覆盖 `title`、`title_zh`、`title_zh_s`、`original_title`、`zb_aliases`、`title_py`、`title_py1`，支持 **≥3 字符**的中英文子串匹配；
  3. `title_py` / `title_py1`：`pypinyin` 生成全拼与首字母列，建 `idx_titles_py` / `idx_titles_py1` 索引，支持拼音检索。
- **中文归一**：OpenCC `t2s` 把繁体标题转简体存为 `title_zh_s`，检索词也同步转换；CJK 正则先抽取汉字再决定走哪条索引。
- **相关性排序**：命中检索词时先按匹配质量分级（`CASE`：完全相等 0 → 前缀匹配 1 → 包含匹配 2 → 其他 3），再叠加用户选择的排序键（热度 / IMDb / 豆瓣 / Bangumi / 票数 / 年份 / TMDB 评分），避免「精确命中的片子排在热门大片后面」。
- **前端**：`web/index2.html` 为单文件实现（暗色海报墙 + 左侧筛选栏 + 排序标签 + 分页），无打包构建，改完刷新即可生效。

---

## 六、目录结构

```
影视/
├─ 启动影视图鉴.bat            # 早期一键启动（v1 服务，端口 8777）
├─ README.md
├─ .gitignore                  # 排除 data/、logs/、数据库与转储文件
├─ requirements.txt            # 运行依赖（版本锁定，运行时 + 采集两段）
├─ Dockerfile                  # 镜像构建（python:3.12-slim，数据库外挂）
├─ docker-compose.yml          # 一键编排（端口 8778、卷挂载、健康检查）
├─ .dockerignore               # 构建上下文排除（数据/日志/config.py）
├─ src/
│  ├─ api2.py                  # 【主服务】FastAPI 只读接口，端口 8778
│  ├─ start_api2.py            # 【主启动】分离进程启动 api2，日志写 logs/api2.log
│  ├─ api.py                   # 早期服务版本（端口 8777，供 .bat 调用）
│  ├─ incremental_index.py     # 【增量索引】fts_dirty 队列 + 触发器，按受影响行重建 FTS
│  ├─ config.example.py        # 配置模板：复制为 config.py 后填写 TMDB Key
│  ├─ config.py                # 本地私密配置：数据库路径、语言、并发、年份区间（已 gitignore）
│  ├─ db.py / schema_ext.py     # 基础表结构与多源扩展表结构
│  ├─ collector.py             # TMDB 全量采集（断点续传）
│  ├─ collect_imdb.py          # IMDb 公开数据集采集
│  ├─ collect_douban.py        # 豆瓣移动端 API 采集
│  ├─ collect_bangumi.py       # Bangumi 动画采集
│  ├─ collect_anilist.py       # AniList GraphQL 采集
│  ├─ collect_tvmaze.py        # TVmaze 剧集采集
│  ├─ fusion.py                # 多源融合引擎（幂等）
│  ├─ match_sources.py         # 跨源匹配与字段回填
│  ├─ merge_dups.py            # 重复条目合并
│  ├─ build_fts.py / build_fts_trigram.py / build_fts_zh.py   # 全文索引构建
│  ├─ build_pinyin.py          # 拼音列与拼音索引构建
│  ├─ update.py                # 每周增量更新（TMDB changes）
│  ├─ stat_db.py / dump_schema.py / tables.py                  # 运维与诊断脚本
│  └─ probe_*.py               # 数据源探测脚本（开发期使用）
├─ web/
│  ├─ index2.html              # 【主前端】海报墙 + 筛选 + 排序 + 详情
│  └─ index.html               # 早期前端版本
├─ docs/                       # GitHub Pages 静态站源码（由 main 分支 /docs 目录发布）
│  ├─ index.html               # 【演示站】单页静态展示页（内联样式，无外部 CDN / 字体依赖）
│  ├─ .nojekyll                # 跳过 Jekyll 处理，保证 screenshots/ 等资源路径原样发布
│  ├─ screenshots/             # README 与演示站使用的 4 张界面截图
│  ├─ 平台首页.png
│  └─ 作品详情.png
├─ data/                       # 数据库与原始转储（约 27 GB，已被 .gitignore 排除）
└─ logs/                       # 采集与服务日志（已被 .gitignore 排除）
```

---

## 七、接口清单

服务默认监听 `http://127.0.0.1:8778`，下列路径均以该地址为前缀。

| 方法 | 路径 | 主要参数 | 说明 |
|---|---|---|---|
| GET | `/` | — | 返回前端页面，优先 `web/index2.html`，不存在时回落 `web/index.html` |
| GET | `/api/stats` | — | 汇总统计：作品总数、电影数、剧集数、动漫数、有海报数、中文标题数、各源已评分数量、年份区间，以及人物数、演职员关系数 |
| GET | `/api/filters` | — | 筛选器数据：类型标签（含作品计数）、国家地区（按数量取前 80）、年份最小 / 最大、分类及计数 |
| GET | `/api/titles` | `q`、`category`、`media_type`、`country`、`genre`、`year_from`、`year_to`、`min_imdb`、`min_douban`、`min_bgm`、`min_tmdb`、`tags`、`tags_mode`、`source`、`has_poster`、`sort`、`order`、`page`、`size` | 作品检索与列表，返回 `total / page / size / items / applied`；`size` 上限 100。`tags` 为逗号分隔多标签，`tags_mode=any`（默认，或）`/all`（且），`order=asc/desc` 控制 `sort` 方向，`applied` 回显实际生效条件便于前端回填 |
| GET | `/api/tags` | `limit`（默认 30） | 高频标签聚合（取自 `titles.tags`，按出现作品数降序），前端标签筛选面板数据源，结果缓存 10 分钟 |
| GET | `/api/title/{tid}` | 路径参数 `tid` | 作品详情：基础字段 + 类型 + 多源评分 + 演职员（最多 40 人）+ 分季概览 + 分集统计 + 首季分集（最多 200 条） |
| GET | `/api/title/{tid}/episodes` | `season`（必填）、`limit`（默认 300，上限 500）、`offset` | 按指定季分页拉取分集 |
| GET | `/api/persons` | `q`（必填）、`limit`（默认 20，上限 50） | 按姓名模糊检索人物，按参演作品数降序 |
| GET | `/api/person/{pid}` | 路径参数 `pid` | 人物详情 + 作品列表（按热度，最多 200 条） |
| GET | `/api/ratings/top` | `source`（`imdb` / `douban` / `bangumi`，默认 `imdb`）、`limit`（默认 50，上限 100） | 分源评分榜：IMDb 榜要求票数 ≥ 1000，Bangumi 榜只取有排名的条目 |

**`sort` 取值：**

| 值 | 排序依据 |
|---|---|
| `hot`（默认） | 热度：`popularity`，为空时回落 IMDb 票数 |
| `imdb` | IMDb 评分降序，同分按票数 |
| `douban` | 豆瓣评分降序，同分按评分人数 |
| `bgm` | Bangumi 排名优先，再按评分 |
| `votes` | IMDb 票数降序 |
| `year` | 年份降序，同年按热度 |
| `rating` | TMDB 评分降序，同分按票数 |

`order=asc|desc` 控制 `sort` 方向；非法 `sort` 自动回落 `hot`，非法 `order` 回落 `desc`。

`tags` 过滤按 `,标签,` 整词匹配（避免「喜剧」误命中「爱情喜剧」），`tags_mode=all` 表示同含全部标签。

示例：

```bash
# 搜「霸王别姬」
curl "http://127.0.0.1:8778/api/titles?q=霸王别姬&size=10"

# 拼音首字母检索
curl "http://127.0.0.1:8778/api/titles?q=bwbj"

# 2020 年后、豆瓣 8.5 分以上、带海报的国产动漫
curl "http://127.0.0.1:8778/api/titles?category=动漫动画&country=中国&year_from=2020&min_douban=8.5&has_poster=true&sort=douban"

# 标签多选（任一 / 全部）+ 年份升序
curl "http://127.0.0.1:8778/api/titles?tags=犯罪,悬疑&tags_mode=all&sort=year&order=asc&size=20"

# 标签候选
curl "http://127.0.0.1:8778/api/tags?limit=20"

# 作品详情与指定季分集
curl "http://127.0.0.1:8778/api/title/12345"
curl "http://127.0.0.1:8778/api/title/12345/episodes?season=2"
```

---

## 八、快速开始

### 1. 环境

- Windows 10 / 11（脚本按 Windows 与 Anaconda 环境编写）
- Python 3.12
- 已配置的 conda 环境：`D:\Anaconda\envs\any-auto-register`

### 2. 依赖

```bash
D:\Anaconda\envs\any-auto-register\python.exe -m pip install -r requirements.txt
```

`requirements.txt` 已按本机实测版本锁定（Python 3.12），分「运行时」与「采集」两段：

| 依赖 | 用途 |
|---|---|
| `fastapi` / `uvicorn` / `starlette` / `pydantic` | HTTP 服务与 ASGI 运行时 |
| `opencc-python-reimplemented` | 繁体 → 简体归一（`OpenCC("t2s")`） |
| `pypinyin` | 生成全拼与首字母列 |
| `requests` / `urllib3` / `certifi` | 各数据源采集（仅采集脚本需要） |

### 3. 准备数据

仓库**不包含**数据库。二选一：

- **自行采集**：先复制配置模板 `cp src/config.example.py src/config.py` 并填入自己的 TMDB Key（或直接设置环境变量 `TMDB_API_KEY`）；随后在 `src/` 下按需运行 `collector.py`、`collect_imdb.py`、`collect_douban.py`、`collect_bangumi.py`、`collect_anilist.py`、`collect_tvmaze.py`，再运行 `fusion.py` / `match_sources.py` 融合；
- **使用已有库**：把自己的 `media.db`（及 `media.db-wal` / `media.db-shm`）放入 `data/` 目录。

数据库就位后构建索引：

```bash
cd src
D:\Anaconda\envs\any-auto-register\python.exe build_pinyin.py
D:\Anaconda\envs\any-auto-register\python.exe build_fts_zh.py
D:\Anaconda\envs\any-auto-register\python.exe build_fts_trigram.py
```

### 4. 启动服务

**推荐方式（当前主入口，端口 8778）**：

```bash
D:\Anaconda\envs\any-auto-register\python.exe src\start_api2.py
```

该脚本会先按端口 8778 结束旧进程，再以分离进程启动 `src/api2.py`，日志写入 `logs/api2.log` 与 `logs/api2.err.log`。浏览器访问：

```
http://127.0.0.1:8778
```

**前台启动（便于看报错）**：

```bash
cd src
D:\Anaconda\envs\any-auto-register\python.exe api2.py
```

**早期方式**：双击根目录 `启动影视图鉴.bat`，它调用 `src/api.py` 并打开 `http://127.0.0.1:8777`（v1 服务，功能少于 `api2.py`）。

### 5. 验证

```bash
curl "http://127.0.0.1:8778/api/stats"
curl "http://127.0.0.1:8778/api/filters"
```

返回 JSON 即服务正常。

### 6. Docker 部署（可选）

镜像只打包代码与依赖，**数据库不入镜像**（media.db 约 5.7GB，连 WAL 约 7.2GB），运行时以卷挂载：

```bash
docker compose up -d --build      # 首次构建并后台启动
docker cp data/media.db tv-atlas-api:/app/data/media.db   # 首次导入数据库
docker compose restart            # 导入后重启使连接生效
docker compose logs -f            # 查看日志
docker compose down               # 停止
```

- 端口：`8778:8778`；健康检查走 `/api/stats`（项目未提供 `/api/health`）；
- 数据挂载：数据库放 **named volume** `tv-atlas-data:/app/data`，日志 `./logs:/app/logs`；
- **⚠️ 数据库不可用 `./data` 绑定挂载**：SQLite WAL 依赖共享内存与 mmap，经 Docker Desktop 的文件共享层（Windows/macOS bind mount）访问会报 `sqlite3.OperationalError: disk I/O error`，实测不可用，named volume 正常；
- 配置分离：`.dockerignore` 排除 `src/config.py`，构建时由 `config.example.py` 生成容器内配置，密钥通过环境变量注入（如 `TMDB_API_KEY=xxx docker compose up -d`）；
- 基础镜像拉取：若 `docker.io` 网络不通，可先 `docker pull docker.m.daocloud.io/library/python:3.12-slim` 再 `docker tag` 为 `python:3.12-slim`；
- 项目目录为中文名，`docker-compose.yml` 顶层显式声明 `name: tv-atlas`，避免 Compose 推导项目名为空。

### 7. 增量索引更新

新增/修改/删除作品后**无需整库重建 FTS**，由队列表 + 触发器驱动增量同步：

```bash
cd src
python incremental_index.py --install-triggers    # 安装 fts_dirty 队列与 3 个触发器（幂等）
python incremental_index.py --status              # 查看待处理量与索引规模
python incremental_index.py --run --batch 500     # 消费队列，仅重建受影响行
python incremental_index.py --run --fill-pinyin   # 顺带补生成拼音列
python incremental_index.py --bench --n 200       # 增量 vs 全量耗时对比
python incremental_index.py --uninstall-triggers  # 卸载触发器（保留队列）
```

实测（本机，titles 149.2 万行）：增量约 11.8 ms/行，全量重建触发器等价的逐行成本外推约 4.9 小时，增量路径优势明显。`--status` 中 `queued` 长期不为 0 说明有变更未被消费，建议挂定时任务。

---

## 九、界面截图

> 以下截图取自当前运行实例（2026-11-30），视口宽度 1440px，连接全量库：有效条目 **146.1 万**，另 3.0 万无海报无中文名无简介的空壳条目已标记 `is_stub` 并在前端默认屏蔽。

**首页**：顶栏汇总收录规模与各源评分覆盖，左侧为分类 / 类型 / 国家 / 年份 / 题材 / 标签 / 最低评分筛选面板，主体为海报墙。

![首页](docs/screenshots/01-home.png)

**搜索**：输入片名即时检索，命中后按热度排序并显示结果总数（示例「教父」命中 69 条）。

![搜索](docs/screenshots/02-search.png)

**作品详情**：以抽屉形式打开，多源评分并排（IMDb / 豆瓣 / Bangumi / AniList）、题材标签、中文简介、演职员与分季概览。

![作品详情](docs/screenshots/03-detail.png)

**分集**：剧集按季展开，逐集列出集号、单集标题、播出日期与评分。

![分集](docs/screenshots/04-episodes.png)

---

## 十、已知限制与路线图

### 已知限制

1. **人物页尚未接入前端**：`/api/person/{pid}` 与 `/api/persons` 已可使用，但前端只有作品列表页与详情页，点击演职员暂不跳转人物页。
2. **同名人物记录未合并**：多源导入会产生同名 `persons` 记录，详情页头像通过「同名兜底」补齐（`name_profile()`），因此个别演员的头像或作品归属可能不精确。
3. **豆瓣单源条目数据稀疏**：仅由豆瓣匹配入库的条目缺少海报、时长、分集，详情页相应区块为空。
4. **拼音检索仍需完善**：拼音列只对中文标题生成，纯字母输入在部分场景会退化到模糊匹配；多音字按 `pypinyin` 默认读音处理。
5. **数据量受机器限制**：完整库约 27 GB，SQLite 单文件在数百 GB 级会触及维护瓶颈；当前规模下检索仍在秒级以内。
6. **仅 Windows 脚本**：启动脚本与 `.bat` 按 Windows 编写，Linux / macOS 需手动执行 Python 入口。
7. **配置与密钥分离**：`src/config.py` 已被 `.gitignore` 排除，仓库只提供 `src/config.example.py`；使用前请复制为 `config.py` 并填入自己的 TMDB Key，或改用环境变量 `TMDB_API_KEY`。
8. **启动脚本版本并存**：根目录 `启动影视图鉴.bat` 仍指向 v1 服务（`src/api.py`，端口 8777），当前主服务为 `src/start_api2.py`（端口 8778）。

### 路线图

- [ ] 前端接入人物页（人物作品年表 / 合作影人）
- [ ] 同名人物跨源合并与消歧，提升演职员归属准确率
- [ ] 拼音首字母模糊匹配完善（多音字词典、别名拼音）
- [ ] 详情页补全豆瓣单源条目的海报与分集（回补 TMDB / TVmaze）
- [ ] 检索支持「类型 + 关键词」组合标签与相似作品推荐
- [ ] 采集与索引构建脚本跨平台化，补充 `requirements.txt` 与 Docker 方案
- [ ] 引入增量索引更新，避免每次全量 rebuild

---

## 说明

本项目仅用于**本地学习与研究**，数据版权归 TMDB、IMDb、豆瓣、Bangumi、AniList、TVmaze 各平台所有。使用时请遵守各数据源的服务条款，不要用于商业分发或大规模再发布。
*（内容由AI生成，仅供参考）*
