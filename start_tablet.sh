#!/data/data/com.termux/files/usr/bin/bash
# Start Putte and open the console as soon as it answers.
cd "$HOME/putte" 2>/dev/null || { echo "Putte isn't installed yet. Run setup_tablet.sh from Putte.zip."; exit 1; }
PORT=$(sed -n 's/^PUTTE_PORT="\{0,1\}\([0-9][0-9]*\)"\{0,1\}.*/\1/p' putte.env 2>/dev/null | tail -1)
PORT=${PORT:-8770}
pkill -f "python putte.py" 2>/dev/null && sleep 1
mkdir -p data
termux-wake-lock 2>/dev/null
nohup python putte.py > data/run.log 2>&1 &
PID=$!
i=0
while [ $i -lt 30 ]; do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "Putte stopped while starting. What it said:"; tail -n 12 data/run.log; exit 1
  fi
  if python -c 'import sys, urllib.request; urllib.request.urlopen("http://127.0.0.1:%s/api/ping" % sys.argv[1], timeout=1)' "$PORT" 2>/dev/null; then
    echo "Putte is running."; termux-open-url "http://127.0.0.1:$PORT"; exit 0
  fi
  i=$((i + 1)); sleep 0.5
done
echo "Putte is slow to start. The last lines of its log:"; tail -n 12 data/run.log; exit 1
