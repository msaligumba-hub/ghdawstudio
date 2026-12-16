@echo off
rem Optional: makes a standalone "GH Studio" folder with GH Studio.exe (no Python needed to run it).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run "Run GH Studio.bat" once first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --windowed --name "GH Studio" --icon ghstudio\assets\icon.ico --add-data "ghstudio\assets;ghstudio\assets" --collect-all _sounddevice_data --collect-all _soundfile_data --collect-all rtmidi main.py
echo.
echo Done. The app is in the dist\GH Studio folder. You can copy that folder anywhere.
pause
