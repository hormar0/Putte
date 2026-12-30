#!/data/data/com.termux/files/usr/bin/bash
# Putte console on a new tablet - one command in Termux:
#   bash /sdcard/Download/putte-tablet-install.sh
# Needs Putte.zip in the tablet's Download folder.
set -euo pipefail

DL="${PUTTE_DOWNLOAD:-/sdcard/Download}"
PKG_DIR="$HOME/putte_pkg"

cleanup() {
  rm -rf "$PKG_DIR" 2>/dev/null || true
}
trap cleanup EXIT

# ── Check Termux storage access ───────────────────────────────────────────
if ! ls "$DL" >/dev/null 2>&1; then
  echo "Termux can't see the Download folder yet."
  echo "Type termux-setup-storage, tap Allow, then run this again."
  exit 1
fi

# ── Locate the newest Putte*.zip BEFORE upgrading packages ────────────────
f=$(find "$DL" -maxdepth 2 -name 'Putte*.zip' -type f -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)
if [ -z "$f" ]; then
  echo "There's no Putte.zip in Download. Download it, then run this again."
  exit 1
fi

# ── Verify the zip before installing anything ─────────────────────────────
if ! unzip -t "$f" >/dev/null 2>&1; then
  echo "That zip couldn't be opened. Download Putte.zip again."
  exit 1
fi

echo "1/3  Installing Python and unzip (a few minutes the first time)..."
DEBIAN_FRONTEND=noninteractive pkg upgrade -y -o Dpkg::Options::=--force-confold
if ! pkg install -y python unzip termux-api; then
  echo "Note: termux-api didn't install. Only volume from the console needs it."
  pkg install -y python unzip || { echo "The packages didn't install. Check the Wi-Fi and run this again."; exit 1; }
fi

echo "2/3  Installing Putte from $f"
rm -rf "$PKG_DIR"
unzip -oq "$f" -d "$PKG_DIR"

# Resolve setup_tablet.sh dynamically (handles any top-level folder name)
SETUP=$(find "$PKG_DIR" -maxdepth 2 -name setup_tablet.sh -type f | head -1)
if [ -z "$SETUP" ]; then
  echo "setup_tablet.sh not found inside the zip. Download Putte.zip again."
  exit 1
fi

bash "$SETUP" --quiet --zip "$f"

echo "3/3  Starting the console - it finds the Putte bar on the Wi-Fi by itself."
echo "     Shortcut on the home screen: install Termux:Widget (F-Droid), long-press the home screen >"
echo "     Widgets > Termux:Widget > Termux shortcut > Putte."
exec bash "$HOME/putte/start.sh"
