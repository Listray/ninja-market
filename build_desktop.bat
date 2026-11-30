@echo off
cd /d "%~dp0"
python -m pip install -r requirements-desktop.txt
if errorlevel 1 goto :error
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "Ninja Market" --icon "assets/ninja-market.ico" --add-data "web;web" --add-data "assets;assets" desktop.py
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
