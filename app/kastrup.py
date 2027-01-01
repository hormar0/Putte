#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Putte (PTE-CPH-01) - meeting-room bar software v0.1.

Runs on the computer beside the TV. It
  * serves the touch console to any tablet on the network  (https://<this-pc>:8770)
  * shows an idle screen on the TV with the clock and the next meeting
  * reads today's meetings from Microsoft 365
  * drives Teams full screen on the TV: join, mute, camera, raise hand, leave
  * takes voice from the ring on the console (ElevenLabs speech-to-text)

  python kastrup.py            run Putte
  python kastrup.py --setup    one-time sign-in: Microsoft 365 calendar, then Teams on the TV
"""
import base64
import collections
import datetime as dt
import errno
import http.server
import http.cookiejar
import ipaddress
import json
import logging
import logging.handlers
import os
import platform
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
import email.utils
import xml.etree.ElementTree as ET

VERSION = "1.49"
HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = platform.system() == "Windows"
ANDROID = bool(os.environ.get("TERMUX_VERSION")) or os.path.isdir("/data/data/com.termux/files")
DATA = os.path.join(HERE, "data")
os.makedirs(DATA, exist_ok=True)


# ---------------------------------------------------------------- config

def _load_env_file(path, override):
    for line in open(path, encoding="utf-8-sig", errors="ignore"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if v[:1] in ("'", '"'):
            end = v.find(v[0], 1)
            v = v[1:end] if end > 0 else v[1:]
        else:
            v = v.split(" #", 1)[0].strip()
        if k and (override or k not in os.environ):
            os.environ[k] = v


STARTUP_NOTES = []


def load_env():
    """putte.env first (shared keys), then kastrup.env for room settings."""
    for p in (os.environ.get("PUTTE_ENV", ""),
              r"C:\putte speaker\config\putte.env",
              os.path.expanduser("~/putte/config/putte.env"),
              os.path.expanduser("~/portfolio/putte.env"),
              os.path.join(HERE, "..", "config", "putte.env")):
        if p and os.path.isfile(p):
            try:
                _load_env_file(p, override=False)
            except OSError as e:
                STARTUP_NOTES.append("could not read %s: %s" % (p, e))
            break
    own = os.path.join(HERE, "kastrup.env")
    if os.path.isfile(own):
        try:
            _load_env_file(own, override=True)
        except OSError as e:
            STARTUP_NOTES.append("could not read kastrup.env (%s) - using defaults" % e)


load_env()




def cfg(key, default=""):
    return os.environ.get(key, default)


ROOM = cfg("KASTRUP_ROOM_NAME") or "Man Cave"
ROOM_DETAIL = cfg("KASTRUP_ROOM_DETAIL", "")
try:
    PORT = int(cfg("KASTRUP_PORT", "8770"))
    if not 1024 <= PORT <= 65535:
        raise ValueError(PORT)
except ValueError:
    STARTUP_NOTES.append("KASTRUP_PORT %r isn't a usable port - using 8770" % cfg("KASTRUP_PORT"))
    PORT = 8770
# bar: the computer by the TV runs Teams.  console: a tablet that drives a bar.  tablet: everything on one tablet.
MODE = cfg("KASTRUP_MODE", "console" if ANDROID else "bar")
PIN = cfg("KASTRUP_PIN", "")
HEADLESS = cfg("KASTRUP_HEADLESS") == "1"
WINDOWED = cfg("KASTRUP_WINDOWED") == "1"
NO_BROWSER = cfg("KASTRUP_NO_BROWSER") == "1"
CLIENT_ID = next((cfg(k) for k in ("MS365_CLIENT_ID", "MSGRAPH_CLIENT_ID", "GRAPH_CLIENT_ID", "AZURE_CLIENT_ID") if cfg(k)), "")
TENANT = cfg("MS365_TENANT_ID", cfg("MS365_TENANT", "organizations"))
SCOPES = ["Calendars.Read", "OnlineMeetings.ReadWrite", "User.Read"]
ELEVEN = cfg("ELEVENLABS_API_KEY")
PROFILE = os.path.join(DATA, "browser-profile")
TOKEN = os.path.join(DATA, "ms365_token.json")
TEAMS_PACKAGE = "com.microsoft.teams"
LOG = os.path.join(DATA, "kastrup.log")
VIDEO_SOURCES = {"reuters": {"name": "Reuters", "url": cfg("KASTRUP_VIDEO_URL", "https://www.reuters.com/video/home/")}}
SCHEME = "http"

# ---------------------------------------------------------------- logging

logger = logging.getLogger("kastrup")
logger.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
try:
    _fh = logging.handlers.RotatingFileHandler(LOG, maxBytes=1000000, backupCount=3, encoding="utf-8")
    _fh.setFormatter(_fmt)
    logger.addHandler(_fh)
except OSError as _e:
    print("Putte cannot write its log in %s: %s" % (DATA, _e))
_sh = logging.StreamHandler(sys.stdout)
_sh.setFormatter(_fmt)
logger.addHandler(_sh)


def log(msg, level=logging.INFO):
    logger.log(level, msg)


def warn(msg):
    logger.warning(msg)


# ---------------------------------------------------------------- errors
# Every failure the console can see is a PutteError: a code, a plain message, what to do next.

ERRORS = {
    "offline": ("Putte can't reach the internet.", "Check the Wi-Fi on this device, then try again.", 503),
    "ms365_not_set": ("Microsoft 365 isn't set up yet.", "Add the app ID in Settings, then sign in.", 409),
    "ms365_signin": ("Microsoft 365 needs you to sign in again.", "Open Settings and tap Sign in.", 401),
    "ms365_permission": ("Microsoft 365 didn't allow that.", "The app registration needs %s. Add it, then sign in again.", 403),
    "ms365_busy": ("Microsoft 365 asked Putte to slow down.", "Try again in a minute.", 429),
    "ms365_down": ("Microsoft 365 isn't answering right now.", "Try again in a moment.", 502),
    "ms365_error": ("Microsoft 365 turned the request down.", "The details are in the log.", 502),
    "voice_not_set": ("Voice isn't set up.", "Add ELEVENLABS_API_KEY to putte.env.", 409),
    "voice_key": ("ElevenLabs didn't accept the key.", "Check ELEVENLABS_API_KEY in putte.env.", 401),
    "voice_quota": ("ElevenLabs is busy or out of speech-to-text credit.", "Try again later, or check the ElevenLabs plan.", 429),
    "voice_empty": ("Putte didn't hear anything.", "Hold the ring while you speak.", 400),
    "voice_down": ("Speech-to-text isn't answering.", "Try again in a moment.", 502),
    "teams_signin": ("Teams wanted a sign-in that wasn't finished.", "Join again and sign in on the Lenovo when Teams asks. Choose Yes to stay signed in.", 409),
    "teams_join": ("Teams didn't open the meeting.", "Try again. The step that stopped is in the log.", 502),
    "teams_control": ("That Teams button isn't on screen right now.", "Use the controls on the TV, or try again.", 409),
    "browser_down": ("The TV browser isn't running.", "Restart Putte from Settings.", 503),
    "busy": ("The room is still busy with the last step.", "Try again in a moment.", 409),
    "no_meeting": ("That meeting is no longer in today's calendar.", "The list refreshes every minute.", 404),
    "no_link": ("This meeting has no Teams link.", "Use Join with meeting ID, or ask for a Teams invite.", 409),
    "sample": ("That's a sample meeting.", "Sign in to Microsoft 365 in Settings to see your real meetings.", 409),
    "bad_id": ("That meeting ID is too short.", "Enter the full meeting ID from the invite.", 400),
    "tv_power": ("TV power needs an HDMI-CEC adapter on the bar.", "", 409),
    "bar_offline": ("The console can't reach the Putte bar.", "Check that the Lenovo is on and on the same Wi-Fi. Putte keeps looking.", 502),
    "bar_not_found": ("No Putte bar answered at that address.", "Check the address the TV shows, then try again.", 404),
    "google_not_set": ("Google Docs isn't set up yet.", "Add the Google client ID and secret in Settings, then tap Connect.", 409),
    "google_signin": ("Google Docs isn't connected.", "Open Settings and tap Connect under Google Docs.", 401),
    "google_error": ("Google Docs turned the request down.", "The details are in the log.", 502),
    "notes_no_key": ("Speaker notes need the Claude key.", "Add ANTHROPIC_API_KEY to putte.env on this computer.", 409),
    "notes_error": ("Claude didn't finish the speaker notes this time.", "Try again in a moment.", 502),
    "ics_error": ("Putte couldn't read the calendar link.", "Check the link in Settings. If you published it again in Outlook, copy the new one.", 502),
    "tv_error": ("The TV didn't answer the power command.", "Check the HDMI-CEC adapter and cable.", 502),
    "settings": ("%s", "", 400),
    "settings_file": ("Putte couldn't save kastrup.env.", "Check that the file isn't open elsewhere and the folder is writable.", 500),
    "pin": ("This console needs the room PIN.", "", 401),
    "bad_request": ("Putte didn't understand that request.", "Reload the console.", 400),
    "too_large": ("That recording was too long.", "Keep voice commands to a few seconds.", 413),
    "not_found": ("There's nothing at that address.", "", 404),
    "internal": ("Something went wrong inside Putte.", "It's in the log as %s.", 500),
}


class PutteError(Exception):
    def __init__(self, code, arg=None, detail=""):
        message, hint, status = ERRORS.get(code, ERRORS["internal"])
        if arg is not None:
            if "%s" in message:
                message = message % arg
            if "%s" in hint:
                hint = hint % arg
        self.id = uuid.uuid4().hex[:6]
        if code == "internal" and "%s" in hint:
            hint = hint % self.id
        super().__init__(message)
        self.code, self.message, self.hint, self.status, self.detail = code, message, hint, status, detail
        self.at = time.time()

    def to_dict(self):
        return {"code": self.code, "message": self.message, "hint": self.hint, "id": self.id, "at": self.at}


RECENT = collections.deque(maxlen=40)
_recent_lock = threading.Lock()


def record(err, where=""):
    """Log an error once and keep it for the Settings > Recent problems list."""
    if getattr(err, "_recorded", False):
        return err
    err._recorded = True
    level = logging.ERROR if err.status >= 500 else logging.WARNING
    logger.log(level, "[%s] %s: %s%s%s" % (err.id, err.code, err.message, " | " + err.detail if err.detail else "", " (" + where + ")" if where else ""))
    with _recent_lock:
        RECENT.appendleft(dict(err.to_dict(), where=where))
    return err


def as_kastrup_error(exc, where=""):
    """Anything unexpected becomes 'internal' with a reference id; the traceback goes to the log."""
    if isinstance(exc, PutteError):
        return record(exc, where)
    err = PutteError("internal")
    err.detail = "%s: %s" % (type(exc).__name__, exc)
    logger.error("[%s] unexpected error in %s\n%s" % (err.id, where or "kastrup",
                 "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip()))
    err._recorded = True
    with _recent_lock:
        RECENT.appendleft(dict(err.to_dict(), where=where))
    return err


class HttpFailure(Exception):
    def __init__(self, status, body):
        super().__init__("HTTP %s" % status)
        self.status, self.body = status, body


def http_json(req, timeout=20, retries=2):
    """urlopen with retries for throttling, server errors and dropped connections."""
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:400]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                try:
                    wait = float(e.headers.get("Retry-After") or 0)
                except ValueError:
                    wait = 0
                time.sleep(min(wait or 1.5 * (attempt + 1), 8))
                continue
            raise HttpFailure(e.code, body)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError) as e:
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise PutteError("offline", detail="%s: %s" % (req.full_url.split("?")[0], getattr(e, "reason", e)))
        except ValueError as e:
            raise HttpFailure(200, "not JSON: %s" % e)


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


# ---------------------------------------------------------------- Microsoft 365

class Graph:
    """Microsoft 365 over plain HTTPS (device-code sign-in + refresh token). Stdlib only, so it runs in Termux."""
    AUTH = "https://login.microsoftonline.com/%s/oauth2/v2.0/" % TENANT
    SCOPE = "offline_access " + " ".join(SCOPES)

    def __init__(self):
        self.lock = threading.Lock()
        try:
            self.tok = json.load(open(TOKEN, encoding="utf-8"))
        except Exception:
            self.tok = {}

    @property
    def ready(self):
        return bool(CLIENT_ID and self.tok.get("refresh_token"))

    def _post(self, endpoint, data):
        """Sign-in endpoint. OAuth errors come back as JSON bodies; network trouble raises 'offline'."""
        req = urllib.request.Request(self.AUTH + endpoint, data=urllib.parse.urlencode(data).encode(), method="POST")
        try:
            return http_json(req, timeout=20, retries=1)
        except HttpFailure as e:
            try:
                return json.loads(e.body or "{}")
            except ValueError:
                return {"error": "http_%s" % e.status, "error_description": e.body[:160]}

    def _store(self, r):
        self.tok = {"access_token": r["access_token"],
                    "refresh_token": r.get("refresh_token", self.tok.get("refresh_token")),
                    "expires_at": time.time() + int(r.get("expires_in", 3600))}
        try:
            tmp = TOKEN + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.tok, f)
            os.replace(tmp, TOKEN)
        except OSError as e:
            warn("could not save the Microsoft 365 sign-in (%s); it lasts until Putte restarts" % e)

    def token(self, force=False):
        if not CLIENT_ID:
            raise PutteError("ms365_not_set")
        if not self.tok.get("refresh_token"):
            raise PutteError("ms365_signin")
        with self.lock:
            if not force and self.tok.get("access_token") and self.tok.get("expires_at", 0) > time.time() + 120:
                return self.tok["access_token"]
            r = self._post("token", {"grant_type": "refresh_token", "client_id": CLIENT_ID,
                                     "refresh_token": self.tok["refresh_token"], "scope": self.SCOPE})
            if "access_token" in r:
                self._store(r)
                return r["access_token"]
            err = r.get("error", "")
            desc = (r.get("error_description") or err)[:200]
            if err in ("invalid_grant", "interaction_required", "invalid_client", "unauthorized_client"):
                self.tok = {}
                try:
                    os.remove(TOKEN)
                except OSError:
                    pass
                raise PutteError("ms365_signin", detail=desc)
            raise PutteError("ms365_down", detail=desc)

    def _poll_flow(self, f):
        interval, end = int(f.get("interval", 5)), time.time() + int(f.get("expires_in", 900))
        while time.time() < end:
            time.sleep(interval)
            r = self._post("token", {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                     "client_id": CLIENT_ID, "device_code": f["device_code"]})
            if "access_token" in r:
                self._store(r)
                self._who = None
                _mcache["at"] = 0.0
                return True, None
            err = r.get("error")
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += 5
                continue
            return False, r.get("error_description") or err
        return False, "The sign-in code expired. Start the sign-in again."

    def begin(self):
        """Start a sign-in from the console; the code shows on screen."""
        if not CLIENT_ID:
            raise PutteError("ms365_not_set")
        f = self._post("devicecode", {"client_id": CLIENT_ID, "scope": self.SCOPE})
        if "device_code" not in f:
            desc = (f.get("error_description") or f.get("error") or "no answer")[:200]
            if f.get("error") in ("invalid_client", "unauthorized_client") or "AADSTS700016" in desc:
                raise PutteError("settings", "Microsoft 365 doesn't know that app ID. Check it in Settings.", detail=desc)
            if "AADSTS7000218" in desc:
                raise PutteError("settings", "Turn on 'Allow public client flows' in the app registration, then sign in.", detail=desc)
            raise PutteError("ms365_error", detail=desc)
        self.pending = {"code": f["user_code"], "url": f.get("verification_uri") or "https://microsoft.com/devicelogin",
                        "expires": time.time() + int(f.get("expires_in", 900)), "error": None}

        def wait(flow, pend):
            try:
                ok, err = self._poll_flow(flow)
            except PutteError as e:
                ok, err = False, "%s %s" % (record(e, "sign-in").message, e.hint)
            except Exception as e:
                ok, err = False, as_kastrup_error(e, "sign-in").message
            if ok:
                log("Microsoft 365 signed in from the console")
                if self.pending is pend:
                    self.pending = None
            else:
                pend["error"] = err
        threading.Thread(target=wait, args=(f, self.pending), daemon=True).start()
        return self.pending

    def who(self):
        if not self.ready:
            return None
        if getattr(self, "_who", None) is None:
            try:
                me = self.call("GET", "/me?$select=displayName,mail,userPrincipalName")
                self._who = me.get("displayName") or me.get("mail") or me.get("userPrincipalName") or ""
            except PutteError as e:
                record(e, "who is signed in")
                return ""
        return self._who

    def status(self):
        pend = getattr(self, "pending", None)
        if pend and pend["expires"] < time.time():
            pend = self.pending = None
        return {"signedIn": self.ready, "account": self.who() if self.ready else None, "pending": pend}

    def signout(self):
        self.tok, self._who, self.pending = {}, None, None
        if os.path.exists(TOKEN):
            os.remove(TOKEN)
        _mcache["at"], _mcache["items"] = 0.0, []
        _rcache.clear()

    def login(self):
        if not CLIENT_ID:
            print("Add MS365_CLIENT_ID to kastrup.env (the same app as ms365_setup.py) and run this again.")
            return False
        try:
            f = self._post("devicecode", {"client_id": CLIENT_ID, "scope": self.SCOPE})
        except PutteError as e:
            print("Microsoft 365 sign-in could not start: %s %s" % (e.message, e.hint))
            return False
        if "device_code" not in f:
            print("Microsoft 365 sign-in could not start:", f.get("error_description") or f)
            return False
        print("\n" + f.get("message", "Go to %s and enter %s" % (f.get("verification_uri"), f.get("user_code"))) + "\n")
        try:
            ok, err = self._poll_flow(f)
        except PutteError as e:
            ok, err = False, "%s %s" % (e.message, e.hint)
        print("Microsoft 365 is signed in. Your meetings show on the console." if ok else "Microsoft 365 sign-in stopped: %s" % err)
        return ok

    def call(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        for attempt in (1, 2):
            h = {"Authorization": "Bearer " + self.token(force=attempt == 2), "Content-Type": "application/json"}
            h.update(headers or {})
            req = urllib.request.Request("https://graph.microsoft.com/v1.0" + path, data=data, headers=h, method=method)
            try:
                return http_json(req)
            except HttpFailure as e:
                if e.status == 401 and attempt == 1:
                    continue  # token went stale early: refresh once and retry
                if e.status == 401:
                    raise PutteError("ms365_signin", detail=e.body)
                if e.status == 403:
                    perm = "OnlineMeetings.ReadWrite" if "onlineMeetings" in path else "Calendars.Read" if "calendar" in path else "User.Read"
                    raise PutteError("ms365_permission", perm, detail=e.body)
                if e.status == 429:
                    raise PutteError("ms365_busy", detail=e.body)
                if e.status >= 500:
                    raise PutteError("ms365_down", detail="%s %s" % (e.status, e.body))
                raise PutteError("ms365_error", detail="%s %s %s" % (e.status, path.split("?")[0], e.body))


graph = Graph()

UTC = dt.timezone.utc


def _iso(d):
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s):
    return dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)


_samples = []


def sample_meetings():
    if not _samples:
        now = dt.datetime.now(UTC).replace(second=0, microsecond=0)

        def q(mins):
            d = now + dt.timedelta(minutes=mins)
            return d.replace(minute=(d.minute // 15) * 15)
        rows = [("Weekly sync", now + dt.timedelta(minutes=6), 30, "Organised by you, 5 people"),
                ("Walnut supplier call", q(130), 45, "Snickeriet, 2 people"),
                ("Putte design review", q(250), 60, "Design team, 4 people")]
        for i, (t, s, m, who) in enumerate(rows):
            _samples.append({"id": "sample-%d" % i, "title": t, "start": _iso(s),
                             "end": _iso(s + dt.timedelta(minutes=m)), "who": who,
                             "joinUrl": None, "demo": True})
    now = dt.datetime.now(UTC)
    return [m for m in _samples if _parse(m["end"]) > now]


_mcache = {"at": 0.0, "items": [], "error": None}


_known = {}  # every meeting seen, by id, so Join works from the day and week views too
_invite = {}  # meeting id -> invite text, kept on this machine for the speaker-notes agent


def _event(ev):
    if ev.get("isCancelled") or not (ev.get("start") or {}).get("dateTime") or not (ev.get("end") or {}).get("dateTime"):
        return None
    start, end = ev["start"]["dateTime"][:19] + "Z", ev["end"]["dateTime"][:19] + "Z"
    org = ((ev.get("organizer") or {}).get("emailAddress") or {}).get("name", "")
    n = len(ev.get("attendees") or []) + 1
    who = ", ".join(x for x in ("Organised by " + org if org else "", "%d people" % n if n > 1 else "") if x)
    m = {"id": ev["id"], "title": ev.get("subject") or "Meeting", "start": start, "end": end, "who": who,
         "joinUrl": (ev.get("onlineMeeting") or {}).get("joinUrl"), "demo": False, "allDay": bool(ev.get("isAllDay"))}
    if ev.get("bodyPreview"):
        _invite[m["id"]] = ev["bodyPreview"]
    if m["allDay"]:
        # all-day events are dates, not times: take the local day around their middle
        m["startDate"] = (_parse(start) + dt.timedelta(hours=12)).astimezone().date().isoformat()
        m["endDate"] = (_parse(end) + dt.timedelta(hours=12)).astimezone().date().isoformat()
    _known[m["id"]] = m
    return m


def fetch_meetings():
    now = dt.datetime.now(UTC)
    end_local = dt.datetime.now().astimezone().replace(hour=23, minute=59, second=0, microsecond=0)
    params = {"startDateTime": _iso(now - dt.timedelta(hours=3)),
              "endDateTime": _iso(end_local),
              "$select": "id,subject,start,end,organizer,onlineMeeting,attendees,isCancelled,isAllDay,bodyPreview",
              "$orderby": "start/dateTime", "$top": "30"}
    data = graph.call("GET", "/me/calendarView?" + urllib.parse.urlencode(params),
                      headers={"Prefer": 'outlook.timezone="UTC"'})
    items = []
    for ev in data.get("value", []):
        m = _event(ev)
        if m and not m["allDay"] and _parse(m["end"]) > now:
            items.append(m)
    return items


# ---------------------------------------------------------------- calendar link (ICS published from Outlook)

import hashlib

ICS_URL = cfg("KASTRUP_ICS_URL")
_ics = {"at": 0.0, "events": [], "error": None, "good": None, "url": ""}
_TEAMS_LINK = re.compile(r"https://teams\.microsoft\.com/(?:l/meetup-join|meet)/[^\s<>\"'\\]+")
_WD = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_WIN_TZ = {"W. Europe Standard Time": "Europe/Stockholm", "Central Europe Standard Time": "Europe/Budapest",
           "Romance Standard Time": "Europe/Paris", "GMT Standard Time": "Europe/London", "UTC": "UTC",
           "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
           "Pacific Standard Time": "America/Los_Angeles", "FLE Standard Time": "Europe/Helsinki"}


def _ics_text(v):
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _ics_parse(text):
    """Unfold and split an ICS file into components: [(name, [(prop, params, value)], [children])]."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    root = ("ROOT", [], [])
    stack = [root]
    for line in lines:
        if ":" not in line:
            continue
        head, value = line.split(":", 1)
        parts = head.split(";")
        name, params = parts[0].upper(), {}
        for p_ in parts[1:]:
            if "=" in p_:
                k, v = p_.split("=", 1)
                params[k.upper()] = v.strip('"')
        if name == "BEGIN":
            comp = (value.strip().upper(), [], [])
            stack[-1][2].append(comp)
            stack.append(comp)
        elif name == "END":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1][1].append((name, params, value))
    return root


