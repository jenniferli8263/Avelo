#!/usr/bin/env bash
# Run collector.py every 5 minutes until stopped (Ctrl+C).

cd "$(dirname "$0")" || exit 1

PYTHON=.venv/bin/python
if [[ ! -x "$PYTHON" ]]; then
    PYTHON=../.venv/bin/python
fi

INTERVAL=300

while true; do
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] collecting snapshot"
    "$PYTHON" collector.py "$@" || echo "collector.py failed (exit $?)"
    sleep "$INTERVAL"
done
