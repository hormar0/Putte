#!/usr/bin/env bash
# Putte (PTE-CPH-01) - installer for the Linux bar (N100 mini-PC, Ubuntu/Debian desktop)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DST="$HOME/putte"

# ── Validate source before touching the destination ───────────────────────
[ -d "$SCRIPT_DIR/app" ] || { echo "app/ folder not found next to this script. Extract the full Putte.zip first." >&2; exit 1; }
[ -f "$SCRIPT_DIR/app/putte.py" ] || { echo "app/putte.py not found. Extract the full Putte.zip first." >&2; exit 1; }
[ -f "$SCRIPT_DIR/app/putte.env.example" ] || { echo "app/putte.env.example not found. Extract the full Putte.zip first." >&2; exit 1; }
[ -f "$SCRIPT_DIR/app/requirements.txt" ] || { echo "app/requirements.txt not found. Extract the full Putte.zip first." >&2; exit 1; }

# ── Stop any running Putte before overwriting ─────────────────────────────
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

mkdir -p "$DST"

# ── Migrate kastrup.env -> putte.env ──────────────────────────────────────
if [ ! -f "$DST/putte.env" ] && [ -f "$DST/kastrup.env" ]; then
  echo "Migrating kastrup.env -> putte.env (old file kept as kastrup.env.bak)"
  cp "$DST/kastrup.env" "$DST/putte.env"
  mv "$DST/kastrup.env" "$DST/kastrup.env.bak"
  chmod 600 "$DST/putte.env" "$DST/kastrup.env.bak"
elif [ -f "$DST/putte.env" ] && [ -f "$DST/kastrup.env" ]; then
  echo "Note: both putte.env and kastrup.env exist. Keeping putte.env; kastrup.env left untouched."
fi

cp -r "$SCRIPT_DIR/app/." "$DST/"
cd "$DST"

# ── Seed putte.env on fresh install ───────────────────────────────────────
if [ ! -f putte.env ]; then
  cp putte.env.example putte.env
  chmod 600 putte.env
fi
[ -f kastrup.env.bak ] && chmod 600 kastrup.env.bak

# ── System packages ───────────────────────────────────────────────────────
sudo apt-get install -y python3-venv cec-utils pulseaudio-utils

# ── Virtual environment + dependencies ────────────────────────────────────
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install --with-deps chromium

# ── Run script ────────────────────────────────────────────────────────────
cat > run.sh <<'RUN'
#!/usr/bin/env bash
cd "$(dirname "$0")" && exec .venv/bin/python putte.py "$@"
RUN
chmod +x run.sh

# ── Autostart ─────────────────────────────────────────────────────────────
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/putte.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Putte
Exec=$DST/run.sh
X-GNOME-Autostart-enabled=true
DESK

echo "Putte installed in $DST. Edit putte.env, run '$DST/run.sh --setup' once, then log out and in (it starts by itself)."
