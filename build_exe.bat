@echo off
REM Genera dist\GrabaDeck\GrabaDeck.exe (carpeta portable) con PyInstaller.
cd /d "%~dp0"
if not exist .venv (
    py -3.12 -m venv .venv || py -3 -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
REM Traduccion al espanol de los textos de Qt (ventanas de archivo, botones Aceptar y Cancelar)
set TRANS=
if exist ".venv\Lib\site-packages\PySide6\translations\qtbase_es.qm" set TRANS=--add-data ".venv\Lib\site-packages\PySide6\translations\qtbase_es.qm;grabadeck\translations"
pyinstaller --noconfirm --clean --windowed --name GrabaDeck %TRANS% ^
  --icon "grabadeck\assets\icon.ico" ^
  --add-data "grabadeck\mappings;grabadeck\mappings" ^
  --add-data "grabadeck\assets;grabadeck\assets" ^
  --collect-all winrt ^
  --collect-binaries soundfile --collect-binaries sounddevice ^
  --hidden-import rtmidi --hidden-import mido.backends.rtmidi ^
  main.py
if errorlevel 1 (
    echo ERROR: fallo PyInstaller.
    exit /b 1
)
echo.
echo Listo: dist\GrabaDeck\GrabaDeck.exe
if not "%1"=="nopause" pause
