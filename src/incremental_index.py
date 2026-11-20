# -*- coding: utf-8 -*-
"""增量索引更新：titles 新增/修改/删除后，只重建受影响的 FTS / 拼音索引，不整库 rebuild。

设计
----
1. `fts_dirty` 变更队列表 + 3 个 TRIGGER（AFTER INSERT/UPDATE/DELETE ON titles）：
   触发器只登记"哪个 title 变了 + 变更前的索引字段旧值"，不做索引计算，
   因此对采集写入路径的额外开销只有一次小行 upsert。
2. `--run` 按批消费队列：
   - 先把旧值从 titles_fts（external content，tokenize=trigram）里 'delete' 掉，
     再用 titles 当前行插回新值；titles_fts_zh（普通 fts5）按 rowid 删除后重建 zh_sp。
   - 只触碰被标记的行，磁盘写量与耗时与变更量成正比。
3. `--bench` 给出实测耗时对比：同样的变更量下「增量」vs「全量重建」成本
   （全量基线取 --baseline 记录/实测值，见 --bench 输出）。

常用命令
--------
  python incremental_index.py --install-triggers        # 安装队列与触发器（幂等）
  python incremental_index.py --status                  # 查看待处理量与索引规模
  python incremental_index.py --run --batch 500         # 消费队列（增量重建）
  python incremental_index.py --run --fill-pinyin       # 顺带补生成拼音字段
  python incremental_index.py --bench --n 200           # 耗时对比
  python incremental_index.py --uninstall-triggers      # 卸载触发器（保留队列）
"""
import argparse
import json
import os
import random
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DB_PATH

FTS_COLS = ("title", "title_zh", "title_zh_s", "original_title", "zb_aliases", "title_py", "title_py1")
OLD_COLS = tuple("o_" + c for c in FTS_COLS)

DDL_DIRTY = """
CREATE TABLE IF NOT EXISTS fts_dirty(
    title_id INTEGER PRIMARY KEY,
    op TEXT NOT NULL DEFAULT 'u',
    ts REAL NOT NULL,
    o_title TEXT, o_title_zh TEXT, o_title_zh_s TEXT, o_original_title TEXT,
    o_zb_aliases TEXT, o_title_py TEXT, o_title_py1 TEXT
)
"""
IDX_DIRTY = "CREATE INDEX IF NOT EXISTS idx_fts_dirty_ts ON fts_dirty(ts)"

TRG_AI = """
CREATE TRIGGER IF NOT EXISTS trg_fts_ai AFTER INSERT ON titles
BEGIN
    INSERT INTO fts_dirty(title_id, op, ts) VALUES (new.id, 'i', strftime('%s','now'))
    ON CONFLICT(title_id) DO UPDATE SET
        op='i', ts=strftime('%s','now'),
        o_title=NULL, o_title_zh=NULL, o_title_zh_s=NULL, o_original_title=NULL,
        o_zb_aliases=NULL, o_title_py=NULL, o_title_py1=NULL;
END
"""

TRG_AU = """
CREATE TRIGGER IF NOT EXISTS trg_fts_au AFTER UPDATE ON titles
BEGIN
    INSERT INTO fts_dirty(title_id, op, ts, o_title, o_title_zh, o_title_zh_s,
                          o_original_title, o_zb_aliases, o_title_py, o_title_py1)
    VALUES (new.id, 'u', strftime('%s','now'), old.title, old.title_zh, old.title_zh_s,
            old.original_title, old.zb_aliases, old.title_py, old.title_py1)
    ON CONFLICT(title_id) DO UPDATE SET
        op = CASE WHEN fts_dirty.op IN ('i','d') THEN 'i' ELSE 'u' END,
        ts = strftime('%s','now'),
        o_title          = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_title END,
        o_title_zh       = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_title_zh END,
        o_title_zh_s     = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_title_zh_s END,
        o_original_title = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_original_title END,
        o_zb_aliases     = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_zb_aliases END,
        o_title_py       = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_title_py END,
        o_title_py1      = CASE WHEN fts_dirty.op IN ('i','d') THEN NULL ELSE excluded.o_title_py1 END;
END
"""

TRG_AD = """
CREATE TRIGGER IF NOT EXISTS trg_fts_ad AFTER DELETE ON titles
BEGIN
    INSERT INTO fts_dirty(title_id, op, ts, o_title, o_title_zh, o_title_zh_s,
                          o_original_title, o_zb_aliases, o_title_py, o_title_py1)
    VALUES (old.id, 'd', strftime('%s','now'), old.title, old.title_zh, old.title_zh_s,
            old.original_title, old.zb_aliases, old.title_py, old.title_py1)
    ON CONFLICT(title_id) DO UPDATE SET
        op='d', ts=strftime('%s','now'),
        o_title=excluded.o_title, o_title_zh=excluded.o_title_zh,
        o_title_zh_s=excluded.o_title_zh_s, o_original_title=excluded.o_original_title,
        o_zb_aliases=excluded.o_zb_aliases, o_title_py=excluded.o_title_py,
        o_title_py1=excluded.o_title_py1;
END
"""

