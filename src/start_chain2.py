# -*- coding: utf-8 -*-
"""方案B 链式启动器：先跑完 cn 残余，再跑 anime 层
- 每个 scope 以保守 GAP(s=3.5/d=5.0) 单路运行
- 子进程 stdout/stderr 全部落盘，异常退出记录返回码并有限次重启
- 全部 scope 完成后退出
用法: python start_chain2.py [--cooldown N]
"""
import os
import subprocess
import sys
import time

ROOT = r'E:\ai_project\marvis_project\影视'
LOG_DIR = os.path.join(ROOT, 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
RUN_LOG = os.path.join(LOG_DIR, 'start_chain2.log')
PY = r'D:\Anaconda\envs\any-auto-register\python.exe'

COOLDOWN = int(os.environ.get('COOLDOWN', '0'))
MAX_RESTART = 3
SCOPES = ['anime']

if len(sys.argv) > 2 and sys.argv[1] == '--cooldown':
    COOLDOWN = int(sys.argv[2])


def w(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    print(line, flush=True)
    with open(RUN_LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def run_scope(scope):
    console_log = os.path.join(LOG_DIR, f'douban_expand_{scope}.console.log')
    env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
    cmd = [PY, '-u', os.path.join(ROOT, 'src', 'douban_expand.py'),
           '--scope', scope, '--limit', '0']

    for attempt in range(1, MAX_RESTART + 1):
        w(f'[{scope}] 第 {attempt} 次启动: {" ".join(cmd)}')
        with open(console_log, 'a', encoding='utf-8', errors='replace') as cf:
            cf.write(f'\n===== launch #{attempt} at {time.strftime("%Y-%m-%d %H:%M:%S")} =====\n')
            cf.flush()
            p = subprocess.Popen(cmd, cwd=ROOT, env=env,
                                 stdout=cf, stderr=subprocess.STDOUT)
            w(f'[{scope}] 子进程 PID={p.pid}')
            rc = p.wait()
        w(f'[{scope}] 子进程退出 rc={rc}')
        if rc == 0:
            w(f'[{scope}] 正常完成')
            return True
        w(f'[{scope}] 异常退出，退避 600s 后重试')
        time.sleep(600)
    w(f'[{scope}] 已达最大重启次数，跳过')
    return False


def main():
    w(f'=== 链式启动器启动 cooldown={COOLDOWN}s scopes={SCOPES} ===')
    if COOLDOWN > 0:
        w(f'静置冷却 {COOLDOWN}s')
        time.sleep(COOLDOWN)
    for scope in SCOPES:
        ok = run_scope(scope)
        if not ok:
            w(f'{scope} 未能正常完成，终止链式流程')
            sys.exit(1)
    w('=== 全部 scope 完成，链式启动器结束 ===')


if __name__ == '__main__':
    main()