def _props(comp, name):
    return [(pa, v) for n, pa, v in comp[1] if n == name]


def _prop(comp, name, default=None):
    got = _props(comp, name)
    return got[0] if got else (None, default)


def _nth_weekday(year, month, wd, n):
    if n > 0:
        d = dt.date(year, month, 1)
        d += dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
    else:
        nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
        d = nxt - dt.timedelta(days=1)
        d -= dt.timedelta(days=(d.weekday() - wd) % 7 + 7 * (-n - 1))
    return d if d.month == month else None


class _Zone:
    """UTC offset of an ICS TZID: from the file's VTIMEZONE rules, else zoneinfo, else this device's clock."""

    def __init__(self, tzid, vtz):
        self.tzid, self.rules, self.zi = tzid, [], None
        for kind, props, _ in (vtz[2] if vtz else []):
            if kind not in ("STANDARD", "DAYLIGHT"):
                continue
            c = (kind, props, [])
            start = _prop(c, "DTSTART", "19700101T000000")[1]
            off = _prop(c, "TZOFFSETTO", "+0000")[1]
            rr = dict(x.split("=", 1) for x in (_prop(c, "RRULE", "")[1] or "").split(";") if "=" in x)
            try:
                st = dt.datetime.strptime(start[:15], "%Y%m%dT%H%M%S")
                sign = -1 if off.startswith("-") else 1
                mins = sign * (int(off[1:3]) * 60 + int(off[3:5]))
                self.rules.append((st, mins, rr))
            except ValueError:
                continue
        if not self.rules:
            try:
                import zoneinfo
                self.zi = zoneinfo.ZoneInfo(_WIN_TZ.get(tzid, tzid))
            except Exception:
                self.zi = None

    def _onset(self, rule, year):
        st, _, rr = rule
        if not rr:
            return st if st.year <= year else None
        month = int(rr.get("BYMONTH", st.month))
        byday = rr.get("BYDAY", "")
        m = re.fullmatch(r"([+-]?\d+)?([A-Z]{2})", byday)
        if m:
            d = _nth_weekday(year, month, _WD[m.group(2)], int(m.group(1) or 1))
        else:
            d = dt.date(year, month, min(st.day, 28))
        return dt.datetime(d.year, d.month, d.day, st.hour, st.minute) if d else None

    def to_utc(self, local):
        if self.rules:
            best, best_at = None, None
            for rule in self.rules:
                for y in (local.year, local.year - 1):
                    on = self._onset(rule, y)
                    if on and on <= local and (best_at is None or on > best_at):
                        best, best_at = rule, on
            mins = (best or min(self.rules, key=lambda r: r[0]))[1]
            return (local - dt.timedelta(minutes=mins)).replace(tzinfo=UTC)
        if self.zi:
            return local.replace(tzinfo=self.zi).astimezone(UTC)
        return local.astimezone().astimezone(UTC)  # floating time: this device's zone


def _ics_time(params, value, zones):
    """-> (datetime in UTC or date, all_day)"""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value[:8], "%Y%m%d").date(), True
    naive = dt.datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return naive.replace(tzinfo=UTC), False
    tzid = params.get("TZID")
    if tzid:
        if tzid not in zones:
            zones[tzid] = _Zone(tzid, None)
        return zones[tzid].to_utc(naive), False
    return naive.astimezone().astimezone(UTC), False


def _duration(v):
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v.strip())
    if not m:
        return dt.timedelta(hours=1)
    w, d_, h, mi, se = (int(x or 0) for x in m.groups()[1:])
    return dt.timedelta(weeks=w, days=d_, hours=h, minutes=mi, seconds=se)


def _occurrences(start_local, rr, until_utc, to_utc, range_end_local, cap=3000):
    """Expand an RRULE in the event's own local time. Yields local datetimes (the first one is the event itself)."""
    freq = rr.get("FREQ", "")
    interval = max(1, int(rr.get("INTERVAL", "1") or 1))
    count = int(rr["COUNT"]) if rr.get("COUNT", "").isdigit() else None
    bydays = [x for x in rr.get("BYDAY", "").split(",") if x]
    bymonthday = [int(x) for x in rr.get("BYMONTHDAY", "").split(",") if x.lstrip("-").isdigit()]
    bymonth = [int(x) for x in rr.get("BYMONTH", "").split(",") if x.isdigit()]
    made, k = 0, 0
    t = start_local.time()
    while k < cap:
        cands = []
        if freq == "DAILY":
            cands = [start_local + dt.timedelta(days=k * interval)]
        elif freq == "WEEKLY":
            monday = (start_local - dt.timedelta(days=start_local.weekday())).date() + dt.timedelta(weeks=k * interval)
            days = sorted(_WD[b[-2:]] for b in bydays) if bydays else [start_local.weekday()]
            cands = [dt.datetime.combine(monday + dt.timedelta(days=d_), t) for d_ in days]
        elif freq in ("MONTHLY", "YEARLY"):
            if freq == "MONTHLY":
                mi = start_local.month - 1 + k * interval
                ym = [(start_local.year + mi // 12, mi % 12 + 1)]
            else:
                y = start_local.year + k * interval
                ym = [(y, mo) for mo in (bymonth or [start_local.month])]
            for y, mo in ym:
                if bydays:
                    for b in bydays:
                        m = re.fullmatch(r"([+-]?\d+)?([A-Z]{2})", b)
                        if not m:
                            continue
                        if m.group(1):
                            d_ = _nth_weekday(y, mo, _WD[m.group(2)], int(m.group(1)))
                            if d_:
                                cands.append(dt.datetime.combine(d_, t))
                        else:
                            d_ = dt.date(y, mo, 1)
                            while d_.month == mo:
                                if d_.weekday() == _WD[m.group(2)]:
                                    cands.append(dt.datetime.combine(d_, t))
                                d_ += dt.timedelta(days=1)
                else:
                    last = (dt.date(y + (mo == 12), mo % 12 + 1, 1) - dt.timedelta(days=1)).day
                    for md in (bymonthday or [start_local.day]):
                        day = md if md > 0 else last + 1 + md
                        if 1 <= day <= last:
                            cands.append(dt.datetime(y, mo, day, t.hour, t.minute, t.second))
        else:
            yield start_local
            return
        for c in sorted(cands):
            if c < start_local:
                continue
            if until_utc and to_utc(c) > until_utc:
                return
            yield c
            made += 1
            if count and made >= count:
                return
        if cands and min(cands) > range_end_local:
            return
        k += 1


def _ics_events(text, first_utc, last_utc):
    root = _ics_parse(text)
    cal = next((c for c in root[2] if c[0] == "VCALENDAR"), root)
    zones = {}
    for comp in cal[2]:
        if comp[0] == "VTIMEZONE":
            tzid = _prop(comp, "TZID", "")[1]
            if tzid:
                zones[tzid] = _Zone(tzid, comp)
    masters, overrides = [], {}
    for comp in cal[2]:
        if comp[0] != "VEVENT":
            continue
        rid = _props(comp, "RECURRENCE-ID")
        if rid:
            try:
                key = (_prop(comp, "UID", "")[1], _ics_time(rid[0][0], rid[0][1], zones)[0])
                overrides[key] = comp
            except ValueError:
                pass
        else:
            masters.append(comp)
    out = []

    def item(comp, start, end, all_day):
        status = (_prop(comp, "STATUS", "")[1] or "").upper()
        if status == "CANCELLED":
            return
        title = _ics_text(_prop(comp, "SUMMARY", "")[1] or "") or "Busy"
        desc = _ics_text(_prop(comp, "DESCRIPTION", "")[1] or "")
        loc = _ics_text(_prop(comp, "LOCATION", "")[1] or "")
        link = (_prop(comp, "X-MICROSOFT-SKYPETEAMSMEETINGURL", "")[1] or "").strip()
        if not link:
            m = _TEAMS_LINK.search(desc + " " + loc + " " + (_prop(comp, "URL", "")[1] or ""))
            link = m.group(0) if m else ""
        org = _prop(comp, "ORGANIZER", "")[0] or {}
        n = len(_props(comp, "ATTENDEE"))
        who = ", ".join(x for x in ("Organised by " + org.get("CN", "") if org.get("CN") else "",
                                    "%d people" % (n + 1) if n else "") if x)
        uid = _prop(comp, "UID", "")[1] or title
        if all_day:
            m_ = {"allDay": True, "startDate": start.isoformat(), "endDate": end.isoformat(),
                  "start": _iso(dt.datetime(start.year, start.month, start.day).astimezone()),
                  "end": _iso(dt.datetime(end.year, end.month, end.day).astimezone())}
        else:
            m_ = {"allDay": False, "start": _iso(start), "end": _iso(end)}
        m_.update({"id": "ics-" + hashlib.sha1(("%s|%s" % (uid, m_["start"])).encode()).hexdigest()[:16],
                   "title": title, "who": who, "joinUrl": link or None, "demo": False})
        _known[m_["id"]] = m_
        if desc:
            _invite[m_["id"]] = desc
        out.append(m_)

    for comp in masters:
        try:
            sp, sv = _prop(comp, "DTSTART", None)
            if sv is None:
                continue
            start, all_day = _ics_time(sp, sv, zones)
            ep, ev = _prop(comp, "DTEND", None)
            if ev is not None:
                end = _ics_time(ep, ev, zones)[0]
            else:
                dur = _prop(comp, "DURATION", None)[1]
                end = start + (_duration(dur) if dur else (dt.timedelta(days=1) if all_day else dt.timedelta(0)))
            length = end - start
            rr_raw = _prop(comp, "RRULE", None)[1]
            uid = _prop(comp, "UID", "")[1]
            if not rr_raw:
                if all_day:
                    if dt.datetime.combine(end, dt.time()).replace(tzinfo=UTC) >= first_utc - dt.timedelta(days=1) and \
                       dt.datetime.combine(start, dt.time()).replace(tzinfo=UTC) <= last_utc + dt.timedelta(days=1):
                        item(comp, start, end, True)
                elif end > first_utc and start < last_utc:
                    item(comp, start, end, False)
                continue
            rr = dict(x.split("=", 1) for x in rr_raw.split(";") if "=" in x)
            tzid = sp.get("TZID")
            if all_day:
                start_local = dt.datetime.combine(start, dt.time())
                to_utc = lambda l: l.replace(tzinfo=UTC)  # noqa: E731
            elif tzid:
                zone = zones.setdefault(tzid, _Zone(tzid, None))
                start_local = dt.datetime.strptime(sv.strip()[:15], "%Y%m%dT%H%M%S")
                to_utc = zone.to_utc
            elif sv.strip().endswith("Z"):
                start_local = start.replace(tzinfo=None)
                to_utc = lambda l: l.replace(tzinfo=UTC)  # noqa: E731
            else:
                start_local = start.astimezone().replace(tzinfo=None)
                to_utc = lambda l: l.astimezone().astimezone(UTC)  # noqa: E731
            until = None
            if rr.get("UNTIL"):
                try:
                    u = rr["UNTIL"]
                    until = _ics_time({} if u.endswith("Z") or len(u) == 8 else {"TZID": tzid} if tzid else {}, u, zones)[0]
                    if isinstance(until, dt.date) and not isinstance(until, dt.datetime):
                        until = dt.datetime.combine(until, dt.time(23, 59, 59)).replace(tzinfo=UTC)
                except ValueError:
                    until = None
            exdates = set()
            for pa, v in _props(comp, "EXDATE"):
                for one in v.split(","):
                    try:
                        x = _ics_time(pa, one, zones)[0]
                        exdates.add(x if isinstance(x, dt.datetime) else dt.datetime.combine(x, dt.time()).replace(tzinfo=UTC))
                    except ValueError:
                        pass
            range_end_local = (last_utc + dt.timedelta(days=2)).replace(tzinfo=None)
            for occ in _occurrences(start_local, rr, until, to_utc, range_end_local):
                o_utc = to_utc(occ)
                if o_utc in exdates:
                    continue
                ov = overrides.pop((uid, o_utc), None) or (overrides.pop((uid, occ.date()), None) if all_day else None)
                if ov is not None:
                    try:
                        s2, a2 = _ics_time(*_prop(ov, "DTSTART"), zones)
                        e2p, e2v = _prop(ov, "DTEND", None)
                        e2 = _ics_time(e2p, e2v, zones)[0] if e2v else s2 + length
                        if (a2 and dt.datetime.combine(e2, dt.time()).replace(tzinfo=UTC) >= first_utc) or (not a2 and e2 > first_utc and s2 < last_utc):
                            item(ov, s2, e2, a2)
                    except (ValueError, TypeError):
                        pass
                    continue
                if all_day:
                    d0 = occ.date()
                    if first_utc.date() - dt.timedelta(days=1) <= d0 <= last_utc.date() + dt.timedelta(days=1):
                        item(comp, d0, d0 + length, True)
                elif o_utc + length > first_utc and o_utc < last_utc:
                    item(comp, o_utc, o_utc + length, False)
                if o_utc > last_utc:
                    break
        except (ValueError, KeyError, TypeError, OverflowError) as e:
            warn("calendar link: skipped one event (%s)" % e)
    # moved occurrences whose new time falls in range but whose original slot didn't
    for (uid, _), ov in overrides.items():
        try:
            s2, a2 = _ics_time(*_prop(ov, "DTSTART"), zones)
            e2p, e2v = _prop(ov, "DTEND", None)
            e2 = _ics_time(e2p, e2v, zones)[0] if e2v else s2 + dt.timedelta(hours=1)
            if not a2 and e2 > first_utc and s2 < last_utc:
                item(ov, s2, e2, False)
        except (ValueError, TypeError):
            pass
    return sorted(out, key=lambda m: m["start"])


def _ics_fetch():
    """Download the published calendar at most every 5 minutes; keep the last good copy if it fails."""
    url = ICS_URL.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[9:]
    if _ics["url"] != url:
        _ics.update(at=0.0, text="", error=None, good=None, url=url)
    if time.time() - _ics["at"] < 300 and _ics.get("text"):
        return
    _ics["at"] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "Putte/" + VERSION, "Accept": "text/calendar"})
    try:
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(req, timeout=25) as r:
                    text = r.read().decode("utf-8", "replace")
                break
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
                if isinstance(e, urllib.error.HTTPError) or attempt == 2:
                    raise
                time.sleep(1.5)
        if "BEGIN:VCALENDAR" not in text[:2000]:
            raise PutteError("ics_error", detail="the link didn't return a calendar (%s…)" % text[:60].replace("\n", " "))
        _ics.update(text=text, error=None, good=time.time())
    except urllib.error.HTTPError as e:
        _ics["error"] = record(PutteError("ics_error", detail="HTTP %s" % e.code), "calendar link").to_dict()
    except PutteError as e:
        _ics["error"] = record(e, "calendar link").to_dict()
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError) as e:
        _ics["error"] = record(PutteError("offline", detail=str(e)), "calendar link").to_dict()
    except Exception as e:
        _ics["error"] = as_kastrup_error(e, "calendar link").to_dict()


def ics_range(first_utc, last_utc):
    _ics_fetch()
    items = _ics_events(_ics.get("text") or "", first_utc, last_utc) if _ics.get("text") else []
    out = {"items": items}
    if _ics["error"]:
        out.update(error=_ics["error"], stale=bool(_ics.get("text")), updated=_ics.get("good"))
    return out


def calendar_source():
    """m365 when signed in; otherwise 'none' (no app ID) or 'signin' - sample meetings only when asked for."""
    if graph.ready:
        return "m365"
    if ICS_URL:
        return "ics"
    if cfg("KASTRUP_SAMPLES") == "1":
        return "sample"
    return "signin" if CLIENT_ID else "none"


def meetings():
    src = calendar_source()
    if src == "sample":
        return {"source": "sample", "items": sample_meetings()}
    if src == "ics":
        now = dt.datetime.now(UTC)
        end = dt.datetime.now().astimezone().replace(hour=23, minute=59, second=59, microsecond=0).astimezone(UTC)
        got = ics_range(now, end)
        got["items"] = [m for m in got["items"] if not m["allDay"] and _parse(m["end"]) > now]
        got["source"] = "ics"
        return got
    if src != "m365":
        return {"source": src, "items": []}
    if time.time() - _mcache["at"] > 60:
        _mcache["at"] = time.time()
        try:
            _mcache["items"] = fetch_meetings()
            _mcache["error"] = None
            _mcache["good"] = time.time()
        except Exception as e:  # keep the last good list on screen
            _mcache["error"] = as_kastrup_error(e, "calendar").to_dict()
    now = dt.datetime.now(UTC)
    items = []
    for m in _mcache["items"]:
        try:
            if _parse(m["end"]) > now:
                items.append(m)
        except (KeyError, ValueError):
            continue
    out = {"source": "m365", "items": items}
    if _mcache["error"]:
        out.update(error=_mcache["error"], stale=True, updated=_mcache.get("good"))
    return out