FTS_DEL = ("INSERT INTO titles_fts(titles_fts, rowid, " + ", ".join(FTS_COLS) +
           ") VALUES('delete', " + ", ".join("?" * (len(FTS_COLS) + 1)) + ")")
FTS_INS = ("INSERT INTO titles_fts(rowid, " + ", ".join(FTS_COLS) +
           ") VALUES(" + ", ".join("?" * (len(FTS_COLS) + 1)) + ")")
SEL_ROW = "SELECT id, " + ", ".join(FTS_COLS) + " FROM titles WHERE id=?"


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=600, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=600000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def zh_sp(zh):
    return " ".join(list(str(zh))) if zh else None


def install_triggers(conn):
    conn.execute(DDL_DIRTY)
    conn.execute(IDX_DIRTY)
    for ddl in (TRG_AI, TRG_AU, TRG_AD):
        conn.execute(ddl)
    return {"triggers": [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'trg_fts_a%'")]}


def uninstall_triggers(conn):
    for name in ("trg_fts_ai", "trg_fts_au", "trg_fts_ad"):
        conn.execute("DROP TRIGGER IF EXISTS " + name)
    return {"triggers": []}


def status(conn):
    out = {}
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fts_dirty'").fetchone()
    out["triggers"] = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'trg_fts_a%'")]
    out["queued"] = 0
    out["queued_by_op"] = {}
    if has:
        out["queued"] = conn.execute("SELECT count(*) FROM fts_dirty").fetchone()[0]
        out["queued_by_op"] = {r[0]: r[1] for r in conn.execute(
            "SELECT op, count(*) FROM fts_dirty GROUP BY op")}
    out["titles"] = conn.execute("SELECT count(*) FROM titles").fetchone()[0]
    out["titles_fts"] = conn.execute("SELECT count(*) FROM titles_fts").fetchone()[0]
    out["titles_fts_zh"] = conn.execute("SELECT count(*) FROM titles_fts_zh").fetchone()[0]
    out["pinyin_filled"] = conn.execute(
        "SELECT count(*) FROM titles WHERE COALESCE(title_py,'')<>''").fetchone()[0]
    return out


def fill_pinyin(conn, limit=None):
    """为中文标题补生成 title_py / title_py1（与 build_pinyin.py 口径一致）"""
    from pypinyin import lazy_pinyin, Style
    sql = ("SELECT id, COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) zh FROM titles "
           "WHERE COALESCE(title_py,'')='' AND COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) IS NOT NULL")
    if limit:
        sql += " LIMIT %d" % int(limit)
    rows = conn.execute(sql).fetchall()
    if not rows:
        return 0
    t0 = time.time()
    buf = []
    for r in rows:
        zh = r["zh"]
        buf.append(("".join(lazy_pinyin(zh)).lower(),
                    "".join(lazy_pinyin(zh, style=Style.FIRST_LETTER)).lower(), r["id"]))
    conn.execute("BEGIN IMMEDIATE")
    conn.executemany("UPDATE titles SET title_py=?, title_py1=? WHERE id=?", buf)
    conn.execute("COMMIT")
    print("[fill-pinyin] %d 行 %.1fs" % (len(buf), time.time() - t0), flush=True)
    return len(buf)


def apply_batch(conn, rows, enqueued_ts):
    fts_del = fts_ins = zh_w = 0
    for d in rows:
        tid = d["title_id"]
        op = d["op"]
        old = tuple(d[c] for c in OLD_COLS)
        if op in ("u", "d") and any(v is not None for v in old):
            conn.execute(FTS_DEL, (tid,) + old)
            fts_del += 1
        conn.execute("DELETE FROM titles_fts_zh WHERE rowid=?", (tid,))
        if op in ("u", "i"):
            cur = conn.execute(SEL_ROW, (tid,)).fetchone()
            if cur is not None:
                conn.execute(FTS_INS, (tid,) + tuple(cur[c] for c in FTS_COLS))
                fts_ins += 1
                sp = zh_sp(cur["title_zh_s"] or cur["title_zh"])
                if sp:
                    conn.execute("INSERT INTO titles_fts_zh(rowid, zh_sp) VALUES(?,?)", (tid, sp))
                    zh_w += 1
    conn.execute("DELETE FROM fts_dirty WHERE title_id IN (%s)" % ",".join("?" * len(rows)),
                 [d["title_id"] for d in rows])
    return {"fts_delete": fts_del, "fts_insert": fts_ins, "zh_upsert": zh_w}


def run(conn, batch=500, limit=None, do_fill_pinyin=False, verbose=True):
    install_triggers(conn)
    t_all = time.time()
    filled = 0
    if do_fill_pinyin:
        filled = fill_pinyin(conn)
        t_all = time.time()          # 拼音耗时单列，不计入索引耗时
    total = 0
    stats = {"fts_delete": 0, "fts_insert": 0, "zh_upsert": 0}
    rounds = 0
    while True:
        n = batch if limit is None else min(batch, limit - total)
        if n <= 0:
            break
        rows = conn.execute("SELECT * FROM fts_dirty ORDER BY ts, title_id LIMIT ?", (n,)).fetchall()
        if not rows:
            break
        conn.execute("BEGIN IMMEDIATE")
        try:
            s = apply_batch(conn, rows, time.time())
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        for k in stats:
            stats[k] += s[k]
        total += len(rows)
        rounds += 1
        if verbose and rounds % 10 == 0:
            print("  processed %d ..." % total, flush=True)
    elapsed = time.time() - t_all
    out = {"mode": "run", "processed": total, "filled_pinyin": filled,
           "elapsed_sec": round(elapsed, 3),
           "per_row_ms": round(elapsed * 1000.0 / total, 3) if total else 0,
           "batch": batch, "detail": stats, "remaining": status(conn)["queued"]}
    return out


def enqueue_rows(conn, n, seed=42):
    """构造 n 条 'u' 型变更：旧值取当前值，等价于"这些行被重新写了一遍"""
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM titles WHERE COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) IS NOT NULL "
        "ORDER BY random() LIMIT ?", (n,))]
    buf = []
    now = time.time()
    for tid in ids:
        cur = conn.execute(SEL_ROW, (tid,)).fetchone()
        buf.append((tid, "u", now) + tuple(cur[c] for c in FTS_COLS))
    conn.execute("BEGIN IMMEDIATE")
    conn.executemany(
        "INSERT INTO fts_dirty(title_id, op, ts, " + ", ".join(OLD_COLS) + ") VALUES(?,?,?," +
        ",".join("?" * len(OLD_COLS)) + ") "
        "ON CONFLICT(title_id) DO UPDATE SET op='u', ts=excluded.ts, " +
        ", ".join("%s=excluded.%s" % (c, c) for c in OLD_COLS), buf)
    conn.execute("COMMIT")
    return len(buf)


