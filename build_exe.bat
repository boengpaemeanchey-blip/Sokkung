@echo off
cd /d "%~dp0"
echo [1/2] Building ONC_Caption_Studio.exe with PyInstaller...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean ONC_Caption_Studio.spec
if errorlevel 1 exit /b 1

echo [2/2] Building Windows Installer ONC_Caption_Studio_Setup.exe...
set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" (
    "%ISCC%" installer.iss
) else (
    echo Inno Setup not found - skipping Setup.exe
)
echo Done! Check dist\ folder.
pause
