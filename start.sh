#!/bin/bash
# AI Diet Bot — startup script for Ubuntu/Debian VM

cd "$(dirname "$0")"

pkill -f "python.*bot.py" 2>/dev/null
sleep 3

nohup ./venv/bin/python bot.py > bot_stdout.log 2> bot_stderr.log &
echo "Bot started (PID: $!)"