def find_meeting(mid):
    for m in meetings()["items"]:
        if m["id"] == mid:
            return m
    return _known.get(mid)


# ---------------------------------------------------------------- day and week

SAMPLE_WEEK = [  # weekday (Mon=0), hour, minute, minutes, title, who
    (0, 9, 0, 30, "Weekly sync", "Organised by you, 5 people"),
    (0, 13, 30, 60, "Plate artwork review", "Design team, 3 people"),
    (1, 10, 30, 45, "Walnut supplier call", "Snickeriet, 2 people"),
    (2, 8, 30, 30, "Morning stand-up", "Organised by you, 4 people"),
    (2, 14, 0, 90, "Putte design review", "Design team, 4 people"),
    (3, 11, 0, 60, "Speaker tuning session", "Acoustics, 2 people"),
    (4, 15, 0, 45, "Friday wrap-up", "Organised by you, 6 people"),
]


def sample_range(first, days):
    items = []
    for i in range(days):
        day = first + dt.timedelta(days=i)
        for n, (wd, h, mi, mins, title, who) in enumerate(SAMPLE_WEEK):
            if day.weekday() != wd:
                continue
            start = dt.datetime(day.year, day.month, day.day, h, mi).astimezone()
            m = {"id": "sample-%s-%d" % (day.isoformat(), n), "title": title, "start": _iso(start),
                 "end": _iso(start + dt.timedelta(minutes=mins)), "who": who, "joinUrl": None, "demo": True, "allDay": False}
            items.append(m)
            _known[m["id"]] = m
        if day.weekday() == 3:
            m = {"id": "sample-%s-allday" % day.isoformat(), "title": "Walnut delivery", "allDay": True,
                 "startDate": day.isoformat(), "endDate": (day + dt.timedelta(days=1)).isoformat(),
                 "start": _iso(dt.datetime(day.year, day.month, day.day).astimezone()),
                 "end": _iso(dt.datetime(day.year, day.month, day.day).astimezone() + dt.timedelta(days=1)),
                 "who": "", "joinUrl": None, "demo": True}
            items.append(m)
            _known[m["id"]] = m
    today = dt.date.today()
    if first <= today < first + dt.timedelta(days=days):
        # the Now screen's sample meetings are relative to the clock: show the ones that fall today, once
        now_items = [dict(m, allDay=False) for m in sample_meetings() if _parse(m["start"]).astimezone().date() == today]
        titles = {m["title"] for m in now_items}
        items = [m for m in items if not (m["title"] in titles and _parse(m["start"]).astimezone().date() == today)] + now_items
    return sorted(items, key=lambda m: m["start"])


_rcache = {}


def calendar_range(date_str, days):
    """Meetings from local midnight of date_str for `days` days - past ones included, for the day and week views."""
    try:
        first = dt.date.fromisoformat(date_str) if date_str else dt.date.today()
    except ValueError:
        raise PutteError("bad_request", detail="date %r" % date_str)
    days = max(1, min(int(days or 1), 14))
    src = calendar_source()
    if src == "sample":
        return {"source": "sample", "date": first.isoformat(), "days": days, "items": sample_range(first, days)}
    if src == "ics":
        start = dt.datetime(first.year, first.month, first.day).astimezone().astimezone(UTC)
        got = ics_range(start, start + dt.timedelta(days=days))
        got.update(source="ics", date=first.isoformat(), days=days)
        return got
    if src != "m365":
        return {"source": src, "date": first.isoformat(), "days": days, "items": []}
    key = (first.isoformat(), days)
    c = _rcache.get(key) or {"at": 0.0, "items": [], "error": None}
    if time.time() - c["at"] > 60:
        c["at"] = time.time()
        start = dt.datetime(first.year, first.month, first.day).astimezone()
        params = {"startDateTime": _iso(start), "endDateTime": _iso(start + dt.timedelta(days=days)),
                  "$select": "id,subject,start,end,organizer,onlineMeeting,attendees,isCancelled,isAllDay,bodyPreview",
                  "$orderby": "start/dateTime", "$top": "150"}
        try:
            data = graph.call("GET", "/me/calendarView?" + urllib.parse.urlencode(params),
                              headers={"Prefer": 'outlook.timezone="UTC"'})
            c["items"] = [m for m in (_event(ev) for ev in data.get("value", [])) if m]
            c["error"], c["good"] = None, time.time()
        except Exception as e:
            c["error"] = as_kastrup_error(e, "calendar %s +%dd" % key).to_dict()
        _rcache[key] = c
        if len(_rcache) > 24:  # keep the cache small: drop the oldest ranges
            for k in sorted(_rcache, key=lambda k: _rcache[k]["at"])[:len(_rcache) - 24]:
                _rcache.pop(k, None)
    out = {"source": "m365", "date": first.isoformat(), "days": days, "items": c["items"]}
    if c["error"]:
        out.update(error=c["error"], stale=True, updated=c.get("good"))
    return out


# ---------------------------------------------------------------- business news (RSS)

NEWS_FEEDS = [
    {"id": "reuters", "name": "Reuters Business",
     "urls": ["https://news.google.com/rss/search?q=site:reuters.com/business&hl=en-US&gl=US&ceid=US:en",
              "https://news.google.com/rss/search?q=site:reuters.com&hl=en-US&gl=US&ceid=US:en"]},
    {"id": "cio", "name": "CIO.com",
     "urls": ["https://www.cio.com/index.rss", "https://www.cio.com/feed/"]},
]
_news_cache = {"at": 0.0, "feeds": []}


def _rss_items(text, limit=12):
    root = ET.fromstring(text)
    out = []

    def txt(el, *names):
        for n in names:
            x = el.find(n)
            if x is not None and x.text:
                return x.text.strip()
        return ""

    for it in root.iter("item"):  # RSS 2.0
        title, link = txt(it, "title"), txt(it, "link")
        if not title or not link:
            continue
        ts = None
        pub = txt(it, "pubDate", "date")
        if pub:
            try:
                ts = email.utils.parsedate_to_datetime(pub).timestamp()
            except (TypeError, ValueError):
                try:
                    ts = _parse(pub).timestamp()
                except (TypeError, ValueError):
                    ts = None
        out.append({"title": title, "link": link, "published": ts})
        if len(out) >= limit:
            break
    if not out:  # Atom
        ns = "{http://www.w3.org/2005/Atom}"
        for e in root.iter(ns + "entry"):
            title = txt(e, ns + "title")
            link = ""
            for l in e.findall(ns + "link"):
                if l.get("href") and l.get("rel") in (None, "alternate"):
                    link = l.get("href")
                    break
            if not title or not link:
                continue
            ts = None
            pub = txt(e, ns + "published", ns + "updated")
            if pub:
                try:
                    ts = _parse(pub).timestamp()
                except (TypeError, ValueError):
                    ts = None
            out.append({"title": title, "link": link, "published": ts})
            if len(out) >= limit:
                break
    return out


VIDEO_FEEDS = [
    "https://www.youtube.com/feeds/videos.xml?playlist_id=PLZhRxE9191zMbz4Wgv749d1By-_UAJBdd",  # Reuters "Business News" playlist (latest business videos)
    "https://www.youtube.com/feeds/videos.xml?channel_id=UChqUTb7kYRX8-EiaN3XFrSQ",  # fallback: the main Reuters channel
]
_video_cache = {"at": 0.0, "video": None, "videos": None, "error": None}


def reuters_video():
    """Latest Reuters Business videos (up to 8) from the YouTube playlist RSS (main channel as fallback), cached 10 min.
    Returns (list_of_videos, error); the first entry is also kept as the single 'video' for older clients."""
    if time.time() - _video_cache["at"] < 600 and (_video_cache["videos"] or _video_cache["error"]):
        return _video_cache["videos"], _video_cache["error"]
    _video_cache["at"] = time.time()
    last_err = None
    for feed_url in VIDEO_FEEDS:
        try:
            req = urllib.request.Request(feed_url, headers={"User-Agent": "Putte/" + VERSION, "Accept": "application/rss+xml"})
            with urllib.request.urlopen(req, timeout=20) as r:
                text = r.read().decode("utf-8", "replace")
            entries = re.findall(r"<entry>([\s\S]*?)</entry>", text)
            if not entries:
                raise ValueError("no entries in the feed")
            vids = []
            for entry in entries[:8]:
                vid = re.search(r"<yt:videoId>([^<]+)</yt:videoId>", entry)
                ttl = re.search(r"<title>([\s\S]*?)</title>", entry)
                if not vid:
                    continue
                v = vid.group(1)
                title = (ttl.group(1) if ttl else "Reuters video").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()
                vids.append({"videoId": v, "title": title,
                             "embed": "https://www.youtube.com/embed/%s?autoplay=1&mute=1&loop=1&playlist=%s&rel=0&modestbranding=1" % (v, v)})
            if not vids:
                raise ValueError("no video ids in the feed")
            _video_cache.update(videos=vids, video=vids[0], error=None)
            return _video_cache["videos"], None
        except Exception as e:
            last_err = e
    _video_cache.update(videos=None, video=None, error={"code": "video_down", "message": str(last_err)[:140]})
    return None, _video_cache["error"]


def news_payload():
    if time.time() - _news_cache["at"] < 300 and _news_cache["feeds"]:
        return _news_cache["feeds"]
    feeds = []
    for f in NEWS_FEEDS:
        feed = {"id": f["id"], "name": f["name"], "items": [], "error": None, "updated": None}
        for url in f["urls"]:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Putte meeting room console)"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    text = r.read().decode("utf-8", "replace")
                items = _rss_items(text)
                if items:
                    feed["items"] = items
                    feed["updated"] = time.time()
                    break
                feed["error"] = "empty feed"
            except Exception as e:
                feed["error"] = str(e)[:120]
        feeds.append(feed)
    _news_cache.update(at=time.time(), feeds=feeds)
    return feeds


_ticker_cache = {"at": 0.0, "data": None}
TICKER_SYMBOLS = "^OMXSPI,^GSPC,^DJI,^IXIC,AAPL,MSFT,NVDA,AMZN,TSLA,META,GOOGL,AMD,EURSEK=X,USDSEK=X"
_TICKER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Putte/" + VERSION)
# Yahoo symbol -> Stooq symbol (stocks/indices); the two SEK FX pairs come from Frankfurter
_STOOQ_MAP = {
    "^OMXSPI": "^omxspi", "^GSPC": "^spx", "^DJI": "^dji", "^IXIC": "^ixic",
    "AAPL": "aapl.us", "MSFT": "msft.us", "NVDA": "nvda.us", "AMZN": "amzn.us",
    "TSLA": "tsla.us", "META": "meta.us", "GOOGL": "googl.us", "AMD": "amd.us",
}


