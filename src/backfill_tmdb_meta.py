# -*- coding: utf-8 -*-
"""从 TMDB 补全缺失的 origin_country / original_language / spoken_languages / country_name。

背景：is_anime=1 的 69595 条动画中，55566 条（80%）国家与语言元数据为空，
导致「动漫」分类无法按地区分层（日漫 / 国漫 / 欧美卡通 混杂）。
titles.tmdb_id 覆盖 100%，可直接回查 TMDB 补齐，无需经过豆瓣/代理风控。

用法：
  python backfill_tmdb_meta.py                       # 默认补 is_anime=1 且国家为空的
  python backfill_tmdb_meta.py --scope all --limit 0 # 全库（谨慎，耗时极长）
  python backfill_tmdb_meta.py --workers 10
"""
import argparse
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

DB = r'E:\ai_project\marvis_project\影视\data\media.db'
KEY = 'ce781a81c8bfa865690c184c65494a65'
PROXY = 'socks5h://127.0.0.1:10808'

_lock = threading.Lock()
STAT = {'ok': 0, 'nodata': 0, 'fail': 0, 'written': 0}


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


def make_session():
    s = requests.Session()
    s.trust_env = False
    if PROXY:
        s.proxies = {'http': PROXY, 'https': PROXY}
    s.headers.update({'Accept': 'application/json'})
    return s


_tl = threading.local()


def sess():
    if not hasattr(_tl, 's'):
        _tl.s = make_session()
    return _tl.s


def fetch(row):
    """返回 (id, dict|None)。dict 为要写入的字段。"""
    tid, tmdb_id, mt = row
    kind = 'movie' if (mt or '').lower() == 'movie' else 'tv'
    url = f'https://api.themoviedb.org/3/{kind}/{tmdb_id}?api_key={KEY}'
    for attempt in range(3):
        try:
            r = sess().get(url, timeout=25)
            if r.status_code == 200:
                d = r.json()
                oc = d.get('origin_country') or []
                sl = [x.get('iso_639_1') for x in (d.get('spoken_languages') or []) if x.get('iso_639_1')]
                out = {
                    'oc': ','.join([x for x in oc if x]) or None,
                    'lang': d.get('original_language') or None,
                    'spoken': ','.join(sl) or None,
                }
                if not out['oc'] and not out['lang']:
                    return tid, None
                return tid, out
            if r.status_code == 404:
                return tid, None
            # 429 / 5xx 退避重试
            time.sleep(1.5 * (attempt + 1))
        except Exception:
            time.sleep(1.0 * (attempt + 1))
    return tid, 'ERR'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scope', default='anime', choices=['anime', 'all'])
    ap.add_argument('--limit', type=int, default=0, help='0 表示不限')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--batch', type=int, default=600)
    a = ap.parse_args()

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute('PRAGMA busy_timeout=60000')
    conn.execute('PRAGMA journal_mode=WAL')

    where = "tmdb_id IS NOT NULL AND (origin_country IS NULL OR origin_country='' OR original_language IS NULL OR original_language='')"
    if a.scope == 'anime':
        where += ' AND is_anime=1'
    sql = f'SELECT id, tmdb_id, media_type FROM titles WHERE {where} ORDER BY popularity DESC'
    if a.limit > 0:
        sql += f' LIMIT {a.limit}'

    rows = conn.execute(sql).fetchall()
    log(f'待补全 {len(rows)} 条 | scope={a.scope} workers={a.workers}')
    if not rows:
        return

    t0 = time.time()
    done = 0
    for i in range(0, len(rows), a.batch):
        chunk = rows[i:i + a.batch]
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            results = list(ex.map(fetch, chunk))
        ups = []
        for tid, out in results:
            if out == 'ERR':
                STAT['fail'] += 1
                continue
            if not out:
                STAT['nodata'] += 1
                continue
            ups.append((out['oc'], out['lang'], out['spoken'], tid))
            STAT['ok'] += 1
        if ups:
            conn.executemany("""UPDATE titles SET
                origin_country=COALESCE(NULLIF(origin_country,''), ?),
                original_language=COALESCE(NULLIF(original_language,''), ?),
                spoken_languages=COALESCE(NULLIF(spoken_languages,''), ?),
                updated_at=datetime('now','localtime')
                WHERE id=?""", ups)
            conn.commit()
            STAT['written'] += len(ups)
        done += len(chunk)
        el = time.time() - t0
        rate = done / el if el else 0
        eta = (len(rows) - done) / rate / 60 if rate else 0
        log(f'-- {done}/{len(rows)} {el:.0f}s {rate:.1f}条/s 剩余{eta:.0f}min | {STAT}')

    log(f'DONE {STAT} 耗时{(time.time()-t0)/60:.1f}min')
    conn.close()


if __name__ == '__main__':
    main()
