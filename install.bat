@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1
title ATS ATLAS BOT - Installer
:::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::
::  ATS ATLAS BOT — One-Click Installer (Windows)
::  Double-click this file to set up everything.
:::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::::

:: Resolve project root
set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

echo.
echo ================================================================
echo           ATS ATLAS BOT - WINDOWS INSTALLER
echo ================================================================
echo   Project Root : %SCRIPT_DIR%
echo ================================================================
echo.

set PASS=0
set FAIL=0
set WARN=0

:: ===================================================================
:: 1. CHECK PYTHON 3
:: ===================================================================
echo ----------------------------------------------------------------
echo  [1/7]  Checking Python 3 ...
echo ----------------------------------------------------------------

set "PYTHON_CMD="
where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set PY_VER=%%v
    echo !PY_VER! | findstr /b "3." >nul 2>&1
    if !ERRORLEVEL! equ 0 (
        set "PYTHON_CMD=python"
    )
)

if not defined PYTHON_CMD (
    where python3 >nul 2>&1
    if !ERRORLEVEL! equ 0 (
        set "PYTHON_CMD=python3"
    )
)

if not defined PYTHON_CMD (
    echo   [FAIL] Python 3 is NOT installed.
    echo          Download from https://www.python.org/downloads/
    echo          IMPORTANT: Check "Add Python to PATH" during install!
    set /a FAIL+=1
    goto :summary
) else (
    for /f "tokens=*" %%v in ('!PYTHON_CMD! --version 2^>^&1') do set PY_FULL=%%v
    echo   [OK]  !PY_FULL! (!PYTHON_CMD!)
    set /a PASS+=1
)

:: ===================================================================
:: 2. CREATE VIRTUAL ENVIRONMENT
:: ===================================================================
echo.
echo ----------------------------------------------------------------
echo  [2/7]  Setting up Virtual Environment ...
echo ----------------------------------------------------------------

if not exist "venv" (
    echo   Creating virtual environment ...
    !PYTHON_CMD! -m venv venv
    if !ERRORLEVEL! neq 0 (
        echo   [FAIL] Failed to create virtual environment
        set /a FAIL+=1
        goto :summary
    )
    echo   [OK]  Virtual environment created at .\venv
    set /a PASS+=1
) else (
    echo   [OK]  Virtual environment already exists at .\venv
    set /a PASS+=1
)

:: ===================================================================
:: 3. INSTALL PYTHON DEPENDENCIES
:: ===================================================================
echo.
echo ----------------------------------------------------------------
echo  [3/7]  Installing Python Dependencies ...
echo ----------------------------------------------------------------

venv\Scripts\pip.exe install --upgrade pip -q
venv\Scripts\pip.exe install -r requirements.txt -q
if %ERRORLEVEL% neq 0 (
    echo   [FAIL] Failed to install Python packages
    set /a FAIL+=1
) else (
    echo   [OK]  All Python packages installed from requirements.txt
    set /a PASS+=1
)

:: ===================================================================
:: 4. CHECK .env FILE
:: ===================================================================
echo.
echo ----------------------------------------------------------------
echo  [4/7]  Checking Configuration (.env) ...
echo ----------------------------------------------------------------

if exist ".env" (
    echo   [OK]  .env file found
    set /a PASS+=1
    for %%K in (DATABASE_URL TELEGRAM_BOT_TOKEN NAS_USERNAME NAS_PASSWORD) do (
        findstr /b "%%K=" .env >nul 2>&1
        if !ERRORLEVEL! equ 0 (
            echo   [OK]    %%K is configured
            set /a PASS+=1
        ) else (
            echo   [WARN]  %%K is MISSING from .env
            set /a WARN+=1
        )
    )
) else (
    echo   [FAIL] .env file is MISSING!
    echo          Copy .env.example to .env and fill in your credentials.
    set /a FAIL+=1
)

:: ===================================================================
:: 5. CHECK DATABASE CONNECTION
:: ===================================================================
echo.
echo ----------------------------------------------------------------
echo  [5/7]  Checking PostgreSQL Database Connection ...
echo ----------------------------------------------------------------

