@echo off
chcp 65001 >nul
title Rogue Trader RAG chunking

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Missing venv: %~dp0.venv
    pause
    exit /b 1
)

echo Running chunk_for_rag.py (full corpus)...
"%~dp0.venv\Scripts\python.exe" "%~dp0chunk_for_rag.py"
echo.
echo Output:
echo   %~dp0RogueTrader_Wiki_Clean\rag_chunks.jsonl
echo   %~dp0RogueTrader_Wiki_Clean\rag_chunk_report.json
pause
