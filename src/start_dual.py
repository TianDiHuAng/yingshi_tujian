# -*- coding: utf-8 -*-
"""豆瓣限流冷却后自动拉起双通道扩量：直连 + 本地代理（独立出口 IP）"""
import subprocess, time, sys, os, datetime

ROOT = r'E:\ai_project\marvis_project\影视'
PY = r'D:\Anaconda\envs\any-auto-register\python.exe'
LOG = os.path.join(ROOT, 'logs', 'launcher.log')


def log(msg):
    line = f'[{datetime.datetime.now():%H:%M:%S}] {msg}'
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


COOLDOWN = int(sys.argv[1]) if len(sys.argv) > 1 else 1800
log(f'等待 {COOLDOWN}s 让豆瓣限流窗口自然解除')
time.sleep(COOLDOWN)

env = dict(os.environ, PYTHONUNBUFFERED='1')
common = [PY, '-u', 'src/douban_expand.py', '--scope', 'cn', '--limit', '0', '--shards', '2']
procs = []

p1 = subprocess.Popen(common + ['--shard', '0'], cwd=ROOT, env=env,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
log(f'直连通道启动 PID={p1.pid} (shard 0/2)')
procs.append(p1)
time.sleep(3)

p2 = subprocess.Popen(common + ['--shard', '1', '--proxy', 'http://127.0.0.1:10808'],
                      cwd=ROOT, env=env,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
log(f'代理通道启动 PID={p2.pid} (shard 1/2, 出口 202.55.67.194)')
procs.append(p2)

# 守护 6 小时，任一路退出则记录
deadline = time.time() + 6 * 3600
while time.time() < deadline:
    time.sleep(120)
    alive = [p for p in procs if p.poll() is None]
    if not alive:
        log('两路均已退出，结束守护')
        break
log('守护结束')
