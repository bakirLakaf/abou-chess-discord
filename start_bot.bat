@echo off
setlocal
cd /d "%~dp0"
title ABOU CHESS - Discord Bot
echo ============================================
echo    ABOU CHESS - Discord Bot Launcher
echo ============================================
echo.

rem --- 1) Check Python ---
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found.
    echo Install Python 3.10+ from https://www.python.org and tick "Add python.exe to PATH".
    pause
    exit /b 1
)
for /f "delims=" %%v in ('python --version') do echo [OK] %%v

rem --- 2) Check .env ---
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo [INFO] .env file created.
    echo [INFO] Put your DISCORD_TOKEN and GUILD_ID inside it, save, then run this file again.
    notepad ".env"
    pause
    exit /b 0
)

rem --- 3) Virtual environment + requirements ---
if not exist "venv\Scripts\python.exe" (
    echo [INFO] Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Could not create venv.
        pause
        exit /b 1
    )
)
call "venv\Scripts\activate.bat"
echo [INFO] Installing requirements...
python -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install requirements. Check your internet connection.
    pause
    exit /b 1
)
echo [OK] Requirements installed.

rem --- 4) Ask for port ---
echo.
set "PORT=5000"
set /p "PORT=Health-check port (press Enter for 5000): "
echo [INFO] Health check: http://localhost:%PORT%
echo.

rem --- 5) Run ---
echo [INFO] Starting bot... (close this window or press Ctrl+C to stop)
python bot.py
echo.
echo [INFO] Bot stopped.
pause
