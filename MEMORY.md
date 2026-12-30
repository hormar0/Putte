# MEMORY — Putte (PTE-CPH-01) only

Everything about the Putte meeting-room app, in one file. Hemvy is a different
product (the private dashboard); this file is ONLY about Putte.

## What Putte is
- The meeting-room console for the **Putte bar** (the Lenovo by the TV), room **Kastrup**, unit `PTE-CPH-01`.
- One app, two ways to run it: the **Windows PC by the TV** (installed to `C:\putte`, port **8770**, autostarts with Windows, firewall rule `Putte-console` on TCP 8770 restricted to Private profile + LocalSubnet) and the **tablet console** (Termux, `putte` / `putte-update` commands, finds the bar on Wi-Fi by itself).
- In the Hemvy dashboard, the same room view is the **Kastrup** tab — its code lives here in `app/kastrup.py`.

## Repo layout (this repo)
- `Install_Putte.bat` → runs `putte_install.ps1` (Windows PC installer). Lives inside the extracted `Putte/` folder next to `putte_install.ps1` — NOT standalone in Downloads.
- `putte_install.ps1` — installs to `C:\putte`: Python via winget (fail with instructions if unavailable), local `.venv` for pip requirements, playwright chromium (falls back to Edge), desktop shortcuts **Putte / Putte setup / Putte update** (only for .bat files that exist), Startup shortcut, firewall rule restricted to Private+LocalSubnet, starts `putte.py` minimised and polls `/api/ping`. `putte.env` is copied from the example **only the first time, never overwritten**. Migrates `kastrup.env` → `putte.env` (keeping `kastrup.env.bak`). Restricts NTFS ACLs on env files.
- `putte-tablet-install.sh`, `setup_tablet.sh`, `start_tablet.sh`, `install_linux.sh` — tablet/Linux installers (expect `Putte.zip` in Download). All use `set -euo pipefail`, validate source files before modifying the destination, stop running instances via PID file, and migrate `kastrup.env` → `putte.env`.
- `app/` — the app source related to Putte:
  - `app/kastrup.py` — the room console view (today's meetings with Join buttons, console link/iframe on KASTRUP_PORT), extracted from Hemvy. Env: `KASTRUP_URL`, `KASTRUP_PORT` (default 8770). **Names intentionally kept** — shared with Hemvy's Kastrup tab.
  - `app/ms365_setup.py` — one-time Microsoft 365 device-flow sign-in (public Graph PowerShell client id, `Calendars.Read offline_access` only by default; override with `MS365_SCOPES`). Token written atomically with mode 0o600. Polling bounded by `expires_in`.
  - `app/icsfeed.py` — reads a published Outlook/Google .ics calendar (stdlib only). SSRF protection: blocks private/loopback/link-local/metadata addresses unless `PUTTE_ICS_ALLOW_PRIVATE=1`. User-Agent: `Putte/1.3.1`.

## Update flow
- PC: download the newest `Putte.zip`, double-click **Putte update** on the desktop (it stops the running `putte.py`, unzips, restarts). Desktop shortcuts are recreated by the installer.
- Tablet: `putte-update` finds the newest `Putte.zip` in Download, installs it, deletes only that zip.

## House rules (apply to Putte too)
- `putte.env` is NEVER in git or in Putte.zip (`.gitignore`d, chmod 600); the installer only seeds it from `putte.env.example` once. Back it up before reinstalling.
- **Install_Putte.bat lives inside the extracted `Putte/` folder** next to `putte_install.ps1`. After unzipping Putte.zip, open the `Putte/` folder and double-click `Install_Putte.bat` from there. Do NOT move the .bat to Downloads separately.
- Sign-ins are browser-only (device code shown on screen); never paste tokens into a terminal.
- Keys that are central (ElevenLabs etc.) are set once per household, never in the web UI.

## Environment file migration
- Canonical env file: `putte.env` (was `kastrup.env` in older installations).
- All installers migrate automatically: `kastrup.env` → `putte.env` (old file kept as `kastrup.env.bak`).
- If both exist, `putte.env` wins and `kastrup.env` is left untouched (warning printed).
- `KASTRUP_URL` and `KASTRUP_PORT` env **variable names** are intentionally unchanged (shared with Hemvy).

## Ports / addresses
- Console on the PC: **https://localhost:8770** (settings page; "Putte settings.url" on the desktop). LAN: `http://<pc-ip>:8770` — the tablet opens this.
- Hemvy dashboard (different app): port 8765.

### Protocol discrepancy — TODO: verify against putte.py on the Lenovo

The docs and scripts disagree on whether port 8770 serves HTTP, HTTPS, or both:

| Source | Protocol used |
|--------|--------------|
| `README.md` (Lenovo section) | `https://<lenovo-ip>:8770` |
| `putte_install.ps1` (settings.url) | `https://localhost:$port/settings` |
| `setup_tablet.sh` / `start_tablet.sh` (ping + open) | `http://127.0.0.1:$PORT` |
| `app/kastrup.py` (iframe data-src) | `http://127.0.0.1:{port}/?embed=1` |

`putte.py` is not in this repo, so the actual bind behavior cannot be verified here.
Before aligning URLs, confirm on the Lenovo:

1. Does `putte.py` serve HTTPS with a self-signed cert on all interfaces, or
   HTTP on LAN + HTTPS on loopback (dual), or plain HTTP everywhere?
2. If HTTPS-only: update `setup_tablet.sh`, `start_tablet.sh`, and `app/kastrup.py`
   to use `https://` for ping and iframe. Chrome requires a secure context
   (HTTPS or localhost) for `getUserMedia` and PWA install over the LAN IP.
3. If dual: document both clearly. Keep `http://127.0.0.1:$PORT` for loopback
   ping only if loopback actually answers HTTP.
4. If HTTP-only on LAN: the tablet console cannot use mic/voice or PWA install
   over the LAN IP in Chrome — those require HTTPS. Document this limitation.

## Log files
- `data/putte.log` — application log (what happened, error references like `Ref 3f9a2c`).
- `data/run.log` — stdout/stderr from the tablet start script. Rotated to `data/run.log.prev` on each start.
- `data/putte.pid` — PID file for the running tablet instance (used for clean stop/restart).

## Release zip layout
```
Putte.zip:
└── Putte/
    ├── Install_Putte.bat
    ├── putte_install.ps1
    ├── putte-tablet-install.sh
    ├── setup_tablet.sh
    ├── start_tablet.sh
    ├── install_linux.sh
    ├── app/
    │   ├── putte.py              (not in this repo — lives on Lenovo/release zip)
    │   ├── kastrup.py
    │   ├── ms365_setup.py
    │   ├── icsfeed.py
    │   ├── putte.env.example     (not in this repo)
    │   ├── requirements.txt      (not in this repo)
    │   └── static/
    │       └── icon-192.png      (not in this repo)
    └── bin/
        ├── putte                 (not in this repo)
        ├── putte-stop            (not in this repo)
        ├── putte-log             (not in this repo)
        ├── putte-login           (not in this repo)
        ├── putte-update          (not in this repo)
        └── putte-settings        (not in this repo)
```

## Who is Putte
Putte is named after **Eric Horning, Martin Horning's father** — "Putte" was his
nickname. The meeting room (Kastrup) and the console app carry his name. Origin story:
at Eric's memorial, the opening words included a poem about a light going out and
Cat Stevens' line that the songbird can sing on even while it is still dark — exactly
how Eric himself sang. (Full eulogy PDF is kept privately, NOT in this public repo.)
He also got Martin his first computer in **1986 — an MS-DOS 286 (Intel) — before any
of his friends had one**, and thereby started Martin's life with computers.
