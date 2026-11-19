# -*- coding: utf-8 -*-
"""后台任务启动器（脱离父进程，避免 shell 阻塞）"""
import subprocess, sys, os, time

PY = r"D:\Anaconda\envs\any-auto-register\python.exe"
SRC = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(os.path.dirname(SRC), "logs")
os.makedirs(LOG, exist_ok=True)

def launch(script, args, logname):
    out = open(os.path.join(LOG, logname + ".log"), "ab")
    err = open(os.path.join(LOG, logname + ".err"), "ab")
    DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen([PY, script] + args, cwd=SRC, stdout=out, stderr=err,
                         creationflags=DETACHED, close_fds=True)
    print(f"launched {script} {args} pid={p.pid}")
    return p

if __name__ == "__main__":
    script = sys.argv[1]
    args = sys.argv[2:-1] if len(sys.argv) > 2 else []
    logname = sys.argv[-1]
    launch(script, args, logname)
