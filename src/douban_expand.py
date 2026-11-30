"""豆瓣定向扩量：为缺中文简介的中国影视/动漫条目反查豆瓣并回填简介、评分、IMDb、海报。

链路：标题搜索(rexxar) -> 标题+年份评分选优 -> 详情接口 -> 写 titles / title_ratings / title_sources
断点：titles.douban_fetched ('1'=成功, '-1'=未匹配, NULL=待做)；风控与网络异常不写标记，留待续跑。
限速：搜索 0.8~1.4s，详情 2.0~3.0s（避开豆瓣风控阈值），单线程单写连接。
用法：python douban_expand.py --scope cn --limit 500 [--resume-miss]
"""
import argparse, json, random, re, sqlite3, sys, time
from datetime import datetime

import requests

DB = r'E:\ai_project\marvis_project\影视\data\media.db'
BASE = 'https://m.douban.com/rexxar/api/v2'
UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1')

S = requests.Session()
S.headers.update({'User-Agent': UA, 'Accept': 'application/json',
                  'Referer': 'https://m.douban.com/', 'Accept-Language': 'zh-CN,zh;q=0.9'})

STAT = {'ok': 0, 'miss': 0, 'risk': 0, 'err': 0, 'ch': 0, 'intro': 0, 'imdb': 0, 'poster': 0}


LOG_FILE = None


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
    return re.sub(r'\s+', '', (s or '')).lower()


def api(path, params=None, retry=2):
    """返回 (status, data)。status: ok / risk / miss。限流状态立即上抛，交由主循环自适应退避"""
    for i in range(retry):
        try:
            r = S.get(BASE + path, params=params, timeout=15)
            if r.status_code == 200:
                try:
                    return 'ok', r.json()
                except Exception:
                    STAT['err'] += 1
                    return 'err', None
            if r.status_code == 404:
                return 'miss', None
            if r.status_code in (403, 418, 429):
                STAT['risk'] += 1
                return 'risk', None
            STAT['err'] += 1
            time.sleep(1.5 + i * 2)
        except Exception:
            STAT['err'] += 1
            time.sleep(1.5 + i * 2)
    return 'err', None


def search(name):
    # 注意：type=tv 会被服务端返回 500，不传 type 可同时命中电影与剧集
    st, d = api('/search/subjects', {'q': name, 'count': 8, 'start': 0})
    if st != 'ok' or not d:
        return st, []
    items = ((d.get('subjects') or {}).get('items')) or []
    out = []
    for it in items:
        t = it.get('target') or {}
        if t.get('id') and t.get('title'):
            out.append({'id': t['id'], 'title': t['title'], 'year': t.get('year'),
                        'rating': (t.get('rating') or {}).get('value'),
                        'cover': t.get('cover_url'), 'url': t.get('uri'),
                        'subtitle': t.get('card_subtitle')})
    return 'ok', out


def pick(cands, name, year):
    n0 = norm(name)
    best, bs = None, -9
    for c in cands:
        n = norm(c['title'])
        if not n:
            continue
        s = 0.5
        if n == n0:
            s += 0.3
        elif n0 in n or n in n0:
            s += 0.15
        try:
            cy = int(str(c.get('year') or '')[:4])
        except Exception:
            cy = None
        if cy and year:
            dy = abs(cy - int(year))
            if dy == 0:
                s += 0.2
            elif dy <= 1:
                s += 0.1
            elif dy > 3:
                s -= 0.35
        if s > bs:
            best, bs = c, s
    return (best, bs) if best and bs >= 0.72 else (None, bs)


def detail(did):
    # /movie 与 /tv 对同一 subject 返回等价详情，统一走 /movie
    return api(f'/movie/{did}')[0:2]


