#!/usr/bin/env bash
# Putte (PTE-CPH-01) - installer for the Linux bar (N100 mini-PC, Ubuntu/Debian desktop)
set -e
DST="$HOME/putte"
mkdir -p "$DST"
cp -r "$(cd "$(dirname "$0")" && pwd)/app/." "$DST/"
cd "$DST"
[ -f putte.env ] || cp putte.env.example putte.env
sudo apt-get install -y python3-venv cec-utils pulseaudio-utils || true
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install --with-deps chromium
cat > run.sh <<'RUN'
#!/usr/bin/env bash
cd "$(dirname "$0")" && exec .venv/bin/python putte.py "$@"
RUN
chmod +x run.sh
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/putte.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Putte
Exec=$DST/run.sh
X-GNOME-Autostart-enabled=true
DESK
echo "Putte installed in $DST. Edit putte.env, run '$DST/run.sh --setup' once, then log out and in (it starts by itself)."
