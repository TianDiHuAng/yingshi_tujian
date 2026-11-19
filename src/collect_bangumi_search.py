# -*- coding: utf-8 -*-
"""用 Bangumi 搜索接口为动漫条目补齐评分（按中文名匹配）"""
import os, sys, json, re, time, threading, sqlite3, urllib.request, urllib.error
from queue import Queue

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
UA = "marvis-media-atlas/1.0 (personal research; contact: local)"
API = "https://api.bgm.tv/v0/search/subjects?limit=5"
WORKERS = int(os.environ.get("BGM_WORKERS", "6"))
PROXY = os.environ.get("BGM_PROXY", "http://127.0.0.1:10808")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
_sleep = float(os.environ.get("BGM_SLEEP", "0.2"))
LIMIT = int(os.environ.get("BGM_LIMIT", "0"))

_t2s = None
ERR = {}


def simp(s):
    global _t2s
    if not s:
        return ""
    try:
        if _t2s is None:
            from opencc import OpenCC
            _t2s = OpenCC("t2s")
        s = _t2s.convert(s)
    except Exception:
        pass
    return re.sub(r"[\s\-_:：·・,，.。!！?？'\"“”‘’()（）\[\]【】~～/\\]+", "", s).lower()


def search(keyword):
    body = json.dumps({"keyword": keyword, "filter": {"type": [2]}}).encode()
    req = urllib.request.Request(API, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    with OPENER.open(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def pick(items, target):
    t = simp(target)
    if not t:
        return None
    best = None
    for it in items or []:
        names = [it.get("name") or "", it.get("name_cn") or ""]
        for n in names:
            s = simp(n)
            if not s:
                continue
            if s == t:
                return it
            if best is None and (s.startswith(t) or t.startswith(s)) and min(len(s), len(t)) >= 2:
                best = it
    return best


def main():
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    rows = conn.execute("""SELECT t.id, COALESCE(NULLIF(t.title_zh_s,''), NULLIF(t.title_zh,''), t.title), t.year, t.original_title
        FROM titles t
        LEFT JOIN title_ratings r ON r.title_id=t.id AND r.source='bangumi'
        WHERE t.is_anime=1 AND r.title_id IS NULL
          AND COALESCE(NULLIF(t.title_zh_s,''), NULLIF(t.title_zh,''), t.title) IS NOT NULL
        ORDER BY t.popularity DESC, t.id""").fetchall()
    if LIMIT:
        rows = rows[:LIMIT]
    print("待处理", len(rows), "workers", WORKERS, flush=True)

    lock = threading.Lock()
    stat = {"hit": 0, "miss": 0, "err": 0}
    q = Queue()
    for r in rows:
        q.put(r)
    t0 = time.time()

    def worker():
        c = sqlite3.connect(DB, timeout=3600, isolation_level=None)
        c.execute("PRAGMA busy_timeout=3600000")
        while True:
            try:
                tid, name, year, orig = q.get_nowait()
            except Exception:
                return
            try:
                cands = [name]
                if orig and simp(orig) != simp(name):
                    cands.append(orig)
                it = None
                for kw in cands:
                    data = search(kw).get("data") or []
                    it = pick(data, kw) or pick(data, name)
                    if it:
                        break
                    time.sleep(0.3)
                if not it or not (it.get("rating") or {}).get("score"):
                    with lock:
                        stat["miss"] += 1
                    time.sleep(0.35)
                    continue
                rt = it["rating"]
                bid = it.get("id")
                score = float(rt.get("score") or 0)
                votes = int(rt.get("total") or 0)
                rank = rt.get("rank")
                c.execute("BEGIN IMMEDIATE")
                c.execute("""INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,url,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,datetime('now','localtime'))
                    ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score, raw_score=excluded.raw_score,
                    vote_count=excluded.vote_count, rank_no=excluded.rank_no, updated_at=excluded.updated_at""",
                          (tid, "bangumi", score, score, 10, votes, rank, "https://bgm.tv/subject/%s" % bid))
                c.execute("UPDATE titles SET bangumi_id=COALESCE(bangumi_id,?), bangumi_score=?, bangumi_rank=COALESCE(?,bangumi_rank) WHERE id=?",
                          (bid, score, rank, tid))
                c.execute("""INSERT INTO bangumi_item(bgm_id,name,name_cn,date,rating,rank_no,votes,updated_at)
                    VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))
                    ON CONFLICT(bgm_id) DO UPDATE SET rating=excluded.rating, rank_no=excluded.rank_no, votes=excluded.votes""",
                          (bid, it.get("name"), it.get("name_cn"), it.get("date"), score, rank, votes))
                c.execute("COMMIT")
                with lock:
                    stat["hit"] += 1
            except Exception as e:
                with lock:
                    stat["err"] += 1
                    key = "%s:%s" % (type(e).__name__, str(e)[:40])
                    ERR[key] = ERR.get(key, 0) + 1
                try:
                    c.execute("ROLLBACK")
                except Exception:
                    pass
            time.sleep(_sleep)

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(WORKERS)]
    for t in ts:
        t.start()
    while any(t.is_alive() for t in ts):
        time.sleep(10)
        with lock:
            s = dict(stat)
        print("  hit=%d miss=%d err=%d %.0fs" % (s["hit"], s["miss"], s["err"], time.time() - t0), flush=True)
    with lock:
        s = dict(stat)
    print("[done] hit=%d miss=%d err=%d in %.0fs" % (s["hit"], s["miss"], s["err"], time.time() - t0), flush=True)
    if ERR:
        print("[errs]", ERR, flush=True)
    conn.close()


if __name__ == "__main__":
    main()
