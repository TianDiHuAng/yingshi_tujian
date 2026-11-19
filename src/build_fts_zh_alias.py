# -*- coding: utf-8 -*-
"""中文单字全文索引：标题 + 中文别名合并索引，支持 1-3 字快速检索"""
import os, sys, json, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")


def zh_aliases(raw, limit=4):
    if raw is None:
        return []
    if isinstance(raw, (int, float, bool)):
        return []
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except Exception:
            data = [raw]
    else:
        data = raw
    if isinstance(data, (int, float, bool)):
        return []
    if isinstance(data, str):
        data = [data]
    out = []
    for a in data or []:
        if not isinstance(a, str):
            continue
        a = a.strip()
        if not a or a in out:
            continue
        out.append(a)
        if len(out) >= limit:
            break
    return out


def main():
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("DROP TABLE IF EXISTS titles_fts_zh")
    conn.execute("CREATE VIRTUAL TABLE titles_fts_zh USING fts5(zh_sp, tokenize='unicode61')")
    print("开始写入", flush=True)
    t0 = time.time()
    rows = conn.execute("""SELECT id, COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')), zb_aliases
        FROM titles
        WHERE COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) IS NOT NULL
           OR (zb_aliases IS NOT NULL AND zb_aliases<>'')""").fetchall()
    print("行数", len(rows), flush=True)
    buf, n = [], 0
    for tid, zh, al in rows:
        parts = []
        if zh:
            parts.append(" ".join(list(zh)))
        for a in zh_aliases(al):
            parts.append(" ".join(list(a)))
        if not parts:
            continue
        buf.append((tid, " ".join(parts)))
        if len(buf) >= 20000:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("INSERT INTO titles_fts_zh(rowid, zh_sp) VALUES(?,?)", buf)
            conn.execute("COMMIT")
            n += len(buf)
            buf = []
            print("  ", n, "%.0fs" % (time.time() - t0), flush=True)
    if buf:
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("INSERT INTO titles_fts_zh(rowid, zh_sp) VALUES(?,?)", buf)
        conn.execute("COMMIT")
        n += len(buf)
    print("[done]", n, "%.0fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
