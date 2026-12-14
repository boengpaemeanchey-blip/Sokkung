@echo off
cd /d "%~dp0"
for /f "delims=" %%v in ('".venv\Scripts\python.exe" -c "from app import __version__; print(__version__)"') do set VER=%%v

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

echo Creating GitHub Release v%VER% and uploading ONC_Caption_Studio_Setup.exe...
"%GH%" release create "v%VER%" "dist\ONC_Caption_Studio_Setup.exe" --repo "boengpaemeanchey-blip/Sokkung" --title "ONC Caption Studio v%VER%" --notes "ONC Caption Studio ជំនាន់ទី%VER% by Sokkong-សុខគង់"
if errorlevel 1 (
    echo Release v%VER% already exists, updating Setup.exe asset...
    "%GH%" release upload "v%VER%" "dist\ONC_Caption_Studio_Setup.exe" --repo "boengpaemeanchey-blip/Sokkung" --clobber
)
echo Done!
pause
