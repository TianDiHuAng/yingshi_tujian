# -*- coding: utf-8 -*-
"""通用后台启动器：python run_bg.py <脚本相对src的路径> [日志名]"""
import os, sys, subprocess, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = r"D:\Anaconda\envs\any-auto-register\python.exe"
script = sys.argv[1]
logname = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(os.path.basename(script))[0]
LOG = os.path.join(ROOT, "logs")
os.makedirs(LOG, exist_ok=True)
DETACHED = 0x00000008 | 0x00000200
fout = open(os.path.join(LOG, logname + ".log"), "a", encoding="utf-8")
ferr = open(os.path.join(LOG, logname + ".err.log"), "a", encoding="utf-8")
fout.write("\n===== start %s =====\n" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
fout.flush()
p = subprocess.Popen([PY, os.path.join(ROOT, "src", script)], cwd=ROOT,
                     stdout=fout, stderr=ferr, creationflags=DETACHED, close_fds=True)
print("started", script, "pid", p.pid, "log", logname)
