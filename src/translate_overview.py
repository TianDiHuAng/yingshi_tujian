# -*- coding: utf-8 -*-
"""把非中文简介机翻为中文，补 overview_zh 缺口。来源标记写入 overview_zh_src。
用法:
  python translate_overview.py --limit 100      # 灰度
  python translate_overview.py                  # 全量动漫
"""
import os, sys, sqlite3, time, argparse, threading, io, json, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from config import DB_PATH

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36'}
ENDPOINT = 'https://translate.googleapis.com/translate_a/single'
CJK = re.compile(r'[\u4e00-\u9fff]')
STAT = {'ok': 0, 'fail': 0, 'skip': 0}

_sess = threading.local()
# translate.googleapis.com 国内直连会 16s 超时，必须走本地代理；可用环境变量覆盖或置空关闭
PROXY = os.environ.get('MARVIS_MT_PROXY', 'socks5h://127.0.0.1:10808')
def sess():
    s = getattr(_sess, 'v', None)
    if s is None:
        s = requests.Session(); s.headers.update(UA); s.timeout = (8, 25)
        if PROXY.strip():
            s.proxies = {'http': PROXY.strip(), 'https': PROXY.strip()}
        _sess.v = s
    return s


TAG = re.compile(r'<[^>]{1,80}>')


def clean(text):
    """清洗 HTML 标签与多余空白，避免简介带 <p> 等标记"""
    if not text:
        return ''
    t = TAG.sub(' ', text)
    t = (t.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&quot;', '"')
          .replace('&#39;', "'").replace('&lt;', '<').replace('&gt;', '>'))
    return re.sub(r'\s{2,}', ' ', t).strip()


def translate(text):
    text = clean(text)
    if not text:
        return ''
    if len(text) > 4500:
        text = text[:4500]
    for attempt in range(3):
        try:
            r = sess().get(ENDPOINT, params={'client': 'gtx', 'sl': 'auto', 'tl': 'zh-CN',
                                             'dt': 't', 'q': text})
            if r.status_code == 200:
                d = r.json()
                return ''.join(x[0] for x in d[0] if x and x[0]).strip()
            if r.status_code in (429, 503):
                time.sleep(2 + attempt * 3); continue
            return ''
        except Exception:
            time.sleep(1.5 + attempt * 2)
    return ''


def run_batch(limit=0, workers=8, scope='anime'):
    """执行一批翻译，返回统计字典（供 translate_guard 复用）"""
    global STAT
    STAT = {'ok': 0, 'fail': 0, 'skip': 0}
    args = argparse.Namespace(limit=limit, workers=workers, scope=scope)

    conn = sqlite3.connect(DB_PATH, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=NORMAL")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(titles)")]
    if 'overview_zh_src' not in cols:
        conn.execute("ALTER TABLE titles ADD COLUMN overview_zh_src TEXT")
        print("加列 overview_zh_src", flush=True)

    cond = ["COALESCE(NULLIF(overview_zh,''),'')=''",
            "COALESCE(NULLIF(overview,''),'')<>''",
            "COALESCE(overview_zh_src,'')=''"]
    if args.scope == 'anime':
        cond += ["is_anime=1", "is_stub=0"]
    sql = f"SELECT id, overview FROM titles WHERE {' AND '.join(cond)} ORDER BY popularity DESC"
    if args.limit:
        sql += f" LIMIT {args.limit}"
    rows = conn.execute(sql).fetchall()
    total = len(rows)
    print(f"[target] rows={total} workers={args.workers}", flush=True)

    buf, t0, done = [], time.time(), 0
    lock = threading.Lock()

    def flush():
        nonlocal buf
        if not buf:
            return
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("""UPDATE titles SET overview_zh = ?, overview_zh_src = 'mt:google',
                            updated_at = datetime('now','localtime') WHERE id = ?""", buf)
        conn.execute("COMMIT")
        buf = []

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(translate, r[1]): r[0] for r in rows}
        for fut in as_completed(futs):
            tid = futs[fut]; done += 1
            zh = fut.result()
            if zh and len(CJK.findall(zh)) >= 6:
                with lock:
                    buf.append((zh, tid)); STAT['ok'] += 1
            elif zh:
                with lock: STAT['skip'] += 1
            else:
                with lock: STAT['fail'] += 1
            if done % 200 == 0:
                flush()
                el = time.time() - t0; rate = done / el if el else 0
                print(f"  {done}/{total} {rate:.1f}/s eta {(total-done)/rate/60 if rate else 0:.1f}min "
                      f"ok={STAT['ok']} skip={STAT['skip']} fail={STAT['fail']}", flush=True)
    flush()
    conn.close()
    print("[done]", json.dumps(STAT, ensure_ascii=False), f"{time.time()-t0:.0f}s", flush=True)
    return STAT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--scope', default='anime', choices=['anime', 'all'])
    args = ap.parse_args()
    run_batch(args.limit, args.workers, args.scope)


if __name__ == '__main__':
    main()
