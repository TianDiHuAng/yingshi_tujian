# -*- coding: utf-8 -*-
"""链式调度：p3 完成后 -> 豆瓣中文扩量(cn) -> 豆瓣动漫扩量(anime) -> TMDB p4

替代 watch_p3_to_p4.py：让豆瓣中文简介扩量优先于 p4，避免两进程争抢写库锁与豆瓣配额。
p4 阶段沿用原 detached 启动方式；各阶段日志写入 logs/。
"""
import subprocess, time, os

BASE = r'E:\ai_project\marvis_project\影视'
LOGS = os.path.join(BASE, 'logs')
SRC = os.path.join(BASE, 'src')
PY = r'D:\Anaconda\envs\any-auto-register\python.exe'
LOG_P3 = os.path.join(LOGS, 'enrich_p3.out.log')
LOG_P4 = os.path.join(LOGS, 'enrich_p4.out.log')
LOG_CHAIN = os.path.join(LOGS, 'chain_schedule.log')
DETACHED = 0x00000008 | 0x00000200


def say(msg):
    line = '[%s] %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    with open(LOG_CHAIN, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def tail(path, n=3000):
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode('utf-8', 'ignore')
    except Exception:
        return ''


def run_stage(name, cmd, logfile):
    say('%s 启动: %s' % (name, ' '.join(cmd)))
    with open(logfile, 'a', encoding='utf-8') as out:
        rc = subprocess.call(cmd, cwd=SRC, stdout=out, stderr=subprocess.STDOUT)
    say('%s 结束 rc=%s' % (name, rc))
    return rc


os.makedirs(LOGS, exist_ok=True)
say('chain watcher started, waiting for p3 ALL DONE')
while True:
    time.sleep(60)
    if 'ALL DONE' in tail(LOG_P3):
        break
say('p3 完成，进入豆瓣中文扩量阶段')

run_stage('douban-expand-cn', [PY, 'douban_expand.py', '--scope', 'cn', '--limit', '0'],
          os.path.join(LOGS, 'douban_expand_cn.log'))
run_stage('douban-expand-anime', [PY, 'douban_expand.py', '--scope', 'anime', '--limit', '0'],
          os.path.join(LOGS, 'douban_expand_anime.log'))

say('豆瓣扩量完成，启动 TMDB p4')
out = open(LOG_P4, 'w', encoding='utf-8')
p = subprocess.Popen([PY, 'enrich_tmdb_detail.py', '--tier', 'p4', '--threads', '24', '--limit', '0'],
                     cwd=SRC, stdout=out, stderr=subprocess.STDOUT, creationflags=DETACHED)
say('p4 started pid=%s' % p.pid)
