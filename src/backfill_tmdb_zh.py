# -*- coding: utf-8 -*-
"""用 TMDB language=zh-CN 回查，补中文名/中文简介/海报/中文标语。
不覆盖已有值（COALESCE）；中文名与简介需通过含汉字校验，避免写入日文/英文。
用法:
  python backfill_tmdb_zh.py --scope anime --limit 100      # 灰度
  python backfill_tmdb_zh.py --scope anime                  # 全量动漫有效条目
  python backfill_tmdb_zh.py --scope movie --limit 50000    # 全库电影分批
"""
import os, sys, sqlite3, time, argparse, threading, re, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from config import API_KEY, DB_PATH

PROXY = {'http': 'socks5h://127.0.0.1:10808', 'https': 'socks5h://127.0.0.1:10808'}
BASE = 'https://api.themoviedb.org/3'
CJK = re.compile(r'[\u4e00-\u9fff]')
MODE = os.environ.get('MODE', 'live')
LOCK = threading.Lock()
STAT = {'ok': 0, 'fail404': 0, 'err': 0, 'zh_title': 0, 'zh_ov': 0, 'poster': 0, 'tag': 0}


def session():
    s = requests.Session()
    s.proxies = dict(PROXY)
    s.timeout = 25
    return s


def fetch(s, kind, tid):
    for attempt in range(3):
        try:
            r = s.get(f'{BASE}/{kind}/{tid}', params={'api_key': API_KEY, 'language': 'zh-CN'})
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503):
                time.sleep(1.5 * (attempt + 1)); continue
            return None
        except Exception:
            time.sleep(1.2 * (attempt + 1))
    return None


def is_cn(txt, minlen=2):
    return bool(txt) and len(CJK.findall(txt)) >= minlen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scope', default='anime', choices=['anime', 'movie', 'tv', 'all'])
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=12)
    args = ap.parse_args()

    ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
    NEED = f"""({ZH} IS NULL OR COALESCE(NULLIF(poster_path,''),'')='')"""
    WHERE = ["COALESCE(NULLIF(tmdb_id,''),'')<>''", NEED]
    if args.scope == 'anime':
        WHERE += ["is_anime=1", "is_stub=0"]
    elif args.scope in ('movie', 'tv'):
        WHERE += ["is_anime=0", f"media_type='{args.scope}'"]
    sql = f"""SELECT id, tmdb_id, media_type FROM titles WHERE {' AND '.join(WHERE)}
              ORDER BY popularity DESC"""
    if args.limit:
        sql += f" LIMIT {args.limit}"

    conn = sqlite3.connect(DB_PATH, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=NORMAL")
    rows = conn.execute(sql).fetchall()
    total = len(rows)
    print(f"[target] scope={args.scope} rows={total} workers={args.workers}", flush=True)

    buffered, t0, done = [], time.time(), 0

    def flush():
        nonlocal buffered
        if not buffered:
            return
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("""UPDATE titles SET
              title_zh        = COALESCE(NULLIF(title_zh,''), ?),
              overview_zh     = COALESCE(NULLIF(overview_zh,''), ?),
              poster_path     = COALESCE(NULLIF(poster_path,''), ?),
              tagline_zh      = COALESCE(NULLIF(tagline_zh,''), ?),
              updated_at      = datetime('now','localtime')
            WHERE id = ?""", buffered)
        conn.execute("COMMIT")
        buffered = []

    s = session()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch, s, r[2], r[1]): r for r in rows}
        for fut in as_completed(futs):
            tid, tmid, kind = futs[fut]
            d = fut.result()
            done += 1
            rec = None
            if d is None:
                STAT['fail404'] += 1
            else:
                th = d.get('title') or d.get('name') or ''
                ov = (d.get('overview') or '').strip()
                ps = d.get('poster_path') or ''
                tg = (d.get('tagline') or '').strip()
                tzh = th if is_cn(th, 2) else ''
                ozh = ov if is_cn(ov, 8) and len(ov) >= 20 else ''
                gzh = tg if is_cn(tg, 1) else ''
                if tzh or ozh or ps or gzh:
                    rec = (tzh or None, ozh or None, ps or None, gzh or None, tid)
                    if tzh: STAT['zh_title'] += 1
                    if ozh: STAT['zh_ov'] += 1
                    if ps: STAT['poster'] += 1
                    if gzh: STAT['tag'] += 1
                    STAT['ok'] += 1
                    with LOCK:
                        buffered.append(rec)
            if done % 500 == 0:
                flush()
                el = time.time() - t0
                rate = done / el if el else 0
                print(f"  {done}/{total}  {rate:.1f}/s  eta {(total-done)/rate/60 if rate else 0:.1f}min  "
                      f"ok={STAT['ok']} 404={STAT['fail404']} err={STAT['err']} "
                      f"中文名+{STAT['zh_title']} 简介+{STAT['zh_ov']} 海报+{STAT['poster']}", flush=True)
                with open(os.path.join(os.path.dirname(DB_PATH), '..', 'logs', 'backfill_tmdb_zh.stat.json'), 'w', encoding='utf-8') as fp:
                    json.dump({**STAT, 'done': done, 'total': total}, fp)
    flush()
    conn.close()
    print("[done]", json.dumps(STAT, ensure_ascii=False), f"{time.time()-t0:.0f}s", flush=True)


if __name__ == '__main__':
    main()
