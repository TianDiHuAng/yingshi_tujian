# -*- coding: utf-8 -*-
"""
TMDB 全库回查链式守护：
  1) 若已有 backfill_tmdb_zh 进程在跑，先等它结束；
  2) 依次跑 movie -> tv -> all 剩余缺口，每轮结束检测是否还有待补条目；
  3) 直到 NEED 目标集为空或达到最大轮次。
用法: python src/chain_backfill.py
"""
import io, os, sys, time, subprocess, sqlite3
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'media.db')
PY = sys.executable
SCRIPT = os.path.join(ROOT, 'src', 'backfill_tmdb_zh.py')


def running():
    """返回仍在运行的回查子进程数量"""
    try:
        out = subprocess.run(['wmic', 'process', 'where', "name='python.exe'", 'get', 'CommandLine'],
                             capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return 0
    return sum(1 for ln in out.splitlines() if 'backfill_tmdb_zh' in ln)


def pending(scope):
    c = sqlite3.connect(DB, timeout=120)
    c.execute('PRAGMA busy_timeout=120000')
    ZH = "COALESCE(NULLIF(title_zh_s,''),NULLIF(title_zh,''))"
    need = (f"(COALESCE(poster_path,'')='' OR {ZH} IS NULL)")
    where = ["COALESCE(NULLIF(tmdb_id,''),'')<>''", need]
    if scope == 'anime':
        where += ["is_anime=1", "is_stub=0"]
    elif scope in ('movie', 'tv'):
        where += ["is_anime=0", f"media_type='{scope}'"]
    else:
        where += ["is_stub=0"]
    n = c.execute("SELECT COUNT(*) FROM titles WHERE " + " AND ".join(where)).fetchone()[0]
    c.close()
    return n


def main():
    for rd in range(1, 30):
        while running() > 0:
            print(f"[wait] 已有回查进程运行中，60s 后复查 (round {rd})", flush=True)
            time.sleep(60)
        for scope in ('movie', 'tv', 'all'):
            left = pending(scope)
            print(f"[round {rd}] scope={scope} 待补 {left}", flush=True)
            if left <= 0:
                continue
            log = open(os.path.join(ROOT, 'logs', f'chain_{scope}.out.log'), 'a', encoding='utf-8')
            print(f"[launch] scope={scope}", flush=True)
            p = subprocess.Popen([PY, SCRIPT, '--scope', scope, '--workers', '12'],
                                 cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            p.wait()
            log.close()
            print(f"[done] scope={scope} 退出码 {p.returncode}", flush=True)
        if all(pending(s) <= 0 for s in ('movie', 'tv', 'all')):
            print("[all done] 全库无待补条目", flush=True)
            return
    print("[end] 达到最大轮次", flush=True)


if __name__ == '__main__':
    main()
