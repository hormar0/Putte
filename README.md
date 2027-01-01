# Putte — the meeting room app

`PTE-CPH-01`. One app, two ways to run it.

## Who is Putte?
"Putte" was the nickname of **Eric Horning** — a father, grandfather, friend and colleague. The app carries his name. Read the full story and his memorial speech in [who-is-putte.md](who-is-putte.md).

## The tablet console (with the Lenovo)
On the tablet, Putte runs as the **console** for the Putte bar (the Lenovo by the TV). It finds the Lenovo on the Wi-Fi by itself, needs no certificate click-through, and installs as a proper app. If the Lenovo is off, it says so and connects by itself when it's back. Settings › This tablet shows the link and lets you type the address the TV shows if ever needed.

Install or update on the tablet exactly as below (`putte`, `putte-update`). Room settings (calendar link, PIN, room name) live on the Lenovo and are edited from the console's gear.

## New tablet as the console (complete installation)
1. Install **Termux** from F-Droid (the Play Store version is outdated). Optional: **Termux:API** from F-Droid, for volume from the console.
2. Put **Putte.zip** and **putte-tablet-install.sh** in the tablet's **Download** folder.
3. Open Termux and type, one at a time:
   ```
   termux-setup-storage
   bash /sdcard/Download/putte-tablet-install.sh
   ```
   (tap **Allow** after the first line). Putte installs, starts and opens the console in Chrome, and finds the bar on the Wi-Fi.
