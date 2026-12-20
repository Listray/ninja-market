@echo off
cd /d "%~dp0\.."
if not exist build mkdir build
for /f "delims=" %%i in ('git describe --tags --abbrev=0') do >build\version.txt echo %%i
if not exist build\version.txt goto :error
python -m pip install -r requirements-desktop.txt
if errorlevel 1 goto :error
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "Ninja Market" --icon "assets/ninja-market.ico" --paths "src" --add-data "src/web;src/web" --add-data "assets;assets" --add-data "build\version.txt;src\web" src\desktop.py
if errorlevel 1 goto :error
echo.
echo Готово: dist\Ninja Market.exe
pause
exit /b 0
:error
echo.
echo Сборка не завершилась.
pause
exit /b 1
