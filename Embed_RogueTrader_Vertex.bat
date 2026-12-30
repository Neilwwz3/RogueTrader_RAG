@echo off
chcp 65001 >nul
title Rogue Trader Wiki - Vertex Embeddings


if not exist "%GOOGLE_APPLICATION_CREDENTIALS%" (
    echo Set GOOGLE_APPLICATION_CREDENTIALS to your service account JSON path.
    pause
    exit /b 1
)

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Missing venv: %~dp0.venv
    pause
    exit /b 1
)

"%~dp0.venv\Scripts\python.exe" -m pip install -q -r "%~dp0requirements-vertex-embed.txt"

echo Embedding with gemini-embedding-001 ^(test: first 5 pages^) ...
"%~dp0.venv\Scripts\python.exe" "%~dp0embed_vertex_wiki.py" --limit 5 --output "%~dp0RogueTrader_Wiki_Free\embeddings_sample.jsonl"
if errorlevel 1 (
    echo Sample failed. Check project/region/roles/API enablement.
    pause
    exit /b 1
)

echo Sample OK. Run full corpus without --limit in terminal when ready:
echo   "%~dp0.venv\Scripts\python.exe" "%~dp0embed_vertex_wiki.py"
pause
