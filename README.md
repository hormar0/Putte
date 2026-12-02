# Kastrup — the Putte meeting room

`PTE-CPH-01`. One app, two ways to run it.

## The tablet console (with the Lenovo)
On the tablet, Kastrup runs as the **console** for the Kastrup bar (the Lenovo by the TV). It finds the Lenovo on the Wi-Fi by itself, needs no certificate click-through, and installs as a proper app. If the Lenovo is off, it says so and connects by itself when it's back. Settings › This tablet shows the link and lets you type the address the TV shows if ever needed.

Install or update on the tablet exactly as below (`kastrup`, `kastrup-update`). Room settings (calendar link, PIN, room name) live on the Lenovo and are edited from the console's gear.

## New tablet as the console (complete installation)
1. Install **Termux** from F-Droid (the Play Store version is outdated). Optional: **Termux:API** from F-Droid, for volume from the console.
2. Put **Kastrup.zip** and **kastrup-tablet-install.sh** in the tablet's **Download** folder.
3. Open Termux and type, one at a time:
   ```
   termux-setup-storage
   bash /sdcard/Download/kastrup-tablet-install.sh
   ```
   (tap **Allow** after the first line). Kastrup installs, starts and opens the console in Chrome, and finds the bar on the Wi-Fi.
4. **Shortcut on the home screen:** install **Termux:Widget** from F-Droid, long-press the home screen › Widgets › Termux:Widget › **Termux shortcut** › **Kastrup**. Tapping it opens the console (and starts Kastrup if it isn't running). From then on: `kastrup` starts it, `kastrup-update` updates it.

## A. Everything on the Galaxy Tab (no computer)
To run Teams on the tablet itself instead, add `KASTRUP_MODE=tablet` to `~/kastrup/kastrup.env` and run `kastrup` again.
The tablet is the console, the camera, the mic and the Teams device. It shows on the TV by cable or mirroring.

**Set up once, in Termux**
```
unzip -oq /sdcard/Download/Kastrup.zip -d ~/kastrup_pkg && bash ~/kastrup_pkg/Kastrup/setup_tablet.sh
```
After that, updating is one command: `kastrup-update`. It finds the newest Kastrup.zip anywhere in Download, installs it, and deletes the zip.

1. `kastrup` — starts it and opens the console. In Chrome: menu › **Add to Home screen**. From then on Kastrup is an app icon that opens full screen.
2. Tap the gear for **Settings**: room name, the Microsoft 365 app ID, then **Sign in** — the code shows on screen. Everything saves to `kastrup.env`. The ElevenLabs key comes from `~/portfolio/putte.env`.

**In the room**
- The Teams app is installed and signed in on the tablet.
- To the TV: USB-C to HDMI cable, or Smart View (screen mirroring) to the TV.
- Stand the tablet by the TV with the front camera facing the table. A USB-C speakerphone gives the best sound.
- Tap Join (or hold the ring: "join my next meeting") and the meeting opens in Teams. In the meeting, Teams' own buttons mute, switch the camera and leave.

**Commands:** `kastrup` start · `kastrup-stop` · `kastrup-log` · `kastrup-login` · `kastrup-update` (installs the newest Kastrup.zip from Download).
Volume from the console needs the Termux:API app.

## B. The Lenovo by the TV (the Kastrup bar)
The Lenovo runs Teams full screen on the TV with its camera and mic; the tablet is the console, with the mute ring, camera, raise hand and leave.
1. On the Lenovo: unzip Kastrup.zip and double-click **Install_Kastrup.bat**. It installs to `C:\kastrup`, adds desktop shortcuts, and starts Kastrup with Windows.
2. Double-click **Kastrup setup** once. Edge opens Teams: sign in with your work account, allow camera and mic, then press Enter in the setup window.
3. Double-click **Kastrup**. The TV shows the console address, e.g. `https://192.168.50.59:8770`.
4. On the tablet: open that address in Chrome, tap Advanced › Proceed once (the certificate is Kastrup's own), then menu › Add to Home screen.
5. On the Lenovo: Windows key + P › **Second screen only** puts everything on the TV; in Sound settings pick the TV as the speaker.

Updating: download Kastrup.zip and double-click **Kastrup update** on the desktop. It installs the newest Kastrup.zip from Downloads, restarts Kastrup and deletes the zip. Your settings stay. (The very first time, unzip and run Install_Kastrup.bat — that adds the Kastrup update shortcut.)

## Background photos (1.3.1)
The console and the TV show a real Unsplash photo behind the glass, one per time of day: dawn 05–09, day 09–17, dusk 17–21, night 21–05. The Lenovo fetches them with the same `UNSPLASH_ACCESS_KEY` as Putte Utsikt (from putte.env, or pasted in Settings › Background), keeps them in `data/`, and picks new ones every couple of days. Settings › Background › **New photos** fetches a fresh set now. Search terms can be changed with `KASTRUP_UNSPLASH_DAWN` / `_DAY` / `_DUSK` / `_NIGHT` in kastrup.env. Without a key Kastrup shows its own four Unsplash photos, loaded straight from Unsplash.
Linux bar (later the N100): `./install_linux.sh`, then `~/kastrup/run.sh --setup` once.

## Microsoft 365 app registration
*Allow public client flows* on; delegated permissions **Calendars.Read**, **OnlineMeetings.ReadWrite** (Meet now) and **User.Read**. Consent is given at sign-in.

## Laptops in the room (room audio)
Kastrup is the room's audio and camera. On a laptop in the room, join the same meeting in Teams and pick **Add this device** (same account as the Lenovo) or **Audio off** (anyone else): Teams keeps that laptop's mic and camera off, so there is no echo, and you can still share your screen to the TV. The console's **Share laptop** button shows these steps.

## Now, Day and Week
The switch in the top bar: **Now** shows the next meeting and the rest of today. **Day** is a timeline with a line for the time now; arrows or a swipe move a day. **Week** shows Monday to Sunday with today outlined; arrows or a swipe move a week. Tap any meeting for its details and Join.

## Your calendar from Outlook
No app or IT approval needed: in Outlook on the web go to Settings › Calendar › Shared calendars › **Publish a calendar**, choose **Can view all details**, Publish, and copy the **ICS** link into Kastrup's Settings › Calendar link. Kastrup reads it every few minutes, including repeating meetings and their Teams links. (If Publish isn't offered, your organisation has it switched off.)

## Speaker notes (Claude + Google Docs)
Open any meeting (tap it in Now, Day or Week, or tap **Speaker notes** on the next meeting), add what you want to get across, and tap **Write speaker notes**. Claude drafts them from the invite and your points and saves a Google Doc in the **Kastrup speaker notes** folder of your Drive; the meeting then shows **Notes** everywhere, including on the TV. By voice: hold the ring and say "speaker notes: …".
Set up once: in Google Cloud (project putte-speaker) turn on the **Google Drive API** and create an OAuth client of type **TVs and Limited Input devices**; paste its ID and secret in Settings › Google Docs and tap **Connect** (enter the code at google.com/device with your programadvisors.eu account). Kastrup only sees files it creates. The Claude key is `ANTHROPIC_API_KEY` in putte.env.

## Settings
Open it with the gear, the **Kastrup settings** icon on the Lenovo desktop, `kastrup-settings` on the tablet, or the address `/settings`. It reads and writes `kastrup.env`: room name and detail, calendar link, Microsoft 365, Google Docs, the language Putte listens for, room PIN, port, and (bar only) the TV browser. Port and TV browser changes take effect after **Restart Kastrup** on the same page. API keys stay in putte.env.

## When something goes wrong
The console says what happened and what to do, with a button for it (Sign in, Open Settings, Try again, Restart). **Settings › Recent problems** lists the last ones with a reference like `Ref 3f9a2c`; the same reference is in `data/kastrup.log` with the full detail. If Kastrup isn't running, the console says so and reconnects by itself. `kastrup` in Termux prints the reason if it can't start.

## Where things are
`data/kastrup.log` — what happened. `kastrup.env` — room settings. The Teams button selectors (bar mode) sit at the top of the Teams section in `kastrup.py`.
