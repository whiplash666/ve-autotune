#!/usr/bin/env bash
# Buduje samodzielne GUI pod Linuksa: dist/ve_autotune_gui (jeden plik wykonywalny).
# Uzycie:  ./build_linux.sh            -- tylko buduje
#          ./build_linux.sh --install  -- buduje i instaluje skrot w menu aplikacji
# Wymaga: python3 (3.11+) z modulem tkinter (Debian/Ubuntu: sudo apt install python3-tk python3-venv).
set -euo pipefail
cd "$(dirname "$0")"

python3 -c "import tkinter" 2>/dev/null || {
    echo "[BLAD] Brak tkinter. Zainstaluj: sudo apt install python3-tk python3-venv" >&2
    exit 1
}

echo "[1/4] Srodowisko wirtualne (.venv-linux)..."
python3 -m venv .venv-linux
PY=.venv-linux/bin/python

echo "[2/4] Zaleznosci + PyInstaller..."
$PY -m pip install --quiet --upgrade pip
$PY -m pip install --quiet -r requirements.txt pyinstaller

echo "[3/4] Testy..."
$PY -m pytest -q

echo "[4/4] Budowanie pliku wykonywalnego..."
$PY -m PyInstaller --onefile --noconfirm --clean --collect-all lxml \
    --name ve_autotune_gui ve_autotune/gui_main.py

echo "Gotowe: $(pwd)/dist/ve_autotune_gui"

if [ "${1:-}" = "--install" ]; then
    install -Dm755 dist/ve_autotune_gui "$HOME/.local/bin/ve_autotune_gui"
    mkdir -p "$HOME/.local/share/applications"
    sed "s|@EXEC@|$HOME/.local/bin/ve_autotune_gui|" linux/ve_autotune_gui.desktop.in \
        > "$HOME/.local/share/applications/ve_autotune_gui.desktop"
    echo "Zainstalowano w ~/.local/bin i w menu aplikacji (VE Autotune)."
fi
