#!/data/data/com.termux/files/usr/bin/bash
# Kastrup on the Galaxy Tab (Termux): everything on the tablet, no computer needed.
set -u
SRC="$(cd "$(dirname "$0")" && pwd)"
DST="$HOME/kastrup"
BIN="${PREFIX:-/data/data/com.termux/files/usr}/bin"
QUIET="${1:-}"
stop() { printf '\nKastrup setup stopped: %s\n' "$*"; exit 1; }

[ -d "$SRC/app" ] || stop "the app folder isn't next to this script. Unzip Kastrup.zip again."
command -v python >/dev/null 2>&1 || pkg install -y python || stop "Python didn't install. Check the internet connection and run it again."
command -v unzip  >/dev/null 2>&1 || pkg install -y unzip  || stop "unzip didn't install. Check the internet connection and run it again."
command -v termux-volume >/dev/null 2>&1 || pkg install -y termux-api >/dev/null 2>&1 || echo "Note: termux-api didn't install. Only volume from the console needs it."
python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || stop "Kastrup needs Python 3.8 or newer (pkg upgrade python)."

mkdir -p "$DST/data" || stop "couldn't create $DST."
cp -r "$SRC/app/." "$DST/" || stop "couldn't copy Kastrup into $DST."
rm -f "$DST"/*.bat "$DST"/*.ps1 "$DST/requirements.txt"
cp "$SRC/start_tablet.sh" "$DST/start.sh" && chmod +x "$DST/start.sh" || stop "couldn't write the start script."
[ -f "$DST/kastrup.env" ] || cp "$DST/kastrup.env.example" "$DST/kastrup.env"
python -m py_compile "$DST/kastrup.py" || stop "kastrup.py didn't pass its check. Download Kastrup.zip again."

# Real commands on the PATH, so they work in every Termux session
# (copy then rename, so a command that is running right now - kastrup-update - is never overwritten mid-run)
for name in kastrup kastrup-stop kastrup-log kastrup-login kastrup-update kastrup-settings; do
  cp "$SRC/bin/$name" "$BIN/.$name.new" && chmod +x "$BIN/.$name.new" && mv -f "$BIN/.$name.new" "$BIN/$name" || stop "couldn't install the $name command."
done
# the old shortcuts from earlier versions would hide the new commands
[ -f "$HOME/.bashrc" ] && sed -i '/# kastrup-alias/d' "$HOME/.bashrc"

# Home-screen shortcut (Termux:Widget): ~/.shortcuts/tasks/Kastrup opens the console, starting Kastrup if needed
mkdir -p "$HOME/.shortcuts/tasks" "$HOME/.shortcuts/icons"
cat > "$HOME/.shortcuts/tasks/Kastrup" <<'SH'
#!/data/data/com.termux/files/usr/bin/bash
PORT=$(sed -n 's/^KASTRUP_PORT="\{0,1\}\([0-9][0-9]*\)"\{0,1\}.*/\1/p' "$HOME/kastrup/kastrup.env" 2>/dev/null | tail -1); PORT=${PORT:-8770}
if python -c 'import sys, urllib.request; urllib.request.urlopen("http://127.0.0.1:%s/api/ping" % sys.argv[1], timeout=1)' "$PORT" 2>/dev/null; then
  termux-open-url "http://127.0.0.1:$PORT"
else
  exec bash "$HOME/kastrup/start.sh"
fi
SH
chmod +x "$HOME/.shortcuts/tasks/Kastrup"
cp -f "$DST/static/icon-192.png" "$HOME/.shortcuts/icons/Kastrup.png" 2>/dev/null || true

VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$DST/kastrup.py")

# Installed: the zip in Download and the unpacked copy aren't needed any more
DL="${KASTRUP_DOWNLOAD:-/sdcard/Download}"
removed=0
for z in "$DL"/Kastrup*.zip "$DL"/*/Kastrup*.zip; do
  [ -f "$z" ] || continue
  if rm -f "$z" 2>/dev/null && [ ! -e "$z" ]; then removed=$((removed + 1)); else echo "Note: couldn't delete $z - remove it by hand if you like."; fi
done
[ "$removed" -eq 1 ] && echo "Deleted Kastrup.zip from Download."
[ "$removed" -gt 1 ] && echo "Deleted $removed Kastrup zips from Download."
case "$SRC" in "$HOME/kastrup_pkg"/*) rm -rf "$HOME/kastrup_pkg" ;; esac
echo ""
echo "Kastrup $VER is installed."
if [ "$QUIET" != "--quiet" ]; then
  echo "Type:  kastrup"
  echo "Home-screen shortcut: install Termux:Widget (F-Droid), then long-press the home screen >"
  echo "Widgets > Termux:Widget > Termux shortcut > Kastrup."
fi
