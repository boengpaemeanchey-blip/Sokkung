@echo off
chcp 65001 >nul
cd /d "%~dp0"

".venv\Scripts\python.exe" -c "from app import __version__; print(__version__)" > "%TEMP%\onc_ver.txt"
set /p VER=<"%TEMP%\onc_ver.txt"
del "%TEMP%\onc_ver.txt" >nul 2>&1

if "%VER%"=="" (
    echo [ERROR] Could not read app version.
    pause
    exit /b 1
)

set "GH=gh"
where gh >nul 2>&1
if errorlevel 1 (
    if exist "C:\Program Files\GitHub CLI\gh.exe" (
        set "GH=C:\Program Files\GitHub CLI\gh.exe"
    ) else (
        echo [ERROR] GitHub CLI ^(gh^) not found.
        pause
        exit /b 1
    )
)

echo ==================================================
echo  Publishing ONC Caption Studio v%VER% to GitHub
echo ==================================================

"%GH%" auth status >nul 2>&1
if errorlevel 1 (
    echo Please log in to GitHub in your browser...
    "%GH%" auth login -h github.com -p https -w
    if errorlevel 1 exit /b 1
)

echo Pushing source code to GitHub...
git push -u origin main

if not exist "dist\ONC_Caption_Studio_Setup.exe" (
    echo Building Setup.exe first...
    call build_exe.bat
)

echo Writing SHA-256 checksum for the auto-updater...
powershell -NoProfile -Command "(Get-FileHash 'dist\ONC_Caption_Studio_Setup.exe' -Algorithm SHA256).Hash.ToLower() | Set-Content -Encoding ascii 'dist\ONC_Caption_Studio_Setup.exe.sha256'"
if errorlevel 1 (
    echo [ERROR] Could not write SHA-256 checksum.
    pause
    exit /b 1
)

echo Creating GitHub Release v%VER% and uploading ONC_Caption_Studio_Setup.exe...
"%GH%" release create "v%VER%" "dist\ONC_Caption_Studio_Setup.exe" "dist\ONC_Caption_Studio_Setup.exe.sha256" --repo "boengpaemeanchey-blip/Sokkung" --title "ONC Caption Studio v%VER%" --notes "ONC Caption Studio v%VER% by Sokkong - Play/Pause video preview, Batch Khmer Caption, Crop, Color Grading, and 720p-4K Export."
if errorlevel 1 (
    echo Release v%VER% already exists, updating Setup.exe asset...
    "%GH%" release upload "v%VER%" "dist\ONC_Caption_Studio_Setup.exe" "dist\ONC_Caption_Studio_Setup.exe.sha256" --repo "boengpaemeanchey-blip/Sokkung" --clobber
)
echo Done!
pause
