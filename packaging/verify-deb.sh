#!/bin/sh
# Verify a built Debian package from a clean, throwaway environment.
#
#   sh packaging/verify-deb.sh dist/lingua-lab_0.2.0_all.deb
#
# Checks: package metadata, installed file layout, every bundled deck, the
# shell launcher from a path containing spaces, the desktop shortcut command
# (installed, idempotent, and the "app not installed" path), and a real window
# start when a display (or xvfb-run) is available.
set -eu
cd -- "$(dirname -- "$0")/.."

deb=${1:-}
[ -n "$deb" ] || { echo "usage: verify-deb.sh path/to/lingua-lab_x.y.z_all.deb" >&2; exit 2; }
[ -f "$deb" ] || { echo "verify-deb: no such file: $deb" >&2; exit 2; }

# Run a GUI command on a virtual display when xvfb-run exists, otherwise on
# the current display. Called only after has_display has passed.
run_gui() {
    if command -v xvfb-run >/dev/null 2>&1; then
        xvfb-run -a "$@"
    else
        "$@"
    fi
}

has_display() {
    command -v xvfb-run >/dev/null 2>&1 || [ -n "${DISPLAY:-}" ]
}

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
root="$work/root"
home="$work/home"
mkdir -p "$root" "$home"

echo "== package metadata"
dpkg-deb --info "$deb" | sed -n '1,20p'

echo "== installed layout"
dpkg-deb -x "$deb" "$root"
test -x "$root/usr/bin/lingua-lab"
test -x "$root/usr/bin/lingua-lab-shortcut"
test -f "$root/usr/share/lingua-lab/lingua_lab.py"
test -f "$root/usr/share/lingua-lab/core/decks.py"
test -f "$root/usr/share/lingua-lab/core/storage.py"
test -f "$root/usr/share/lingua-lab/core/exchange.py"
test -f "$root/usr/share/lingua-lab/engine/providers.py"
test -f "$root/usr/share/lingua-lab/ui/app.py"
test -f "$root/usr/share/applications/lingua-lab.desktop"

echo "== bundled decks"
python3 - "$root" <<'PY'
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
app = root / "usr/share/lingua-lab"
decks = sorted((app / "decks").glob("*.json"))
assert len(decks) == 12, f"expected 12 decks, found {len(decks)}"
sys.path.insert(0, str(app))
from core.decks import LANGUAGES

assert len(LANGUAGES) == 12, len(LANGUAGES)
print(f"decks: {len(decks)}, languages: {len(LANGUAGES)}")
PY

echo "== shell launcher from a path with spaces"
stage="$work/a path with spaces/Lingua Lab"
mkdir -p "$stage"
cp -R lingua_lab.py engines.py lessons.py core engine ui "$stage/"
[ -d decks ] && cp -R decks "$stage/"
cp README.md Launch-Lingua-Lab.sh "$stage/"
rm -rf "$stage"/**/__pycache__ 2>/dev/null || true
if has_display; then
    set +e
    timeout 8 sh -c 'if command -v xvfb-run >/dev/null 2>&1; then xvfb-run -a sh "$1"; else sh "$1"; fi' _ "$stage/Launch-Lingua-Lab.sh" >"$work/launcher.log" 2>&1
    status=$?
    set -e
    # 124 means the window stayed open until the timeout: a successful start.
    if [ "$status" -ne 124 ]; then
        cat "$work/launcher.log" >&2
        echo "verify-deb: launcher from a spaced path failed (status $status)" >&2
        exit 1
    fi
    echo "launcher: started from '$stage'"
else
    echo "launcher: SKIPPED (no display and no xvfb-run)"
fi

echo "== shortcut: app not installed"
if HOME="$home" LINGUA_LAB_BIN=lingua-lab-not-here "$root/usr/bin/lingua-lab-shortcut" >"$work/out" 2>"$work/err"; then
    echo "verify-deb: expected a failure when the app is missing" >&2
    exit 1
fi
grep -qi "not installed" "$work/err" || { cat "$work/err" >&2; exit 1; }

echo "== shortcut: installed and idempotent"
export HOME="$home"
export XDG_DESKTOP_DIR="$home/Desktop"
export LINGUA_LAB_BIN="sh"
export LINGUA_LAB_APP_DIR="$root/usr/share/lingua-lab"
mkdir -p "$XDG_DESKTOP_DIR"
"$root/usr/bin/lingua-lab-shortcut" >"$work/first"
"$root/usr/bin/lingua-lab-shortcut" >"$work/second"
test -x "$XDG_DESKTOP_DIR/Lingua Lab.desktop"
test "$(find "$XDG_DESKTOP_DIR" -maxdepth 1 -type f | wc -l)" -eq 1
grep -q '^X-Lingua-Lab-Shortcut=true$' "$XDG_DESKTOP_DIR/Lingua Lab.desktop"
cat "$work/second"

echo "== window smoke test from installed files"
if has_display; then
    run_gui python3 - "$root" "$home" <<'PY'
import os
import pathlib
import sys
import tkinter as tk

root, home = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
sys.path.insert(0, str(root / "usr/share/lingua-lab"))
os.environ["LINGUA_LAB_DATA_DIR"] = str(home / "data")
from ui.app import LinguaLab

window = tk.Tk()
app = LinguaLab(window, home / "data" / "progress.json")
window.update()
assert window.winfo_ismapped(), "the window never mapped"
assert app.active_language == "Spanish (Latin America)"
app.tabs.select(app.practice_panel)
window.update()
app.actions.winfo_children()[0].invoke()
assert app.back.cget("text") == "Hola", app.back.cget("text")
window.destroy()
print("window: opened, Spanish default, flashcard reveals")
PY
else
    echo "window: SKIPPED (no display and no xvfb-run)"
fi

echo "verify-deb: OK"
