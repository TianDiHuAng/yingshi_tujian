# -*- coding: utf-8 -*-
"""为中文标题生成拼音（全拼 + 首字母）写入 titles.title_py / title_py1，支持拼音搜索"""
import os, sys, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")


def main():
    from pypinyin import lazy_pinyin, Style
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=OFF")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(titles)")]
    for c in ("title_py", "title_py1"):
        if c not in cols:
            conn.execute(f"ALTER TABLE titles ADD COLUMN {c} TEXT")
            print("加列", c, flush=True)

    rows = conn.execute("""SELECT id, COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) AS zh FROM titles
        WHERE COALESCE(NULLIF(title_zh_s,''), NULLIF(title_zh,'')) IS NOT NULL""").fetchall()
    print("待处理", len(rows), flush=True)

    t0 = time.time()
    buf, n = [], 0
    for tid, zh in rows:
        py = "".join(lazy_pinyin(zh)).lower()
        p1 = "".join(lazy_pinyin(zh, style=Style.FIRST_LETTER)).lower()
        buf.append((py, p1, tid))
        n += 1
        if len(buf) >= 20000:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("UPDATE titles SET title_py=?, title_py1=? WHERE id=?", buf)
            conn.execute("COMMIT")
            buf = []
            print("  ", n, "%.0fs" % (time.time() - t0), flush=True)
    if buf:
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("UPDATE titles SET title_py=?, title_py1=? WHERE id=?", buf)
        conn.execute("COMMIT")
    try:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_titles_py ON titles(title_py)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_titles_py1 ON titles(title_py1)")
    except Exception as e:
        print("索引创建跳过", e, flush=True)
    print("[done]", n, "%.0fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
