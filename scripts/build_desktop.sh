#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
trap 'printf "\nСборка не завершена.\n" >&2' ERR

mkdir -p build
git describe --tags --abbrev=0 > build/version.txt
python -m pip install -r requirements-desktop.txt
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "Ninja Market" --icon "assets/ninja-market.ico" --paths "src" --add-data "src/web;src/web" --add-data "assets;assets" --add-data "build/version.txt;src/web" src/desktop.py

trap - ERR
printf "\nГотово: dist\\Ninja Market.exe\n"
