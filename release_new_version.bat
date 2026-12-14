@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/4] Auto-bumping version...
".venv\Scripts\python.exe" bump_version.py --part patch
if errorlevel 1 exit /b 1

".venv\Scripts\python.exe" -c "from app import __version__; print(__version__)" > "%TEMP%\onc_ver.txt"
set /p VER=<"%TEMP%\onc_ver.txt"
del "%TEMP%\onc_ver.txt" >nul 2>&1

echo [2/4] Running verification tests...
".venv\Scripts\python.exe" tests\test_batch_pipeline.py
if errorlevel 1 exit /b 1

echo [3/4] Building ONC_Caption_Studio.exe and Setup.exe v%VER%...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean ONC_Caption_Studio.spec
if errorlevel 1 exit /b 1

set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
"%ISCC%" installer.iss
if errorlevel 1 exit /b 1

echo [4/4] Committing and publishing v%VER% to GitHub...
git add -A
git commit -m "Release v%VER%"
call publish_github_release.bat
