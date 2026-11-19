@echo off
setlocal enabledelayedexpansion

echo ==========================================
echo      University Timetabling Project
echo ==========================================

REM Check for g++
where g++ >nul 2>nul
if %errorlevel% neq 0 (
    echo Error: g++ not found in PATH. Cannot compile solver.
    pause
    exit /b 1
)

echo [1/4] Compiling Backend (solver.cpp)...
g++ backend/solver.cpp -o backend/solver.exe
if %errorlevel% neq 0 (
    echo Error: Compilation failed!
    pause
    exit /b %errorlevel%
)
echo Compilation successful.

echo [2/4] Starting Node.js Server...
start "Node Server" /d server cmd /k "npm start"

echo [3/4] Starting Frontend (Vite)...
start "Frontend" /d frontend cmd /k "npm run dev"

echo [4/4] Opening Browser...
echo Waiting 5 seconds for services to initialize...
timeout /t 5 >nul
start http://localhost:5173

echo ==========================================
echo Project is running!
echo Close the opened terminal windows to stop.
echo ==========================================
