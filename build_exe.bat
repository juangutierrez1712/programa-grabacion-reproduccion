@echo off
REM Genera dist\GrabaDeck\GrabaDeck.exe (carpeta portable) con PyInstaller.
cd /d "%~dp0"
if not exist .venv (
    py -3 -m venv .venv || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --windowed --name GrabaDeck ^
  --add-data "grabadeck\mappings;grabadeck\mappings" ^
  --collect-all winrt ^
  --collect-binaries soundfile --collect-binaries sounddevice ^
  --hidden-import rtmidi --hidden-import mido.backends.rtmidi ^
  main.py
echo.
echo Listo: dist\GrabaDeck\GrabaDeck.exe
pause
