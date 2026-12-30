#!/data/data/com.termux/files/usr/bin/bash
# Putte on the Galaxy Tab (Termux): everything on the tablet, no computer needed.
# Minimum Python: 3.8+ (app/*.py uses only stdlib compatible with 3.8).
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DST="$HOME/putte"
BIN="${PREFIX:-/data/data/com.termux/files/usr}/bin"
QUIET=""
ZIP_PATH=""

while [ $# -gt 0 ]; do
  case "$1" in
    --quiet) QUIET="--quiet" ;;
    --zip)   shift; ZIP_PATH="${1:-}" ;;
    *)       echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
  shift
done

stop() { printf '\nPutte setup stopped: %s\n' "$*" >&2; exit 1; }

# ── Validate source ───────────────────────────────────────────────────────
[ -d "$SRC/app" ] || stop "the app folder isn't next to this script. Unzip Putte.zip again."
[ -f "$SRC/start_tablet.sh" ] || stop "start_tablet.sh isn't next to this script. Unzip Putte.zip again."
[ -f "$SRC/app/putte.env.example" ] || stop "putte.env.example is missing from app/. Unzip Putte.zip again."

# ── Dependencies ──────────────────────────────────────────────────────────
command -v python >/dev/null 2>&1 || pkg install -y python || stop "Python didn't install. Check the internet connection and run it again."
command -v unzip  >/dev/null 2>&1 || pkg install -y unzip  || stop "unzip didn't install. Check the internet connection and run it again."
command -v termux-volume >/dev/null 2>&1 || pkg install -y termux-api >/dev/null 2>&1 || echo "Note: termux-api didn't install. Only volume from the console needs it."
python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || stop "Putte needs Python 3.8 or newer (pkg upgrade python)."

# ── Stop any running Putte before overwriting live files ──────────────────
if [ -f "$DST/data/putte.pid" ]; then
  OLD_PID=$(cat "$DST/data/putte.pid" 2>/dev/null || true)
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "Stopping running Putte (PID $OLD_PID)..."
    kill "$OLD_PID" 2>/dev/null || true
    for _ in 1 2 3 4 5; do
      kill -0 "$OLD_PID" 2>/dev/null || break
      sleep 1
    done
    kill -9 "$OLD_PID" 2>/dev/null || true
  fi
  rm -f "$DST/data/putte.pid"
fi

mkdir -p "$DST/data" || stop "couldn't create $DST."

# ── Migrate kastrup.env -> putte.env ──────────────────────────────────────
if [ ! -f "$DST/putte.env" ] && [ -f "$DST/kastrup.env" ]; then
  echo "Migrating kastrup.env -> putte.env (old file kept as kastrup.env.bak)"
  cp "$DST/kastrup.env" "$DST/putte.env"
  mv "$DST/kastrup.env" "$DST/kastrup.env.bak"
elif [ -f "$DST/putte.env" ] && [ -f "$DST/kastrup.env" ]; then
  echo "Note: both putte.env and kastrup.env exist. Keeping putte.env; kastrup.env left untouched."
fi

# ── Copy app files ────────────────────────────────────────────────────────
cp -r "$SRC/app/." "$DST/" || stop "couldn't copy Putte into $DST."

# Warn about requirements.txt (used by Linux/Windows installers, not needed on tablet)
if [ -f "$DST/requirements.txt" ]; then
  echo "Note: requirements.txt kept (used by Linux/Windows installers; tablet uses stdlib only)."
fi