4. **Shortcut on the home screen:** install **Termux:Widget** from F-Droid, long-press the home screen › Widgets › Termux:Widget › **Termux shortcut** › **Putte**. Tapping it opens the console (and starts Putte if it isn't running). From then on: `putte` starts it, `putte-update` updates it.

## A. Everything on the Galaxy Tab (no computer)
To run Teams on the tablet itself instead, add `PUTTE_MODE=tablet` to `~/putte/putte.env` and run `putte` again.
The tablet is the console, the camera, the mic and the Teams device. It shows on the TV by cable or mirroring.

**Set up once, in Termux**
```
unzip -oq /sdcard/Download/Putte.zip -d ~/putte_pkg && bash ~/putte_pkg/Putte/setup_tablet.sh
```
After that, updating is one command: `putte-update`. It finds the newest Putte.zip anywhere in Download, installs it, and deletes the zip.

1. `putte` — starts it and opens the console. In Chrome: menu › **Add to Home screen**. From then on Putte is an app icon that opens full screen.
2. Tap the gear for **Settings**: room name, the Microsoft 365 app ID, then **Sign in** — the code shows on screen. Everything saves to `putte.env`. The ElevenLabs key comes from `~/portfolio/putte.env`.

**In the room**
- The Teams app is installed and signed in on the tablet.
- To the TV: USB-C to HDMI cable, or Smart View (screen mirroring) to the TV.
- Stand the tablet by the TV with the front camera facing the table. A USB-C speakerphone gives the best sound.
- Tap Join (or hold the ring: "join my next meeting") and the meeting opens in Teams. In the meeting, Teams' own buttons mute, switch the camera and leave.

**Commands:** `putte` start · `putte-stop` · `putte-log` · `putte-login` · `putte-update` (installs the newest Putte.zip from Download).
Volume from the console needs the Termux:API app.

## B. The Lenovo by the TV (the Putte bar)
The Lenovo runs Teams full screen on the TV with its camera and mic; the tablet is the console, with the mute ring, camera, raise hand and leave.
1. On the Lenovo: unzip Putte.zip, open the extracted **Putte** folder, and double-click **Install_Putte.bat** (it sits next to `putte_install.ps1`). It installs to `C:\putte`, adds desktop shortcuts, and starts Putte with Windows.
2. Double-click **Putte setup** once. Edge opens Teams: sign in with your work account, allow camera and mic, then press Enter in the setup window.
3. Double-click **Putte**. The TV shows the console address, e.g. `https://<lenovo-ip>:8770`.
4. On the tablet: open that address in Chrome, tap Advanced › Proceed once (the certificate is Putte's own), then menu › Add to Home screen.
5. On the Lenovo: Windows key + P › **Second screen only** puts everything on the TV; in Sound settings pick the TV as the speaker.

Updating: download Putte.zip and double-click **Putte update** on the desktop. It installs the newest Putte.zip from Downloads, restarts Putte and deletes the zip. Your settings stay. (The very first time, unzip and run Install_Putte.bat from the extracted Putte folder — that adds the Putte update shortcut.)

> **TODO (protocol):** Confirm whether `putte.py` serves HTTP, HTTPS (self-signed), or dual-protocol on port 8770. Docs currently reference `https://` for the LAN address while tablet scripts use `http://127.0.0.1` for loopback checks. Chrome requires HTTPS (secure context) for `getUserMedia`/mic and PWA install over a LAN IP. Verify on the Lenovo and align all URLs accordingly.

## Background photos (1.3.1)
The console and the TV show a real Unsplash photo behind the glass, one per time of day: dawn 05–09, day 09–17, dusk 17–21, night 21–05. The Lenovo fetches them with the same `UNSPLASH_ACCESS_KEY` as Putte Utsikt (from putte.env, or pasted in Settings › Background), keeps them in `data/`, and picks new ones every couple of days. Settings › Background › **New photos** fetches a fresh set now. Search terms can be changed with `PUTTE_UNSPLASH_DAWN` / `_DAY` / `_DUSK` / `_NIGHT` in putte.env. Without a key Putte shows its own four Unsplash photos, loaded straight from Unsplash.
Linux bar (later the N100): `./install_linux.sh`, then `~/putte/run.sh --setup` once.

## Microsoft 365 app registration
*Allow public client flows* on; delegated permissions **Calendars.Read**, **OnlineMeetings.ReadWrite** (Meet now) and **User.Read**. Consent is given at sign-in.

> **Note:** `app/ms365_setup.py` now requests only `Calendars.Read offline_access` by default. If `putte.py` also needs `OnlineMeetings.ReadWrite` or `User.Read`, set `MS365_SCOPES` in `putte.env` to include them.

## Laptops in the room (room audio)
Putte is the room's audio and camera. On a laptop in the room, join the same meeting in Teams and pick **Add this device** (same account as the Lenovo) or **Audio off** (anyone else): Teams keeps that laptop's mic and camera off, so there is no echo, and you can still share your screen to the TV. The console's **Share laptop** button shows these steps.

## Now, Day and Week
The switch in the top bar: **Now** shows the next meeting and the rest of today. **Day** is a timeline with a line for the time now; arrows or a swipe move a day. **Week** shows Monday to Sunday with today outlined; arrows or a swipe move a week. Tap any meeting for its details and Join.

## Your calendar from Outlook
No app or IT approval needed: in Outlook on the web go to Settings › Calendar › Shared calendars › **Publish a calendar**, choose **Can view all details**, Publish, and copy the **ICS** link into Putte's Settings › Calendar link. Putte reads it every few minutes, including repeating meetings and their Teams links. (If Publish isn't offered, your organisation has it switched off.)

> **SSRF note:** `app/icsfeed.py` blocks private/loopback/link-local/metadata addresses by default. If your calendar is published on a private LAN host, set `PUTTE_ICS_ALLOW_PRIVATE=1` in `putte.env`.

## Speaker notes (Claude + Google Docs)
Open any meeting (tap it in Now, Day or Week, or tap **Speaker notes** on the next meeting), add what you want to get across, and tap **Write speaker notes**. Claude drafts them from the invite and your points and saves a Google Doc in the **Putte speaker notes** folder of your Drive; the meeting then shows **Notes** everywhere, including on the TV. By voice: hold the ring and say "speaker notes: …".
Set up once: in Google Cloud (project `putte-speaker-notes`) turn on the **Google Drive API** and create an OAuth client of type **TVs and Limited Input devices**; paste its ID and secret in Settings › Google Docs and tap **Connect** (enter the code at google.com/device with your Google account). Putte only sees files it creates. The Claude key is `ANTHROPIC_API_KEY` in putte.env.

## Settings
Open it with the gear, the **Putte settings** icon on the Lenovo desktop, `putte-settings` on the tablet, or the address `/settings`. It reads and writes `putte.env`: room name and detail, calendar link, Microsoft 365, Google Docs, the language Putte listens for, room PIN, port, and (bar only) the TV browser. Port and TV browser changes take effect after **Restart Putte** on the same page. API keys stay in putte.env.

## When something goes wrong
The console says what happened and what to do, with a button for it (Sign in, Open Settings, Try again, Restart). **Settings › Recent problems** lists the last ones with a reference like `Ref 3f9a2c`; the same reference is in `data/putte.log` with the full detail. If Putte isn't running, the console says so and reconnects by itself. `putte` in Termux prints the reason if it can't start.

## Where things are
`data/putte.log` — what happened (application log). `data/run.log` — stdout/stderr from the tablet start script (rotated to `data/run.log.prev` on each start). `putte.env` — room settings. The Teams button selectors (bar mode) sit at the top of the Teams section in `putte.py`.

## Migrating from Kastrup
Older installations used `kastrup.env` as the config file. All installers now migrate automatically: if `kastrup.env` exists and `putte.env` does not, the old file is copied to `putte.env` and renamed to `kastrup.env.bak`. If both exist, `putte.env` wins and `kastrup.env` is left untouched.

The names `app/kastrup.py`, `KASTRUP_URL`, and `KASTRUP_PORT` are **intentionally kept** — they are shared with Hemvy's **Kastrup** tab (the same room view rendered inside the Hemvy dashboard). Do not rename them.

## Source code (this repo)
- `app/` — the Putte app code: `kastrup.py` (the room console view: today's meetings with Join, console iframe), `ms365_setup.py` (MS365 device-flow sign-in), `icsfeed.py` (published Outlook/Google .ics calendar reader). The same room view also exists as the **Kastrup** tab in Hemvy.
- Root installers: `Install_Putte.bat` / `putte_install.ps1` (Windows PC by the TV), `putte-tablet-install.sh` / `setup_tablet.sh` / `start_tablet.sh` (tablet console), `install_linux.sh`.
- `MEMORY.md` — the full memory dump about Putte only: what it is, ports, env keys, update flow, house rules.
- Building a release: create **Putte.zip** with a single top-level `Putte/` folder containing the root installers (`Install_Putte.bat`, `putte_install.ps1`, `putte-tablet-install.sh`, `setup_tablet.sh`, `start_tablet.sh`, `install_linux.sh`), the `app/` directory (`putte.py`, `kastrup.py`, `ms365_setup.py`, `icsfeed.py`, `putte.env.example`, `requirements.txt`, `static/`), and the `bin/` directory (`putte`, `putte-stop`, `putte-log`, `putte-login`, `putte-update`, `putte-settings`). Unzipping creates one clean `Putte/` folder. Never include `putte.env`, `data/`, or tokens.

### Missing from this repo (intentional)
The following files are referenced by installers and docs but are **not** in this repository. They live on the Lenovo / in the release zip and are verified separately:
- `putte.py` (main runtime)
- `putte.env.example` (config template)
- `requirements.txt` (pip dependencies)
- `Putte.bat`, `Putte_Setup.bat`, `Putte_Update.bat` (Windows shortcuts)
- `static/icon-192.png` (shortcut icon)
- `bin/putte`, `bin/putte-stop`, `bin/putte-log`, `bin/putte-login`, `bin/putte-update`, `bin/putte-settings` (tablet commands)

`data/putte.log` — what happened. `putte.env` — room settings. The Teams button selectors (bar mode) sit at the top of the Teams section in `putte.py`.


## Branch `putte-news`

This branch adds the full app code (`app/`, `bin/`) on top of the installers, with two changes in the console:

* **News tab** next to Now / Day / Week: business-news headlines from Reuters and CIO.com (`/api/news`, cached 5 minutes).
* **Click a meeting to open it directly in Teams** (Now list, Day timeline, Week grid): on the tablet it opens the Teams app at that meeting via deep link; on the bar it joins that meeting on the TV.

### Install from git on the bar PC (Windows)

```
git clone -b putte-news https://github.com/hormar0/Putte.git C:\putte-src
cd C:\putte-src
Install_Putte.bat
```

Copy `app/static/icon-192.png` and `icon-512.png` from your existing Kastrup.zip if the icons are missing (git here carries text files only).

## Branches and pull requests

* **`vibe/<topic>-d42cc3`** — every change is developed on its own `vibe/*` branch (e.g. `vibe/coderabbit-auto-review-d42cc3`) and sent in as a pull request from that branch. **We work from the `vibe` branches, not from `main`.**
* **`putte-news`** — the branch the bar PC installs and runs from (`update-putte.ps1` pulls `putte-news`); PRs from `vibe/*` branches are merged into it.
* **`main`** — public/docs branch only; do not run the app from it.

Every pull request **targeting `putte-news`** gets a **full CodeRabbit review automatically** — configured in [`.coderabbit.yaml`](.coderabbit.yaml) via `reviews.auto_review.enabled: true` and `reviews.auto_review.base_branches: ["^putte-news$"]` (PRs merge into `putte-news`, not the default branch `main`). CodeRabbit reviews need **no GitHub Actions workflow** — that refers to CodeRabbit reviews only, not to lint/test CI workflows. Markdown files are excluded so reviews focus on code. If a PR is ever opened outside the auto-review, comment `@coderabbitai full review` on it.
