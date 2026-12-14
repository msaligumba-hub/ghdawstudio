@echo off
rem GH Studio launcher. The first run sets up a private Python environment in this folder.
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" goto run

echo Setting up GH Studio for the first time. This takes a few minutes...
where py >nul 2>nul
if errorlevel 1 goto nopython
set "PYV=-3"
py -3.12 -c "" >nul 2>nul && set "PYV=-3.12"
py %PYV% -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:run
start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0

:nopython
echo.
echo Python is not installed. Install Python 3.12 from python.org,
echo then double-click this file again.
pause
exit /b 1

:failed
echo.
echo Setup didn't finish. Check the internet connection, then delete the .venv folder
echo here and double-click this file again.
pause
exit /b 1
