# -*- coding: utf-8 -*-
"""中文单字全文索引：支持 1-2 字中文快速检索（unicode61 分词，按字切分）"""
import os, sys, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")


def main():
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("DROP TABLE IF EXISTS titles_fts_zh")
    conn.execute("CREATE VIRTUAL TABLE titles_fts_zh USING fts5(zh_sp, tokenize='unicode61')")
    print("开始写入", flush=True)
    t0 = time.time()
    cur = conn.execute("""SELECT id, COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) FROM titles
        WHERE COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) IS NOT NULL""").fetchall()
    print("行数", len(cur), flush=True)
    buf = []
    for tid, zh in cur:
        buf.append((tid, " ".join(list(zh))))
        if len(buf) >= 20000:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("INSERT INTO titles_fts_zh(rowid, zh_sp) VALUES(?,?)", buf)
            conn.execute("COMMIT")
            print("  ", len(buf), "%.0fs" % (time.time() - t0), flush=True)
            buf = []
    if buf:
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("INSERT INTO titles_fts_zh(rowid, zh_sp) VALUES(?,?)", buf)
        conn.execute("COMMIT")
    print("[done] %.0fs" % (time.time() - t0), flush=True)
    print("条目", conn.execute("SELECT count(*) FROM titles_fts_zh").fetchone()[0], flush=True)
    conn.close()


if __name__ == "__main__":
    main()