# Remove Windows-only files from the tablet install
rm -f "$DST"/*.bat "$DST"/*.ps1

cp "$SRC/start_tablet.sh" "$DST/start.sh" && chmod +x "$DST/start.sh" || stop "couldn't write the start script."

# ── Seed putte.env on fresh install ───────────────────────────────────────
if [ ! -f "$DST/putte.env" ]; then
  cp "$DST/putte.env.example" "$DST/putte.env" || stop "couldn't seed putte.env from putte.env.example."
fi
chmod 600 "$DST/putte.env" 2>/dev/null || true
[ -f "$DST/kastrup.env.bak" ] && chmod 600 "$DST/kastrup.env.bak" 2>/dev/null || true

# ── Syntax-check all Python files ─────────────────────────────────────────
python -m compileall -q "$DST" || stop "Python files didn't pass their syntax check. Download Putte.zip again."

# ── Install bin commands ──────────────────────────────────────────────────
if [ ! -d "$SRC/bin" ]; then
  stop "bin/ folder not found next to this script. Unzip Putte.zip again."
fi
if [ ! -d "$BIN" ] || [ ! -w "$BIN" ]; then
  stop "cannot write to $BIN. Check Termux permissions."
fi

# Copy then rename, so a command that is running right now (putte-update)
# is never overwritten mid-run.
for name in putte putte-stop putte-log putte-login putte-update putte-settings; do
  if [ ! -f "$SRC/bin/$name" ]; then
    echo "Note: bin/$name not found in the zip — skipping."
    continue
  fi
  cp "$SRC/bin/$name" "$BIN/.$name.new" && chmod +x "$BIN/.$name.new" && mv -f "$BIN/.$name.new" "$BIN/$name" || stop "couldn't install the $name command."
done

# the old shortcuts from earlier versions would hide the new commands
[ -f "$HOME/.bashrc" ] && sed -i '/# putte-alias/d' "$HOME/.bashrc" 2>/dev/null || true

# ── Home-screen shortcut (Termux:Widget) ──────────────────────────────────
mkdir -p "$HOME/.shortcuts/tasks" "$HOME/.shortcuts/icons"
cat > "$HOME/.shortcuts/tasks/Putte" <<'SH'
#!/data/data/com.termux/files/usr/bin/bash
PORT=$(python3 -c '
import re
try:
    text = open("'"$HOME"'/putte/putte.env").read()
    m = re.search(r"^PUTTE_PORT\s*=\s*\"?(\d+)\"?", text, re.M)
    print(m.group(1) if m else "8770")
except Exception:
    print("8770")
' 2>/dev/null)
PORT=${PORT:-8770}
if python -c 'import sys, urllib.request; urllib.request.urlopen("http://127.0.0.1:%s/api/ping" % sys.argv[1], timeout=1)' "$PORT" 2>/dev/null; then
  termux-open-url "http://127.0.0.1:$PORT" || echo "Could not open browser. Console: http://127.0.0.1:$PORT"
else
  echo "Putte is not running. Starting it... Log: $HOME/putte/data/run.log"
  exec bash "$HOME/putte/start.sh"
fi
SH
chmod +x "$HOME/.shortcuts/tasks/Putte"
cp -f "$DST/static/icon-192.png" "$HOME/.shortcuts/icons/Putte.png" 2>/dev/null || true

# ── Version ───────────────────────────────────────────────────────────────
VER=$(python3 -c '
import re
try:
    text = open("'"$DST"'/putte.py").read()
    m = re.search(r"^VERSION\s*=\s*\"([^\"]+)\"", text, re.M)
    print(m.group(1) if m else "unknown")
except Exception:
    print("unknown")
' 2>/dev/null)

# ── Delete ONLY the zip we installed from (never wipe rollback copies) ────
if [ -n "$ZIP_PATH" ] && [ -f "$ZIP_PATH" ]; then
  if rm -f "$ZIP_PATH" 2>/dev/null; then
    echo "Deleted $(basename "$ZIP_PATH") from Download."
  else
    echo "Note: couldn't delete $ZIP_PATH - remove it by hand if you like."
  fi
fi

echo ""
echo "Putte $VER is installed."
if [ "$QUIET" != "--quiet" ]; then
  echo "Type:  putte"
  echo "Home-screen shortcut: install Termux:Widget (F-Droid), then long-press the home screen >"
  echo "Widgets > Termux:Widget > Termux shortcut > Putte."
fi
