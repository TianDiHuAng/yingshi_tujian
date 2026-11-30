# -*- coding: utf-8 -*-
"""本地 LLM 简介翻译：调用 Ollama /api/chat 批量把外文简介译为简体中文
用法: python translate_local.py [--limit 0] [--workers 6] [--model qwen2.5:7b-instruct-q4_K_M]
"""
import os, sys, time, json, sqlite3, threading, argparse, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stdout.reconfigure(line_buffering=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from config import DB_PATH

# 内置实现（避免 import translate_overview 时它重复包装 stdout 导致句柄被关闭）
CJK = re.compile(r'[\u4e00-\u9fff]')
_TAG = re.compile(r'<[^>]{1,80}>')

def clean(text):
    """清洗 HTML 标签与多余空白"""
    if not text:
        return ''
    t = _TAG.sub(' ', text)
    t = (t.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&quot;', '"')
          .replace('&#39;', "'").replace('&lt;', '<').replace('&gt;', '>'))
    return re.sub(r'\s{2,}', ' ', t).strip()

LLAMA = os.environ.get('LLAMA_URL', 'http://127.0.0.1:8081')

SYS_PROMPT = ("你是专业的影视简介翻译。把用户给出的外文影视简介翻译成简体中文。"
              "要求：忠实原意、语句通顺、保留专有名词原名（人名可用通用译名）；"
              "只输出译文本身，不要加引号、解释、原文或任何前缀。")

_sess = threading.local()
def sess():
    s = getattr(_sess, 'v', None)
    if s is None:
        s = requests.Session()
        s.timeout = (10, 180)
        _sess.v = s
    return s

def translate(text, model, retries=2):
    text = clean(text)
    if not text: return ''
    if len(text) > 2200: text = text[:2200]
    for attempt in range(retries + 1):
        try:
            r = sess().post(f"{LLAMA}/v1/chat/completions", json={
                "temperature": 0.2, "max_tokens": 700, "top_p": 0.9, "stream": False,
                "messages": [{"role": "system", "content": SYS_PROMPT},
                             {"role": "user", "content": text}]
            })
            if r.status_code != 200:
                time.sleep(3 + attempt * 4); continue
            ch = r.json().get("choices") or [{}]
            out = ((ch[0].get("message") or {}).get("content") or "").strip()
            out = re.sub(r'^(译文|翻译)[:：]\s*', '', out).strip().strip('"').strip('“”')
            if out: return out
        except Exception:
            time.sleep(3 + attempt * 4)
    return ''

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--model', default='qwen2.5:7b-instruct-q4_K_M')
    ap.add_argument('--sleep', type=float, default=0)
    a = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA busy_timeout=3600000")
    conn.execute("PRAGMA synchronous=NORMAL")
    sql = """SELECT id, overview FROM titles
             WHERE COALESCE(NULLIF(overview_zh,''),'')=''
               AND COALESCE(NULLIF(overview,''),'')<>''
               AND COALESCE(overview_zh_src,'')=''
             ORDER BY popularity DESC"""
    if a.limit: sql += f" LIMIT {a.limit}"
    rows = conn.execute(sql).fetchall()
    total = len(rows)
    print(f"[start] 待翻译={total} model={a.model} workers={a.workers}", flush=True)
    if not total: return

    buf, lock = [], threading.Lock()
    st = {'ok': 0, 'fail': 0, 'skip': 0, 'chars': 0}
    done = 0; t0 = time.time()

    def flush():
        nonlocal buf
        if not buf: return
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("""UPDATE titles SET overview_zh=?, overview_zh_src=?,
                            updated_at=datetime('now','localtime') WHERE id=?""",
                         [(z, f'mt:{a.model}', i) for z, i in buf])
        conn.execute("COMMIT")
        buf = []

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(translate, r[1], a.model): r[0] for r in rows}
        for fut in as_completed(futs):
            tid = futs[fut]; done += 1
            try: zh = fut.result()
            except Exception: zh = ''
            if zh and len(CJK.findall(zh)) >= 6:
                with lock:
                    buf.append((zh, tid)); st['ok'] += 1; st['chars'] += len(zh)
                    if len(buf) >= 100: flush()
            elif zh:
                with lock: st['skip'] += 1
            else:
                with lock: st['fail'] += 1
            if done % 100 == 0:
                with lock: flush()
                el = time.time() - t0; rate = done / el if el else 0
                eta = (total - done) / rate / 3600 if rate else 0
                print(f"  {done}/{total} {rate:.2f}/s eta {eta:.1f}h ok={st['ok']} "
                      f"skip={st['skip']} fail={st['fail']} 字数={st['chars']:,}", flush=True)
    with lock: flush()
    conn.close()
    print("[done]", json.dumps(st, ensure_ascii=False), f"{time.time()-t0:.0f}s", flush=True)

if __name__ == '__main__':
    main()
