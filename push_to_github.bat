@echo off
setlocal
cd /d "%~dp0"
title ABOU CHESS - Push to GitHub
set "REPO_URL=https://github.com/bakirLakaf/abou-chess-discord.git"

echo ============================================
echo    ABOU CHESS - Push to GitHub
echo ============================================
echo.

rem --- 1) Check Git ---
where git >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Git not found. Install it from https://git-scm.com/download/win
    pause
    exit /b 1
)

rem --- 2) Safety: never upload secrets ---
if not exist ".gitignore" (
    echo [ERROR] .gitignore is missing. Stopping so .env is not uploaded.
    pause
    exit /b 1
)

rem --- 3) Init repo (first time only) ---
if not exist ".git" (
    git init >nul
    git branch -M main
)
git config user.name >nul 2>&1 || git config user.name "bakirLakaf"
git config user.email >nul 2>&1 || git config user.email "89250704+bakirLakaf@users.noreply.github.com"
git remote get-url origin >nul 2>&1 || git remote add origin %REPO_URL%

rem --- 4) Commit ---
git add -A
git diff --cached --name-only | findstr /i /l /x ".env" >nul
if not errorlevel 1 (
    echo [ERROR] .env is staged! Stopping to protect your tokens.
    git reset >nul
    pause
    exit /b 1
)
set "MSG=Update ABOU CHESS bot"
set /p "MSG=Commit message (Enter = default): "
git commit -m "%MSG%"

rem --- 5) Push (a GitHub login window may open the first time) ---
echo.
echo [INFO] Pushing to %REPO_URL% ...
git push -u origin main
if errorlevel 1 (
    echo [ERROR] Push failed. Check the message above.
    pause
    exit /b 1
)
echo.
echo [OK] Done! Railway will redeploy automatically if it is connected.
pause
