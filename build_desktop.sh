#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
trap 'printf "\nСборка не завершена.\n" >&2' ERR

python -m pip install -r requirements-desktop.txt
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "Ninja Market" --icon "assets/ninja-market.ico" --add-data "web;web" --add-data "assets;assets" desktop.py

trap - ERR
printf "\nГотово: dist\\Ninja Market.exe\n"
