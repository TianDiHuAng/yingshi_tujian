# -*- coding: utf-8 -*-
"""重建 titles 的 FTS5 trigram 索引，加速中英文片名搜索"""
import os, sys, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")

DDL = """CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts USING fts5(
    title, title_zh, original_title, english_title,
    content='titles', content_rowid='id', tokenize='trigram')"""


def main():
    conn = sqlite3.connect(DB, timeout=1800, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=1800000")
    conn.execute("PRAGMA synchronous=OFF")
    t0 = time.time()
    conn.execute(DDL)
    print("[fts] 表就绪 %.1fs" % (time.time() - t0), flush=True)
    t0 = time.time()
    conn.execute("INSERT INTO titles_fts(titles_fts) VALUES('rebuild')")
    print("[fts] rebuild 完成 %.1fs" % (time.time() - t0), flush=True)
    t0 = time.time()
    n = conn.execute("SELECT count(*) FROM titles_fts").fetchone()[0]
    print("[fts] 行数", n, "%.1fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
