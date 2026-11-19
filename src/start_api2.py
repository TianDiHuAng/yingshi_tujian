# -*- coding: utf-8 -*-
"""以完全分离方式启动 api2 服务"""
import os, sys, subprocess, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = r"D:\Anaconda\envs\any-auto-register\python.exe"
LOG = os.path.join(ROOT, "logs")

# 关闭旧进程
try:
    import urllib.request
    # 通过 taskkill 按端口查找
    out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if ":8778" in line and "LISTENING" in line:
            pid = line.split()[-1]
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True)
            print("killed", pid)
except Exception as e:
    print("kill err", e)

DETACHED = 0x00000008 | 0x00000200
fout = open(os.path.join(LOG, "api2.log"), "w", encoding="utf-8")
ferr = open(os.path.join(LOG, "api2.err.log"), "w", encoding="utf-8")
p = subprocess.Popen([PY, os.path.join(ROOT, "src", "api2.py")], cwd=ROOT,
                     stdout=fout, stderr=ferr, creationflags=DETACHED, close_fds=True)
print("started pid", p.pid)