def _http_json(opener, url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": _TICKER_UA, "Accept": "application/json"})
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _yahoo_quotes(symbols=None):
    """Yahoo v7 quote WITH cookie+crumb. Since 2023 Yahoo 401s plain v7 requests,
    so grab a cookie from fc.yahoo.com, then a crumb, then call v7 with both."""
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:
        op.open(urllib.request.Request("https://fc.yahoo.com/", headers={"User-Agent": _TICKER_UA}), timeout=8).read()
    except Exception:
        pass  # fc.yahoo.com answers 404 - the cookie is still set on that response
    host = "https://query1.finance.yahoo.com"
    crumb = ""
    for base in ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"):
        try:
            crumb = op.open(urllib.request.Request(base + "/v1/test/getcrumb",
                             headers={"User-Agent": _TICKER_UA}), timeout=8).read().decode("utf-8").strip()
            if crumb:
                host = base
                break
        except Exception as e:
            log("ticker getcrumb failed on %s: %s" % (base, e))
    sym_str = ",".join(symbols) if symbols else TICKER_SYMBOLS
    url = (host + "/v7/finance/quote?symbols=" + urllib.parse.quote(sym_str)
           + "&fields=symbol,regularMarketPrice,regularMarketChangePercent")
    if crumb:
        url += "&crumb=" + urllib.parse.quote(crumb)
    return _http_json(op, url, 12)


def _stooq_quotes(symbols=None):
    """Stooq free JSON quotes for the stock/index symbols (no key, plain GET)."""
    src = symbols if symbols else TICKER_SYMBOLS.split(",")
    syms = [s for s in src if s in _STOOQ_MAP]
    if not syms:
        return []
    url = ("https://stooq.com/q/l/?s=" + urllib.parse.quote(",".join(_STOOQ_MAP[s] for s in syms))
           + "&f=sd2t2ohlcv&h&e=json")
    op = urllib.request.build_opener()
    data = _http_json(op, url, 12)
    by_lower = {}
    for it in (data.get("symbols") or []):
        by_lower[str(it.get("symbol", "")).lower()] = it
    out = []
    for s in syms:
        it = by_lower.get(_STOOQ_MAP[s].lower())
        if not it:
            continue
        try:
            close = float(it.get("close"))
        except Exception:
            continue
        chg = None
        try:
            o = float(it.get("open"))
            if o:
                chg = (close - o) / o * 100.0
        except Exception:
            pass
        out.append({"symbol": s, "regularMarketPrice": close, "regularMarketChangePercent": chg})
    return out


def _fx_quotes():
    """SEK FX rates from Frankfurter (free, no key): USDSEK and EURSEK."""
    out = []
    op = urllib.request.build_opener()
    try:
        usd = _http_json(op, "https://api.frankfurter.dev/v1/latest?base=USD&symbols=SEK", 10)
        out.append({"symbol": "USDSEK=X", "regularMarketPrice": float(usd["rates"]["SEK"]), "regularMarketChangePercent": None})
        eur = _http_json(op, "https://api.frankfurter.dev/v1/latest?base=EUR&symbols=SEK", 10)
        out.append({"symbol": "EURSEK=X", "regularMarketPrice": float(eur["rates"]["SEK"]), "regularMarketChangePercent": None})
    except Exception as e:
        log("ticker fx failed: %s" % e)
    return out


def ticker_payload(symbols=None):
    """Quotes fetched BY THE BAR PC (the TV page just reads /api/ticker).
    Primary: Yahoo v7 with cookie+crumb (plain v7 gets 401). Fallback: Stooq (stocks/indices)
    + Frankfurter (SEK FX). Cached 60 s for the default symbol set only; keeps last good
    payload on total failure. `symbols` is an optional validated list from ?symbols=."""
    if symbols is None and time.time() - _ticker_cache["at"] < 60 and _ticker_cache["data"] is not None:
        return _ticker_cache["data"]
    result, src = [], ""
    try:
        d = _yahoo_quotes(symbols)
        result = [q for q in (((d or {}).get("quoteResponse") or {}).get("result") or [])
                  if q.get("regularMarketPrice") is not None]
        if result:
            src = "yahoo"
    except Exception as e:
        log("ticker yahoo failed: %s" % e)
    if not result:
        try:
            result = _stooq_quotes(symbols) + _fx_quotes()
            if result:
                src = "stooq+fx"
        except Exception as e:
            log("ticker fallback failed: %s" % e)
    if not result:
        log("ticker: all quote sources empty")
        data = _ticker_cache["data"] or {"quoteResponse": {"result": [], "error": None}}
    else:
        data = {"quoteResponse": {"result": result, "error": None}, "source": src}
    if symbols is None:
        _ticker_cache.update(at=time.time(), data=data)
    return data


# ---------------------------------------------------------------- todoist + goals (console tabs)

_todoist_cache = {"at": 0.0, "data": None}
# Todoist unified API v1 (REST v2 / Sync v9 were shut down 2026-02-10). Lowercase paths only.
TODOIST_API_BASE = "https://api.todoist.com/api/v1"
TODOIST_TASKS_URL = TODOIST_API_BASE + "/tasks"


def _todoist_err(code, message):
    return {"ok": False, "configured": True, "tasks": [],
            "error": {"code": code, "message": message}}


def todoist_payload():
    """Active Todoist tasks via API v1, fetched BY THE BAR PC with TODOIST_API_TOKEN.
    Cached 120 s; keeps last good payload on transient failure. Never logs the token."""
    token = cfg("TODOIST_API_TOKEN")
    if not token:
        return {"ok": True, "configured": False, "tasks": [],
                "error": {"code": "no_token",
                          "message": "Set TODOIST_API_TOKEN in kastrup.env (Todoist > Settings > Integrations > Developer) to show tasks here"}}
    if time.time() - _todoist_cache["at"] < 120 and _todoist_cache["data"] is not None:
        return _todoist_cache["data"]
    tasks = []
    try:
        cursor = None
        for _ in range(5):  # follow next_cursor pagination, bounded
            url = TODOIST_TASKS_URL + ("?cursor=" + urllib.parse.quote(str(cursor)) if cursor else "")
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token,
                                                        "User-Agent": "Putte/" + VERSION})
            with urllib.request.urlopen(req, timeout=15) as r:
                if not (200 <= r.status < 300):
                    raise RuntimeError("HTTP %d" % r.status)
                raw = json.loads(r.read().decode("utf-8"))
            # API v1 shape: {"results": [...], "next_cursor": "..." | null}
            if not isinstance(raw, dict) or not isinstance(raw.get("results"), list):
                raise ValueError("unexpected JSON shape")
            for t in raw["results"]:
                if not isinstance(t, dict):
                    continue
                due = t.get("due") or {}
                tasks.append({"id": str(t.get("id", "")),  # opaque string ID - never cast to int
                              "content": t.get("content", ""),
                              "due": due.get("date"),
                              "priority": t.get("priority", 1),
                              "url": "https://app.todoist.com/app/task/%s" % t.get("id", "")})
            cursor = raw.get("next_cursor")
            if not cursor:
                break
        tasks.sort(key=lambda t: (t["due"] or "9999-12-31", -t["priority"], t["content"].lower()))
        data = {"ok": True, "configured": True, "tasks": tasks, "error": None}
    except urllib.error.HTTPError as e:
        # e carries the URL only - never the Authorization header/token
        if e.code in (401, 403):
            data = _todoist_err("invalid_token", "Todoist rejected the token (HTTP %d) - check TODOIST_API_TOKEN in kastrup.env" % e.code)
        elif e.code == 429:
            data = _todoist_err("rate_limited", "Todoist rate limit hit (HTTP 429) - the console retries shortly")
        else:
            data = _todoist_err("todoist_http", "Todoist returned HTTP %d" % e.code)
        log("todoist HTTP %d" % e.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        log("todoist unreachable")
        data = _todoist_err("todoist_down", "Cannot reach api.todoist.com - check the bar PC's internet connection")
    except (ValueError, json.JSONDecodeError):
        log("todoist bad response")
        data = _todoist_err("bad_response", "Todoist returned an unreadable response")
    except Exception:
        log("todoist failed")
        data = _todoist_cache["data"] or _todoist_err("todoist_down", "Todoist request failed")
    _todoist_cache.update(at=time.time(), data=data)
    return data


_goals_cache = {"mtime": None, "data": None}


def _docx_paragraphs(path):
    """Text paragraphs of a .docx (a zip of XML) using only the standard library."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    paras = []
    for p in re.findall(r"<w:p[ >][\s\S]*?</w:p>|<w:p/>", xml):
        text = "".join(re.findall(r"<w:t[^>]*>([\s\S]*?)</w:t>", p))
        text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
                    .replace("&quot;", '"').replace("&apos;", "'").strip())
        if text:
            paras.append(text)
    return paras


def goals_payload():
    """Goals from a Word document (KASTRUP_GOALS_FILE, default data/goals.docx).
    Re-read only when the file changes. Needs a .docx (Word: Save As > Word Document)."""
    path = cfg("KASTRUP_GOALS_FILE") or os.path.join(DATA, "goals.docx")
    name = os.path.basename(path)
    if not os.path.isfile(path):
        return {"ok": True, "configured": False, "source": name, "updated": None, "goals": [],
                "error": {"code": "no_file", "message": "No goals document yet - save your goals as %s" % path}}
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    if _goals_cache["data"] is not None and _goals_cache["mtime"] == mtime:
        return _goals_cache["data"]
    try:
        goals = _docx_paragraphs(path)
        data = {"ok": True, "configured": True, "source": name, "updated": mtime, "goals": goals, "error": None}
    except Exception as e:
        log("goals failed: %s" % e)
        data = _goals_cache["data"] or {"ok": False, "configured": True, "source": name, "updated": mtime,
                                         "goals": [], "error": {"code": "goals_read", "message": str(e)[:140]}}
    _goals_cache.update(mtime=mtime, data=data)
    return data


def meet_now_url():
    now = dt.datetime.now(UTC)
    res = graph.call("POST", "/me/onlineMeetings", {
        "startDateTime": _iso(now), "endDateTime": _iso(now + dt.timedelta(hours=1)),
        "subject": "%s meeting" % ROOM})
    url = res.get("joinWebUrl") or res.get("joinUrl")
    if not url:
        raise PutteError("ms365_error", detail="onlineMeetings answered without a join link")
    return url


# ---------------------------------------------------------------- room hardware

class Audio:
    """System volume on the bar: Windows (pycaw, else volume keys) or Linux (pactl / amixer)."""

    def __init__(self):
        self.kind = None
        self.guess = 50
        if WINDOWS:
            try:
                import pycaw.pycaw  # noqa: F401
                self.kind = "pycaw"
            except Exception:
                self.kind = "keys"
        elif ANDROID and shutil.which("termux-volume"):
            self.kind = "termux"
            self.max = 15
        elif shutil.which("pactl"):
            self.kind = "pactl"
        elif shutil.which("amixer"):
            self.kind = "amixer"

    def _ep(self):
        from pycaw.pycaw import AudioUtilities
        dev = AudioUtilities.GetSpeakers()
        ep = getattr(dev, "EndpointVolume", None)
        if ep is None:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume
            ep = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
        return ep

    def get(self):
        try:
            if self.kind == "pycaw":
                return int(round(self._ep().GetMasterVolumeLevelScalar() * 100))
            if self.kind == "termux":
                out = subprocess.run(["termux-volume"], capture_output=True, text=True, timeout=6).stdout
                music = next(x for x in json.loads(out) if x.get("stream") == "music")
                self.max = int(music.get("max_volume") or 15)
                return int(round(int(music["volume"]) * 100.0 / self.max))
            if self.kind in ("pactl", "amixer"):
                cmd = ["pactl", "get-sink-volume", "@DEFAULT_SINK@"] if self.kind == "pactl" else ["amixer", "sget", "Master"]
                m = re.search(r"(\d+)%", subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout)
                return int(m.group(1)) if m else self.guess
        except subprocess.TimeoutExpired:
            log("volume: install the Termux:API app to control volume from the console")
            self.kind = None
        except Exception as e:
            log("volume read: %s" % e)
        return self.guess

    def set(self, v):
        v = max(0, min(100, int(v)))
        try:
            if self.kind == "pycaw":
                self._ep().SetMasterVolumeLevelScalar(v / 100.0, None)
            elif self.kind == "termux":
                subprocess.run(["termux-volume", "music", str(int(round(v * self.max / 100.0)))], timeout=6)
            elif self.kind == "keys":
                import ctypes
                steps = int(round((v - self.guess) / 2.0))
                key = 0xAF if steps > 0 else 0xAE
                for _ in range(abs(steps)):
                    ctypes.windll.user32.keybd_event(key, 0, 0, 0)
                    ctypes.windll.user32.keybd_event(key, 0, 2, 0)
            elif self.kind == "pactl":
                subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "%d%%" % v], timeout=5)
            elif self.kind == "amixer":
                subprocess.run(["amixer", "-q", "sset", "Master", "%d%%" % v], timeout=5)
        except Exception as e:
            log("volume set: %s" % e)
        self.guess = v
        return self.get()


class TV:
    """TV power over HDMI-CEC when a CEC adapter is present (cec-client)."""

    def __init__(self):
        self.ok = bool(shutil.which("cec-client"))
        self.on = True

    def power(self, on):
        if not self.ok:
            raise PutteError("tv_power")
        cmd = "on 0" if on else "standby 0"
        try:
            r = subprocess.run(["cec-client", "-s", "-d", "1"], input=cmd + "\n", text=True, timeout=15, capture_output=True)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise PutteError("tv_error", detail=str(e))
        if r.returncode != 0:
            raise PutteError("tv_error", detail=(r.stderr or r.stdout)[-200:])
        self.on = on
        return on


# ---------------------------------------------------------------- Teams driver

LAUNCHER = ['[data-tid="joinOnWeb"]',
            'button:has-text("Continue on this browser")', 'a:has-text("Continue on this browser")',
            'button:has-text("Join on the web instead")', 'a:has-text("Join on the web instead")',
            'button:has-text("Use the web app instead")',
            'button:has-text("Fortsätt i den här webbläsaren")', 'button:has-text("Anslut på webben i stället")']
TEAMS_HOSTS = ("teams.microsoft.com", "teams.cloud.microsoft", "teams.live.com")
PREJOIN_EXTRA = ['button:has-text("Continue without audio or video")', 'button:has-text("Fortsätt utan ljud eller video")',
                 'button:has-text("Dismiss")', 'button:has-text("Stäng")']
JOIN_NOW = ['[data-tid="prejoin-join-button"]', 'button#prejoin-join-button',
            'button:has-text("Join now")', 'button:has-text("Anslut nu")',
            'button:has-text("Delta nu")', 'button:has-text("Gå med nu")']
# Screens Teams puts in the way. Putte answers them so the join never stops halfway.
# "You're already in this meeting on another device": the room takes over the audio (transfer),
# or joins silently next to your other device if KASTRUP_OTHER_DEVICE=add.
DEVICE_TRANSFER = ['button:has-text("Transfer to this device")', '[role="button"]:has-text("Transfer to this device")',
                   'button:has-text("Överför till den här enheten")', '[role="button"]:has-text("Överför till den här enheten")',
                   'text="Transfer to this device"', 'text="Överför till den här enheten"']
DEVICE_ADD = ['button:has-text("Add this device")', '[role="button"]:has-text("Add this device")',
              'button:has-text("Lägg till enheten")', '[role="button"]:has-text("Lägg till enheten")',
              'text="Add this device"', 'text="Lägg till enheten"']
SIGNIN_STEPS = ['#tilesHolder [role="button"][data-test-id]', '#tilesHolder .table[role="button"]',  # pick an account
                '[data-test-id="accountTile"]',
                '#idSIButton9',                                                                       # stay signed in? Yes
                'button:has-text("Continue")', 'button:has-text("Fortsätt")',
                'button:has-text("Got it")', 'button:has-text("Uppfattat")', 'button:has-text("OK")']
HANGUP = ['#hangup-button', '[data-tid="hangup-main-btn"]', '[data-tid="call-hangup"]',
          'button[aria-label^="Leave" i]', 'button[aria-label^="Lämna" i]']
MIC = ['#microphone-button', '[data-tid="microphone-button"]']
CAM = ['#video-button', '[data-tid="video-button"]']

READ_AV = """() => {
  const seen = e => !!e && e.getClientRects().length > 0;
  const q = l => l.map(s => document.querySelector(s)).find(seen);
  const lab = e => e ? ((e.getAttribute('aria-label') || '') + ' ' + (e.title || '')).toLowerCase() : null;
  return { mic: lab(q(%s)), cam: lab(q(%s)), hang: !!q(%s) };
}""" % (json.dumps(MIC), json.dumps(CAM), json.dumps(HANGUP[:3]))


def teams_app_url(url):
    """Android intent that opens a Teams link in the Teams app, with the web page as fallback."""
    u = urllib.parse.urlparse(url)
    rest = u.netloc + u.path + ("?" + u.query if u.query else "")
    return "intent://%s#Intent;scheme=https;package=%s;S.browser_fallback_url=%s;end" % (
        rest, TEAMS_PACKAGE, urllib.parse.quote(url, safe=""))


def teams_deep_url(url):
    """msteams:// deep link - Windows hands it straight to the Teams desktop app.
    No browser tab, no 'open Teams or join on the web?' launcher question."""
    u = urllib.parse.urlparse(url)
    if u.scheme in ("http", "https") and u.netloc:
        q = ("?" + u.query) if u.query else ""
        f = ("#" + u.fragment) if u.fragment else ""
        return "msteams://" + u.netloc + u.path + q + f
    return url


def open_teams_app(url, title=""):
    """Bar PC: launch the msteams:// deep link via the Windows shell (ShellExecute).
    Returns True when the OS accepted it; falls back to the TV-browser join on failure."""
    deep = teams_deep_url(url)
    try:
        log("opening Teams app directly (msteams://): %s" % (title or url))
        os.startfile(deep)
        return True
    except Exception as e:
        log("msteams deep link failed (%s) - falling back to the TV browser" % e)
        return False


def web_join_url(url):
    """Open a meet-up link straight in the Teams web app, skipping the 'open the app?' launcher."""
    u = urllib.parse.urlparse(url)
    if cfg("KASTRUP_DIRECT_WEB", "1") == "1" and u.netloc.endswith("teams.microsoft.com") and u.path.startswith("/l/meetup-join/"):
        return "https://teams.microsoft.com/v2/?meetingjoin=true#" + u.path + ("?" + u.query if u.query else "")
    return url


class Room:
    def __init__(self):
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.audio = Audio()
        self.tv = TV()
        self.pw = self.ctx = self.page = None
        self.browser_error = None
        self._gone = 0
        self.s = {"phase": "idle", "title": "", "since": 0, "mic": True, "cam": True, "hand": False,
                  "vol": 50, "error": None, "notice": None, "signin": False, "watching": None, "putte": None}
        self.worker = threading.Thread(target=self._run, name="room", daemon=True)
        self.worker.start()

    def watchdog(self):
        """If the room worker ever stops, start a fresh one so the console keeps working."""
        while True:
            time.sleep(10)
            if not self.worker.is_alive():
                self.fail(PutteError("internal", detail="room worker stopped - restarted"), "watchdog")
                self.pw = self.ctx = self.page = None
                self.worker = threading.Thread(target=self._run, name="room", daemon=True)
                self.worker.start()

    # -- state
    def _set(self, **kw):
        with self.lock:
            self.s.update(kw)

    def fail(self, err, where="room"):
        err = as_kastrup_error(err, where)
        self._set(error=err.to_dict())
        return err

    def snapshot(self):
        with self.lock:
            s = dict(self.s)
        s.update({"room": ROOM, "detail": ROOM_DETAIL, "version": VERSION, "mode": MODE,
                  "volControl": self.audio.kind is not None,
                  "calendar": calendar_source(), "teamsApp": MODE == "tablet",
                  "browser": self.page is not None, "browserError": self.browser_error,
                  "tvControl": self.tv.ok, "tvOn": self.tv.on, "stt": bool(ELEVEN),
                  "pin": bool(PIN), "now": time.time(),
                  "consoleUrl": "%s://%s:%d" % (SCHEME, lan_ip() or "127.0.0.1", PORT) if MODE == "bar" else ""})
        return s

    # -- the worker thread owns the browser; everything that touches it goes through here
    def do(self, name, *args, wait=True, timeout=20):
        done, box = threading.Event(), {}
        self.q.put((name, args, done, box))
        if not wait:
            return None
        if not done.wait(timeout):
            raise PutteError("busy", detail="%s waited %ss" % (name, timeout))
        if "err" in box:
            raise box["err"]
        return box.get("res")

    def _run(self):
        if WINDOWS and self.audio.kind == "pycaw":
            try:
                import comtypes
                comtypes.CoInitialize()
            except Exception:
                pass
        self._set(vol=self.audio.get())
        if not NO_BROWSER and MODE == "bar":
            try:
                self._start_browser()
            except Exception as e:
                self.browser_error = str(e).splitlines()[0][:200]
                self.fail(PutteError("browser_down", detail=self.browser_error), "starting the TV browser")
        while True:
            try:
                name, args, done, box = self.q.get(timeout=2)
            except queue.Empty:
                try:
                    self._poll()
                except Exception as e:
                    as_kastrup_error(e, "meeting check")
                continue
            try:
                if MODE == "bar" and not NO_BROWSER and name not in ("close", "volume", "tv") and not self._alive():
                    self._revive()
                box["res"] = getattr(self, "_" + name)(*args)
            except Exception as e:
                box["err"] = as_kastrup_error(e, name)
            finally:
                done.set()

    def _alive(self):
        try:
            return self.page is not None and not self.page.is_closed()
        except Exception:
            return False

    def _revive(self):
        """The TV browser was closed or crashed: start it again once, then carry on."""
        warn("TV browser is not running - starting it again")
        try:
            self._close()
        except Exception:
            self.ctx = self.page = self.pw = None
        try:
            self._start_browser()
            self.browser_error = None
        except Exception as e:
            self.browser_error = str(e).splitlines()[0][:200]
            raise PutteError("browser_down", detail=self.browser_error)

    def _start_browser(self, show_home=True):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        args = ["--autoplay-policy=no-user-gesture-required", "--use-fake-ui-for-media-stream",
                "--disable-blink-features=AutomationControlled", "--no-first-run",
                "--noerrdialogs", "--hide-crash-restore-bubble", "--disable-session-crashed-bubble"]
        if not WINDOWED and not HEADLESS:
            args.append("--kiosk")
        if cfg("KASTRUP_SCREEN_X"):
            args.append("--window-position=%s,0" % cfg("KASTRUP_SCREEN_X"))
        kw = dict(user_data_dir=PROFILE, headless=HEADLESS, ignore_https_errors=True,
                  args=args, ignore_default_args=["--enable-automation"])
        if HEADLESS:
            kw["viewport"] = {"width": 1920, "height": 1080}
        else:
            kw["no_viewport"] = True
        channel = cfg("KASTRUP_BROWSER", "msedge" if WINDOWS else "chrome")
        try:
            if channel == "chromium":
                raise RuntimeError("bundled chromium requested")
            self.ctx = self.pw.chromium.launch_persistent_context(channel=channel, **kw)
        except Exception as e:
            log("browser channel %s unavailable (%s) - using Playwright Chromium" % (channel, str(e).splitlines()[0][:120]))
            self.ctx = self.pw.chromium.launch_persistent_context(**kw)
        for origin in ("https://teams.microsoft.com", "https://teams.live.com"):
            try:
                self.ctx.grant_permissions(["microphone", "camera"], origin=origin)
            except Exception:
                pass
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        if show_home:
            self._home()
        log("browser ready (%s)" % ("headless" if HEADLESS else "on screen"))

    # -- Spotify sign-in shown in the TV browser on the bar
    def _spotify_login(self, url):
        if not self.page or not self.ctx:
            import webbrowser
            webbrowser.open(url)
            return
        self._sp_page = self.ctx.new_page()
        self._sp_page.goto(url, wait_until="domcontentloaded", timeout=30000)
        self._sp_page.bring_to_front()

    def _spotify_done(self):
        p = getattr(self, "_sp_page", None)
        if p:
            try:
                p.close()
            except Exception:
                pass
            self._sp_page = None
        if self.page:
            try:
                self.page.bring_to_front()
            except Exception:
                pass

    # -- video on the TV between meetings (Reuters by default)
    def _watch(self, name, url):
        if self.s["phase"] != "idle":
            raise PutteError("bad_request", detail="a meeting is on")
        if not self.page:
            self._set(watching={"name": name, "url": url, "since": time.time(), "playing": True})
            return  # preview / no browser
        log("video on the TV: %s" % url)
        self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        self._set(watching={"name": name, "url": url, "since": time.time(), "playing": False})
        # cookie banner: only what the page needs
        self._click_any(['#onetrust-reject-all-handler', 'button:has-text("Reject All")', 'button:has-text("Reject all")',
                         'button:has-text("Avvisa alla")', 'button:has-text("Only necessary")'], timeout=6)
        end = time.time() + 20
        while time.time() < end:
            try:
                ok = self.page.evaluate("""() => { const v = [...document.querySelectorAll('video')].find(x => x.getClientRects().length);
                    if (!v) return false; v.muted = false; v.play().catch(() => {});
                    (v.closest('[class*="player" i]') || v).scrollIntoView({block: 'center'}); return true; }""")
            except Exception:
                ok = False
            if ok:
                break
            # no player yet: open the first video on the page
            self._click_any(['[data-testid*="video" i] a', 'a[href*="/video/watch/"]', 'button[aria-label*="Play" i]'], timeout=2)
            time.sleep(1)
        self._set(watching=dict(self.s["watching"] or {}, playing=True))

    def _watch_pause(self):
        if not self.s.get("watching"):
            return
        playing = True
        if self.page:
            try:
                playing = self.page.evaluate("""() => { const v = [...document.querySelectorAll('video')].find(x => x.getClientRects().length);
                    if (!v) return null; if (v.paused) { v.play().catch(() => {}); return true; } v.pause(); return false; }""")
            except Exception:
                playing = None
            if playing is None:
                self.page.keyboard.press("k")  # most players: k = play/pause
                playing = not self.s["watching"].get("playing")
        self._set(watching=dict(self.s["watching"], playing=bool(playing)))

    def _watch_stop(self):
        if self.s.get("watching"):
            log("video on the TV stopped")
        self._set(watching=None)
        if self.s["phase"] == "idle":
            self._home()

    def _home(self):
        if self.page:
            try:
                self.page.goto("%s://127.0.0.1:%d/tv" % (SCHEME, PORT), wait_until="domcontentloaded", timeout=15000)
            except Exception as e:
                log("idle screen: %s" % e)

    def _first(self, selectors):
        for sel in selectors:
            try:
                loc = self.page.locator(sel).first
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    def _click_any(self, selectors, timeout):
        end = time.time() + timeout
        while time.time() < end:
            loc = self._first(selectors)
            if loc:
                try:
                    loc.click(timeout=3000)
                    return True
                except Exception:
                    pass
            time.sleep(0.4)
        return False

    def _clear_in_the_way(self):
        """Answer whatever Teams or the Microsoft sign-in put between the room and the meeting. True if it clicked."""
        choice = DEVICE_ADD if cfg("KASTRUP_OTHER_DEVICE", "transfer").lower() == "add" else DEVICE_TRANSFER
        loc = self._first(choice)
        if loc:
            try:
                loc.click(timeout=3000)
                log("Teams asked how to join on this device: chose %s" % ("add this device" if choice is DEVICE_ADD else "transfer to this device"))
                return True
            except Exception:
                pass
        host = urllib.parse.urlparse(self.page.url or "").netloc
        if host.endswith(("login.microsoftonline.com", "login.live.com", "login.microsoft.com")):
            if self._first(['input[type="password"]']):
                return False  # a password is needed: that's for Putte setup, not something to guess
            loc = self._first(SIGNIN_STEPS)
            if loc:
                try:
                    loc.click(timeout=3000)
                    log("Microsoft sign-in step answered at %s" % host)
                    return True
                except Exception:
                    pass
        return False

    LOGIN_HOSTS = ("login.microsoftonline.com", "login.live.com", "login.microsoft.com", "login.windows.net")

    def _on_signin(self):
        host = urllib.parse.urlparse(self.page.url or "").netloc
        return host.endswith(self.LOGIN_HOSTS) or bool(self._first(['input[name="loginfmt"]', 'input[type="password"]']))

    def _wait_for_signin(self):
        """Teams wants a sign-in. Keep it on the screen, fill in the account, and carry on once it's done."""
        account = cfg("KASTRUP_TEAMS_ACCOUNT")
        log("Teams asks for a sign-in: waiting for it on the Lenovo")
        self._set(signin=True, notice={"msg": "Teams wants you to sign in on the Lenovo. Putte joins as soon as you're done.", "at": time.time()})
        try:
            self.page.bring_to_front()
        except Exception:
            pass
        filled = False
        end = time.time() + float(cfg("KASTRUP_SIGNIN_WAIT", "300"))
        try:
            while time.time() < end:
                if not self._on_signin():
                    log("signed in to Teams again")
                    return True
                self._clear_in_the_way()  # account picker, "stay signed in?"
                box = self._first(['input[name="loginfmt"]', 'input[type="email"]'])
                if box and account and not filled:
                    try:
                        if not (box.input_value() or "").strip():
                            box.fill(account)
                            self._click_any(['#idSIButton9', 'input[type="submit"]'], timeout=3)
                        filled = True
                    except Exception:
                        pass
                time.sleep(1)
            return False
        finally:
            self._set(signin=False)

    def _join_now(self, timeout):
        """Press Join now, answering anything Teams shows first."""
        end = time.time() + timeout
        while time.time() < end:
            self._clear_in_the_way()
            loc = self._first(JOIN_NOW)
            if loc:
                try:
                    loc.click(timeout=3000)
                    return True
                except Exception:
                    pass
            if self._first(HANGUP[:3]):
                return True  # Teams went straight into the meeting
            if self._on_signin() and not self._first(SIGNIN_STEPS):
                return "signin"
            time.sleep(0.5)
        return False

    def _read_av(self):
        if not self.page:
            return None
        try:
            r = self.page.evaluate(READ_AV)
        except Exception:
            return None
        upd = {}
        if r.get("mic"):
            upd["mic"] = not any(w in r["mic"] for w in ("unmute", "slå på mikrofon", "sätt på mikrofon", "aktivera ljud"))
        if r.get("cam"):
            upd["cam"] = not any(w in r["cam"] for w in ("turn camera on", "turn on camera", "starta kamera", "slå på kamera", "sätt på kamera"))
        if upd:
            self._set(**upd)
        return r

    def _poll(self):
        if self.s["phase"] != "in" or not self.page or self.s.get("sim"):
            return
        r = self._read_av()
        if r is None:
            return
        self._gone = 0 if r.get("hang") else self._gone + 1
        if self._gone >= 3:  # the meeting ended on its own
            log("meeting ended")
            self._set(phase="idle", title="", hand=False, notice={"msg": "The meeting has ended", "at": time.time()})
            self._gone = 0
            self._home()

    # -- actions (run on the worker thread)
    def _join(self, url, title, simulate=False):
        if simulate or not self.page:
            self._set(phase="in", title=title, since=time.time(), mic=True, cam=True, hand=False, sim=True)
            return
        self._set(phase="joining", title=title, since=time.time(), hand=False, sim=False, watching=None)
        try:
            # 1st try: straight into the Teams web app; 2nd try: the meeting link as sent, through Teams' own launcher page
            targets = [web_join_url(url)]
            if targets[0] != url:
                targets.append(url)
            teams_link = urllib.parse.urlparse(url).netloc.endswith(TEAMS_HOSTS)
            joined, where = False, ""
            signed_in_again = False
            for n, target in enumerate(targets, 1):
                log("joining %s (try %d): opening Teams" % (title, n))
                self.page.goto(target, wait_until="domcontentloaded", timeout=45000)
                self._click_any(LAUNCHER, timeout=8)
                self._click_any(PREJOIN_EXTRA, timeout=2)
                got = self._join_now(timeout=45 if n < len(targets) else 60)
                if got == "signin" and not signed_in_again:
                    if not self._wait_for_signin():
                        self._snapshot("join-signin")
                        raise PutteError("teams_signin", detail="nobody finished the sign-in at %s" % self._where())
                    signed_in_again = True
                    self.page.goto(target, wait_until="domcontentloaded", timeout=45000)  # back to the meeting
                    self._click_any(LAUNCHER, timeout=8)
                    self._click_any(PREJOIN_EXTRA, timeout=2)
                    got = self._join_now(timeout=60)
                if got is True:
                    joined = True
                    break
                where = self._where()
                host = urllib.parse.urlparse(self.page.url or "").netloc
                if teams_link and host and not host.endswith(TEAMS_HOSTS):
                    self._snapshot("join-signin")
                    raise PutteError("teams_signin", detail="Teams sent the browser to %s" % where)
                if self._first(['input[type="email"]', 'input[name="loginfmt"]', 'input[type="password"]']):
                    self._snapshot("join-signin")
                    raise PutteError("teams_signin", detail="sign-in form at %s" % where)
                log("joining %s (try %d): no Join now button at %s" % (title, n, where))
            if not joined:
                shot = self._snapshot("join-failed")
                raise PutteError("teams_join", detail="no Join now button; stopped at %s%s" % (where, "; screenshot " + shot if shot else ""))
            end = time.time() + 120
            while time.time() < end and not self._first(HANGUP[:3]):
                self._clear_in_the_way()  # e.g. "how do you want to join on this device?" after Join now
                if self._on_signin() and not self._first(SIGNIN_STEPS) and not self._wait_for_signin():
                    raise PutteError("teams_signin", detail="nobody finished the sign-in at %s" % self._where())
                time.sleep(0.5)  # lobby or connecting
            self._gone = 0
            self._set(phase="in", since=time.time())
            self._read_av()
            log("joined %s" % title)
        except Exception as e:
            self._set(phase="idle", title="")
            if not isinstance(e, PutteError):
                e = PutteError("teams_join", detail="%s: %s" % (type(e).__name__, str(e).splitlines()[0][:200]))
            self.fail(e, "joining %s" % title)
            self._home()

    def _where(self):
        """Page title and address, for the log when a step doesn't go through."""
        try:
            title = (self.page.title() or "").strip()
        except Exception:
            title = ""
        u = urllib.parse.urlparse(self.page.url or "")
        return "%s (%s%s)" % (title or "untitled page", u.netloc, u.path[:40])

    def _snapshot(self, name):
        """A picture of what the TV browser showed, saved next to the log."""
        try:
            path = os.path.join(DATA, "%s.png" % name)
            self.page.screenshot(path=path)
            return path
        except Exception:
            return ""

    def _mic(self):
        if self.s.get("sim") or not self.page:
            self._set(mic=not self.s["mic"])
            return
        want = not self.s["mic"]
        loc = self._first(MIC)
        if loc:
            loc.click(timeout=3000)
        else:
            self.page.keyboard.press("Control+Shift+M")
        time.sleep(0.4)
        if self._read_av() is None or not self._first(MIC):
            self._set(mic=want)

    def _camera(self):
        if self.s.get("sim") or not self.page:
            self._set(cam=not self.s["cam"])
            return
        loc = self._first(CAM)
        if not loc:
            raise PutteError("teams_control", detail="camera button")
        loc.click(timeout=3000)
        time.sleep(0.4)
        self._read_av()

    def _hand(self):
        if self.page and not self.s.get("sim"):
            self.page.keyboard.press("Control+Shift+K")
        self._set(hand=not self.s["hand"])

    def _leave(self):
        title = self.s["title"]
        if self.page and not self.s.get("sim"):
            self._set(phase="leaving")
            if not self._click_any(HANGUP, timeout=4):
                log("leave button not found - going home anyway")
            time.sleep(1.5)
            self._home()
        self._set(phase="idle", title="", hand=False, sim=False)
        log("left %s" % title)

    def _volume(self, value):
        self._set(vol=self.audio.set(value))

    def _tv(self, on):
        self.tv.power(on)

    def _close(self):
        if self.ctx:
            self.ctx.close()
        if self.pw:
            self.pw.stop()
        self.ctx = self.page = self.pw = None

    def _teams_login(self):
        if not self.page:
            raise PutteError("browser_down")
        self.page.goto("https://teams.microsoft.com/v2/", wait_until="domcontentloaded", timeout=45000)


room = None  # created in main()


# ---------------------------------------------------------------- Google Docs (drive.file) + speaker-notes agent

GOOGLE_TOKEN = os.path.join(DATA, "google_token.json")
NOTES_FILE = os.path.join(DATA, "speaker_notes.json")
NOTES_FOLDER = "Putte speaker notes"


class Google:
    """Google sign-in for devices (a code you enter at google.com/device) and Drive uploads that become Google Docs.
    Scope drive.file: Putte only ever sees the files it creates."""
    SCOPE = "https://www.googleapis.com/auth/drive.file openid email"
    DEVICE_URL = "https://oauth2.googleapis.com/device/code"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    API = "https://www.googleapis.com"

    def __init__(self):
        self.lock = threading.Lock()
        self.pending = None
        try:
            self.tok = json.load(open(GOOGLE_TOKEN, encoding="utf-8"))
        except Exception:
            self.tok = {}

    @staticmethod
    def creds():
        return cfg("GOOGLE_CLIENT_ID"), cfg("GOOGLE_CLIENT_SECRET")

    @property
    def ready(self):
        return bool(self.creds()[0] and self.tok.get("refresh_token"))

    def _post(self, url, data):
        req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
        try:
            return http_json(req, timeout=20, retries=1)
        except HttpFailure as e:
            try:
                return json.loads(e.body or "{}")
            except ValueError:
                return {"error": "http_%s" % e.status}

    def _store(self, r):
        email = self.tok.get("email", "")
        if r.get("id_token"):
            try:
                import base64
                part = r["id_token"].split(".")[1]
                email = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email", email)
            except Exception:
                pass
        self.tok = {"access_token": r["access_token"], "refresh_token": r.get("refresh_token", self.tok.get("refresh_token")),
                    "expires_at": time.time() + int(r.get("expires_in", 3600)), "email": email}
        tmp = GOOGLE_TOKEN + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.tok, f)
        os.replace(tmp, GOOGLE_TOKEN)

    def begin(self):
        cid, secret = self.creds()
        if not cid or not secret:
            raise PutteError("google_not_set")
        f = self._post(self.DEVICE_URL, {"client_id": cid, "scope": self.SCOPE})
        if "device_code" not in f:
            desc = (f.get("error_description") or f.get("error") or "no answer")[:200]
            if f.get("error") in ("invalid_client", "unauthorized_client"):
                raise PutteError("settings", "Google doesn't accept that client. It must be the type 'TVs and Limited Input devices'.", detail=desc)
            raise PutteError("google_error", detail=desc)
        self.pending = {"code": f["user_code"], "url": f.get("verification_url") or "https://www.google.com/device",
                        "expires": time.time() + int(f.get("expires_in", 1800)), "error": None}
        pend = self.pending

        def wait():
            interval, end = int(f.get("interval", 5)), time.time() + int(f.get("expires_in", 1800))
            try:
                while time.time() < end and self.pending is pend:
                    time.sleep(interval)
                    r = self._post(self.TOKEN_URL, {
                        "client_id": cid, "client_secret": secret, "device_code": f["device_code"],
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
                    if "access_token" in r:
                        self._store(r)
                        self.pending = None
                        log("Google Docs connected (%s)" % self.tok.get("email", ""))
                        return
                    err = r.get("error")
                    if err == "authorization_pending":
                        continue
                    if err == "slow_down":
                        interval += 5
                        continue
                    pend["error"] = "Google stopped the connection: %s" % (r.get("error_description") or err)
                    return
                if self.pending is pend:
                    pend["error"] = "The code expired. Tap Connect for a new one."
            except PutteError as e:
                pend["error"] = "%s %s" % (record(e, "Google connect").message, e.hint)
        threading.Thread(target=wait, name="google-connect", daemon=True).start()
        return pend

    def status(self):
        pend = self.pending
        if pend and pend["expires"] < time.time():
            pend = self.pending = None
        return {"set": all(self.creds()), "connected": self.ready, "email": self.tok.get("email") if self.ready else None, "pending": pend}

    def disconnect(self):
        self.tok, self.pending = {}, None
        if os.path.exists(GOOGLE_TOKEN):
            os.remove(GOOGLE_TOKEN)

    def token(self, force=False):
        cid, secret = self.creds()
        if not cid or not secret:
            raise PutteError("google_not_set")
        if not self.tok.get("refresh_token"):
            raise PutteError("google_signin")
        with self.lock:
            if not force and self.tok.get("access_token") and self.tok.get("expires_at", 0) > time.time() + 120:
                return self.tok["access_token"]
            r = self._post(self.TOKEN_URL, {"client_id": cid, "client_secret": secret,
                                            "refresh_token": self.tok["refresh_token"], "grant_type": "refresh_token"})
            if "access_token" not in r:
                if r.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client"):
                    self.disconnect()
                    raise PutteError("google_signin", detail=r.get("error_description") or r.get("error"))
                raise PutteError("google_error", detail=str(r)[:200])
            self._store(r)
            return r["access_token"]

    def call(self, method, url, body=None, ctype="application/json"):
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        for attempt in (1, 2):
            req = urllib.request.Request(url, data=data, method=method,
                                         headers={"Authorization": "Bearer " + self.token(force=attempt == 2), "Content-Type": ctype})
            try:
                return http_json(req, timeout=40)
            except HttpFailure as e:
                if e.status == 401 and attempt == 1:
                    continue
                if e.status == 401:
                    raise PutteError("google_signin", detail=e.body)
                if e.status == 403 and ("has not been used" in e.body or "is disabled" in e.body):
                    raise PutteError("settings", "Turn on the Google Drive API in the Google Cloud project, then try again.", detail=e.body)
                raise PutteError("google_error", detail="%s %s" % (e.status, e.body))

    def folder(self):
        cache = os.path.join(DATA, "google_folder.json")
        try:
            cached = json.load(open(cache, encoding="utf-8"))
            if cached.get("email") == self.tok.get("email") and cached.get("id"):
                return cached["id"]
        except Exception:
            pass
        q = "name = '%s' and mimeType = 'application/vnd.google-apps.folder' and trashed = false" % NOTES_FOLDER
        found = self.call("GET", self.API + "/drive/v3/files?" + urllib.parse.urlencode({"q": q, "fields": "files(id)"}))
        fid = (found.get("files") or [{}])[0].get("id")
        if not fid:
            fid = self.call("POST", self.API + "/drive/v3/files?fields=id",
                            {"name": NOTES_FOLDER, "mimeType": "application/vnd.google-apps.folder"})["id"]
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"id": fid, "email": self.tok.get("email")}, f)
        return fid

    def create_doc(self, name, html_body):
        meta = {"name": name, "mimeType": "application/vnd.google-apps.document", "parents": [self.folder()]}
        b = "kastrup" + uuid.uuid4().hex
        body = ("--%s\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n%s\r\n--%s\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n"
                % (b, json.dumps(meta), b)).encode("utf-8") + html_body.encode("utf-8") + ("\r\n--%s--\r\n" % b).encode()
        r = self.call("POST", self.API + "/upload/drive/v3/files?uploadType=multipart&fields=id,webViewLink",
                      body, "multipart/related; boundary=" + b)
        return r.get("webViewLink") or "https://docs.google.com/document/d/%s/edit" % r["id"]


