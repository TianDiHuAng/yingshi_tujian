# -*- coding: utf-8 -*-
"""
翻译续跑守卫：反复调用 translate_overview.py 的逻辑，
若连续失败率过高（触发 Google 限流）则指数退避休眠后重试，
直到没有待翻译条目或达到最大轮次。

用法: python src/translate_guard.py [--max-rounds 20]
"""
import io, os, sys, time, sqlite3, argparse
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'media.db')
sys.path.insert(0, os.path.join(ROOT, 'src'))

import translate_overview as TO


def pending():
    c = sqlite3.connect(DB, timeout=120)
    c.execute('PRAGMA busy_timeout=120000')
    n = c.execute("""SELECT COUNT(*) FROM titles
        WHERE is_anime=1 AND is_stub=0
          AND COALESCE(NULLIF(overview_zh,''),'')=''
          AND COALESCE(NULLIF(overview,''),'')<>''""").fetchone()[0]
    c.close()
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--max-rounds', type=int, default=24)
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--batch', type=int, default=400)
    ap.add_argument('--base-sleep', type=int, default=420)
    a = ap.parse_args()

    sleep = a.base_sleep
    for rd in range(1, a.max_rounds + 1):
        left = pending()
        print(f"[round {rd}] 待翻译 {left}", flush=True)
        if left <= 0:
            print("[done] 无待翻译条目", flush=True)
            return
        t0 = time.time()
        try:
            TO.run_batch(limit=a.batch, workers=a.workers, scope='anime')   # 单批
        except SystemExit:
            pass
        except Exception as e:
            print(f"[warn] 批次异常 {type(e).__name__}: {str(e)[:120]}", flush=True)
        got = left - pending()
        print(f"[round {rd}] 本轮新增 {got} 条，耗时 {time.time()-t0:.0f}s", flush=True)
        if got >= a.batch * 0.5:
            sleep = a.base_sleep          # 顺利则保持基础间隔
            time.sleep(20)
        else:
            print(f"[backoff] 产出不足，休眠 {sleep}s 规避限流", flush=True)
            time.sleep(sleep)
            sleep = min(sleep * 2, 3600)
    print("[end] 达到最大轮次", flush=True)


if __name__ == '__main__':
    main()
