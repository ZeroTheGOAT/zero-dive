#!/bin/bash
# What the entry "ZeroDive" in the app overview runs. What goes wrong is written to logs/app.log.
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." || exit 1
mkdir -p logs
export ZERODIVE_APP=1 PYTHONUTF8=1
exec .venv/bin/python -m zerodive "$@" >> logs/app.log 2>&1 < /dev/null
