# -*- coding: utf-8 -*-
"""构建 titles 全文索引（trigram），支持中文子串快速搜索"""
import os, sys, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
COLS = ("title", "title_zh", "title_zh_s", "original_title", "zb_aliases")


def main():
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")

    exist = conn.execute("SELECT name FROM sqlite_master WHERE name='titles_fts'").fetchone()
    if exist:
        conn.execute("DROP TABLE titles_fts")
        print("已删除旧索引", flush=True)
    conn.execute("""CREATE VIRTUAL TABLE titles_fts USING fts5(
        title, title_zh, title_zh_s, original_title, zb_aliases, title_py, title_py1,
        content='titles', content_rowid='id', tokenize='trigram')""")
    print("索引表已建，开始 rebuild", flush=True)
    t0 = time.time()
    conn.execute("INSERT INTO titles_fts(titles_fts) VALUES('rebuild')")
    print("[done] rebuild %.0fs" % (time.time() - t0), flush=True)
    n = conn.execute("SELECT count(*) FROM titles_fts").fetchone()[0]
    print("索引条目", n, flush=True)
    conn.execute("ANALYZE")
    conn.close()


if __name__ == "__main__":
    main()
