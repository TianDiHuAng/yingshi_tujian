@echo off
cd /d E:\ai_project\marvis_project\影视
set PYTHONIOENCODING=utf-8
start "douban_cn" /min D:\Anaconda\envs\any-auto-register\python.exe src\douban_expand.py --scope cn --limit 0 > logs\douban_cn.out.log 2>&1