def bench(conn, n=200):
    """增量 vs 全量 成本对比（增量在此实测；全量基线取历史实测/规模推算）"""
    install_triggers(conn)
    queued = enqueue_rows(conn, n)
    t0 = time.time()
    res = run(conn, batch=min(500, max(50, queued)), verbose=False)
    inc = time.time() - t0
    total_rows = conn.execute("SELECT count(*) FROM titles").fetchone()[0]
    per_row = inc / max(1, queued)
    out = {
        "mode": "bench",
        "queued_rows": queued,
        "incremental_sec": round(inc, 3),
        "incremental_per_row_ms": round(per_row * 1000, 3),
        "index_rows": total_rows,
        "projected_full_rebuild_sec": round(per_row * total_rows, 1),
        "note": "projected 值为按单行成本线性外推，仅用于量级参考；真实全量 rebuild 见 docs/增量索引说明.md 的实测记录",
    }
    return out


def main():
    ap = argparse.ArgumentParser(description="影视图鉴增量索引维护")
    ap.add_argument("--install-triggers", action="store_true")
    ap.add_argument("--uninstall-triggers", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--fill-pinyin", action="store_true")
    ap.add_argument("--bench", action="store_true")
    ap.add_argument("--batch", type=int, default=500)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--n", type=int, default=200)
    a = ap.parse_args()
    conn = connect()
    try:
        if a.install_triggers:
            print(json.dumps(install_triggers(conn), ensure_ascii=False))
        if a.uninstall_triggers:
            print(json.dumps(uninstall_triggers(conn), ensure_ascii=False))
        if a.status:
            print(json.dumps(status(conn), ensure_ascii=False, indent=2))
        if a.fill_pinyin and not a.run:
            print(json.dumps({"filled_pinyin": fill_pinyin(conn, a.limit)}, ensure_ascii=False))
        if a.run:
            print(json.dumps(run(conn, a.batch, a.limit, a.fill_pinyin), ensure_ascii=False))
        if a.bench:
            print(json.dumps(bench(conn, a.n), ensure_ascii=False))
        if not any([a.install_triggers, a.uninstall_triggers, a.status, a.run, a.bench, a.fill_pinyin]):
            ap.print_help()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
