#!/data/data/com.termux/files/usr/bin/bash
# Kastrup console on a new tablet - one command in Termux:
#   bash /sdcard/Download/kastrup-tablet-install.sh
# Needs Kastrup.zip in the tablet's Download folder.
set -u
DL="${KASTRUP_DOWNLOAD:-/sdcard/Download}"
if [ ! -r "$DL" ]; then
  echo "Termux can't see the Download folder yet."
  echo "Type termux-setup-storage, tap Allow, then run this again."
  exit 1
fi
echo "1/3  Installing Python and unzip (a few minutes the first time)..."
yes | pkg upgrade -y >/dev/null 2>&1
pkg install -y python unzip termux-api >/dev/null 2>&1 || pkg install -y python unzip || { echo "The packages didn't install. Check the Wi-Fi and run this again."; exit 1; }
f=$(ls -t "$DL"/Kastrup*.zip "$DL"/*/Kastrup*.zip 2>/dev/null | head -1)
if [ -z "$f" ]; then
  echo "There's no Kastrup.zip in Download. Download it, then run this again."
  exit 1
fi
echo "2/3  Installing Kastrup from $f"
rm -rf "$HOME/kastrup_pkg"
unzip -oq "$f" -d "$HOME/kastrup_pkg" || { echo "That zip couldn't be opened. Download Kastrup.zip again."; exit 1; }
bash "$HOME/kastrup_pkg/Kastrup/setup_tablet.sh" --quiet || exit 1
echo "3/3  Starting the console - it finds the Kastrup bar on the Wi-Fi by itself."
echo "     Shortcut on the home screen: install Termux:Widget (F-Droid), long-press the home screen >"
echo "     Widgets > Termux:Widget > Termux shortcut > Kastrup."
exec bash "$HOME/kastrup/start.sh"
