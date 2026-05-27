@echo off
setlocal
chcp 65001 >nul 2>&1
title ATS ATLAS BOT - Running
:::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::
::  ATS ATLAS BOT — Quick Run (Windows)
::  Double-click this file to start the bot server.
:::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::

:: Resolve project root
set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

echo.
echo ================================================================
echo           ATS ATLAS BOT - STARTING
echo ================================================================
echo.

:: Quick sanity checks
if not exist "venv" (
    echo   [FAIL] Virtual environment not found!
    echo          Run install.bat first.
    pause
    exit /b 1
)

if not exist ".env" (
    echo   [FAIL] .env configuration file not found!
    echo          Run install.bat first.
    pause
    exit /b 1
)

:: Ensure local directories exist
if not exist "chat_cache" mkdir chat_cache
if not exist "Agents" mkdir Agents

echo   Project  : %SCRIPT_DIR%
echo   Server   : http://0.0.0.0:8000
echo   Telegram : Open your bot and type /start
echo   Stop     : Press Ctrl+C
echo.

:: Launch
venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
pause
