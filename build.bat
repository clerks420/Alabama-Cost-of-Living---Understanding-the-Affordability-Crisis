@echo off
setlocal
echo ============================================================
echo  Alabama Cost of Living Calculator - Build Script
echo ============================================================
echo.

REM Check PyInstaller is installed
where pyinstaller >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: PyInstaller not found.
    echo Run:  pip install pyinstaller
    echo.
    pause
    exit /b 1
)

REM Clean previous build artifacts
if exist build  rmdir /s /q build
if exist dist   rmdir /s /q dist

echo Building executable...
echo.

pyinstaller ^
    --onefile ^
    --windowed ^
    --name "AL Cost of Living" ^
    --add-data "BCDlogo.png;." ^
    --add-data "data/expenses_al_counties.json;data" ^
    --add-data "data/household_scenarios.json;data" ^
    --add-data "data/zhvi_al_history.json;data" ^
    --hidden-import matplotlib ^
    --hidden-import matplotlib.backends.backend_tkagg ^
    --collect-submodules matplotlib ^
    app.py

if %errorlevel% neq 0 (
    echo.
    echo BUILD FAILED. See output above for details.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Build complete!
echo  Executable: dist\AL Cost of Living.exe
echo ============================================================
echo.
echo Distribute the single file in dist\ — no Python needed.
echo.
pause
