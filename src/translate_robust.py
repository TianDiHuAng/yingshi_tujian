# -*- coding: utf-8 -*-
"""稳健版简介翻译驱动：全局令牌桶限速 + 指数退避 + 断点续跑
用法: python translate_robust.py [--rps 5] [--workers 4] [--limit 0]
"""
import os, sys, time, json, sqlite3, threading, argparse, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from config import DB_PATH

# 内置实现（避免 import translate_overview 时它重复包装 stdout 导致句柄被关闭）
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36'}
CJK = re.compile(r'[\u4e00-\u9fff]')
_TAG = re.compile(r'<[^>]{1,80}>')

def clean(text):
    if not text:
        return ''
    t = _TAG.sub(' ', text)
    t = (t.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&quot;', '"')
          .replace('&#39;', "'").replace('&lt;', '<').replace('&gt;', '>'))
    return re.sub(r'\s{2,}', ' ', t).strip()

PROXY = os.environ.get('MARVIS_MT_PROXY', 'socks5h://127.0.0.1:10808')
ENDPOINT = 'https://translate.googleapis.com/translate_a/single'

class RateLimiter:
    """全局令牌桶：控制每秒请求数，避免触发 Google 限流"""
    def __init__(self, rps):
        self.interval = 1.0 / max(rps, 0.1)
        self.lock = threading.Lock()
        self.next_t = time.time()
    def acquire(self):
        with self.lock:
            now = time.time()
            if self.next_t < now:
                self.next_t = now
            self.next_t += self.interval
            wait = self.next_t - now
        if wait > 0:
            time.sleep(wait)

_rl = None
_sess = threading.local()
def sess():
    s = getattr(_sess, 'v', None)
    if s is None:
        s = requests.Session(); s.headers.update(UA); s.timeout = (8, 30)
        if PROXY.strip():
            s.proxies = {'http': PROXY.strip(), 'https': PROXY.strip()}
        _sess.v = s
    return s

def translate(text, max_attempt=4):
    text = clean(text)
    if not text: return ''
    if len(text) > 4500: text = text[:4500]
    for attempt in range(max_attempt):
        _rl.acquire()
        try:
            r = sess().get(ENDPOINT, params={'client': 'dict-chrome-ex', 'sl': 'auto', 'tl': 'zh-CN',
                                             'dt': 't', 'q': text})
            if r.status_code == 200:
                d = r.json()
                out = ''.join(x[0] for x in d[0] if x and x[0]).strip()
                if out: return out
                return ''
            if r.status_code in (429, 503, 502, 500):
                time.sleep(8 * (attempt + 1))   # 指数退避：8/16/24/32s
                continue
            time.sleep(3)
        except Exception:
            time.sleep(5 + attempt * 5)
    return ''

def main():
    global _rl
    ap = argparse.ArgumentParser()
    ap.add_argument('--rps', type=float, default=5.0)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--order', choices=['asc', 'desc'], default='desc')
    a = ap.parse_args()
    _rl = RateLimiter(a.rps)

    conn = sqlite3.connect(DB_PATH, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=NORMAL")
    sql = f"""SELECT id, overview FROM titles
             WHERE COALESCE(NULLIF(overview_zh,''),'')=''
               AND COALESCE(NULLIF(overview,''),'')<>''
               AND COALESCE(overview_zh_src,'')=''
               AND LENGTH(overview) >= 40
             ORDER BY popularity {a.order}"""
    if a.limit: sql += f" LIMIT {a.limit}"
    rows = conn.execute(sql).fetchall()
    total = len(rows)
    print(f"[start] 待翻译={total} rps={a.rps} workers={a.workers}", flush=True)
    if not total: return

    buf, lock = [], threading.Lock()
    st = {'ok': 0, 'fail': 0, 'skip': 0}
    done = 0
    t0 = time.time()

    def flush():
        nonlocal buf
        if not buf: return
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("""UPDATE titles SET overview_zh=?, overview_zh_src='mt:google',
                            updated_at=datetime('now','localtime') WHERE id=?""", buf)
        conn.execute("COMMIT")
        buf = []

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(translate, r[1]): r[0] for r in rows}
        for fut in as_completed(futs):
            tid = futs[fut]; done += 1
            try: zh = fut.result()
            except Exception: zh = ''
            if zh and len(CJK.findall(zh)) >= 6:
                with lock:
                    buf.append((zh, tid)); st['ok'] += 1
                    if len(buf) >= 200: flush()
            elif zh:
                with lock: st['skip'] += 1
            else:
                with lock: st['fail'] += 1
            if done % 200 == 0:
                with lock: flush()
                el = time.time() - t0; rate = done / el if el else 0
                eta = (total - done) / rate / 60 if rate else 0
                print(f"  {done}/{total} {rate:.1f}/s eta {eta:.0f}min ok={st['ok']} "
                      f"skip={st['skip']} fail={st['fail']}", flush=True)
    with lock: flush()
    conn.close()
    print("[done]", json.dumps(st, ensure_ascii=False), f"{time.time()-t0:.0f}s", flush=True)

if __name__ == '__main__':
    main()
