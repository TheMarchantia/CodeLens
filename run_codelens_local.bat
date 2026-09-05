@echo off
title CodeLens - Local Test
cd /d "%~dp0"

echo ==========================================
echo          CodeLens Local Test
echo ==========================================
echo.

if not exist "api\index.py" (
    echo [ERROR] api\index.py not found.
    echo Put this BAT file inside the CodeLens project folder.
    pause
    exit /b 1
)

if not exist "index.html" (
    echo [ERROR] index.html not found.
    echo Put this BAT file inside the CodeLens project folder.
    pause
    exit /b 1
)

REM ------------------------------------------
REM Create virtual environment if needed
REM ------------------------------------------
if not exist "venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv venv

    if errorlevel 1 (
        echo.
        echo [ERROR] Could not create the virtual environment.
        echo Make sure Python is installed and available in PATH.
        pause
        exit /b 1
    )
)

REM ------------------------------------------
REM Install dependencies
REM ------------------------------------------
echo Checking Python dependencies...
"venv\Scripts\python.exe" -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

REM ------------------------------------------
REM Start FastAPI backend
REM ------------------------------------------
echo Starting FastAPI backend on port 8000...

start "CodeLens API - 8000" cmd /k "cd /d ""%~dp0"" && ""%~dp0venv\Scripts\python.exe"" -m uvicorn api.index:app --reload --port 8000"

timeout /t 3 /nobreak >nul

REM ------------------------------------------
REM Start frontend
REM ------------------------------------------
echo Starting frontend on port 5500...

start "CodeLens Frontend - 5500" cmd /k "cd /d ""%~dp0"" && ""%~dp0venv\Scripts\python.exe"" -m http.server 5500"

timeout /t 3 /nobreak >nul

REM ------------------------------------------
REM Open browser
REM ------------------------------------------
echo Opening CodeLens...
start "" "http://127.0.0.1:5500"

echo.
echo ==========================================
echo CodeLens is running!
echo.
echo Frontend: http://127.0.0.1:5500
echo API:      http://127.0.0.1:8000
echo ==========================================
echo.
echo You can close this window.
echo Keep the API and Frontend windows open.
echo.

pause