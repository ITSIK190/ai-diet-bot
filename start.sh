#!/bin/bash
# AI Diet Bot — startup script for Ubuntu/Debian VM

cd "$(dirname "$0")"

pkill -9 -f "python.*bot.py" 2>/dev/null
sleep 3

PYEXE=$(find venv/bin -name 'python3.*' -type f -executable | head -1)
if [ -z "$PYEXE" ]; then
    PYEXE="venv/bin/python3"
fi

$PYEXE bot.py > bot_stdout.log 2> bot_stderr.log &
echo "Bot started"
