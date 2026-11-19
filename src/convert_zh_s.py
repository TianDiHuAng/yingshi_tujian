# -*- coding: utf-8 -*-
"""繁体→简体统一：生成 titles.title_zh_s（简体正名，展示与搜索用）"""
import os, sys, json, sqlite3, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
from opencc import OpenCC

DB = os.path.join(ROOT, "data", "media.db")
oc = OpenCC("t2s")


def flush(conn, buf, tries=240):
    """分批写入，遇到锁冲突指数退避重试"""
    for i in range(tries):
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("UPDATE titles SET title_zh_s=? WHERE id=?", buf)
            conn.execute("COMMIT")
            return True
        except sqlite3.OperationalError as e:
            if "locked" in str(e) or "busy" in str(e):
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                time.sleep(min(30, 1 + i * 0.5))
                continue
            raise
    raise RuntimeError("数据库持续被占用，写入失败")


def main():
    conn = sqlite3.connect(DB, timeout=1800, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=1800000")
    conn.execute("PRAGMA synchronous=OFF")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(titles)")]
    if "title_zh_s" not in cols:
        conn.execute("ALTER TABLE titles ADD COLUMN title_zh_s TEXT")
        print("已加 title_zh_s 列", flush=True)

    t0 = time.time()
    buf, n, changed = [], 0, 0
    rows = conn.execute("""SELECT id, title_zh, zb_aliases FROM titles
        WHERE (title_zh IS NOT NULL AND title_zh<>'') OR (zb_aliases IS NOT NULL AND zb_aliases<>'')""").fetchall()
    print("待处理行数", len(rows), flush=True)
    for tid, zh, al in rows:
        c = zh
        if not c and al:
            try:
                lst = json.loads(al)
                if isinstance(lst, list) and lst:
                    c = lst[0]
            except Exception:
                c = None
        if not c:
            continue
        s = oc.convert(c)
        if zh and s != zh:
            changed += 1
        buf.append((s, tid))
        n += 1
        if len(buf) >= 20000:
            flush(conn, buf)
            buf = []
            print("  处理", n, "%.0fs" % (time.time() - t0), flush=True)
    if buf:
        flush(conn, buf)
    print("[done] 处理", n, "其中含繁体转简体", changed,
          "覆盖:", conn.execute("SELECT count(*) FROM titles WHERE title_zh_s IS NOT NULL AND title_zh_s<>''").fetchone()[0],
          "%.0fs" % (time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
