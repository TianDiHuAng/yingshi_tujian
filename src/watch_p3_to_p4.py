# -*- coding: utf-8 -*-
"""p3 完成后自动接 p4 的守护脚本（脱离会话运行，仅做进程接力）"""
import subprocess, time, os

BASE = r'E:\ai_project\marvis_project\影视'
LOG_P3 = os.path.join(BASE, 'logs', 'enrich_p3.out.log')
LOG_P4 = os.path.join(BASE, 'logs', 'enrich_p4.out.log')
MARK = os.path.join(BASE, 'logs', 'p4_autostart.marker')
WD = os.path.join(BASE, 'src')
PY = r'D:\Anaconda\envs\any-auto-register\python.exe'
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def tail(path, n=3000):
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode('utf-8', 'ignore')
    except Exception:
        return ''


print('watcher started, waiting for p3 ALL DONE', flush=True)
while True:
    time.sleep(60)
    t = tail(LOG_P3)
    if 'ALL DONE' in t:
        out = open(LOG_P4, 'w', encoding='utf-8')
        p = subprocess.Popen(
            [PY, 'enrich_tmdb_detail.py', '--tier', 'p4', '--threads', '24', '--limit', '0'],
            cwd=WD, stdout=out, stderr=subprocess.STDOUT, creationflags=DETACHED)
        with open(MARK, 'w', encoding='utf-8') as f:
            f.write('p3 done, p4 pid=%s at %s\n' % (p.pid, time.strftime('%Y-%m-%d %H:%M:%S')))
        print('p4 started pid=%s' % p.pid, flush=True)
        break
print('watcher exit', flush=True)
