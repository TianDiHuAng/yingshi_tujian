@echo off
chcp 65001 >nul
title 影视图鉴
cd /d "%~dp0src"
echo ============================================
echo   影视图鉴 - 本地服务启动中
echo   启动后请用浏览器访问 http://127.0.0.1:8777
echo ============================================
start "" http://127.0.0.1:8777
"D:\Anaconda\envs\any-auto-register\python.exe" api.py
pause
