# -*- coding: utf-8 -*-
"""导入 IMDb 中文别名到 titles（title_zh / zb_aliases / title_ext）"""
import os, sys, json, sqlite3, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
SRC = os.path.join(ROOT, "data", "akas_zh.jsonl")

def main():
    conn = sqlite3.connect(DB, timeout=300, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA busy_timeout=300000")
    conn.execute("PRAGMA synchronous=NORMAL")

    idmap = {}
    for tid, imdb in conn.execute("SELECT id, imdb_id FROM titles WHERE imdb_id IS NOT NULL AND imdb_id<>''"):
        idmap[imdb] = tid
    print(f"[akas-import] idmap={len(idmap)}", flush=True)

    agg = {}
    n = 0
    with open(SRC, encoding="utf-8") as f:
        for line in f:
            n += 1
            try: d = json.loads(line)
            except Exception: continue
            tid = idmap.get(d.get("id"))
            if not tid: continue
            t = (d.get("t") or "").strip()
            if not t: continue
            e = agg.get(tid)
            if e is None:
                e = agg[tid] = {"zh": None, "orig": None, "aliases": []}
            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in t)
            if d.get("orig") and has_cjk and not e["orig"]:
                e["orig"] = t
            if has_cjk and not e["zh"]:
                r = (d.get("r") or "")
                if r in ("CN", "HK", "TW", ""):
                    e["zh"] = t
            if has_cjk and t not in e["aliases"] and len(e["aliases"]) < 12:
                e["aliases"].append(t)
    print(f"[akas-import] read={n} matched_titles={len(agg)}", flush=True)

    conn.execute("BEGIN")
    i = 0
    for tid, e in agg.items():
        zh = e["zh"] or e["orig"]
        aliases = e["aliases"]
        if zh:
            conn.execute("""UPDATE titles SET title_zh=COALESCE(title_zh,?),
                            zb_aliases=COALESCE(zb_aliases,?) WHERE id=?""",
                         (zh, json.dumps(aliases, ensure_ascii=False) if aliases else None, tid))
        elif aliases:
            conn.execute("UPDATE titles SET zb_aliases=COALESCE(zb_aliases,?) WHERE id=?", (json.dumps(aliases, ensure_ascii=False), tid))
        i += 1
        if i % 50000 == 0:
            conn.execute("COMMIT"); conn.execute("BEGIN")
            print(f"  [akas-import] {i}/{len(agg)}", flush=True)
    conn.execute("COMMIT")
    print("[akas-import] DONE updated =", i, flush=True)
    print("[akas-import] title_zh 覆盖 =",
          conn.execute("SELECT count(*) FROM titles WHERE title_zh IS NOT NULL AND title_zh<>''").fetchone()[0], flush=True)
    conn.close()

if __name__ == "__main__":
    main()
