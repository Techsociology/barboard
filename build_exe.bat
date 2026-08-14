@echo off
REM //Build BarBoard Windows executable//
setlocal enabledelayedexpansion

REM //Skip interactive "pause" prompts when running in CI (GitHub Actions sets CI=true)//
REM //Otherwise `pause` reads EOF from stdin and returns errorlevel 1, failing the step//
set "MAYBE_PAUSE=pause"
if defined CI set "MAYBE_PAUSE=rem"

set VENV_DIR=.venv_build

REM //Find whichever Python command works on this machine//
set PYTHON_CMD=
where py >nul 2>&1 && set PYTHON_CMD=py
if "!PYTHON_CMD!"=="" where python >nul 2>&1 && set PYTHON_CMD=python
if "!PYTHON_CMD!"=="" where python3 >nul 2>&1 && set PYTHON_CMD=python3
if "!PYTHON_CMD!"=="" (
    echo.
    echo   ERROR: Python not found. Install Python 3.9+ from python.org
    echo   and make sure to check "Add to PATH" during install.
    echo.
    %MAYBE_PAUSE%
    exit /b 1
)
echo   Using: !PYTHON_CMD!

REM //Create venv if it doesn't exist//
if not exist "%VENV_DIR%\Scripts\activate.bat" (
    echo [1/4] Creating virtual environment...
    !PYTHON_CMD! -m venv "%VENV_DIR%"
    if !errorlevel! neq 0 (
        echo.
        echo   ERROR: Failed to create virtual environment.
        echo.
        %MAYBE_PAUSE%
        exit /b 1
    )
) else (
    echo [1/4] Reusing existing virtual environment...
)

REM //Activate venv//
call "%VENV_DIR%\Scripts\activate.bat"

echo [2/4] Installing Python dependencies...
python -m pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
if %errorlevel% neq 0 (
    echo ERROR: pip install failed.
    %MAYBE_PAUSE%
    exit /b 1
)

echo [3/4] Installing PyInstaller...
pip install --quiet pyinstaller
if %errorlevel% neq 0 (
    echo ERROR: PyInstaller install failed.
    %MAYBE_PAUSE%
    exit /b 1
)

echo [4/4] Building executable...
pyinstaller BarBoard.spec --clean --noconfirm
if %errorlevel% neq 0 (
    echo ERROR: PyInstaller build failed.
    %MAYBE_PAUSE%
    exit /b 1
)

call deactivate

echo.
echo ============================================================
echo  Build complete!
echo  Output: dist\BarBoard.exe
echo.
echo  Run dist\BarBoard.exe then open http://localhost:5050
echo ============================================================

%MAYBE_PAUSE%
exit /b 0
