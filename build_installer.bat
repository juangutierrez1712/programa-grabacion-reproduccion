@echo off
REM Crea el instalador para el cliente: instalador\GrabaDeck-Setup-<version>.exe
REM Requiere Inno Setup 6 (gratis):  winget install JRSoftware.InnoSetup
cd /d "%~dp0"
call build_exe.bat nopause || exit /b 1
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist %ISCC% (
    echo No se encontro Inno Setup 6. Instalalo con:  winget install JRSoftware.InnoSetup
    pause
    exit /b 1
)
%ISCC% installer.iss
echo.
echo Instalador listo en la carpeta "instalador".
pause
