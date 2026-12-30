@echo off
chcp 65001 >nul
title Rogue Trader Wiki Free Crawler

echo.
echo ================================================
echo   Rogue Trader Wiki 免费抓取（Playwright）
echo   输出位置: %~dp0RogueTrader_Wiki_Free
echo ================================================
echo.

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo 错误: 未找到虚拟环境 Python: %~dp0.venv\Scripts\python.exe
    echo 请先创建虚拟环境: python -m venv %~dp0.venv
    pause
    exit /b 1
)

mkdir "%~dp0RogueTrader_Wiki_Free" 2>nul

echo 正在安装依赖（free crawler）...
"%~dp0.venv\Scripts\python.exe" -m pip install -q -r "%~dp0requirements-roguetrader-free.txt"

echo 正在安装浏览器内核（首次会较慢）...
"%~dp0.venv\Scripts\python.exe" -m playwright install chromium

echo.
echo 运行中可查看:
echo   %~dp0RogueTrader_Wiki_Free\progress.json
echo.

"%~dp0.venv\Scripts\python.exe" "%~dp0crawl_roguetrader_free.py" --url "https://roguetrader.wiki.fextralife.com/" --limit 300 --delay-ms 1500 --output-dir "%~dp0RogueTrader_Wiki_Free"

echo.
echo ================================================
echo 命令执行结束
echo 输出路径: %~dp0RogueTrader_Wiki_Free
echo ================================================
echo.
pause
