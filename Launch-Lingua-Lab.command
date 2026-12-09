#!/bin/sh
set -eu
cd "$(dirname "$0")"
for py in /usr/local/bin/python3 /opt/homebrew/bin/python3 python3; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys, tkinter; assert sys.version_info >= (3,10)' >/dev/null 2>&1; then
        exec "$py" lingua_lab.py
    fi
done
printf '%s\n' 'Install Python 3.10+ with Tk from https://www.python.org/downloads/macos/ then retry.'
exit 1
