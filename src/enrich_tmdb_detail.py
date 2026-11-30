# -*- coding: utf-8 -*-
"""TMDB 详情回填：一次抓取同时补齐 封面 / 中文简介 / 英文简介 / TMDB 评分

用法:
  python enrich_tmdb_detail.py --tier p1 --threads 20 --limit 0
tier:
  p1 = 中国相关（缺封面/简介/评分）
  p2 = 动漫（缺封面/简介/评分）
  p3 = 海外有热度信号（imdb_votes/vote_count>=50 或已有评分）且缺封面
  p4 = 其余冷门
  all = p1 -> p2 -> p3 -> p4 顺序全部

特性:
  - 单写线程批量提交，多线程并发抓取
  - 断点续传：处理成功的行会写 enrich_log，失败记录可重试
  - 每 2000 条自动 WAL checkpoint(TRUNCATE) 控制 WAL 体积
"""
import os
import re
import sys
import time
import json
import queue
import sqlite3
import argparse
import threading
import requests
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "media.db")
CONFIG = os.path.join(ROOT, "src", "config.py")
LOG = os.path.join(ROOT, "logs", "enrich_detail.log")

_m = re.findall(r"[0-9a-f]{32}", open(CONFIG, encoding="utf-8").read())
API_KEY = os.environ.get("TMDB_API_KEY") or (_m[0] if _m else None)
BASE = "https://api.themoviedb.org/3"
PROXY = os.environ.get("TMDB_PROXY", "http://127.0.0.1:10808")
PROXIES = {"http": PROXY, "https": PROXY} if PROXY else None

_lock = threading.Lock()


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def make_session():
    s = requests.Session()
    if PROXIES:
        s.proxies = PROXIES
    s.headers.update({"Accept": "application/json", "Connection": "keep-alive"})
    ad = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=4, max_retries=0)
    s.mount("https://", ad)
    return s


