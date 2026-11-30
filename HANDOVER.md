# 影视图鉴 HANDOVER.md

> 交接文档 · 面向接手维护者
> 核实时间：2026-11-30 · 核实基准：`main` @ `fbaf32b`、运行中的 API 进程、`data/media.db` 实际结构
> 配套项目说明见 [PROJECT.md](PROJECT.md)

---

## 目录

- [1. 一句话现状](#1-一句话现状)
- [2. 完成状态与里程碑](#2-完成状态与里程碑)
- [3. 运行环境](#3-运行环境)
- [4. 数据库现状](#4-数据库现状)
- [5. 部署现状](#5-部署现状)
- [6. 遗留问题清单](#6-遗留问题清单)
- [7. 常见故障与排查](#7-常见故障与排查)
- [8. 后续路线图](#8-后续路线图)
- [9. 接手约束与红线](#9-接手约束与红线)
- [10. 待确认事项](#10-待确认事项)
- [11. 快速上手 Checklist](#11-快速上手-checklist)

---

## 1. 一句话现状

**本地可用的完整图鉴**：数据采集与融合已完成，`data/media.db`（6.25 GB，146 万有效条目）结构与索引齐备，只读 FastAPI 服务在 `127.0.0.1:8778` 常驻运行且接口全部可用，单文件前端可正常搜索/筛选/看详情；Docker 配置可用（named volume）。GitHub 仓库已推送，GitHub Pages **静态演示站已上线**，但**真实可交互站尚未上线**，另有 2 个性能瓶颈与若干数据覆盖缺口待处理。

---

## 2. 完成状态与里程碑

`main` 分支提交历史（`git log --oneline`，共 10 次提交，最新 `fbaf32b` 2026-11-30 16:34，工作区干净）：

| commit | 说明 | 状态 |
|---|---|---|
| `fbaf32b` | docs: README 增加在线预览地址与 docs 目录说明 | 完成 |
| `1e75c42` | docs: 新增 GitHub Pages 静态演示站 | 完成 |
| `2e7e117` | docs: 添加声明：本库仅用于图鉴展示，不提供影视资源 | 完成 |
| `de38821` | fix: 豆瓣封面走服务端代理缓存 + 按源排序过滤无评分条目 + 合并豆瓣/IMDb 同名同年重复 | 完成 |
| `ffdcc86` | docs: 补充 Docker 部署注意（named volume、基础镜像国内源） | 完成 |
| `e5d3bcc` | fix(docker): 数据库改用 named volume，规避 bind mount 下 SQLite WAL 的 disk I/O error | 完成 |
| `09449c6` | chore: 归档探测脚本与历史备份至 `_archive`，纳入翻译与运维工具脚本 | 完成 |
| `6759028` | feat(api): 默认屏蔽空壳条目（stub）并从统计与筛选口径剔除 | 完成 |
| `38602cf` | feat(stage2): 工程化与组合搜索 - requirements / Docker / 增量索引 / 筛选面板 | 完成 |
| `0a528a9` | feat: 影视图鉴检索平台首版（FastAPI + SQLite FTS5 多源影视库） | 完成 |

**功能阶段完成度**

| 阶段 | 内容 | 状态 |
|---|---|---|
| 采集 | 六源（TMDB / IMDb / 豆瓣 / Bangumi / AniList / TVmaze）批量导入 | 已完成主体，豆瓣与番组覆盖仍稀疏 |
| 融合 | 多源对齐、重复合并、空壳标记 | 已完成（`fusion.py`、`merge_dups*.py`、`mark_stub.py`） |
| 补全 | 封面 / 中英文简介 / 评分回填、机器翻译 | 进行中（`enrich_tmdb_detail.py --tier p1..p4`、`translate_robust.py`） |
| 索引 | 拼音列、FTS5 双层、增量索引 | 已完成 |
| 服务 | 只读 FastAPI 11 个端点 | 已完成，2 个端点性能待优化 |
| 前端 | 单文件检索界面（搜索/筛选/详情/人物/分集） | 已完成 |
| 部署 | Dockerfile + compose（named volume） | 已完成，仅本机验证 |
| 线上 | GitHub 仓库 + Pages 静态演示站 | 静态站已上线；可交互站未上线 |
| 工程化 | 测试 / CI / 监控 | **未开始** |

---

## 3. 运行环境

### 3.1 关键路径与端口

| 项目 | 值 | 备注 |
|---|---|---|
| 项目根 | `E:\ai_project\marvis_project\影视` | 所有脚本以根目录为工作目录 |
| Python 解释器 | `D:\Anaconda\envs\any-auto-register\python.exe` | **硬编码**在 `src/start_api2.py`、`src/watch_chain.py` 中，换机必须改 |
| 服务端口 | `8778` | 本地绑定 `127.0.0.1:8778`，容器内 `0.0.0.0:8778` |
| 旧版端口 | `8777` | `启动影视图鉴.bat` → `src/api.py`，仅供回退 |
| 当前进程 | 已常驻（PID 127012），`netstat` 可见 `127.0.0.1:8778 LISTENING` | 截至 2026-11-30 15:00 仍在运行 |
| 启动入口 | `python src\start_api2.py` | 分离进程 + 自动杀旧进程 |
| 服务代码 | `src\api2.py`（27.4 KB / 651 行） | 11 个路由 |
| 日志 | `logs\api2.log`、`logs\api2.err.log` | 由 `start_api2.py` 重定向；`logs\` 总计仅 4.3 MB |
| 主库 | `data\media.db` | 6.25 GB，WAL 模式 |
| 图床缓存 | `data\cache\` | 0.31 GB / 4,100 个文件 |

### 3.2 配置

- `src/config.py`：本地实际配置（`DB_PATH`、`ROOT`、`IMG_BASE`、TMDB 凭据）。**已被 `.gitignore` 排除，NOT in Git**，内含明文 TMDB v3 key。
- `src/config.example.py`：入库模板，占位符。
- 接手第一件事：确认 `src/config.py` 存在且 `DB_PATH` 指向 `data/media.db`；如需重置，复制模板后补 key。

### 3.3 可执行入口与脚本清单

| 入口 | 类型 | 作用 |
|---|---|---|
| `src\start_api2.py` | Python | **生产启动入口**：杀 8778 旧进程 → detached 拉起 `api2.py` → 日志落 `logs\` |
| `src\api2.py` | Python | FastAPI 应用本体（只读） |
| `src\api.py` | Python | 旧版服务（8777），保留回退 |
| `启动影视图鉴.bat` | Bat | 旧版一键启动（8777） |
| `run_chain.bat` | Bat | 链式调度入口（`watch_chain.py`：p3 → 豆瓣 cn → 豆瓣 anime → TMDB p4） |
| `run_douban_cn.bat` | Bat | 豆瓣中文扩量入口 |
| `src\start_chain2.py` | Python | 方案 B 链式启动（保守 GAP，子进程日志落盘 + 有限次重启） |
| `src\watch_chain.py` | Python | 阶段串联调度（避免采集进程争抢写锁与配额） |
| `src\start_dual.py` / `start_single.py` | Python | 双路/单路采集分片启动（含代理 `127.0.0.1:10808`） |
| `src\stop_proc.py` | Python | 按端口/进程名停止 |
| `src\incremental_index.py` | Python | `--run` 消费 `fts_dirty` 队列增量重建索引；`--bench` 对比增量 vs 全量成本 |
| `src\translate_robust.py` | Python | 简介机翻驱动：全局令牌桶限速 + 指数退避 + 断点续跑（`--rps 5 --workers 4`） |
| `src\translate_guard.py` | Python | 翻译续跑守卫：失败率过高则指数退避，最多 `--max-rounds` 轮 |
| `src\enrich_tmdb_detail.py` | Python | 详情回填：一次抓取补齐封面/中英简介/评分，`--tier p1..p4`，每 2000 条 WAL checkpoint(TRUNCATE) |
| `src\merge_dups.py` / `merge_dups2.py` | Python | 重复条目合并（分批 800 行小事务，避免长时间锁库） |
| `src\douban_expand.py` | Python | 豆瓣定向扩量（搜索 0.8–1.4s、详情 2.0–3.0s 限速，`douban_fetched` 断点标记） |
| `src\build_*.py` | Python | 拼音列（`build_pinyin.py` / `build_pinyin_inc.py`）、FTS5（`build_fts*.py`）全量构建 |
| `src\stat_*.py` / `check_*.py` / `mark_stub.py` | Python | 覆盖度统计、一致性体检、空壳标记 |

> **命名澄清**：`p1_merge.py`、`p2_prewarm.py` 在仓库中不存在（全仓库检索无结果）。`p1`–`p4` 是 `enrich_tmdb_detail.py` 的 `--tier` 分层代号：p1 中国相关、p2 动漫、p3 海外有热度且缺封面、p4 其余冷门。重复合并的实际脚本是 `merge_dups.py` / `merge_dups2.py`。

---

## 4. 数据库现状

### 4.1 文件与体积

| 文件 | 体积 | 说明 |
|---|---:|---|
| `data\media.db` | 6.25 GB（6,707,421,184 B） | 主库，`journal_mode=wal` |
| `data\media.db-wal` | 约 54 MB | WAL 日志，随写入增长 |
| `data\media.db-shm` | 约 32 KB | 共享内存索引 |
| `data\backup\media_pre_dedup_20261130.db` | 6.24 GB | **去重前备份**（2026-11-30），回滚用 |
| `data\backup\media.db.bak20261119` | 5.59 GB | 2026-11-19 历史备份 |
| `data\backup\work.db` | 0.78 GB | 中间工作库，可按需清理 |
| `data\` 总计 | 42.07 GB | 含 IMDb 原始转储（`imdb_principals.jsonl` 12.56 GB、`imdb_akas.jsonl` 7.49 GB、`imdb\` 1.87 GB、`imdb_episode.jsonl` 0.80 GB）、`backup\` 12.61 GB、`cache\` 0.31 GB |
| 磁盘余量 | E 盘剩余 226 GB / 总 1007 GB | 备份与 VACUUM 前留足 2 倍库体积余量 |

### 4.2 结构概览

- **39 张表**（含 FTS5 内部表 `titles_fts_*`、`titles_fts_zh_*`）。
- 核心表：`titles`（70 列，1,490,313 行）、`persons`（3,927,831）、`credits`（14,171,824）、`title_episodes`（7,960,292）、`title_ratings`（638,484）、`title_genres`（2,192,901）、`seasons`（142,040）、`genres`（35）。
- 分源原始表：`imdb_title`、`douban_item`、`bangumi_item`、`anilist_item`、`tvmaze_show`；扩展表：`title_ext`、`title_crew_ext`、`voice_credits`、`title_studios`、`title_keywords`、`title_tags`、`title_relations`、`title_sources`。
- 运维表：`fts_dirty`（增量索引队列）、`collect_progress`、`source_fetch_log`、`backfill_log`。
- 索引：约 40 个 B-Tree 索引（含 `idx_titles_imdb`、`idx_titles_douban`、`idx_titles_year`、`idx_titles_py1`、`idx_c_title`、`idx_c_person` 等）。
- 触发器：`trg_fts_ai` / `trg_fts_au` / `trg_fts_ad`（写 `fts_dirty`，不做索引计算）。
- FTS5：`titles_fts`（external content + trigram）、`titles_fts_zh`（按字）。

> 完整表清单与字段级统计见 PROJECT.md 第 2 节。查结构用 `src/dump_schema.py`、`src/db.py` 的 `SCHEMA` 常量；`credits` 真实列是 `job / department / role_type / character / cast_order`，**没有 `role` 列**，写查询时勿臆造。

### 4.3 WAL 注意事项（重点）

1. **备份必须三件套一起取**：`media.db` + `media.db-wal` + `media.db-shm`。只拷 `.db` 会丢失 WAL 中未 checkpoint 的事务。
2. **能停机就停机备份**：先 `stop_proc.py` 停服务，再 `PRAGMA wal_checkpoint(TRUNCATE)`，然后拷贝；在线备份可用 `sqlite3 .backup` 命令（一致性快照）。
3. **不要手工删除 `-wal` / `-shm`**：库有未提交事务时直接删除会损坏数据。
4. **Docker 场景禁止 bind mount 库文件**：必须用 named volume `tv-atlas-data`，否则 WAL 报 `disk I/O error`（已修复，commit `e5d3bcc`）。
5. **WAL 膨胀排查**：长事务或采集进程未 checkpoint 会让 `-wal` 涨到数 GB；`enrich_tmdb_detail.py` 每 2000 条做一次 `wal_checkpoint(TRUNCATE)`，自建脚本请照此办理。

### 4.4 备份与回滚步骤

```powershell
# 1) 停服务
D:\Anaconda\envs\any-auto-register\python.exe src\stop_proc.py

# 2) checkpoint 并校验
D:\Anaconda\envs\any-auto-register\python.exe -c "import sqlite3;c=sqlite3.connect(r'E:\ai_project\marvis_project\影视\data\media.db');print(c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone());c.close()"

# 3) 一致性备份（推荐，在线安全）
D:\Anaconda\envs\any-auto-register\python.exe -c "import sqlite3,os;src=r'E:\ai_project\marvis_project\影视\data\media.db';dst=src.replace('media.db','backup\\media_pre_change.db');s=sqlite3.connect(src);d=sqlite3.connect(dst);s.backup(d);d.close();s.close();print('ok',os.path.getsize(dst))"

# 4) 回滚（数据出问题时）
#   停服务 → 把 data\backup\media_pre_dedup_20261130.db 覆盖回 data\media.db
#   → 删除残留 media.db-wal / media.db-shm → 重启服务
```

---

## 5. 部署现状

### 5.1 代码托管

| 项 | 值 |
|---|---|
| 远端 | `https://github.com/TianDiHuAng/yingshi_tujian.git` |
| 分支 | `main`（本地与 `origin/main` 同步，工作区干净） |
| 入库范围 | `src/`、`web/`、`docs/`、`Dockerfile`、`docker-compose.yml`、`requirements.txt`、`README.md`、`PROJECT.md`、`HANDOVER.md`、`.bat` 脚本 |
| 不入库 | `data/`、`logs/`、`*.db`、`src/config.py`、`_archive/`（见 `.gitignore`） |

### 5.2 GitHub Pages 静态演示站：已上线

| 项 | 值 |
|---|---|
| 地址 | `https://tiandihuang.github.io/yingshi_tujian/` |
| 实测状态 | HTTP **200**，`Content-Length` 43,028 字节，与 `docs/index.html` 完全一致 |
| 内容 | 单页静态介绍：项目定位、数据规模、功能截图（`docs/screenshots/01-home.png` ~ `04-episodes.png`）、本地/Docker 启动标签页 |
| 技术 | 内联 CSS，无 CDN、无外部请求；`docs/.nojekyll` 已建（绕过 Jekyll，保证资源路径正确） |
| 边界 | **纯静态展示，不含搜索/筛选/详情等交互**，无后端 |

### 5.3 真实可交互站：未上线，原因与候选方案

**为什么还没上线**（均为事实约束）：

1. 站点本质是**常驻 Python 进程 + 6.25 GB SQLite**，GitHub Pages 只托管静态文件，无法承载。
2. 仓库不允许提交 6.25 GB 数据库（GitHub 单文件 100 MB 硬限制、仓库建议 < 1 GB），因此线上环境必须**另行投放数据文件**。
3. GitHub Actions 可跑构建但**无法提供长期常驻服务**，也无法在每次请求时冷加载 6 GB 库（冷启动数十秒）。
4. 项目无鉴权、CORS 全开，直接公网暴露有被爬与被打的风险。

**候选方案（均未实施，需评估后择一）**

| 方案 | 做法 | 优点 | 风险/成本 |
|---|---|---|---|
| A. 云主机 + Docker | 买 4C8G 以上 VPS，`docker compose up -d`，`docker cp` 投放 6.25 GB 库，前置 Nginx + HTTPS + Basic Auth | 与现有代码零改造，最贴近当前形态 | 月成本；6 GB 库需 ≥ 20 GB 磁盘；带宽与内存常驻 |
| B. 家宽 + 内网穿透 | 本机继续跑 8778，用 Cloudflare Tunnel / frp 暴露 | 零迁移成本，数据不动 | 家宽不稳、上行带宽小、机器需常开 |
| C. 静态化子集 | 预渲染 Top N（如 2 万条）为 JSON + 纯前端检索（IndexedDB/预构建索引），仍部署 Pages | 零服务器成本、可公开演示 | 只覆盖子集，全量检索能力丧失；需新增导出管线 |
| D. 托管平台（Fly.io / Railway 等） | 容器部署 + 持久卷 | 免运维 | 免费额度磁盘远小于 6.25 GB，付费卷成本高；冷启动慢 |

> 结论建议：若要"能搜能筛"的公开站，走 **方案 A（VPS + Docker + 反代鉴权）** 最稳；若只要门面，现状 Pages 静态站已够。

---

## 6. 遗留问题清单

| # | 优先级 | 问题 | 现象/证据 | 建议处理方式 |
|---:|---|---|---|---|
| P1-1 | **高** | `/api/filters` 慢 | 无缓存，每次全库 `GROUP BY`；实测热缓存 **6.91s / 6.94s**，历史冷场景约 **27s** | ①进程内 TTL 缓存（如 10 分钟，参照 `/api/tags`）；②改为预计算表 `filter_dict`，采集结束后重建；③国家对 `LIMIT 80` 已在，类型聚合可考虑物化视图替代 |
| P1-2 | **高** | `/api/stats` 慢 | 每次 2.82s，三次全表 `count(*)` | 同上，改为启动时算一次 + TTL 缓存；或用 `sqlite_stat1` 近似（需接受误差） |
| P1-3 | **高** | 可交互站未上线 | 仅 Pages 静态站（HTTP 200），无后端 | 见 5.3 候选方案，优先评估方案 A |
| P2-1 | 中 | 豆瓣评分覆盖极低 | `douban` 评分仅 7,250 条（0.5%），`bangumi` 11,010、`anilist` 6,164 | 用 `douban_expand.py` 扩量（注意限速 0.8–1.4s / 2.0–3.0s，勿触发风控）；或前端把豆瓣评分筛选默认隐藏 |
| P2-2 | 中 | 海报与中文名覆盖率 35% | `poster_path` 509,035 / `title_zh` 517,604（分母 1,459,940） | 继续跑 `enrich_tmdb_detail.py --tier p3/p4` 与 `translate_robust.py`；封面优先补热门层 |
| P2-3 | 中 | 空壳条目 30,373 条 | `is_stub=1` 占比 2.0%，默认屏蔽但占库体积 | 定期 `mark_stub.py` 重扫；确认无引用后可物理清理（**先备份**） |
| P2-4 | 中 | 人物作品无真分页 | `/api/person/{pid}` 一次取 ≤400 条，高产人物被截断 | 增加 `page`/`size` 参数 + `COUNT` 缓存 |
| P2-5 | 中 | 前端单文件维护性差 | `web/index2.html` 676 行内联 CSS/JS | 若要长期演进，拆为 Vite/原生 ES module 多文件；短期改动前先留 `.bak` |
| P2-6 | 中 | 无鉴权、CORS 全开 | `allow_origins=["*"]` | 公网部署前加 Basic Auth / API Key + 限流 + 反向代理 |
| P2-7 | 中 | `config.py` 明文凭据 | TMDB v3 key 硬编码在本地配置文件 | 改为环境变量注入，并**轮换旧 key**（曾以文件形式存在于工作目录） |
| P3-1 | 低 | 无测试 / 无 CI | 仓库无 `tests/`、无 workflow | 先补 `/api/*` 冒烟测试（`httpx` + `TestClient`），再上 GitHub Actions |
| P3-2 | 低 | 硬编码绝对路径 | `start_api2.py`、`watch_chain.py`、`douban_expand.py` 写死 `E:\...` 与 `D:\Anaconda\...` | 抽成 `config.py` 常量或环境变量，便于换机 |
| P3-3 | 低 | 旧入口仍在 | `api.py`（8777）+ `启动影视图鉴.bat` | 明确标注"已弃用"，或移入 `_archive/` |
| P3-4 | 低 | README 数据规模过期 | README 写 412 万 persons / 1538 万 credits，实测 392.8 万 / 1417 万 | 与负责人确认口径后同步更新 |
| P3-5 | 低 | 排行榜能力未接入前端 | `/api/ratings/top` 无页面入口 | 前端加"榜单"标签页（成本低、可见度高） |

---

## 7. 常见故障与排查

| 现象 | 根因 | 排查与处置 |
|---|---|---|
| `sqlite3.OperationalError: disk I/O error` | Docker **bind mount** 挂载库文件，WAL 依赖共享内存/mmap，文件共享层不满足 | 改 `docker-compose.yml` 使用 named volume `tv-atlas-data:/app/data`；已修（`e5d3bcc`），不要改回 `./data:/app/data` |
| 启动报 `ModuleNotFoundError: No module named 'fastapi'` | 误用系统默认解释器 | 必须用 `D:\Anaconda\envs\any-auto-register\python.exe`；或缺依赖 → `pip install -r requirements.txt` |
| 端口 8778 被占用 / 起不来 | 旧进程残留 | `netstat -ano \| findstr :8778` 查 PID；`start_api2.py` 会自动杀；也可 `python src\stop_proc.py` |
| 页面能开但接口全 404 | 访问了 8777（旧 `api.py`）或路径写错 | 确认 `http://127.0.0.1:8778/api/stats`；8777 是旧版服务 |
| 海报全部不显示 | 豆瓣图床对外链直连返回 **418**，必须走代理 | 检查 `/img/douban?u=...` 是否 200；确认 `data/cache/` 可写、host 白名单包含 `doubanio.com` |
| 页面样式全丢 / 路径 404 | Pages 缺少 `.nojekyll`，Jekyll 处理了资源 | 确认 `docs/.nojekyll` 存在且已提交 |
| 控制台中文乱码 | Windows 控制台编码非 UTF-8 | `chcp 65001`；设置 `PYTHONIOENCODING=utf-8`；脚本内多数已 `reconfigure(encoding='utf-8')` |
| `database is locked` | 采集/索引重建与其它写进程并发 | 错峰执行；脚本内用 `busy_timeout`；合并类脚本按小事务分批（`merge_dups.py` 已做 800 行/批） |
| 搜索结果缺新条目 | 写入后 FTS/拼音索引未更新 | 跑 `python src\incremental_index.py --run` 消费 `fts_dirty`；核对 `SELECT count(*) FROM fts_dirty` |
| 搜索"零结果"但库里有 | FTS 前缀未命中（无限定前缀的子串） | 代码已回退 `LIKE`；若仍空，检查 `q` 是否含 FTS 特殊字符，或该行 `title_py1` 为空（覆盖率 35.7%） |
| `-wal` 涨到数 GB | 长事务未 checkpoint | `PRAGMA wal_checkpoint(TRUNCATE)`；自建写入脚本每 2000 条 checkpoint 一次 |
| `/api/filters` 前端超时 | 6.9s（冷场景 27s） | 前端放宽超时 + 加载态；根治见 P1-1 |
| 翻译脚本批量失败 | Google 侧限流 | 用 `translate_guard.py` 指数退避续跑；降 `--rps` / `--workers`；`translate_robust.py` 支持断点续跑 |
| 豆瓣抓取返回风控页 | 触发频控 | `douban_expand.py` 已限速（搜索 0.8–1.4s、详情 2.0–3.0s），勿并行加线程；失败不写 `douban_fetched` 标记，可续跑 |

---

## 8. 后续路线图

**第一阶段：可交付（1–2 周）**

1. `/api/filters`、`/api/stats` 加 TTL 缓存或预计算表，目标 < 500 ms（P1-1、P1-2）。
2. 补 `/api/*` 冒烟测试 + GitHub Actions（P3-1）。
3. `config.py` 凭据改环境变量并轮换（P2-7）。
4. README 数据规模与"人物页未接入前端"等过期描述同步（P3-4）。

**第二阶段：数据补齐（2–4 周）**

5. 豆瓣/番组评分扩量，目标豆瓣覆盖从 0.5% 提到 5% 以上（P2-1）。
6. 热门层海报与中文简介补全（P2-2）。
7. 空壳条目复扫与清理（P2-3）。

**第三阶段：上线与体验（与第二阶段并行）**

8. 选定方案 A（VPS + Docker + Nginx + HTTPS + 访问控制）上线可交互站（P1-3、P2-6）。
9. 前端加"榜单"页，接入 `/api/ratings/top`（P3-5）。
10. 人物作品真分页（P2-4）。

**第四阶段：工程化（长期）**

11. 前端拆分为多文件工程（P2-5）。
12. 硬编码路径集中化（P3-2）；旧入口下线（P3-3）。
13. 采集/索引任务加定时调度与失败告警。

---

## 9. 接手约束与红线

**数据安全**

1. **先备份再动库**：任何批量写操作（合并、清洗、VACUUM）前，必须做一致性备份；`data\backup\media_pre_dedup_20261130.db` 是当前唯一去重前快照，**不要删除**。
2. **WAL 三件套一起处理**：备份/迁移时 `.db` + `-wal` + `-shm` 一并；禁止单独删除 `-wal` / `-shm`。
3. **不做无备份的 VACUUM**：6.25 GB 库需要约等量临时空间，耗时以小时计，必须在停机 + 备份后执行。
4. **删除类操作只走回收站/受控通道**：禁止 `rm -rf`、`Remove-Item -Recurse -Force` 直接作用于 `data\`。

**服务约束**

5. **API 永远只读**：`api2.py` 连接固定 `mode=ro` + `PRAGMA query_only=1`，任何"顺手加个写接口"的改动都属于破坏性设计变更，需单独评审。
6. **不要并发写库**：采集、索引重建、合并脚本同一时刻只允许一个写进程；否则 `database is locked` 或 WAL 膨胀。
7. **端口与入口不要混用**：生产入口固定 `src\start_api2.py`（8778）；`api.py`（8777）是旧版，改动新功能不要改错文件。

**仓库与发布**

8. **`data/`、`logs/`、`*.db`、`src/config.py` 永不入库**；提交前 `git status` 自查，避免 6 GB 数据库误入仓库。
9. **`docs/` 是 GitHub Pages 发布目录**，只放静态演示站相关文件。新的项目文档写在**根目录**（如本轮的 `PROJECT.md`、`HANDOVER.md`），不要写进 `docs/`，否则会被当作站点内容发布。
10. **凭据不入库、不外泄**：TMDB key 只存在 `src/config.py`（已被忽略）；如需引用，用环境变量 `TMDB_API_KEY`。

**合规**

11. **豆瓣抓取必须限速**：遵守 `douban_expand.py` 内的 GAP 设置，禁止提高并发或缩小间隔。
12. **不添加任何资源链接能力**：项目定位为元数据图鉴，禁止引入下载、磁力、播放、网盘相关字段或接口。

**环境**

13. **解释器固定**：所有命令使用 `D:\Anaconda\envs\any-auto-register\python.exe`；换机须同步修改 `start_api2.py`、`watch_chain.py` 中的硬编码路径。
14. **Docker 库挂载固定 named volume**：不得改回 bind mount。

---

## 10. 待确认事项

| # | 待确认 | 当前记录 | 需要谁确认 |
|---:|---|---|---|
| 1 | `p1_merge.py` / `p2_prewarm.py` 是否存在过 | 仓库内不存在；`p1`–`p4` 为 `enrich_tmdb_detail.py --tier` 代号，重复合并实为 `merge_dups.py`/`merge_dups2.py` | 项目负责人（确认是否有未提交版本或口头代号的真实所指） |
| 2 | 豆瓣海报端点命名 | 实际 `GET /img/douban?u=`；`/api/douban` 实测 404 | 是否需要加 `/api/douban` 兼容别名 |
| 3 | 数据规模以谁为准 | README 412 万 persons / 1538 万 credits / 785 万 eps；实测 392.8 万 / 1417 万 / 796 万 | 负责人确认是否更新 README |
| 4 | `/api/filters` 27 秒的历史观测条件 | 当前热缓存 6.9s；27s 疑为冷启动/页缓存未热 | 记录该数据的同学（确认机器与场景，便于定优化目标） |
| 5 | 可交互站上线方案 | 未定 | 负责人（在 5.3 的 A/B/C/D 中决策） |

---

## 11. 快速上手 Checklist

```powershell
# 1) 进入项目、确认工作区干净与远端同步
cd E:\ai_project\marvis_project\影视
git status
git log --oneline -3

# 2) 确认库与配置就位
Get-ChildItem data\media.db*, data\backup\*
Test-Path src\config.py

# 3) 看服务是否已在跑
netstat -ano | findstr :8778

# 4) 启动（如未运行）
D:\Anaconda\envs\any-auto-register\python.exe src\start_api2.py

# 5) 冒烟验证（全部应返回 200）
Invoke-WebRequest http://127.0.0.1:8778/api/stats      -UseBasicParsing | Select-Object StatusCode
Invoke-WebRequest http://127.0.0.1:8778/api/filters    -UseBasicParsing | Select-Object StatusCode   # 约 7s
Invoke-WebRequest 'http://127.0.0.1:8778/api/titles?q=教父&size=5' -UseBasicParsing | Select-Object StatusCode
Invoke-WebRequest 'http://127.0.0.1:8778/api/titles?q=bwbj&size=5' -UseBasicParsing | Select-Object StatusCode  # 拼音首字母

# 6) 页面自检
Start-Process 'http://127.0.0.1:8778/'
```

**交接验收标准**

- [ ] `GET /api/stats` 返回 `total ≈ 1,459,940`（有效口径）
- [ ] `GET /api/titles?q=教父` 与 `?q=bwbj` 均有命中
- [ ] 前端首页可加载、筛选面板可用、详情页海报正常显示
- [ ] `docs/` 静态站线上地址返回 200
- [ ] 备份文件在位，回滚步骤已演练过一遍

---

*文档版本：2026-11-30 · 核实基准 commit `fbaf32b` · 配套说明见 [PROJECT.md](PROJECT.md)*
