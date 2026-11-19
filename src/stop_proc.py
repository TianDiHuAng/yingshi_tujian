# -*- coding: utf-8 -*-
"""按命令行关键字结束本机 python 子进程（仅供本项目运维使用）"""
import subprocess, sys, os

kw = sys.argv[1] if len(sys.argv) > 1 else ''
me = os.getpid()
out = subprocess.run(["wmic", "process", "where", "name='python.exe'", "get", "ProcessId,CommandLine"],
                     capture_output=True, text=True, errors="ignore").stdout
for line in out.splitlines():
    if kw and kw in line:
        parts = line.strip().split()
        if not parts:
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if pid == me:
            continue
        try:
            os.kill(pid, 9)
            print("terminated", pid, line.strip()[:80])
        except Exception as e:
            print("fail", pid, e)
