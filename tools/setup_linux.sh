#!/usr/bin/env bash
# Install RSI-Network in this checkout, build native ns-3-UB and test both simulators.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
umask 077

if [[ $(uname -s) != Linux || $EUID == 0 ]]; then
    echo "Run this script on Linux as a regular user. Only system package installation needs sudo." >&2
    exit 1
fi
for cmd in git gcc g++ make cmake; do
    command -v "$cmd" >/dev/null || { echo "Missing: $cmd" >&2; exit 1; }
done

# Older openEuler releases ship Python 3.9. Leave system Python untouched.
unset PYTHONHOME PYTHONPATH
if [[ -z "${PYTHON:-}" ]]; then
    for cmd in .venv/bin/python python3.11 python3.12 python3.13 python3; do
        if command -v "$cmd" >/dev/null && "$cmd" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 13))'; then
            PYTHON=$cmd
            break
        fi
    done
fi
if [[ -z "${PYTHON:-}" && $(uname -m) == aarch64 ]]; then
    archive=.local/native/cpython.tar.gz
    mkdir -p .local/native
    PYTHON="$PWD/.local/native/python/bin/python3.11"
    if [[ ! -x "$PYTHON" ]]; then
        curl -fL --retry 3 -o "$archive" 'https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.11.18%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz'
        echo "d7724ebe89a9e37ebd1e973f618c691dc434dd588994b41847215689a2e3bba0  $archive" | sha256sum -c -
        tar -xzf "$archive" -C .local/native
    fi
fi
if [[ -z "${PYTHON:-}" ]]; then
    echo "Set PYTHON to a Python 3.11–3.13 interpreter with venv support." >&2
    exit 1
fi

if [[ ! -x .venv/bin/python ]]; then
    "$PYTHON" -m venv .venv
fi
export PATH="$PWD/.venv/bin:$PATH" PYTHONUTF8=1
python -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else "Need Python 3.11–3.13 in .venv")'
python -m pip install -r requirements.txt
python -m pip check
python tools/build_native.py --jobs "${JOBS:-4}"
python run.py --topology
python run.py --experiment experiments/ub_dcqcn_smoke.yaml
python run.py --experiment experiments/network.yaml --mode run
echo "NATIVE_SMOKE_OK"
