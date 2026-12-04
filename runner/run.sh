#!/usr/bin/env bash
# Double-click/run from a terminal: the start menu of the regression tests.
# Set BOX and LOGS here, or override them in the environment.
BOX="${BOX:-192.168.1.100}"
LOGS="${LOGS:-/home/root/logs}"
export PYTHONDONTWRITEBYTECODE=1

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/regression.py" --host "$BOX" --logs "$LOGS" --menu "$@"
