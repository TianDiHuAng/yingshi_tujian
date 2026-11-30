@echo off
cd /d E:\ai_project\marvis_project\影视
set PYTHONIOENCODING=utf-8
start "" /b D:\Anaconda\envs\any-auto-register\python.exe src\watch_chain.py > logs\watch_chain.out.log 2>&1
