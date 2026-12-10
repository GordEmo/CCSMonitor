#!/usr/bin/env bash
# Install into this project only. No sudo or system Python changes.
set -euo pipefail
PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ required"'
if [[ ! -x .venv/bin/python ]]; then
    "$PYTHON_BIN" -m venv .venv
fi
.venv/bin/python -m pip install --cache-dir "$PROJECT_ROOT/.local-runtime/pip-cache" -r requirements.txt

TK_VERSION="$(.venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
TK_LIB="$PROJECT_ROOT/.local-runtime/usr/lib/python$TK_VERSION"
export PYTHONPATH="$TK_LIB:$TK_LIB/lib-dynload:${PYTHONPATH:-}"
if command -v dpkg-architecture >/dev/null; then
    TK_ARCH="$(dpkg-architecture -qDEB_HOST_MULTIARCH)"
    export LD_LIBRARY_PATH="$PROJECT_ROOT/.local-runtime/usr/lib:$PROJECT_ROOT/.local-runtime/usr/lib/$TK_ARCH:${LD_LIBRARY_PATH:-}"
fi
if ! .venv/bin/python -c 'import tkinter' >/dev/null 2>&1; then
    if command -v apt-get >/dev/null && command -v dpkg-deb >/dev/null; then
        mkdir -p .local-runtime
        (
            cd .local-runtime
            apt-get download python3-tk tk8.6-blt2.5
            for package in python3-tk_*.deb tk8.6-blt2.5_*.deb; do
                dpkg-deb -x "$package" .
            done
        )
    fi
    if ! .venv/bin/python -c 'import tkinter'; then
        echo "Install Tkinter matching Python $TK_VERSION (Ubuntu: sudo apt install python3-tk), then rerun setup." >&2
        exit 1
    fi
fi
.venv/bin/python -m pip check
echo "Ready. Run ./run.sh --demo for synthetic data, or ./run.sh for Binance market data."
