@echo off
setlocal
cd /d "%~dp0"
python -m pip install --upgrade pip pyinstaller
if errorlevel 1 exit /b 1
python -m PyInstaller --clean --noconfirm rf_scope.spec
if errorlevel 1 exit /b 1
echo Built Windows executable at: dist\RF-Scope.exe
