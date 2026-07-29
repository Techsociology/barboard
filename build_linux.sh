#!/usr/bin/env bash
# //Build BarBoard Linux binary//
set -e

VENV_DIR=".venv_build"

# //Check python3-venv is available before trying to create a venv//
if ! python3 -m venv --help &>/dev/null; then
    echo ""
    echo "  ERROR: python3-venv is not installed."
    echo "  Run:   sudo apt install python3-venv"
    echo ""
    exit 1
fi

# //Create venv if it doesn't exist//
if [ ! -d "$VENV_DIR" ]; then
    echo "[1/4] Creating virtual environment..."
    python3 -m venv "$VENV_DIR"
else
    echo "[1/4] Reusing existing virtual environment..."
fi

# //Activate venv//
source "$VENV_DIR/bin/activate"

echo "[2/4] Installing Python dependencies..."
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

echo "[3/4] Installing PyInstaller..."
pip install --quiet pyinstaller

echo "[4/4] Building executable..."
pyinstaller BarBoard.spec --clean --noconfirm

deactivate

# //Make the binary executable//
chmod +x dist/BarBoard

echo ""
echo "============================================================"
echo " Build complete!"
echo " Binary:  dist/BarBoard"
echo ""
echo " To run:  ./dist/BarBoard"
echo " Then open http://localhost:5050 in your browser"
echo "============================================================"
