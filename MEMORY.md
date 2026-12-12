# MEMORY — Putte (PTE-CPH-01) only

Everything about the Putte meeting-room app, in one file. Hemvy is a different
product (the private dashboard); this file is ONLY about Putte.

## What Putte is
- The meeting-room console for the **Putte bar** (the Lenovo by the TV), room **Kastrup**, unit `PTE-CPH-01`.
- One app, two ways to run it: the **Windows PC by the TV** (installed to `C:\putte`, port **8770**, autostarts with Windows, firewall rule `Putte-console` on TCP 8770) and the **tablet console** (Termux, `putte` / `putte-update` commands, finds the bar on Wi-Fi by itself).
- In the Hemvy dashboard, the same room view is the **Kastrup** tab — its code lives here in `app/kastrup.py`.

## Repo layout (this repo)
- `Install_Putte.bat` → runs `putte_install.ps1` (Windows PC installer)
- `putte_install.ps1` — installs to `C:\putte`: Python via winget (python.org fallback), pip requirements, playwright chromium (falls back to Edge), desktop shortcuts **Putte / Putte setup / Putte update**, Startup shortcut, port-8770 firewall rule, starts `putte.py` minimised. `putte.env` is copied from the example **only the first time, never overwritten**.
- `putte-tablet-install.sh`, `setup_tablet.sh`, `start_tablet.sh`, `install_linux.sh` — tablet/Linux installers (expect `Putte.zip` in Download).
- `app/` — the app source related to Putte:
  - `app/kastrup.py` — the room console view (today's meetings with Join buttons, console link/iframe on KASTRUP_PORT), extracted from Hemvy. Env: `KASTRUP_URL`, `KASTRUP_PORT` (default 8770).
  - `app/ms365_setup.py` — one-time Microsoft 365 device-flow sign-in (public Graph PowerShell client id, Calendars.Read only).
  - `app/icsfeed.py` — reads a published Outlook/Google .ics calendar (stdlib only).

## Update flow
- PC: download the newest `Putte.zip`, double-click **Putte update** on the desktop (it stops the running `putte.py`, unzips, restarts). Desktop shortcuts are recreated by the installer.
- Tablet: `putte-update` finds the newest `Putte.zip` in Download, installs it, deletes the zip.

## House rules (apply to Putte too)
- `putte.env` is NEVER in git or in Putte.zip (`.gitignore`d, chmod 600); the installer only seeds it from `putte.env.example` once. Back it up before reinstalling.
- The **.bat always lives in Downloads** — always double-click the one in Downloads.
- Sign-ins are browser-only (device code shown on screen); never paste tokens into a terminal.
- Keys that are central (ElevenLabs etc.) are set once per household, never in the web UI.

## Ports / addresses
- Console on the PC: **https://localhost:8770** (settings page; "Putte settings.url" on the desktop). LAN: `http://<pc-ip>:8770` — the tablet opens this.
- Hemvy dashboard (different app): port 8765.

## Who is Putte
Putte is named after **Eric Horning, Martin Horning's father** — "Putte" was his
nickname. The meeting room (Kastrup) and the console app carry his name. Origin story:
at Eric's memorial, the opening words included a poem about a light going out and
Cat Stevens' line that the songbird can sing on even while it is still dark — exactly
how Eric himself sang. (Full eulogy PDF is kept privately, NOT in this public repo.)
He also got Martin his first computer in **1986 — an MS-DOS 286 (Intel) — before any
of his friends had one**, and thereby started Martin's life with computers.

