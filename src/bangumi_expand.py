# -*- coding: utf-8 -*-
"""Bangumi 定向扩量：为缺中文简介的动漫条目从番组计划（bangumi.tv）回填中文简介、评分、海报。

链路：标题搜索(type=2) -> 标题+年份相似度选优 -> 写 titles / title_ratings / title_sources
断点：titles.bangumi_fetched ('1'=成功, '-1'=未匹配, NULL=待做)；网络异常不写标记
限速：实测 74 请求/分钟零风控，默认间隔 0.45~0.65s，可用 --interval 调整
用法：python bangumi_expand.py --scope anime --limit 500 [--resume-miss]
"""
import argparse
import difflib
import json
import random
import re
import sqlite3
import time
from datetime import datetime

import requests

DB = r'E:\ai_project\marvis_project\影视\data\media.db'
BASE = 'https://api.bgm.tv'
UA = 'marvis-media-index/1.0 (local media indexer)'

S = requests.Session()
S.trust_env = False          # Bangumi 不需要代理，直连延迟最低
S.headers.update({'User-Agent': UA, 'Accept': 'application/json'})

STAT = {'ok': 0, 'miss': 0, 'err': 0, 'intro': 0, 'poster': 0, 'score': 0}
LOG_FILE = None

# 季/章标记：用于避免跨季错配（分季条目名高度相似）
SEASON_RE = re.compile(r'(第\s*[一二三四五六七八九十\d]+\s*[季期部]|[Ss]eason\s*\d+|\d+\s*$)')


def log(msg):
    line = f'[{datetime.now():%H:%M:%S}] {msg}'
    print(line, flush=True)
    if LOG_FILE:
        try:
            with open(LOG_FILE, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
        except Exception:
            pass


def norm(s):
    """归一化：去空白与常见标点，全角转半角，小写"""
    s = (s or '').strip()
    s = ''.join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in s)
    s = re.sub(r'[\s\u3000·:：\-—_/\\|,，。.、!！?？\'"“”‘’()（）\[\]【】~～]', '', s)
    return s.lower()


def season_key(s):
    m = SEASON_RE.search((s or '').strip())
    if not m:
        return ''
    t = m.group(1)
    t = re.sub(r'[^\d一二三四五六七八九十]', '', t)
    if t.isdigit():
        return str(int(t))
    cn = {'一': '1', '二': '2', '三': '3', '四': '4', '五': '5',
          '六': '6', '七': '7', '八': '8', '九': '9', '十': '10'}
    return cn.get(t, t)


def api_search(name, max_results=6):
    """返回 (status, list)。status: ok / miss / err"""
    url = f'{BASE}/search/subject/{requests.utils.quote(name)}'
    try:
        r = S.get(url, params={'type': 2, 'responseGroup': 'large',
                               'max_results': max_results}, timeout=20)
    except Exception:
        STAT['err'] += 1
        return 'err', []
    if r.status_code == 200:
        try:
            d = r.json()
        except Exception:
            STAT['err'] += 1
            return 'err', []
        if not isinstance(d, dict):
            return 'miss', []
        lst = d.get('list') or []
        out = []
        for it in lst:
            if not isinstance(it, dict):
                continue
            out.append({
                'id': it.get('id'),
                'name': it.get('name') or '',
                'name_cn': it.get('name_cn') or '',
                'summary': (it.get('summary') or '').strip(),
                'score': (it.get('rating') or {}).get('score'),
                'total': (it.get('rating') or {}).get('total'),
                'date': it.get('air_date') or '',
                'cover': (it.get('images') or {}).get('large') or '',
                'url': it.get('url') or '',
                'eps': it.get('eps_count'),
            })
        return 'ok', out
    if r.status_code == 404:
        return 'miss', []
    STAT['err'] += 1
    return 'err', []


def pick(cands, name, year):
    """标题相似度 + 年份 + 季号一致性打分，阈值 0.80"""
    n0 = norm(name)
    s0 = season_key(name)
    best, bs = None, -9.0
    for c in cands:
        cn, en = norm(c['name_cn']), norm(c['name'])
        if not cn and not en:
            continue
        r1 = difflib.SequenceMatcher(None, n0, cn).ratio() if cn else 0.0
        r2 = difflib.SequenceMatcher(None, n0, en).ratio() if en else 0.0
        s = max(r1, r2)
        # 精确命中加成
        if n0 and n0 in (cn, en):
            s = min(1.0, s + 0.18)
        # 季号必须一致，否则重罚（避免「第三季」错配到第一季）
        cs = season_key(c['name_cn'] or c['name'])
        if s0 or cs:
            if s0 == cs:
                s += 0.08
            else:
                s -= 0.22
        # 年份
        try:
            cy = int(str(c.get('date') or '')[:4])
        except Exception:
            cy = None
        if cy and year:
            dy = abs(cy - int(year))
            if dy == 0:
                s += 0.15
            elif dy <= 1:
                s += 0.06
            elif dy > 3:
                s -= 0.30
        if s > bs:
            best, bs = c, s
    return (best, bs) if best and bs >= 0.80 else (None, bs)


