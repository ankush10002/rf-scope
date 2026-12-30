@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 rf_scope.py %*
  goto :eof
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
  python rf_scope.py %*
  goto :eof
)

echo Python 3 was not found on PATH.
echo Opening standalone offline web\index.html directly instead...
start "" "%~dp0web\index.html"
pause