venv\Scripts\python.exe -c "import asyncio,asyncpg,sys;exec(\"async def c():\n try:\n  from dotenv import load_dotenv;import os;load_dotenv()\n  conn=await asyncpg.connect(os.environ['DATABASE_URL'],timeout=5)\n  v=await conn.fetchval('SELECT version()')\n  t=await conn.fetch(\\\"SELECT tablename FROM pg_tables WHERE schemaname='public'\\\")\n  print(f'OK|{v[:50]}|{len(t)} tables');await conn.close()\n except Exception as e:\n  print(f'FAIL|{e}')\nasyncio.run(c())\")" 2>nul
if %ERRORLEVEL% neq 0 (
    echo   [WARN] Database check could not run
    set /a WARN+=1
) else (
    echo   [OK]  Database check completed (see above)
    set /a PASS+=1
)

:: ===================================================================
:: 6. CHECK NAS CONNECTION
:: ===================================================================
echo.
echo ----------------------------------------------------------------
echo  [6/7]  Checking NAS (Synology) Connection ...
echo ----------------------------------------------------------------

venv\Scripts\python.exe -c "import httpx,sys;from dotenv import load_dotenv;import os;load_dotenv();urls=[(k,os.environ.get(k,'')) for k in ['NAS_LAN_URL','NAS_WAN_URL']];urls=[(k,v) for k,v in urls if v];[print(f'OK|{k}={v}') or sys.exit(0) for k,v in urls if (lambda r: r.status_code==200 and r.json().get('success'))(httpx.get(f'{v}/webapi/query.cgi?api=SYNO.API.Info&version=1&method=query',verify=False,timeout=5))];print('FAIL|unreachable')" 2>nul
if %ERRORLEVEL% neq 0 (
    echo   [WARN] NAS check could not run
    set /a WARN+=1
) else (
    echo   [OK]  NAS check completed (see above)
    set /a PASS+=1
)

:: ===================================================================
:: 7. CHECK GPU WORKSTATION (Ollama)
:: ===================================================================
echo.
echo ----------------------------------------------------------------
echo  [7/7]  Checking GPU Workstation (Ollama AI) ...
echo ----------------------------------------------------------------

venv\Scripts\python.exe -c "import httpx,sys;from dotenv import load_dotenv;import os;load_dotenv();urls=[(k,os.environ.get(k,'')) for k in ['OLLAMA_LAN_URL','OLLAMA_WAN_URL']];urls=[(k,v) for k,v in urls if v];[print(f'OK|{k}={v}|Models: {\", \".join([m[\"name\"] for m in httpx.get(f\"{v}/api/tags\",timeout=5).json().get(\"models\",[])][:5])}') or sys.exit(0) for k,v in urls if httpx.get(f'{v}/api/tags',timeout=5).status_code==200];print('FAIL|unreachable')" 2>nul
if %ERRORLEVEL% neq 0 (
    echo   [WARN] Ollama check could not run
    set /a WARN+=1
) else (
    echo   [OK]  Ollama check completed (see above)
    set /a PASS+=1
)

:summary
:: ===================================================================
::  SUMMARY
:: ===================================================================
echo.
echo ================================================================
echo                    INSTALLATION SUMMARY
echo ================================================================
echo   Passed  : %PASS%
echo   Warnings: %WARN%
echo   Failed  : %FAIL%
echo ================================================================
echo.

if %FAIL% gtr 0 (
    echo   Some checks FAILED. Fix the issues above before running.
    echo   Once fixed, run:  run.bat
    pause
    exit /b 1
)

echo   All checks passed! Starting ATS ATLAS BOT ...
echo.

:: Create local directories
if not exist "chat_cache" mkdir chat_cache
if not exist "Agents" mkdir Agents

:: Launch the server
echo   Starting Uvicorn server on http://0.0.0.0:8000 ...
echo   Open your Telegram bot and type /start to begin!
echo   Press Ctrl+C to stop the server.
echo.
venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
pause