def write(conn, tid, hit, conf):
    intro = hit['summary']
    cover = hit['cover']
    score = hit.get('score')
    try:
        if score is not None and float(score) <= 0:
            score = None
    except (TypeError, ValueError):
        score = None
    votes = hit.get('total') or None
    if votes in (0, '0', ''):
        votes = None
    url = hit.get('url') or f'https://bgm.tv/subject/{hit["id"]}'

    conn.execute("""UPDATE titles SET bangumi_id=?, bangumi_score=COALESCE(?,bangumi_score),
        bangumi_fetched='1',
        overview_zh=CASE WHEN overview_zh IS NULL OR overview_zh='' THEN NULLIF(?,'') ELSE overview_zh END,
        poster_path=CASE WHEN poster_path IS NULL OR poster_path='' THEN NULLIF(?,'') ELSE poster_path END,
        updated_at=datetime('now','localtime') WHERE id=?""",
                 (hit['id'], score, intro, cover, tid))
    if intro:
        STAT['intro'] += 1
    if cover:
        STAT['poster'] += 1
    if score:
        STAT['score'] += 1
        conn.execute("""INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,url,updated_at)
            VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))
            ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score, raw_score=excluded.raw_score,
            vote_count=excluded.vote_count, url=excluded.url, updated_at=excluded.updated_at""",
                     (tid, 'bangumi', float(score), float(score), 10.0, votes or 0, url))
    conn.execute("""INSERT INTO title_sources(title_id,source,source_id,url,match_type,confidence)
        VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                 (tid, 'bangumi', str(hit['id']), url, 'title_year', round(conf, 3)))


def build_sql(scope, resume_miss):
    flag = "bangumi_fetched IS NULL" if not resume_miss else "(bangumi_fetched IS NULL OR bangumi_fetched='-1')"
    base = f"""SELECT id,title,title_zh,year,category,media_type,is_anime,origin_country FROM titles
        WHERE {flag} AND (overview_zh IS NULL OR overview_zh='')
          AND ((title_zh IS NOT NULL AND title_zh<>'') OR (title IS NOT NULL AND title<>''))"""
    if scope == 'anime':
        # Bangumi 为日式/中式动画库，欧美动画几乎无条目，默认只跑中国动漫（与豆瓣本轮范围一致）
        base += " AND is_anime=1 AND origin_country IN ('CN','HK','TW','MO')"
    elif scope == 'all_anime':
        base += " AND is_anime=1"
    elif scope == 'cn':
        base += " AND origin_country IN ('CN','HK','TW','MO')"
    base += " ORDER BY popularity DESC"
    return base


def ensure_column(conn):
    cols = [r[1] for r in conn.execute('PRAGMA table_info(titles)').fetchall()]
    if 'bangumi_fetched' not in cols:
        conn.execute('ALTER TABLE titles ADD COLUMN bangumi_fetched TEXT')
        conn.commit()
        log('已新增列 titles.bangumi_fetched')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=100)
    ap.add_argument('--scope', default='anime', choices=['anime', 'cn', 'all'])
    ap.add_argument('--resume-miss', action='store_true')
    ap.add_argument('--interval', type=float, default=0.55, help='请求间隔基准秒数')
    ap.add_argument('--tag', default='', help='日志标签')
    a = ap.parse_args()

    global LOG_FILE
    LOG_FILE = rf'E:\ai_project\marvis_project\影视\logs\bangumi_expand_{a.scope}{a.tag}.log'
    log(f'=== Bangumi 扩量启动 scope={a.scope} limit={a.limit} interval={a.interval} ===')

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute('PRAGMA busy_timeout=60000')
    conn.execute('PRAGMA journal_mode=WAL')
    ensure_column(conn)

    sql = build_sql(a.scope, a.resume_miss)
    cur = conn.execute(sql)
    rows = cur.fetchall() if a.limit <= 0 else cur.fetchmany(a.limit)
    log(f'待处理 {len(rows)} 条')
    t0 = time.time()

    for i, (tid, title, title_zh, year, cat, mt, anime, oc) in enumerate(rows, 1):
        name = (title_zh or title or '').strip()
        if not name:
            conn.execute("UPDATE titles SET bangumi_fetched='-1' WHERE id=?", (tid,))
            continue
        st, cands = api_search(name)
        if st == 'err':
            log(f'{i}/{len(rows)} ERR-SKIP {name}')
            time.sleep(random.uniform(2, 4))
            continue
        hit, conf = (None, 0.0) if st == 'miss' else pick(cands, name, year)
        if not hit:
            conn.execute("UPDATE titles SET bangumi_fetched='-1' WHERE id=?", (tid,))
            STAT['miss'] += 1
            log(f'{i}/{len(rows)} MISS {name}({year}) cands={len(cands)} best={conf:.2f}')
        else:
            write(conn, tid, hit, conf)
            STAT['ok'] += 1
            log(f'{i}/{len(rows)} OK {name}({year}) -> {hit["name_cn"] or hit["name"]}({hit["date"][:4]}) '
                f'sc={conf:.2f} 简介={len(hit["summary"])}字 评={hit.get("score")}')
        time.sleep(max(0.15, a.interval * random.uniform(0.8, 1.25)))
        if i % 25 == 0:
            conn.commit()
            el = time.time() - t0
            log(f'-- {i}条 {el:.0f}s {el/i:.2f}s/条 剩余约{(len(rows)-i)*el/i/60:.0f}min | {STAT}')
        if i % 500 == 0:
            conn.commit()

    conn.commit()
    log(f'DONE {STAT} 总耗时{(time.time()-t0)/60:.1f}min')
    conn.close()


if __name__ == '__main__':
    main()
