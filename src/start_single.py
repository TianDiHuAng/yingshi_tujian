# -*- coding: utf-8 -*-
"""方案B：保守单路冷却启动器
- 先静置 COOLDOWN 秒避开豆瓣限流窗口
- 然后以保守 GAP(s=3.5/d=5.0) 单路启动 douban_expand.py --scope cn
- 子进程 stdout/stderr 全部落盘（不吞日志），异常退出记录返回码并有限次重启
"""
import os
import subprocess
import sys
import time

ROOT = r'E:\ai_project\marvis_project\影视'
LOG_DIR = os.path.join(ROOT, 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
RUN_LOG = os.path.join(LOG_DIR, 'start_single.log')
CONSOLE_LOG = os.path.join(LOG_DIR, 'douban_expand_cn.console.log')
PY = r'D:\Anaconda\envs\any-auto-register\python.exe'

COOLDOWN = int(os.environ.get('COOLDOWN', '2700'))   # 45 分钟
MAX_RESTART = 3


def w(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    print(line, flush=True)
    with open(RUN_LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def main():
    w(f'=== 方案B 保守单路启动器启动，静置冷却 {COOLDOWN}s ===')
    w(f'目标: scope=cn, GAP=s3.5/d5.0, 参数已内置脚本')
    time.sleep(COOLDOWN)
    w('冷却结束，开始拉起扩量进程')

    env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
    cmd = [PY, '-u', os.path.join(ROOT, 'src', 'douban_expand.py'),
           '--scope', 'cn', '--limit', '0']

    for attempt in range(1, MAX_RESTART + 1):
        w(f'第 {attempt} 次启动: {" ".join(cmd)}')
        with open(CONSOLE_LOG, 'a', encoding='utf-8', errors='replace') as cf:
            cf.write(f'\n===== launch #{attempt} at {time.strftime("%Y-%m-%d %H:%M:%S")} =====\n')
            cf.flush()
            p = subprocess.Popen(cmd, cwd=ROOT, env=env,
                                 stdout=cf, stderr=subprocess.STDOUT)
            w(f'子进程 PID={p.pid}')
            rc = p.wait()
        w(f'子进程退出 rc={rc}')
        if rc == 0:
            w('正常完成，启动器结束')
            return
        # 异常退出：判断是否仍在限流，退避后重试
        w(f'异常退出，退避 600s 后重试')
        time.sleep(600)

    w('已达最大重启次数，启动器结束，请人工检查日志')
    sys.exit(1)


if __name__ == '__main__':
    main()
