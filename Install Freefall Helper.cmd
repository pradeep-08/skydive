@echo off
setlocal
title Freefall Helper setup
cd /d "%~dp0"
echo.
echo   Freefall Helper setup
echo   ---------------------
if not exist "helper.py" (
  echo   Please extract the whole zip first: right-click it, choose Extract All, then run this again.
  goto :failed
)

set "PY="
call :try py -3
if not defined PY call :try python
if not defined PY call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PY goto :havepy

echo   Python 3.10 or newer is needed. It is free, from python.org.
where winget >nul 2>nul
if errorlevel 1 (
  echo   Get it from https://www.python.org/downloads/ and run this again.
  goto :failed
)
choice /c YN /m "  Install Python 3.12 now"
if errorlevel 2 goto :failed
winget install --exact --id Python.Python.3.12 --scope user
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY (
  echo   Python was not found yet. Restart the PC and run this again.
  goto :failed
)

:havepy
echo   [1/2] Preparing...
%PY% -m venv .venv
if errorlevel 1 goto :failed
echo   [2/2] Downloading two small parts, pillow and mss...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto :failed
echo.
echo   Done. Keep this folder: the helper runs from it.
if /i "%~1"=="/nostart" exit /b 0
echo   The tutorial opens now.
start "" ".venv\Scripts\pythonw.exe" "%~dp0helper.py"
timeout /t 6 >nul
exit /b 0

:try
%* -c "import sys,tkinter; sys.exit(sys.version_info<(3,10))" >nul 2>nul && set PY=%*
exit /b 0

:failed
echo.
echo   Setup did not finish. Take a photo of this window and send it to whoever gave you the helper.
if /i not "%~1"=="/nostart" pause
exit /b 1