google = Google()
_notes_lock = threading.Lock()
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"


def notes_index():
    try:
        return json.load(open(NOTES_FILE, encoding="utf-8"))
    except Exception:
        return {}


def _clean_invite(text):
    """Drop the Teams join boilerplate from an invite so only the agenda and message remain."""
    keep = []
    for line in (text or "").splitlines():
        l_ = line.strip()
        if re.match(r"(?i)^(_{5,}|-{5,}|microsoft teams|join (the meeting|on your computer|with a video)|click here to join|meeting id|passcode|dial in|need help|for organizers|learn more|meeting options|\+\d[\d\s()-]{6,}|https?://)", l_):
            continue
        keep.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()[:4000]


_ALLOWED = {"h2", "h3", "p", "ul", "ol", "li", "b", "strong", "em", "i", "br"}


def _safe_html(fragment):
    def tag(m):
        name = m.group(2).lower()
        return "<%s%s>" % (m.group(1), name) if name in _ALLOWED else ""
    fragment = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", fragment)
    return re.sub(r"<(/?)([a-zA-Z0-9]+)[^>]*>", tag, fragment)


# ---------------------------------------------------------------- Spotify (mini player on the console)
# Same Spotify app as Putte Utsikt: SPOTIPY_CLIENT_ID / SPOTIPY_CLIENT_SECRET in putte.env or kastrup.env,
# redirect URI http://127.0.0.1:8888/callback. Sign-in happens once on the bar; the token is kept in data/.

SPOTIFY_TOKEN = os.path.join(DATA, "spotify_token.json")
SPOTIFY_SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"