def write(conn, tid, kind, hit, d):
    intro = (d.get('intro') or '').strip()
    cover = d.get('cover_url') or d.get('pic') or ''
    imdb = ''
    v = d.get('vendor')
    if isinstance(v, list):
        for it in v:
            u = (it or {}).get('url') or ''
            m = re.search(r'(tt\d{7,9})', u)
            if m:
                imdb = m.group(1)
                break
    if not imdb:
        m = re.search(r'(tt\d{7,9})', json.dumps(d, ensure_ascii=False)[:4000])
        if m:
            imdb = m.group(1)
    rating = d.get('rating') or {}
    score = rating.get('value') if isinstance(rating, dict) else None
    votes = d.get('votes') or (rating.get('count') if isinstance(rating, dict) else None)
    # 豆瓣无评分时接口返回 0，需视为缺失，避免污染评分字段
    try:
        if score is not None and float(score) <= 0:
            score = None
    except (TypeError, ValueError):
        score = None
    if votes in (0, '0', ''):
        votes = None
    url = d.get('url') or (f'https://movie.douban.com/subject/{hit["id"]}/')

    conn.execute("""UPDATE titles SET douban_id=?, douban_score=COALESCE(?,douban_score),
        douban_votes=COALESCE(?,douban_votes), douban_url=?, douban_fetched='1',
        overview_zh=CASE WHEN overview_zh IS NULL OR overview_zh='' THEN NULLIF(?,'') ELSE overview_zh END,
        poster_path=CASE WHEN poster_path IS NULL OR poster_path='' THEN NULLIF(?,'') ELSE poster_path END,
        imdb_id=CASE WHEN imdb_id IS NULL OR imdb_id='' THEN NULLIF(?,'') ELSE imdb_id END,
        updated_at=datetime('now','localtime') WHERE id=?""",
                 (hit['id'], score, votes, url, intro, cover, imdb, tid))
    if intro:
        STAT['intro'] += 1
    if imdb:
        STAT['imdb'] += 1
    if cover:
        STAT['poster'] += 1
    if score:
        conn.execute("""INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,url,updated_at)
            VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))
            ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score,raw_score=excluded.raw_score,
            vote_count=excluded.vote_count,url=excluded.url,updated_at=excluded.updated_at""",
                     (tid, 'douban', float(score), float(score), 10.0, votes or 0, url))
    conn.execute("""INSERT INTO title_sources(title_id,source,source_id,url,match_type,confidence)
        VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                 (tid, 'douban', str(hit['id']), url, 'title_year', 0.85))
    genres = d.get('genres') or d.get('genre') or []
    if isinstance(genres, str):
        genres = [x for x in re.split(r'[/,、]', genres) if x]
    for g in genres[:8]:
        conn.execute("""INSERT INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,0)
            ON CONFLICT DO NOTHING""", (tid, str(g).strip(), 'douban'))


def build_sql(scope, resume_miss):
    flag = "douban_fetched IS NULL" if not resume_miss else "(douban_fetched IS NULL OR douban_fetched='-1')"
    base = f"""SELECT id,title,title_zh,year,category,media_type,is_anime,origin_country FROM titles
        WHERE {flag} AND title_zh IS NOT NULL AND title_zh<>'' AND year BETWEEN 1900 AND 2026"""
    if scope == 'cn':
        base += " AND origin_country IN ('CN','HK','TW','MO')"
    elif scope == 'anime':
        base += " AND is_anime=1"
    base += " AND (overview_zh IS NULL OR overview_zh='') ORDER BY popularity DESC"
    return base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=100)
    ap.add_argument('--scope', default='cn', choices=['cn', 'anime', 'all'])
    ap.add_argument('--resume-miss', action='store_true')
    ap.add_argument('--proxy', default='', help='形如 http://127.0.0.1:10808，走独立出口 IP')
    ap.add_argument('--direct', action='store_true', help='绕过系统代理直连（使用本机教育网出口，延迟低、风控更宽松）')
    ap.add_argument('--tag', default='', help='日志文件名附加标签，便于灰度对照')
    ap.add_argument('--shard', type=int, default=0, help='分片序号 0-based')
    ap.add_argument('--shards', type=int, default=1, help='分片总数')
    a = ap.parse_args()

    global LOG_FILE
    suffix = f'_s{a.shard}' if a.shards > 1 else ''
    LOG_FILE = rf'E:\ai_project\marvis_project\影视\logs\douban_expand_{a.scope}{suffix}{a.tag}.log'

    if a.direct:
        S.trust_env = False
        S.proxies.clear()
        chan = '直连(绕过系统代理)'
    elif a.proxy:
        S.proxies.update({'http': a.proxy, 'https': a.proxy})
        chan = '代理 ' + a.proxy
    else:
        chan = '系统代理(默认)'
    log(f'通道: {chan} | 分片 {a.shard + 1}/{a.shards}')

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute('PRAGMA busy_timeout=60000')
    conn.execute('PRAGMA journal_mode=WAL')
    sql = build_sql(a.scope, a.resume_miss)
    cur = conn.execute(sql)
    rows = cur.fetchall() if a.limit <= 0 else cur.fetchmany(a.limit)
    if a.shards > 1:
        rows = [r for r in rows if int(r[0]) % a.shards == a.shard]
    log(f'scope={a.scope} limit={a.limit} 待处理 {len(rows)} 条')
    t0 = time.time()

    # 保守单路节流：实测豆瓣单 IP 阈值约 25~30 请求/分钟，双通道已验证会叠加触发风控
    # 本档位 s=3.5/d=5.0 对应约 9~11 请求/分钟，安全带内运行；加速极缓慢、下限锁死
    GAP = {'s': 3.5, 'd': 5.0}
    GAP_MIN = {'s': 3.0, 'd': 4.2}
    GAP_MAX = {'s': 6.0, 'd': 9.0}
    ok_streak = 0

    def pace(kind):
        time.sleep(max(0.05, GAP[kind] * random.uniform(0.85, 1.15)))

    def on_ok():
        nonlocal ok_streak
        ok_streak += 1
        if ok_streak >= 30:
            ok_streak = 0
            for k in GAP:
                GAP[k] = max(GAP_MIN[k], GAP[k] * 0.93)

    def on_risk():
        nonlocal ok_streak
        ok_streak = max(0, ok_streak - 10)
        for k in GAP:
            GAP[k] = min(GAP_MAX[k], GAP[k] * 1.4)

    log(f'初始节流参数 {GAP}')
    risk_streak = 0
    for i, (tid, title, title_zh, year, cat, mt, anime, oc) in enumerate(rows, 1):
        name = (title_zh or title or '').strip()
        if not name:
            continue
        st, cands = search(name)
        hit, sc = pick(cands, name, year)
        if st == 'err':
            # 服务端 5xx / 网络异常 / 坏响应：非风控，短退避后跳过，不写标记
            log(f'{i}/{len(rows)} ERR-SKIP {name}({year})')
            time.sleep(random.uniform(2, 4))
            continue
        if st != 'ok':
            # 请求受限/异常：不写标记，留待续跑
            risk_streak += 1
            on_risk()
            log(f'{i}/{len(rows)} RISK-SKIP {name}({year}) streak={risk_streak}')
            if risk_streak >= 4:
                cool = 360 if risk_streak >= 6 else 180
                log(f'连续受限 {risk_streak} 次，冷却 {cool}s')
                time.sleep(cool)
                risk_streak = 0
            time.sleep(random.uniform(3, 5))
            continue
        risk_streak = 0
        if not hit:
            conn.execute("UPDATE titles SET douban_fetched='-1' WHERE id=?", (tid,))
            STAT['miss'] += 1
            log(f'{i}/{len(rows)} MISS {name}({year}) cands={len(cands)}')
            on_ok()
            pace('s')
        else:
            pace('d')
            dst, d = detail(hit['id'])
            if dst == 'ok' and d:
                write(conn, tid, 'movie', hit, d)
                STAT['ok'] += 1
                on_ok()
                pace('d')
                log(f'{i}/{len(rows)} OK {name}({year}) -> {hit["title"]}({hit.get("year")}) sc={sc:.2f} intro={len((d.get("intro") or ""))}')
            elif dst == 'miss':
                conn.execute("UPDATE titles SET douban_fetched='-1' WHERE id=?", (tid,))
                STAT['miss'] += 1
            elif dst == 'err':
                log(f'{i}/{len(rows)} ERR-SKIP {name} 详情异常不标记')
                time.sleep(random.uniform(2, 4))
            else:
                risk_streak += 1
                on_risk()
                log(f'{i}/{len(rows)} RISK-SKIP {name} 不标记 streak={risk_streak}')
                if risk_streak >= 4:
                    cool = 360 if risk_streak >= 6 else 180
                    log(f'连续受限 {risk_streak} 次，冷却 {cool}s')
                    time.sleep(cool)
                    risk_streak = 0
                time.sleep(random.uniform(3, 5))
        if i % 30 == 0:
            conn.commit()
            el = time.time() - t0
            log(f'-- {i}条 {el:.0f}s {(el/i):.1f}s/条 剩余约{(len(rows)-i)*el/i/60:.0f}min | gap={GAP} {STAT}')
        if i % 300 == 0:
            log('批量休息 20s')
            conn.commit()
            time.sleep(20)

    conn.commit()
    log(f'DONE {STAT} 总耗时{(time.time()-t0)/60:.1f}min')
    conn.close()


if __name__ == '__main__':
    main()
