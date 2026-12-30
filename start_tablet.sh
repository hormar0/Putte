#!/data/data/com.termux/files/usr/bin/bash
# Start Putte and open the console as soon as it answers.
# Note: putte-stop should call termux-wake-unlock after stopping Putte.
set -euo pipefail

cd "$HOME/putte" 2>/dev/null || { echo "Putte isn't installed yet. Run setup_tablet.sh from Putte.zip."; exit 1; }

PORT=$(python3 -c '
import re
try:
    text = open("putte.env").read()
    m = re.search(r"^PUTTE_PORT\s*=\s*\"?(\d+)\"?", text, re.M)
    print(m.group(1) if m else "8770")
except Exception:
    print("8770")
' 2>/dev/null)
PORT=${PORT:-8770}

mkdir -p data

# ── Stop any previous instance via PID file (SIGTERM, 5s poll, SIGKILL) ───
PID_FILE="data/putte.pid"
if [ -f "$PID_FILE" ]; then
  OLD_PID=$(cat "$PID_FILE" 2>/dev/null || true)
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    kill "$OLD_PID" 2>/dev/null || true
    for _ in 1 2 3 4 5; do
      kill -0 "$OLD_PID" 2>/dev/null || break
      sleep 1
    done
    kill -9 "$OLD_PID" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
fi

# ── Rotate log ────────────────────────────────────────────────────────────
[ -f data/run.log ] && mv data/run.log data/run.log.prev 2>/dev/null || true

termux-wake-lock 2>/dev/null || true
nohup python -u putte.py > data/run.log 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"

i=0
while [ $i -lt 30 ]; do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "Putte stopped while starting. What it said:"
    echo "Full log: $HOME/putte/data/run.log"
    tail -n 12 data/run.log
    rm -f "$PID_FILE"
    exit 1
  fi
  if python -c 'import sys, urllib.request; urllib.request.urlopen("http://127.0.0.1:%s/api/ping" % sys.argv[1], timeout=1)' "$PORT" 2>/dev/null; then
    echo "Putte is running."
    if ! termux-open-url "http://127.0.0.1:$PORT" 2>/dev/null; then
      echo "Could not open the browser automatically."
      echo "Open this address manually: http://127.0.0.1:$PORT"
    fi
    exit 0
  fi
  i=$((i + 1)); sleep 0.5
done

echo "Putte is slow to start. The last lines of its log:"
echo "Full log: $HOME/putte/data/run.log"
tail -n 12 data/run.log
exit 1
