@echo off
rem Re-make the "Preview Sample" voices that sound like the wrong gender (needs the AI engine installed).
rem Add --check to only see each sample's pitch, or name samples, e.g. default_female
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "tools\make_voice_samples.py" %*
) else (
    python "tools\make_voice_samples.py" %*
)
pause