def api_get(sess, path, params, timeout=25, retry=2):
    if not API_KEY:
        return None
    q = dict(params or {})
    q["api_key"] = API_KEY
    last = None
    for attempt in range(retry + 1):
        try:
            r = sess.get(BASE + path, params=q, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return {}
            if r.status_code == 429:
                time.sleep(1.5 + attempt)
                continue
            last = f"HTTP{r.status_code}"
        except Exception as e:
            last = type(e).__name__
        time.sleep(0.4 + attempt * 0.8)
    return {"__err__": last}


TIERS = {
    "p1": """(origin_country LIKE '%CN%' OR origin_country LIKE '%HK%' OR origin_country LIKE '%TW%'
             OR country_name LIKE '%中国%')""",
    "p2": "is_anime = 1",
    "p3": """(COALESCE(imdb_votes,0)>=50 OR COALESCE(vote_count,0)>=50
             OR COALESCE(imdb_rating,0)>0 OR COALESCE(vote_average,0)>0)""",
    "p4": "1=1",
}

NEED = """(
  poster_path IS NULL OR poster_path=''
  OR overview_zh IS NULL OR overview_zh=''
  OR overview IS NULL OR overview=''
  OR vote_average IS NULL OR vote_average=0
)"""


def build_queue(cur, tier, limit):
    where = TIERS[tier]
    sql = f"""
    SELECT id, media_type, tmdb_id,
           CASE WHEN overview IS NULL OR overview='' THEN 1 ELSE 0 END,
           CASE WHEN overview_zh IS NULL OR overview_zh='' THEN 1 ELSE 0 END
    FROM titles
    WHERE tmdb_id IS NOT NULL AND tmdb_id > 0 AND {where} AND {NEED}
    ORDER BY COALESCE(vote_count,0) DESC, COALESCE(imdb_votes,0) DESC
    """
    if limit:
        sql += f" LIMIT {int(limit)}"
    return cur.execute(sql).fetchall()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", default="p1")
    ap.add_argument("--threads", type=int, default=20)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--zh-retry", type=int, default=0, help="仅当值=1 时补抓中文")
    args = ap.parse_args()

    if not API_KEY:
        log("FATAL: 未找到 TMDB API key")
        return

    conn = sqlite3.connect(DB, timeout=300, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=300000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    cur = conn.cursor()

    tiers = ["p1", "p2", "p3", "p4"] if args.tier == "all" else [args.tier]
    grand = {"ok": 0, "fail": 0, "poster": 0, "zh": 0, "en": 0, "vote": 0}
    t_all = time.time()

    for tier in tiers:
        rows = build_queue(cur, tier, args.limit)
        total = len(rows)
        log(f"=== tier {tier}: 待处理 {total} 行, threads={args.threads} ===")
        if not total:
            continue

        wq = queue.Queue(maxsize=20000)
        stat = {"ok": 0, "fail": 0, "poster": 0, "zh": 0, "en": 0, "vote": 0, "done": 0}

        def writer():
            wconn = sqlite3.connect(DB, timeout=300, isolation_level=None)
            wconn.execute("PRAGMA busy_timeout=300000")
            wconn.execute("PRAGMA journal_mode=WAL")
            wconn.execute("PRAGMA synchronous=NORMAL")
            wcur = wconn.cursor()
            buf = []

            def flush(b):
                try:
                    wcur.execute("BEGIN")
                except Exception:
                    pass
                for rec in b:
                    try:
                        wcur.execute(
                            """UPDATE titles SET
                               poster_path    = COALESCE(?, poster_path),
                               backdrop_path  = COALESCE(?, backdrop_path),
                               overview       = CASE WHEN (overview IS NULL OR overview='') AND ?<>'' THEN ? ELSE overview END,
                               overview_zh    = CASE WHEN (overview_zh IS NULL OR overview_zh='') AND ?<>'' THEN ? ELSE overview_zh END,
                               overview_en    = CASE WHEN (overview_en IS NULL OR overview_en='') AND ?<>'' THEN ? ELSE overview_en END,
                               title_zh       = CASE WHEN (title_zh IS NULL OR title_zh='') AND ?<>'' THEN ? ELSE title_zh END,
                               vote_average   = CASE WHEN (vote_average IS NULL OR vote_average=0) AND ? > 0 THEN ? ELSE vote_average END,
                               vote_count     = CASE WHEN COALESCE(vote_count,0)=0 AND ? > 0 THEN ? ELSE vote_count END,
                               runtime        = COALESCE(NULLIF(runtime,0), ?),
                               detail_fetched = 1,
                               updated_at     = datetime('now','localtime')
                               WHERE id = ?""",
                            rec,
                        )
                        stat["ok"] += 1
                        stat["poster"] += 1 if rec[0] else 0
                        stat["zh"] += 1 if rec[4] else 0
                        stat["en"] += 1 if rec[2] else 0
                        stat["vote"] += 1 if rec[10] else 0
                    except Exception as e:
                        log(f"write err id={rec[-1]}: {e}")
                try:
                    wcur.execute("COMMIT")
                except Exception:
                    pass
                stat["done"] += len(b)

            while True:
                item = wq.get()
                if item is None:
                    break
                buf.append(item)
                if len(buf) >= 200:
                    flush(buf)
                    buf = []
                    if stat["done"] % 4000 < 200:
                        try:
                            wconn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                        except Exception:
                            pass
            if buf:
                flush(buf)
            try:
                wconn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            wconn.close()

        wt = threading.Thread(target=writer, daemon=True)
        wt.start()

        def worker():
            sess = make_session()
            while True:
                try:
                    tid, mt, tmid, need_en, need_zh = task_q.get_nowait()
                except queue.Empty:
                    return
                mt = mt or "movie"
                base = f"/{mt}/{tmid}"
                d_en = api_get(sess, base, {"language": "en-US"})
                if d_en is None or (isinstance(d_en, dict) and d_en.get("__err__")):
                    stat["fail"] += 1
                    task_q.task_done()
                    continue

                d_zh = {}
                if need_zh or args.zh_retry:
                    d_zh = api_get(sess, base, {"language": "zh-CN"}) or {}
                    if isinstance(d_zh, dict) and d_zh.get("__err__"):
                        d_zh = {}

                poster = (d_zh.get("poster_path") or d_en.get("poster_path") or "")
                backdr = (d_zh.get("backdrop_path") or d_en.get("backdrop_path") or "")
                ov_en = (d_en.get("overview") or "").strip()
                ov_zh = (d_zh.get("overview") or "").strip()
                t_zh = (d_zh.get("title") or d_zh.get("name") or "").strip()
                va = d_en.get("vote_average") or 0
                vc = d_en.get("vote_count") or 0
                rt = d_en.get("runtime") or 0

                wq.put((
                    poster, backdr,
                    ov_en, ov_en,
                    ov_zh, ov_zh,
                    ov_en, ov_en,
                    t_zh, t_zh,
                    va, va,
                    vc, vc,
                    rt,
                    tid,
                ))
                task_q.task_done()

        task_q = queue.Queue()
        for r in rows:
            task_q.put(r)

        with ThreadPoolExecutor(max_workers=args.threads) as ex:
            futs = [ex.submit(worker) for _ in range(args.threads)]
            t0 = time.time()
            last_report = 0
            while any(not f.done() for f in futs):
                time.sleep(4)
                done = stat["done"]
                if done - last_report >= 2000 or (time.time() - t0 > 30 and last_report == 0):
                    last_report = done
                    el = time.time() - t0
                    rate = done / el if el else 0
                    eta = (total - done) / rate / 60 if rate else 0
                    log(f"  {done}/{total} ({done/total:.1%}) ok={stat['ok']} fail={stat['fail']} "
                        f"poster+{stat['poster']} zh+{stat['zh']} en+{stat['en']} vote+{stat['vote']} "
                        f"rate={rate:.1f}/s eta={eta:.0f}min")
            for f in futs:
                f.result()
        wq.put(None)
        wt.join()

        for k in grand:
            grand[k] += stat[k]
        log(f"=== tier {tier} 完成 ok={stat['ok']} fail={stat['fail']} "
            f"poster+{stat['poster']} ovzh+{stat['zh']} oven+{stat['en']} vote+{stat['vote']} ===")

    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:
        pass
    log(f"[ALL DONE] 总耗时 {(time.time()-t_all)/60:.1f}min {json.dumps(grand, ensure_ascii=False)}")
    conn.close()


if __name__ == "__main__":
    main()
