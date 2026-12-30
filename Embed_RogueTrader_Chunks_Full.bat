@echo off
chcp 65001 >nul
title Vertex embed RAG chunks (full)

if not exist "%GOOGLE_APPLICATION_CREDENTIALS%" (
    echo Set GOOGLE_APPLICATION_CREDENTIALS to your service account JSON path.
    pause
    exit /b 1
)

echo This will embed all lines in rag_chunks.jsonl — may run for many hours.
echo Output: %~dp0RogueTrader_Wiki_Clean\chunk_embeddings.jsonl
echo.

"%~dp0.venv\Scripts\python.exe" -m pip install -q -r "%~dp0requirements-vertex-embed.txt"

"%~dp0.venv\Scripts\python.exe" -u "%~dp0embed_vertex_wiki.py" ^
  --rag-chunks "%~dp0RogueTrader_Wiki_Clean\rag_chunks.jsonl" ^
  --output "%~dp0RogueTrader_Wiki_Clean\chunk_embeddings.jsonl" ^
  --no-strip-boilerplate ^
  --resume

echo.
echo Exit code: %ERRORLEVEL%
pause