class Spotify:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = None      # {"url", "since", "error"}
        self._state = {"at": 0.0, "data": None}

    @staticmethod
    def creds():
        cid = cfg("SPOTIPY_CLIENT_ID") or cfg("SPOTIFY_CLIENT_ID")
        sec = cfg("SPOTIPY_CLIENT_SECRET") or cfg("SPOTIFY_CLIENT_SECRET")
        red = cfg("SPOTIPY_REDIRECT_URI") or cfg("SPOTIFY_REDIRECT_URI") or "http://127.0.0.1:8888/callback"
        return cid.strip(), sec.strip(), red.strip()

    def _token_file(self):
        for p in (SPOTIFY_TOKEN, os.path.join(HERE, ".spotify_cache"), os.path.join(DATA, ".spotify_cache")):
            if os.path.isfile(p):
                return p  # a .spotify_cache copied over from Putte Utsikt works too
        return SPOTIFY_TOKEN

    def _load(self):
        try:
            with open(self._token_file(), encoding="utf-8") as f:
                t = json.load(f)
                return t if t.get("refresh_token") or t.get("access_token") else None
        except (OSError, ValueError):
            return None

    def _save(self, tok):
        tok["expires_at"] = int(time.time() + int(tok.get("expires_in", 3600)))
        with open(SPOTIFY_TOKEN + ".tmp", "w", encoding="utf-8") as f:
            json.dump(tok, f)
        os.replace(SPOTIFY_TOKEN + ".tmp", SPOTIFY_TOKEN)

    def _token_call(self, fields):
        cid, sec, _ = self.creds()
        auth = base64.b64encode(("%s:%s" % (cid, sec)).encode()).decode()
        req = urllib.request.Request("https://accounts.spotify.com/api/token", data=urllib.parse.urlencode(fields).encode(),
                                     headers={"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    def access(self):
        with self.lock:
            t = self._load()
            if not t:
                return None
            if t.get("expires_at", 0) - 60 > time.time() and t.get("access_token"):
                return t["access_token"]
            try:
                new = self._token_call({"grant_type": "refresh_token", "refresh_token": t["refresh_token"]})
            except Exception as e:
                warn("spotify token refresh: %s" % e)
                return None
            new.setdefault("refresh_token", t["refresh_token"])
            self._save(new)
            return new["access_token"]

    def status(self):
        cid, sec, _ = self.creds()
        return {"set": bool(cid and sec), "connected": bool(self._load()), "pending": self.pending}

    # sign-in: listen on the redirect port, open Spotify's page in the TV browser on the bar
    def begin(self):
        cid, sec, red = self.creds()
        if not (cid and sec):
            raise PutteError("settings", "Add the Spotify client ID and secret first (the same as Putte Utsikt).")
        u = urllib.parse.urlparse(red)
        url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode(
            {"client_id": cid, "response_type": "code", "redirect_uri": red, "scope": SPOTIFY_SCOPES, "show_dialog": "true"})
        me = self

        class CB(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
                ok = False
                if q.get("code"):
                    try:
                        me._save(me._token_call({"grant_type": "authorization_code", "code": q["code"], "redirect_uri": red}))
                        ok = True
                        log("Spotify connected")
                    except Exception as e:
                        me.pending = dict(me.pending or {}, error="Spotify didn't accept the sign-in: %s" % e)
                else:
                    me.pending = dict(me.pending or {}, error="Spotify sign-in was cancelled.")
                body = ("<html><body style='font-family:sans-serif;background:#0A1B39;color:#F3EEE4;padding:60px;text-align:center'>"
                        "<h1 style='color:#E3B27A'>%s</h1><p>You can go back to the console.</p></body></html>" %
                        ("Spotify is connected" if ok else "Spotify isn't connected")).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
                if ok:
                    me.pending = None
                threading.Thread(target=lambda: (time.sleep(1.5), room.do("spotify_done", wait=False)), daemon=True).start()
                threading.Thread(target=srv.shutdown, daemon=True).start()

            def log_message(self, *a):
                pass

        try:
            srv = http.server.HTTPServer((u.hostname or "127.0.0.1", u.port or 8888), CB)
        except OSError as e:
            raise PutteError("settings", "Port %s is busy, so the Spotify sign-in can't listen for the answer." % (u.port or 8888), detail=str(e))
        threading.Thread(target=srv.serve_forever, name="spotify-signin", daemon=True).start()
        threading.Timer(600, srv.shutdown).start()
        self.pending = {"url": url, "since": time.time(), "error": None}
        room.do("spotify_login", url, timeout=30)
        return self.pending

    def disconnect(self):
        for p in (SPOTIFY_TOKEN,):
            try:
                os.remove(p)
            except OSError:
                pass

    def _api(self, method, path, body=None):
        tok = self.access()
        if not tok:
            raise PutteError("settings", "Spotify isn't connected. Connect it in Settings.")
        req = urllib.request.Request("https://api.spotify.com/v1" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else (b"" if method != "GET" else None),
                                     headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise PutteError("settings", "Nothing is playing. Start Spotify on a speaker or your phone first.")
            if e.code == 403:
                raise PutteError("settings", "Spotify only lets Premium accounts control playback.")
            raise PutteError("settings", "Spotify answered with an error (%d)." % e.code)
        except (urllib.error.URLError, socket.timeout, OSError) as e:
            raise PutteError("settings", "Putte couldn't reach Spotify.", detail=str(e))

    def now(self):
        if not self._load():
            return {"ok": True, "connected": False, "set": all(self.creds()[:2])}
        if time.time() - self._state["at"] < 2 and self._state["data"]:
            return self._state["data"]
        try:
            p = self._api("GET", "/me/player") or {}
        except PutteError as e:
            return {"ok": True, "connected": True, "playing": False, "error": e.message}
        item = p.get("item") or {}
        imgs = (item.get("album") or {}).get("images") or (item.get("show") or {}).get("images") or []
        d = {"ok": True, "connected": True, "active": bool(item), "playing": bool(p.get("is_playing")),
             "title": item.get("name", ""),
             "artist": ", ".join(a.get("name", "") for a in item.get("artists") or []) or (item.get("show") or {}).get("name", ""),
             "art": (imgs[-2] if len(imgs) > 1 else imgs[0])["url"] if imgs else "",
             "device": (p.get("device") or {}).get("name", ""),
             "progress": p.get("progress_ms") or 0, "duration": item.get("duration_ms") or 0}
        self._state.update(at=time.time(), data=d)
        return d

    def act(self, action):
        paths = {"play": ("PUT", "/me/player/play"), "pause": ("PUT", "/me/player/pause"),
                 "next": ("POST", "/me/player/next"), "prev": ("POST", "/me/player/previous")}
        if action == "toggle":
            action = "pause" if (self.now() or {}).get("playing") else "play"
        if action not in paths:
            raise PutteError("bad_request", detail="spotify action %s" % action)
        self._api(*paths[action])
        self._state["at"] = 0.0
        time.sleep(0.35)
        return self.now()


spotify = Spotify()


def write_speaker_notes(meeting_id, points=""):
    """The speaker-notes agent: Claude drafts the notes, Google Docs keeps them. Returns the doc link."""
    m = find_meeting(meeting_id)
    if not m:
        raise PutteError("no_meeting", detail=meeting_id)
    key = cfg("ANTHROPIC_API_KEY")
    if not key:
        raise PutteError("notes_no_key")
    google.token()  # fail fast, before Claude spends time, if Google isn't connected
    st = _parse(m["start"]).astimezone()
    when = st.strftime("%A %d %B %Y, %H:%M")
    invite = _clean_invite(_invite.get(meeting_id, ""))
    prompt = ("Meeting: %s\nWhen: %s\n%s\n\nInvite text:\n%s\n\nWhat I want to get across:\n%s"
              % (m["title"], when, m.get("who") or "", invite or "(no invite text)",
                 points.strip() or "(nothing added - work from the invite)"))
    system = ("You are the speaker-notes assistant in Putte, a meeting-room system. Write short, practical speaker notes the "
              "person can glance at while speaking in this meeting. Use the language of the invite and the person's points "
              "(Swedish or English). Plain, direct sentences; no filler. Output ONLY an HTML fragment using <h2>, <h3>, <p>, <ul>, "
              "<li> and <b>. Sections, in order: Purpose (one line); Opening (two or three lines to say); Key points (three to six "
              "bullets, each a sentence to say); Questions to ask (two to four); Decisions and asks (what you need from the room); "
              "Close (one or two lines). Never invent facts, figures, names, dates or decisions that are not in the input; where "
              "something is needed but unknown, write [to fill].")
    req = urllib.request.Request(ANTHROPIC_URL, method="POST",
                                 data=json.dumps({"model": cfg("KASTRUP_MODEL", "claude-sonnet-5"), "max_tokens": 1800,
                                                  "system": system, "messages": [{"role": "user", "content": prompt}]}).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        r = http_json(req, timeout=90, retries=1)
    except HttpFailure as e:
        if e.status == 401:
            raise PutteError("settings", "Claude didn't accept ANTHROPIC_API_KEY. Check it in putte.env.", detail=e.body)
        raise PutteError("notes_error", detail="%s %s" % (e.status, e.body[:200]))
    text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text").strip()
    text = re.sub(r"^```(?:html)?|```$", "", text, flags=re.M).strip()
    if len(text) < 40:
        raise PutteError("notes_error", detail="empty answer")
    esc = lambda x: x.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    doc = ("<html><head><meta charset='utf-8'></head><body>"
           "<h1>%s</h1><p><i>%s%s</i></p>%s<hr><p><i>Speaker notes by Putte, %s.%s</i></p></body></html>"
           % (esc(m["title"]), esc(when), (" &middot; " + esc(m["who"])) if m.get("who") else "", _safe_html(text),
              dt.datetime.now().strftime("%d %b %Y %H:%M"), (" Your points: " + esc(points.strip())) if points.strip() else ""))
    name = "%s %s - speaker notes" % (st.strftime("%Y-%m-%d %H.%M"), re.sub(r"[\\/:*?\"<>|]", " ", m["title"]).strip())
    url = google.create_doc(name, doc)
    with _notes_lock:
        idx = notes_index()
        idx[meeting_id] = {"url": url, "title": m["title"], "start": m["start"], "at": time.time()}
        tmp = NOTES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(idx, f)
        os.replace(tmp, NOTES_FILE)
    log("speaker notes for %s saved to Google Docs" % m["title"])
    return url


# ---------------------------------------------------------------- voice

SWEDISH = re.compile(r"\b(anslut|gå med|nästa|mötet?|starta|tysta|lämna|avsluta|kameran?|högre|lägre|tystare|räck|handen|mikrofonen|volymen|spela|pausa|låt(en)?|nyheter(na)?|visa|stäng|vad|förra|musik(en)?)\b", re.I)
INTENTS = [
    ("video_stop", r"(stop|close|end) (the )?(video|reuters|news)|stäng (av )?(videon|nyheterna|reuters)|stoppa (videon|nyheterna)|back to the clock|tillbaka till klockan"),
    ("video", r"\b(reuters|news video|the news|nyheterna|nyheter|visa nyheter)\b"),
    ("music_next", r"(next (song|track)|skip( this)?( song| track)?|nästa (låt|spår)|hoppa över)"),
    ("music_prev", r"(previous (song|track)|last (song|track)|förra (låten|spåret)|föregående)"),
    ("music_pause", r"(pause|stop) (the )?(music|spotify|song)|pausa|stoppa musiken|stäng av musiken"),
    ("music_what", r"(what('s| is) (playing|this song)|vad (spelas|är det här för låt))"),
    ("music_play", r"(play|resume|start) (some )?(music|spotify)|spela( musik| spotify)?\b|fortsätt spela"),
    ("notes", r"(speaker notes|talking points|talarmanus|stödanteckningar|anteckningar till|anteckningar för)"),
    ("leave", r"\b(leave|hang up|end (the )?(call|meeting)|lämna|avsluta|lägg på)\b"),
    ("unmute", r"\b(unmute|slå på (mikrofonen|ljudet)|sätt på mikrofonen)\b"),
    ("mute", r"\b(mute|tysta|stäng av (mikrofonen|ljudet))\b"),
    ("cam_off", r"(camera off|turn off the camera|stäng av kameran)"),
    ("cam_on", r"(camera on|turn on the camera|sätt på kameran|slå på kameran)"),
    ("hand", r"(raise|lower) (my |the |your )?hand|räck upp|ta ner handen"),
    ("louder", r"\b(louder|volume up|turn it up|högre)\b"),
    ("quieter", r"\b(quieter|volume down|turn it down|lägre|tystare)\b"),
    ("meetnow", r"(meet now|start a meeting|new meeting|starta (ett )?möte|nytt möte)"),
    ("join", r"\b(join|anslut|gå med|koppla upp)\b"),
]
REPLIES = {
    "join": ("Joining %s now.", "Ansluter till %s nu."),
    "nothing": ("Nothing is booked. Say “meet now” to start one.", "Inget är bokat. Säg ”starta möte” för att börja ett."),
    "meetnow": ("Starting a meeting.", "Startar ett möte."),
    "leave": ("Leaving the meeting.", "Lämnar mötet."),
    "mute": ("The room is muted.", "Rummet är tystat."),
    "unmute": ("The room can be heard.", "Rummet hörs nu."),
    "cam_off": ("Camera off.", "Kameran är av."),
    "cam_on": ("Camera on.", "Kameran är på."),
    "hand": ("Done.", "Klart."),
    "louder": ("Louder.", "Högre."),
    "quieter": ("Quieter.", "Lägre."),
    "notes": ("Speaker notes for %s are in Google Docs.", "Talarmanus för %s finns i Google Docs."),
    "unknown": ("Here I can join, start, mute and leave meetings, play Reuters on the TV and control Spotify.",
                "Här kan jag ansluta, starta, tysta och lämna möten, visa Reuters på TV:n och styra Spotify."),
    "video": ("Reuters is on the TV.", "Reuters visas på TV:n."),
    "video_stop": ("Back to the clock.", "Tillbaka till klockan."),
    "music_play": ("Playing.", "Spelar."),
    "music_pause": ("Paused.", "Pausat."),
    "music_next": ("Next song.", "Nästa låt."),
    "music_prev": ("Previous song.", "Förra låten."),
    "music_what": ("That's %s.", "Det är %s."),
    "music_none": ("Nothing is playing on Spotify.", "Inget spelas på Spotify."),
    "busy": ("Not during a meeting.", "Inte under ett möte."),
    "notin": ("There is no meeting running.", "Inget möte pågår."),
    "inteams": ("In the meeting, use the buttons in Teams.", "I mötet använder du knapparna i Teams."),
}


def tts(text):
    """Putte's answer spoken in Roger's voice (ElevenLabs), like Putte Utsikt. Cached, so the same answer costs nothing twice."""
    if not ELEVEN:
        raise PutteError("voice_not_set")
    text = (text or "").strip()[:600]
    if not text:
        raise PutteError("bad_request", detail="nothing to say")
    voice = (cfg("ELEVENLABS_VOICE_ID") or "CwhRBWXzGAHq8TQ4Fs17").strip().strip('"').strip("'").split("#")[0].strip() or "CwhRBWXzGAHq8TQ4Fs17"
    model = cfg("ELEVENLABS_MODEL", "eleven_multilingual_v2").strip()
    import hashlib
    cache_dir = os.path.join(DATA, "tts")
    os.makedirs(cache_dir, exist_ok=True)
    cached = os.path.join(cache_dir, hashlib.sha1(("%s|%s|%s" % (voice, model, text)).encode("utf-8")).hexdigest() + ".mp3")
    if os.path.isfile(cached) and os.path.getsize(cached) > 500:
        with open(cached, "rb") as f:
            return f.read()
    body = json.dumps({"text": text, "model_id": model,
                       "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True}}).encode("utf-8")
    req = urllib.request.Request("https://api.elevenlabs.io/v1/text-to-speech/" + voice, data=body, method="POST",
                                 headers={"xi-api-key": ELEVEN, "content-type": "application/json", "accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            audio = r.read()
    except urllib.error.HTTPError as e:
        raise PutteError("voice_key" if e.code == 401 else "voice_down", detail="text-to-speech HTTP %d" % e.code)
    except (urllib.error.URLError, socket.timeout, OSError) as e:
        raise PutteError("voice_down", detail=str(e))
    try:
        with open(cached, "wb") as f:
            f.write(audio)
    except OSError:
        pass
    log("spoke %d KB in voice %s" % (len(audio) // 1024, voice))
    return audio


def stt(audio, ctype):
    if not ELEVEN:
        raise PutteError("voice_not_set")
    if len(audio) < 1200:  # a few hundred bytes = just the container header, nothing said
        raise PutteError("voice_empty")
    ext = "webm" if "webm" in ctype else "ogg" if "ogg" in ctype else "mp4" if "mp4" in ctype else "wav"
    last = None
    for model in dict.fromkeys([cfg("ELEVENLABS_STT_MODEL", "scribe_v2"), "scribe_v1"]):
        b = uuid.uuid4().hex
        fields = [("model_id", model)]
        if cfg("PUTTE_STT_LANGUAGE"):
            fields.append(("language_code", cfg("PUTTE_STT_LANGUAGE")))
        body = b"".join(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (b, k, v)).encode() for k, v in fields)
        body += ('--%s\r\nContent-Disposition: form-data; name="file"; filename="ring.%s"\r\nContent-Type: %s\r\n\r\n' % (b, ext, ctype)).encode()
        body += audio + ("\r\n--%s--\r\n" % b).encode()
        req = urllib.request.Request("https://api.elevenlabs.io/v1/speech-to-text", data=body, method="POST",
                                     headers={"xi-api-key": ELEVEN, "Content-Type": "multipart/form-data; boundary=" + b})
        try:
            text = (http_json(req, timeout=30, retries=1).get("text") or "").strip()
            if not text:
                raise PutteError("voice_empty")
            return text
        except HttpFailure as e:
            last = "%s %s" % (e.status, e.body[:160])
            if e.status == 401:
                raise PutteError("voice_key", detail=last)
            if e.status in (402, 429):
                raise PutteError("voice_quota", detail=last)
            if e.status >= 500:
                raise PutteError("voice_down", detail=last)
            # 400/422: this model may not be on the plan - try the next one
        except PutteError as e:
            if e.code == "offline":
                raise PutteError("voice_down", detail=e.detail)
            raise
    raise PutteError("voice_down", detail=last or "")


def command(text):
    out = _command(text)
    try:
        room._set(putte={"text": out.get("reply", ""), "heard": text, "at": time.time(), "listening": False})
    except Exception:
        pass
    return out


def _command(text):
    t = (text or "").lower()
    sv = 1 if SWEDISH.search(t) else 0
    act = next((name for name, rx in INTENTS if re.search(rx, t)), "unknown")
    s = room.snapshot()
    in_meeting = s["phase"] in ("in", "joining")
    say = lambda k, *a: {"reply": (REPLIES[k][sv] % a) if a else REPLIES[k][sv]}  # noqa: E731
    if act == "video":
        if in_meeting:
            return say("busy")
        src = VIDEO_SOURCES["reuters"]
        room.do("watch", src["name"], src["url"], timeout=60)
        return say("video")
    if act == "video_stop":
        room.do("watch_stop", timeout=30)
        return say("video_stop")
    if act.startswith("music_"):
        if act == "music_what":
            d = spotify.now()
            return say("music_what", "%s by %s" % (d["title"], d["artist"]) if sv == 0 else "%s med %s" % (d["title"], d["artist"])) if d.get("active") else say("music_none")
        spotify.act({"music_play": "play", "music_pause": "pause", "music_next": "next", "music_prev": "prev"}[act])
        return say(act)
    if act == "notes":
        items = meetings()["items"]
        nxt = next((m for m in items if not m.get("demo")), None) or (items[0] if items else None)
        if not nxt:
            return say("nothing")
        points = re.split(r"(?i)(?:speaker notes|talking points|talarmanus|stödanteckningar|anteckningar till|anteckningar för)", text, 1)[-1]
        url = write_speaker_notes(nxt["id"], points.strip(" :,.-"))
        out = say("notes", nxt["title"])
        out["notesUrl"] = url
        return out
    if act == "join":
        if in_meeting:
            return say("unknown")
        items = meetings()["items"]
        nxt = next((m for m in items if m.get("joinUrl") or (m.get("demo") and MODE == "bar")), None)
        if not nxt:
            return say("nothing")
        out = say("join", nxt["title"])
        out.update(start_meeting(nxt))
        return out
    if act == "meetnow":
        out = say("meetnow")
        out.update(do_meet_now())
        return out
    if act in ("leave", "mute", "unmute", "cam_off", "cam_on", "hand") and MODE == "tablet":
        return say("inteams")
    if act in ("leave", "mute", "unmute", "cam_off", "cam_on", "hand") and not in_meeting:
        return say("notin")
    if act == "leave":
        room.do("leave", timeout=30)
    elif act == "mute" and s["mic"]:
        room.do("mic")
    elif act == "unmute" and not s["mic"]:
        room.do("mic")
    elif act == "cam_off" and s["cam"]:
        room.do("camera")
    elif act == "cam_on" and not s["cam"]:
        room.do("camera")
    elif act == "hand":
        room.do("hand")
    elif act == "louder":
        room.do("volume", s["vol"] + 10)
    elif act == "quieter":
        room.do("volume", s["vol"] - 10)
    return say(act)


def start_meeting(m):
    """Bar: opens the meeting straight in the Teams app (msteams:// deep link via the Windows
    shell - no browser tab, no 'open Teams or web?' question); falls back to the TV browser.
    Tablet: returns the link that opens the Teams app."""
    if MODE == "tablet":
        if m.get("demo") or not m.get("joinUrl"):
            raise PutteError("sample")
        log("opening Teams: %s" % m.get("title"))
        return {"open": teams_app_url(m["joinUrl"]), "title": m.get("title")}
    if m.get("joinUrl"):
        if urllib.parse.urlparse(m["joinUrl"]).netloc.endswith(TEAMS_HOSTS):
            if open_teams_app(m["joinUrl"], m.get("title") or ""):
                return {"app": True, "title": m.get("title")}
        room.do("join", m["joinUrl"], m["title"], wait=False)
        room._set(phase="joining", title=m["title"])
    else:
        # no Teams link on this meeting: the room still joins (simulated), so every meeting has a working Join button
        room.do("join", None, m["title"], True)
    return {}


def do_meet_now():
    if not graph.ready:
        if MODE == "tablet":
            raise PutteError("ms365_not_set" if not CLIENT_ID else "ms365_signin")
        room.do("join", None, "Meet now", True)
        return {}
    return start_meeting({"joinUrl": meet_now_url(), "title": "Meet now"})


# ---------------------------------------------------------------- backgrounds (Unsplash)
# Same idea as Putte Utsikt's unsplash.py: one real photo per time of day, cached
# in data/, re-fetched every couple of days. Uses UNSPLASH_ACCESS_KEY from putte.env.

BG_SCENES = ("dawn", "day", "dusk", "night")
BG_QUERIES = {
    "dawn": "misty sunrise over the sea sweden",
    "day": "oresund coast summer",
    "dusk": "oresund bridge sunset",
    "night": "northern lights over sweden",
}
BG_CREDITS = os.path.join(DATA, "bg-credits.json")
_bg_lock = threading.Lock()
_bg = {"error": None, "checked": 0.0, "busy": False}


class BgError(Exception):
    pass


def _unsplash_block_key():
    """The raw block pasted from unsplash.com/oauth/applications ('Access Key=...'
    under an 'unsplash' heading) - the same thing Utsikt reads."""
    for p in (os.environ.get("PUTTE_ENV", ""), r"C:\putte speaker\config\putte.env",
              os.path.expanduser("~/putte/config/putte.env"), os.path.expanduser("~/portfolio/putte.env"),
              os.path.join(HERE, "..", "config", "putte.env"), os.path.join(HERE, "kastrup.env")):
        if not p or not os.path.isfile(p):
            continue
        inside = False
        try:
            lines = open(p, encoding="utf-8", errors="ignore").read().splitlines()
        except OSError:
            continue
        for raw in lines:
            line = raw.strip().lstrip("#").strip()
            if "unsplash" in line.lower() and "=" not in line:
                inside = True
                continue
            if inside and "=" in line:
                name, _, val = line.partition("=")
                name = name.strip().lower().replace(" ", "_").replace("-", "_")
                if name in ("access_key", "accesskey", "unsplash_access_key") and val.strip():
                    return val.strip().strip('"').strip("'")
            elif inside and line:
                inside = False
    return ""


def unsplash_key():
    k = cfg("UNSPLASH_ACCESS_KEY") or cfg("UNPLASH_ACCESS_KEY") or cfg("UNSPLASH_KEY")
    if not k:  # every putte.env on this computer, not only the first one found
        for p in (os.environ.get("PUTTE_ENV", ""), r"C:\putte speaker\config\putte.env",
                  os.path.expanduser("~/putte/config/putte.env"), os.path.expanduser("~/portfolio/putte.env"),
                  os.path.join(HERE, "..", "config", "putte.env")):
            if p and os.path.isfile(p):
                v = read_env(p)
                k = v.get("UNSPLASH_ACCESS_KEY") or v.get("UNPLASH_ACCESS_KEY") or v.get("UNSPLASH_KEY")
                if k:
                    break
    return (k or _unsplash_block_key()).strip()


def bg_scene(when=None):
    h = (when or dt.datetime.now()).hour
    return "dawn" if 5 <= h < 9 else "day" if 9 <= h < 17 else "dusk" if 17 <= h < 21 else "night"


def bg_credits():
    try:
        with open(BG_CREDITS, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _bg_file(scene):
    return os.path.join(DATA, "bg-%s.jpg" % scene)


def _bg_fetch(scene, key):
    q = cfg("KASTRUP_UNSPLASH_" + scene.upper()) or BG_QUERIES[scene]
    head = {"Authorization": "Client-ID " + key, "Accept-Version": "v1", "User-Agent": "Putte/" + VERSION}
    url = "https://api.unsplash.com/search/photos?" + urllib.parse.urlencode(
        {"query": q, "orientation": "landscape", "content_filter": "high", "per_page": 12})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=15) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise BgError({401: "Unsplash didn't accept the access key. Use the Access Key, not the Secret key.",
                       403: "Unsplash says the hourly limit is reached. Putte tries again later."}
                      .get(e.code, "Unsplash answered with an error (%d)." % e.code))
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        raise BgError("Putte couldn't reach Unsplash. It keeps the painted scene for now.")
    results = res.get("results") or []
    if not results:
        raise BgError("Unsplash found nothing for '%s'." % q)
    ttl = max(0.25, float(cfg("KASTRUP_UNSPLASH_TTL_DAYS", "2") or 2))
    pick = results[int(time.time() // (ttl * 86400)) % len(results)]
    raw = (pick.get("urls") or {}).get("raw") or (pick.get("urls") or {}).get("full")
    if not raw:
        raise BgError("Unsplash sent a photo without a link.")
    width = cfg("KASTRUP_UNSPLASH_WIDTH", "1920")
    with urllib.request.urlopen(urllib.request.Request("%s&w=%s&q=80&fm=jpg&fit=max" % (raw, width),
                                                       headers={"User-Agent": "Putte/" + VERSION}), timeout=40) as r:
        data = r.read()
    if len(data) < 10000:
        raise BgError("The photo from Unsplash came back empty.")
    tmp = _bg_file(scene) + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, _bg_file(scene))
    dl = (pick.get("links") or {}).get("download_location")
    if dl:  # Unsplash asks that a photo in use is counted as a download
        try:
            urllib.request.urlopen(urllib.request.Request(dl, headers=head), timeout=8).read()
        except Exception:
            pass
    user = pick.get("user") or {}
    ref = "?utm_source=kastrup&utm_medium=referral"
    return {"scene": scene, "query": q, "photographer": user.get("name") or "Unknown",
            "photographer_url": ((user.get("links") or {}).get("html") or "https://unsplash.com") + ref,
            "photo_url": ((pick.get("links") or {}).get("html") or "https://unsplash.com") + ref,
            "id": pick.get("id", ""), "fetched": time.strftime("%Y-%m-%d"), "at": time.time()}


def refresh_backgrounds(force=False):
    key = unsplash_key()
    if not key:
        _bg.update(error=None, checked=time.time())
        return bg_credits()
    with _bg_lock:
        if _bg["busy"]:
            return bg_credits()
        _bg["busy"] = True
    try:
        credits, ttl = bg_credits(), float(cfg("KASTRUP_UNSPLASH_TTL_DAYS", "2") or 2) * 86400
        err = None
        for scene in BG_SCENES:
            p = _bg_file(scene)
            if os.path.isfile(p) and scene not in credits and not force:
                continue  # a photo you put there yourself is never replaced
            fresh = os.path.isfile(p) and os.path.getsize(p) > 10000 and time.time() - os.path.getmtime(p) < ttl
            if fresh and not force:
                continue
            try:
                credits[scene] = _bg_fetch(scene, key)
                log("background %s: %s" % (scene, credits[scene]["photographer"]))
            except BgError as e:
                err = str(e)
                warn("background %s: %s" % (scene, e))
            except Exception as e:
                err = "Putte couldn't fetch the photo from Unsplash."
                warn("background %s: %s" % (scene, e))
        try:
            with open(BG_CREDITS + ".tmp", "w", encoding="utf-8") as f:
                json.dump(credits, f, indent=2, ensure_ascii=False)
            os.replace(BG_CREDITS + ".tmp", BG_CREDITS)
        except OSError:
            pass
        _bg.update(error=err, checked=time.time())
        return credits
    finally:
        _bg["busy"] = False


def background_payload():
    credits, scenes = bg_credits(), {}
    for s in BG_SCENES:
        p = _bg_file(s)
        if os.path.isfile(p) and os.path.getsize(p) > 10000:
            c = credits.get(s) or {}
            scenes[s] = {"url": "/bg/%s.jpg?v=%d" % (s, int(os.path.getmtime(p))),
                         "photographer": c.get("photographer"), "photographer_url": c.get("photographer_url"),
                         "photo_url": c.get("photo_url"), "own": s not in credits}
    return {"ok": True, "scene": bg_scene(), "scenes": scenes, "key": bool(unsplash_key()),
            "error": _bg["error"], "checked": _bg["checked"] or None}


def background_watch():
    time.sleep(8)
    while True:
        try:
            refresh_backgrounds()
        except Exception as e:
            warn("backgrounds: %s" % e)
        time.sleep(6 * 3600)


# ---------------------------------------------------------------- settings (kastrup.env)

ENV_FILE = os.path.join(HERE, "kastrup.env")
# shown on the console's bottom Apps bar until the user picks their own in Settings
DEFAULT_APPS = ("Notepad|notepad.exe; Calculator|calc.exe; Snipping Tool|snippingtool.exe; "
                "File Explorer|explorer.exe; Task Manager|taskmgr.exe; Edge|start msedge; "
                "Chrome|start chrome; Spotify|start spotify")
# key, default, applies without a restart
SETTINGS = [
    ("KASTRUP_ROOM_NAME", "Man Cave", True),
    ("KASTRUP_ROOM_DETAIL", "", True),
    ("MS365_CLIENT_ID", "", True),
    ("MS365_TENANT_ID", "organizations", True),
    ("KASTRUP_ICS_URL", "", True),
    ("GOOGLE_CLIENT_ID", "", True),
    ("GOOGLE_CLIENT_SECRET", "", True),
    ("PUTTE_STT_LANGUAGE", "", True),
    ("KASTRUP_TEAMS_ACCOUNT", "", True),
    ("KASTRUP_APPS", DEFAULT_APPS, True),
    ("SPOTIPY_CLIENT_ID", "", True),
    ("SPOTIPY_CLIENT_SECRET", "", True),
    ("UNSPLASH_ACCESS_KEY", "", True),
    ("UNSPLASH_SECRET_KEY", "", True),
    ("KASTRUP_PIN", "", True),
    ("KASTRUP_PORT", "8770", False),
    ("KASTRUP_BROWSER", "", False),
    ("KASTRUP_WINDOWED", "", False),
    ("KASTRUP_SCREEN_X", "", False),
]
RESTART_LABELS = {"KASTRUP_PORT": "Port", "KASTRUP_BROWSER": "Browser",
                  "KASTRUP_WINDOWED": "Window setting", "KASTRUP_SCREEN_X": "TV screen position"}
_env_line = re.compile(r"^\s*(#\s*)?(export\s+)?([A-Z0-9_]+)\s*=")


def read_env(path):
    vals = {}
    if not os.path.isfile(path):
        return vals
    for line in open(path, encoding="utf-8-sig", errors="ignore"):
        m = _env_line.match(line)
        if not m or m.group(1):
            continue
        v = line.split("=", 1)[1].strip()
        if v[:1] in ("'", '"'):
            end = v.find(v[0], 1)
            v = v[1:end] if end > 0 else v[1:]
        else:
            v = v.split(" #", 1)[0].strip()
        vals[m.group(3)] = v
    return vals


def write_env(path, updates):
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.isfile(path) else [
        "# Putte room settings - edited from the console Settings page"]
    for key, val in updates.items():
        new = '%s="%s"' % (key, str(val).replace('"', "").replace("\n", " ").strip())
        active = [i for i, l in enumerate(lines) if (_env_line.match(l) and not _env_line.match(l).group(1) and _env_line.match(l).group(3) == key)]
        commented = [i for i, l in enumerate(lines) if (_env_line.match(l) and _env_line.match(l).group(1) and _env_line.match(l).group(3) == key)]
        if active:
            lines[active[0]] = new
            for i in reversed(active[1:]):
                del lines[i]
        elif commented:
            lines[commented[0]] = new
        else:
            lines.append(new)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def _parse_apps(raw):
    apps = []
    for part in (raw or "").split(";"):
        part = part.strip()
        if not part or "|" not in part:
            continue
        name, cmd = part.split("|", 1)
        name, cmd = name.strip(), cmd.strip()
        if not name or not cmd:
            continue
        apps.append({"id": "app%d" % (len(apps) + 1), "name": name[:40], "cmd": cmd[:500]})
        if len(apps) >= 12:
            break
    return apps


def app_buttons():
    """Configurable buttons that open local apps on the bar PC: KASTRUP_APPS = 'Name|command; Name2|command2'.
    Unset -> DEFAULT_APPS. Set but empty/malformed -> DEFAULT_APPS as well, so the Apps bar is never
    accidentally blank (a blank bar is indistinguishable from a broken one on the TV)."""
    own = read_env(ENV_FILE)
    raw = own["KASTRUP_APPS"] if "KASTRUP_APPS" in own else (cfg("KASTRUP_APPS") or DEFAULT_APPS)
    apps = _parse_apps(raw)
    if not apps:
        apps = _parse_apps(DEFAULT_APPS)
    return apps


def settings_payload():
    own = read_env(ENV_FILE)
    live = {"KASTRUP_ROOM_NAME": ROOM, "KASTRUP_ROOM_DETAIL": ROOM_DETAIL, "MS365_CLIENT_ID": CLIENT_ID,
            "MS365_TENANT_ID": TENANT, "KASTRUP_PIN": PIN}
    values = {}
    for key, default, _ in SETTINGS:
        if key in own:
            val, src = own[key], "kastrup.env"
        elif live.get(key) or cfg(key):
            val, src = live.get(key) or cfg(key), "putte.env"
        else:
            val, src = default, "default"
        values[key] = {"value": val, "source": src}
    eleven_src = "kastrup.env" if own.get("ELEVENLABS_API_KEY") else ("putte.env" if ELEVEN else None)
    return {"values": values, "mode": MODE, "version": VERSION, "file": ENV_FILE, "log": LOG,
            "voice": {"set": bool(ELEVEN), "source": eleven_src},
            "calendar": calendar_source(),
            "google": google.status(), "notesAgent": bool(cfg("ANTHROPIC_API_KEY")),
            "ics": {"set": bool(ICS_URL), "ok": bool(_ics.get("text")) and not _ics.get("error"),
                    "error": (_ics.get("error") or {}).get("message"), "updated": _ics.get("good")},
            "volume": room.audio.kind is not None, "tvPower": room.tv.ok,
            "background": background_payload(), "spotify": spotify.status()}


def save_settings(values):
    global ROOM, ROOM_DETAIL, PIN, CLIENT_ID, TENANT, ICS_URL
    known = {k for k, _, _ in SETTINGS}
    current = {k: v["value"] for k, v in settings_payload()["values"].items()}
    changes = {}
    for key, val in (values or {}).items():
        if key not in known:
            continue
        val = str(val).strip()
        if key in ("KASTRUP_PORT", "KASTRUP_SCREEN_X") and val and not re.fullmatch(r"\d{1,5}", val):
            raise PutteError("settings", "%s must be a number." % RESTART_LABELS[key])
        if key == "KASTRUP_PORT" and val and not 1024 <= int(val) <= 65535:
            raise PutteError("settings", "Choose a port between 1024 and 65535.")
        if key == "KASTRUP_ROOM_NAME" and not val:
            raise PutteError("settings", "The room needs a name.")
        if key == "KASTRUP_ICS_URL" and val and not re.match(r"(?i)^(https?|webcal)://\S+$", val):
            raise PutteError("settings", "The calendar link starts with https:// and ends with .ics. Copy the ICS link from Outlook.")
        if val != current.get(key, ""):
            changes[key] = val
    if not changes:
        return []
    if "MS365_CLIENT_ID" in changes and changes["MS365_CLIENT_ID"] and not re.fullmatch(r"[0-9a-fA-F-]{36}", changes["MS365_CLIENT_ID"]):
        raise PutteError("settings", "The app ID is a 36-character code like 1a2b3c4d-…. Copy it from the app registration.")
    try:
        write_env(ENV_FILE, changes)
    except OSError as e:
        raise PutteError("settings_file", detail=str(e))
    for key, val in changes.items():
        os.environ[key] = val
    ROOM = cfg("KASTRUP_ROOM_NAME") or "Man Cave"
    ROOM_DETAIL = cfg("KASTRUP_ROOM_DETAIL", "")
    PIN = cfg("KASTRUP_PIN", "")
    if "KASTRUP_ICS_URL" in changes:
        ICS_URL = cfg("KASTRUP_ICS_URL")
        _ics.update(at=0.0, text="", error=None, good=None, url="")
        _rcache.clear()
    if "MS365_CLIENT_ID" in changes or "MS365_TENANT_ID" in changes:
        CLIENT_ID = cfg("MS365_CLIENT_ID") or CLIENT_ID
        TENANT = cfg("MS365_TENANT_ID") or "organizations"
        Graph.AUTH = "https://login.microsoftonline.com/%s/oauth2/v2.0/" % TENANT
        _mcache["at"] = 0.0
    if changes.get("UNSPLASH_ACCESS_KEY"):
        threading.Thread(target=refresh_backgrounds, kwargs={"force": True}, name="backgrounds", daemon=True).start()
    log("settings saved: %s" % ", ".join(sorted(changes)))
    return [RESTART_LABELS[k] for k in changes if k in RESTART_LABELS]


def restart_soon():
    def go():
        time.sleep(0.6)
        log("restarting")
        try:
            if room and room.ctx:
                room.do("close", timeout=15)
        except Exception:
            pass
        os.execv(sys.executable, [sys.executable] + sys.argv)
    threading.Thread(target=go, daemon=True).start()


# ---------------------------------------------------------------- web server

STATIC = os.path.join(HERE, "static")


MAX_BODY = 8 * 1024 * 1024
_client_errors = collections.deque(maxlen=30)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "Putte/" + VERSION
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLError):
            pass  # the tablet went away mid-answer; nothing to do

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, name):
        p = os.path.join(STATIC, name)
        if not os.path.isfile(p):
            if name == "console.html":
                return self._send(500, b"Putte is missing static/console.html. Reinstall Putte.", "text/plain; charset=utf-8")
            return self._send(404, b"not found", "text/plain")
        ctype = ("text/html; charset=utf-8" if name.endswith(".html") else
                 "application/manifest+json" if name.endswith(".webmanifest") else
                 "text/javascript" if name.endswith(".js") else mimetypes_guess(name))
        with open(p, "rb") as f:
            self._send(200, f.read(), ctype)

    def _bg_photo(self, path):
        scene = os.path.basename(path).split(".")[0]
        p = _bg_file(scene) if scene in BG_SCENES else ""
        if not p or not os.path.isfile(p):
            return self._send(404, b"not found", "text/plain")
        with open(p, "rb") as f:
            data = f.read()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLError):
            pass

    def _pin_ok(self):
        local = self.client_address[0] in ("127.0.0.1", "::1")  # the TV screen on the bar itself
        return not PIN or local or self.headers.get("X-Putte-Pin", "") == PIN

    def _fail(self, err, path):
        err = as_kastrup_error(err, path)
        out = {"ok": False, "error": err.to_dict()}
        try:
            out["state"] = room.snapshot()
        except Exception:
            pass
        self._json(out, err.status)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            if path in ("/", "/index.html", "/console", "/settings"):
                return self._file("console.html")
            if path == "/tv":
                return self._file("tv.html")
            if path.startswith("/static/"):
                return self._file(os.path.basename(path))
            if path in ("/manifest.webmanifest", "/sw.js", "/icon-192.png", "/icon-512.png", "/favicon.svg"):
                return self._file(path[1:])
            if path.startswith("/bg/"):
                return self._bg_photo(path)
            if path == "/api/ping":
                return self._json({"ok": True, "pin": bool(PIN), "version": VERSION, "mode": MODE, "room": ROOM})
            if not path.startswith("/api/"):
                return self._send(404, b"not found", "text/plain")
            if not self._pin_ok():
                raise PutteError("pin")
            if path == "/api/state":
                return self._json(room.snapshot())
            if path == "/api/meetings":
                return self._json(meetings())
            if path == "/api/news":
                return self._json({"ok": True, "feeds": news_payload()})
            if path == "/api/ticker":
                syms = None
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                raw_syms = (q.get("symbols") or [""])[0]
                if raw_syms:
                    cand = [s.strip() for s in raw_syms.split(",") if re.match(r"^[A-Za-z0-9^.\-=]{1,12}$", s.strip())]
                    if cand:
                        syms = cand[:20]
                return self._json(ticker_payload(syms))
            if path == "/api/todoist":
                return self._json(todoist_payload())
            if path == "/api/goals":
                return self._json(goals_payload())
            if path == "/api/video":
                vids, err = reuters_video()
                out = {"ok": True, "video": vids[0] if vids else None, "videos": vids or []}
                if err:
                    out["error"] = err
                return self._json(out)
            if path == "/api/calendar":
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                try:
                    days = int((qs.get("days") or ["1"])[0])
                except ValueError:
                    raise PutteError("bad_request", detail="days")
                return self._json(calendar_range((qs.get("date") or [""])[0], days))
            if path == "/api/settings":
                return self._json(settings_payload())
            if path == "/api/ms365":
                return self._json(graph.status())
            if path == "/api/google":
                return self._json(google.status())
            if path == "/api/notes":
                return self._json({"ok": True, "notes": notes_index(), "ready": bool(cfg("ANTHROPIC_API_KEY")) and google.ready})
            if path == "/api/background":
                return self._json(background_payload())
            if path == "/api/spotify":
                return self._json(spotify.now())
            if path == "/api/errors":
                with _recent_lock:
                    return self._json({"ok": True, "errors": list(RECENT), "log": LOG})
            if path == "/api/apps":
                return self._json({"ok": True, "apps": app_buttons()})
            raise PutteError("not_found", detail=path)
        except Exception as e:
            self._fail(e, "GET " + path)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise PutteError("bad_request", detail="Content-Length")
            if n > MAX_BODY:
                left = min(n, 4 * MAX_BODY)  # read it off the line so the console gets the answer, not a dropped connection
                while left > 0:
                    chunk = self.rfile.read(min(65536, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                raise PutteError("too_large", detail="%d bytes" % n)
            raw = self.rfile.read(n) if n else b""
            if not self._pin_ok():
                raise PutteError("pin")
            out = {"ok": True}
            if path == "/api/voice":
                heard = stt(raw, self.headers.get("Content-Type", "audio/webm"))
                out["heard"] = heard
                out.update(command(heard))
            else:
                try:
                    body = json.loads(raw or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError("not an object")
                except ValueError as e:
                    raise PutteError("bad_request", detail="JSON: %s" % e)
                if path == "/api/command":
                    out.update(command(str(body.get("text", ""))))
                elif path == "/api/background/refresh":
                    if not unsplash_key():
                        raise PutteError("bad_request", detail="no Unsplash key")
                    refresh_backgrounds(force=True)
                    out["background"] = background_payload()
                elif path == "/api/join":
                    m = find_meeting(body.get("id", "")) if body.get("id") else None
                    if m:
                        out.update(start_meeting(m))
                    elif body.get("joinUrl"):
                        out.update(start_meeting({"joinUrl": body["joinUrl"], "title": body.get("title") or "Meeting"}))
                    else:
                        raise PutteError("no_meeting", detail=str(body.get("id", ""))[:60])
                elif path == "/api/joinid":
                    mid = re.sub(r"\D", "", str(body.get("meetingId", "")))
                    if len(mid) < 9:
                        raise PutteError("bad_id")
                    url = "https://teams.microsoft.com/meet/%s" % mid
                    if body.get("passcode"):
                        url += "?p=" + urllib.parse.quote(str(body["passcode"]))
                    title = "Meeting " + " ".join(mid[i:i + 3] for i in range(0, len(mid), 3))
                    out.update(start_meeting({"joinUrl": url, "title": title, "demo": MODE == "bar" and not room.page}))
                elif path == "/api/meetnow":
                    out.update(do_meet_now())
                elif path == "/api/mic":
                    room.do("mic")
                elif path == "/api/camera":
                    room.do("camera")
                elif path == "/api/hand":
                    room.do("hand")
                elif path == "/api/leave":
                    room.do("leave", timeout=30)
                elif path == "/api/watch":
                    src = VIDEO_SOURCES.get(str(body.get("source") or "reuters").lower())
                    if not src:
                        raise PutteError("bad_request", detail="unknown video source")
                    room.do("watch", src["name"], src["url"], timeout=60)
                elif path == "/api/listening":
                    room._set(putte=dict(room.s.get("putte") or {}, listening=bool(body.get("on")), at=0))
                elif path == "/api/speak":
                    return self._send(200, tts(str(body.get("text", ""))), "audio/mpeg")
                elif path == "/api/spotify":
                    out["spotify"] = spotify.act(str(body.get("action", "toggle")))
                elif path == "/api/spotify/connect":
                    out["pending"] = spotify.begin()
                elif path == "/api/spotify/disconnect":
                    spotify.disconnect()
                elif path == "/api/watch/pause":
                    room.do("watch_pause")
                elif path == "/api/watch/stop":
                    room.do("watch_stop", timeout=30)
                elif path == "/api/volume":
                    if room.audio.kind is None:
                        raise PutteError("settings", "Volume control isn't available here. On the tablet, install the Termux:API app." if MODE == "tablet"
                                           else "Putte can't reach this computer's volume. Use the TV remote for now; it's in the log.")
                    try:
                        v = int(body["value"]) if body.get("value") is not None else room.snapshot()["vol"] + int(body.get("delta", 0))
                    except (TypeError, ValueError):
                        raise PutteError("bad_request", detail="volume")
                    room.do("volume", v)
                elif path == "/api/settings":
                    out["restart"] = save_settings(body.get("values") if isinstance(body.get("values"), dict) else {})
                    out["settings"] = settings_payload()
                elif path == "/api/ms365/signin":
                    out["pending"] = graph.begin()
                elif path == "/api/notes":
                    out["url"] = write_speaker_notes(str(body.get("id", "")), str(body.get("points", ""))[:3000])
                elif path == "/api/google/connect":
                    out["pending"] = google.begin()
                elif path == "/api/google/disconnect":
                    google.disconnect()
                elif path == "/api/ms365/signout":
                    graph.signout()
                elif path == "/api/restart":
                    restart_soon()
                elif path == "/api/windows-settings":
                    if not WINDOWS:
                        raise PutteError("bad_request", detail="Windows Settings only exists on the Windows bar PC")
                    log("opening Windows Settings on the bar PC")
                    try:
                        subprocess.Popen("explorer.exe ms-settings:", shell=True)
                    except OSError as e:
                        raise PutteError("script", detail=str(e))
                    out["opened"] = True
                elif path == "/api/launch":
                    app = next((a for a in app_buttons() if a["id"] == str(body.get("id") or "")), None)
                    if not app:
                        raise PutteError("bad_request", detail="unknown app button")
                    log("launching app: %s (%s)" % (app["name"], app["cmd"][:120]))
                    try:
                        subprocess.Popen(app["cmd"], shell=True, cwd=os.path.expanduser("~"))
                    except OSError as e:
                        raise PutteError("script", detail=str(e))
                    out["name"] = app["name"]
                elif path == "/api/tv":
                    room.do("tv", bool(body.get("on")), timeout=25)
                elif path == "/api/errors/clear":
                    with _recent_lock:
                        RECENT.clear()
                elif path == "/api/clienterror":
                    # the console reports its own script errors here, so they land in the same log
                    now = time.time()
                    if sum(1 for t in _client_errors if now - t < 60) < 20:
                        _client_errors.append(now)
                        warn("console error: %s (%s:%s) %s" % (str(body.get("message", ""))[:200], str(body.get("source", ""))[-60:],
                                                               body.get("line", ""), str(body.get("stack", ""))[:600].replace("\n", " | ")))
                else:
                    raise PutteError("not_found", detail=path)
            out["state"] = room.snapshot()
            self._json(out)
        except Exception as e:
            self._fail(e, "POST " + path)


def mimetypes_guess(name):
    import mimetypes
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def ensure_cert():
    crt, key = os.path.join(DATA, "kastrup-cert.pem"), os.path.join(DATA, "kastrup-key.pem")
    ip = lan_ip()
    stamp = os.path.join(DATA, "kastrup-cert.ip")
    if os.path.exists(crt) and os.path.exists(key) and os.path.exists(stamp) and open(stamp).read() == str(ip):
        return crt, key
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        return None
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Putte")])
    alt = [x509.DNSName("localhost"), x509.DNSName(socket.gethostname()), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    if ip:
        alt.append(x509.IPAddress(ipaddress.ip_address(ip)))
    now = dt.datetime.now(UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False).sign(k, hashes.SHA256()))
    with open(crt, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption()))
    with open(stamp, "w") as f:
        f.write(str(ip))
    return crt, key


# ---------------------------------------------------------------- console: a tablet that drives the Putte bar

BAR = {"url": cfg("KASTRUP_BAR_URL").rstrip("/"), "ok": False, "seen": 0.0, "searching": False, "last_search": 0.0, "room": ""}
_bar_lock = threading.Lock()
_insecure = ssl.create_default_context()
_insecure.check_hostname = False
_insecure.verify_mode = ssl.CERT_NONE  # the bar's certificate is its own; the console trusts it on the local network


def _ping_bar(url, timeout=1.5):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/ping", timeout=timeout, context=_insecure) as r:
            d = json.loads(r.read() or b"{}")
        return d if d.get("ok") and d.get("mode") == "bar" else None
    except Exception:
        return None


def _found(url, info):
    with _bar_lock:
        changed = BAR["url"] != url
        BAR.update(url=url, ok=True, seen=time.time(), room=info.get("room", ""))
    if changed:
        log("Putte bar found at %s" % url)
        try:
            write_env(ENV_FILE, {"KASTRUP_BAR_URL": url})
        except OSError as e:
            warn("could not remember the bar address: %s" % e)


def find_bar(block=False):
    """Look for the bar: the remembered address first, then every address on this Wi-Fi."""
    def run():
        try:
            if BAR["url"]:
                info = _ping_bar(BAR["url"])
                if info:
                    return _found(BAR["url"], info)
            ip = lan_ip()
            if not ip:
                return
            port = cfg("KASTRUP_BAR_PORT", "8770")
            base = ".".join(ip.split(".")[:3])
            hosts = ["%s.%d" % (base, i) for i in range(1, 255) if "%s.%d" % (base, i) != ip]
            from concurrent.futures import ThreadPoolExecutor
            for scheme in ("https", "http"):
                urls = ["%s://%s:%s" % (scheme, h, port) for h in hosts]
                with ThreadPoolExecutor(max_workers=64) as pool:
                    for url, info in zip(urls, pool.map(lambda u: _ping_bar(u, 0.8), urls)):
                        if info:
                            return _found(url, info)
            log("no Putte bar answered on %s.x - still looking" % base)
        finally:
            with _bar_lock:
                BAR["searching"] = False
    with _bar_lock:
        if BAR["searching"]:
            return
        BAR["searching"], BAR["last_search"] = True, time.time()
    if block:
        run()
    else:
        threading.Thread(target=run, name="find-bar", daemon=True).start()


BACKUP = os.path.join(DATA, "bar-settings-backup.json")


def _backup_read():
    try:
        with open(BACKUP, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) and isinstance(d.get("values"), dict) else None
    except (OSError, ValueError):
        return None


def _backup_keep(settings):
    """The tablet keeps a copy of the bar's settings, so a new or reinstalled bar gets them back in one tap.
    Filled-in values are kept; an empty value from a fresh bar never wipes a saved one."""
    try:
        vals = {k: str((v or {}).get("value", "")) for k, v in (settings.get("values") or {}).items()}
    except AttributeError:
        return
    old = (_backup_read() or {}).get("values", {})
    merged = dict(old)
    changed = False
    defaults = {k: d for k, d, _ in SETTINGS}
    for k, v in vals.items():
        if v.strip() and v != defaults.get(k) and merged.get(k) != v:
            merged[k] = v
            changed = True
    if not changed:
        return
    try:
        with open(BACKUP + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"values": merged, "saved": time.time(), "room": merged.get("KASTRUP_ROOM_NAME", "")}, f, indent=1, ensure_ascii=False)
        os.replace(BACKUP + ".tmp", BACKUP)
    except OSError as e:
        warn("could not keep the settings backup: %s" % e)


def relay_status():
    b = _backup_read()
    return {"bar": BAR["url"], "connected": BAR["ok"], "seen": BAR["seen"] or None,
            "searching": BAR["searching"], "room": BAR["room"], "version": VERSION,
            "backup": {"saved": b.get("saved"), "room": b.get("room"), "count": len(b["values"]),
                       "calendar": bool(b["values"].get("KASTRUP_ICS_URL"))} if b else None}


class RelayHandler(Handler):
    """The console page comes from this tablet; everything under /api/ goes on to the bar."""

    def _forward(self, method):
        path = self.path
        if not BAR["url"]:
            find_bar()
            raise PutteError("bar_offline", detail="no bar found yet")
        body = None
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise PutteError("too_large", detail="%d bytes" % n)
            body = self.rfile.read(n) if n else b""
        headers = {"X-Putte-Pin": self.headers.get("X-Putte-Pin", ""),
                   "Content-Type": self.headers.get("Content-Type", "application/json")}
        slow = ("/api/speak", "/api/watch", "/api/watch/stop", "/api/background/refresh", "/api/voice", "/api/join", "/api/joinid", "/api/meetnow", "/api/leave", "/api/tv", "/api/ms365/signin", "/api/google/connect")
        timeout = 150 if path.split("?")[0] in ("/api/notes", "/api/voice", "/api/background/refresh") and method == "POST" else 50 if path.split("?")[0] in slow else 20
        req = urllib.request.Request(BAR["url"] + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_insecure) as r:
                status, raw, ctype = r.status, r.read(), r.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            status, raw, ctype = e.code, e.read(), e.headers.get("Content-Type", "application/json")
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError, OSError) as e:
            with _bar_lock:
                BAR["ok"] = False
            if time.time() - BAR["last_search"] > 20:
                find_bar()
            raise PutteError("bar_offline", detail="%s: %s" % (BAR["url"], getattr(e, "reason", e)))
        with _bar_lock:
            BAR["ok"], BAR["seen"] = True, time.time()
        p0 = path.split("?")[0]
        if p0 == "/api/settings" and status == 200 and "json" in ctype:
            try:
                d0 = json.loads(raw)
                _backup_keep(d0.get("settings") if method == "POST" else d0)
            except (ValueError, AttributeError):
                pass
        if p0 in ("/api/state", "/api/settings") and status == 200 and "json" in ctype:
            try:  # let the console know it's talking through this tablet
                d = json.loads(raw)
                if d.get("room"):
                    BAR["room"] = d["room"]
                d["relay"] = relay_status()
                raw = json.dumps(d, ensure_ascii=False).encode("utf-8")
            except ValueError:
                pass
        self._send(status, raw, ctype)

    def _local(self, method, path):
        if path == "/api/ping":
            return self._json({"ok": True, "version": VERSION, "mode": "console", "relay": relay_status()})
        if path == "/api/console":
            return self._json(dict(relay_status(), ok=True))
        if path == "/api/console/find" and method == "POST":
            find_bar(block=True)
            if not BAR["ok"]:
                raise PutteError("bar_offline", detail="search found nothing")
            return self._json(dict(relay_status(), ok=True))
        if path == "/api/console/restore" and method == "POST":
            b = _backup_read()
            if not b:
                raise PutteError("bad_request", detail="no settings saved on this tablet")
            if not BAR["url"]:
                raise PutteError("bar_offline", detail="no bar found yet")
            req = urllib.request.Request(BAR["url"] + "/api/settings", data=json.dumps({"values": b["values"]}).encode("utf-8"), method="POST",
                                         headers={"Content-Type": "application/json", "X-Putte-Pin": b["values"].get("KASTRUP_PIN", "") or self.headers.get("X-Putte-Pin", "")})
            try:
                with urllib.request.urlopen(req, timeout=20, context=_insecure) as r:
                    out = json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                out = json.loads(e.read() or b"{}")
            except (urllib.error.URLError, socket.timeout, OSError) as e:
                raise PutteError("bar_offline", detail=str(e))
            log("settings restored to the bar from this tablet (%d values)" % len(b["values"]))
            out["relay"] = relay_status()
            return self._json(out, 200 if out.get("ok", True) else 400)
        if path == "/api/console/set" and method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise PutteError("bad_request", detail="JSON")
            url = str(body.get("url", "")).strip().rstrip("/")
            if url and not re.match(r"(?i)^https?://", url):
                url = "https://" + url
            if url and not re.search(r":\d+$", url):
                url += ":" + cfg("KASTRUP_BAR_PORT", "8770")
            info = _ping_bar(url, 3) if url else None
            if not info and url.startswith("https://"):
                alt = "http://" + url[8:]
                info = _ping_bar(alt, 3)
                url = alt if info else url
            if not info:
                raise PutteError("bar_not_found", detail=url)
            _found(url, info)
            return self._json(dict(relay_status(), ok=True))
        return None

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/bg/"):
            try:
                return self._forward("GET")
            except Exception:
                return self._send(404, b"not found", "text/plain")
        if not path.startswith("/api/"):
            return Handler.do_GET(self)
        try:
            if self._local("GET", path) is None:
                self._forward("GET")
        except Exception as e:
            self._relay_fail(e, "GET " + path)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            if self._local("POST", path) is None:
                self._forward("POST")
        except Exception as e:
            self._relay_fail(e, "POST " + path)

    def _relay_fail(self, e, where):
        err = e if isinstance(e, PutteError) and e.code == "bar_offline" else as_kastrup_error(e, where)
        self._json({"ok": False, "error": err.to_dict(), "relay": relay_status()}, err.status)


def console_watch():
    """Keep an eye on the bar so the console knows straight away when it's back."""
    while True:
        time.sleep(15)
        if BAR["url"]:
            info = _ping_bar(BAR["url"], 2)
            with _bar_lock:
                BAR["ok"] = bool(info)
                if info:
                    BAR["seen"] = time.time()
        if not BAR["ok"] and time.time() - BAR["last_search"] > 60:
            find_bar()


def serve():
    global SCHEME
    host = "127.0.0.1" if ANDROID else "0.0.0.0"  # Windows (bar PC): always listen on the LAN too, even if KASTRUP_MODE=console is set; the PIN guards the API
    srv = http.server.ThreadingHTTPServer((host, PORT), RelayHandler if MODE == "console" else Handler)
    srv.daemon_threads = True
    pair = None
    if cfg("KASTRUP_HTTP") != "1" and MODE == "bar":
        try:
            pair = ensure_cert()
            if not pair:
                warn("no certificate tool (cryptography) - the console runs on http and voice needs https")
        except Exception as e:
            warn("could not make the https certificate (%s) - running on http" % e)
    if pair:
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*pair)
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            SCHEME = "https"
        except (ssl.SSLError, OSError) as e:
            warn("certificate could not be loaded (%s) - running on http" % e)
    threading.Thread(target=srv.serve_forever, name="web", daemon=True).start()
    return srv


def start_console_background():
    """Run the tablet console inside another program - Putte Utsikt starts it from putteserver.
    Returns True when the console is serving (or one is already running on this port)."""
    if MODE != "console":
        warn("start_console_background needs KASTRUP_MODE=console")
        return False
    try:
        serve()
    except OSError as e:
        if e.errno in (errno.EADDRINUSE, 10048):
            log("a Putte console is already running on port %d - using that one" % PORT)
            return True
        warn("Putte console did not start on port %d: %s" % (PORT, e))
        return False
    log("Putte %s console is running inside Putte: http://127.0.0.1:%d" % (VERSION, PORT))
    find_bar()
    threading.Thread(target=console_watch, name="console-watch", daemon=True).start()
    return True


def setup():
    """One-time sign-ins, run from the 'Putte setup' shortcut."""
    print("\nPutte setup\n=============\n")
    if MODE == "console":
        print("Nothing to set up on this tablet: the console finds the Putte bar by itself.")
        print("Run Putte setup on the Lenovo to sign in to Teams there.")
        return
    if MODE == "tablet":
        graph.login()
        return
    print("Step 1 of 2 - Microsoft 365 calendar")
    if CLIENT_ID:
        graph.login()
    else:
        print("Skipped: add MS365_CLIENT_ID to kastrup.env to show your real meetings.")
    print("\nStep 2 of 2 - Teams on the TV")
    print("A browser window opens on Teams. Sign in with the room's Microsoft 365 account,")
    print("allow camera and microphone if asked, then come back here and press Enter.")
    os.environ["KASTRUP_WINDOWED"] = "1"
    global WINDOWED
    WINDOWED = True
    r = Room.__new__(Room)
    r.s, r.lock = {}, threading.Lock()
    r._start_browser(show_home=False)
    r.page.goto("https://teams.microsoft.com/v2/", wait_until="domcontentloaded", timeout=60000)
    input("\nPress Enter when Teams shows your chats or calendar... ")
    r.ctx.close()
    r.pw.stop()
    print("\nSetup done. Start Putte from the desktop shortcut.")


def _hook(exc_type, exc, tb, where="kastrup"):
    if issubclass(exc_type, KeyboardInterrupt):
        return
    exc.__traceback__ = tb
    as_kastrup_error(exc, where)


def main():
    global room
    sys.excepthook = lambda t, e, tb: _hook(t, e, tb, "main")
    threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback, "thread %s" % getattr(a.thread, "name", ""))
    for note in STARTUP_NOTES:
        warn(note)
    if "--setup" in sys.argv:
        return setup()
    if "--login" in sys.argv:
        return graph.login()
    try:
        srv = serve()
    except OSError as e:
        if e.errno in (errno.EADDRINUSE, 10048):
            print("\nPort %d is already in use. Putte is probably running already -" % PORT)
            print("open http://127.0.0.1:%d, or stop it first (kastrup-stop)." % PORT)
        elif e.errno in (errno.EACCES, 10013):
            print("\nPutte isn't allowed to use port %d. Pick another in kastrup.env (KASTRUP_PORT)." % PORT)
        else:
            print("\nPutte could not start its server: %s" % e)
        logger.error("server did not start on port %d: %s" % (PORT, e))
        sys.exit(2)
    if MODE == "console":
        log("Putte %s console is running on this tablet: http://127.0.0.1:%d" % (VERSION, PORT))
        find_bar()
        threading.Thread(target=console_watch, name="console-watch", daemon=True).start()
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            srv.shutdown()
        return
    room = Room()
    threading.Thread(target=room.watchdog, name="watchdog", daemon=True).start()
    threading.Thread(target=background_watch, name="backgrounds", daemon=True).start()
    ip = "127.0.0.1" if MODE == "tablet" else (lan_ip() or "this-pc")
    log("Putte %s is running (%s)" % (VERSION, "on this tablet" if MODE == "tablet" else "bar by the TV"))
    log("Console: %s://%s:%d" % (SCHEME, ip, PORT))
    cal = {"m365": "Microsoft 365", "ics": "Outlook calendar link", "sample": "sample meetings"}.get(calendar_source(), "not connected (add the calendar link in Settings)")
    log("Calendar: %s   Voice: %s" % (cal, "on" if ELEVEN else "needs ELEVENLABS_API_KEY"))
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        log("stopping")
        srv.shutdown()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        err = as_kastrup_error(e, "startup")
        print("\nPutte stopped: %s %s" % (err.message, err.hint))
        sys.exit(1)
