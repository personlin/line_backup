@echo off
setlocal
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py %*
) else if exist "dist\LineBackup.exe" (
    "dist\LineBackup.exe" %*
) else (
    echo Install the Windows dependencies as described in README.md first.
    pause
    exit /b 1
)
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
