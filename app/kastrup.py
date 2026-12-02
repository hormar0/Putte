#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kastrup (PTE-CPH-01) - the Putte meeting room. Bar software v0.1.

Runs on the computer beside the TV. It
  * serves the touch console to any tablet on the network  (https://<this-pc>:8770)
  * shows an idle screen on the TV with the clock and the next meeting
  * reads today's meetings from Microsoft 365
  * drives Teams full screen on the TV: join, mute, camera, raise hand, leave
  * takes voice from the ring on the console (ElevenLabs speech-to-text)

  python kastrup.py            run Kastrup
  python kastrup.py --setup    one-time sign-in: Microsoft 365 calendar, then Teams on the TV
"""
import base64
import collections
import datetime as dt
import errno
import http.server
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
import email.utils
import xml.etree.ElementTree as ET

VERSION = "1.11"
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
    print("Kastrup cannot write its log in %s: %s" % (DATA, _e))
_sh = logging.StreamHandler(sys.stdout)
_sh.setFormatter(_fmt)
logger.addHandler(_sh)


def log(msg, level=logging.INFO):
    logger.log(level, msg)


def warn(msg):
    logger.warning(msg)


# ---------------------------------------------------------------- errors
# Every failure the console can see is a KastrupError: a code, a plain message, what to do next.

ERRORS = {
    "offline": ("Kastrup can't reach the internet.", "Check the Wi-Fi on this device, then try again.", 503),
    "ms365_not_set": ("Microsoft 365 isn't set up yet.", "Add the app ID in Settings, then sign in.", 409),
    "ms365_signin": ("Microsoft 365 needs you to sign in again.", "Open Settings and tap Sign in.", 401),
    "ms365_permission": ("Microsoft 365 didn't allow that.", "The app registration needs %s. Add it, then sign in again.", 403),
    "ms365_busy": ("Microsoft 365 asked Kastrup to slow down.", "Try again in a minute.", 429),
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
    "browser_down": ("The TV browser isn't running.", "Restart Kastrup from Settings.", 503),
    "busy": ("The room is still busy with the last step.", "Try again in a moment.", 409),
    "no_meeting": ("That meeting is no longer in today's calendar.", "The list refreshes every minute.", 404),
    "no_link": ("This meeting has no Teams link.", "Use Join with meeting ID, or ask for a Teams invite.", 409),
    "sample": ("That's a sample meeting.", "Sign in to Microsoft 365 in Settings to see your real meetings.", 409),
    "bad_id": ("That meeting ID is too short.", "Enter the full meeting ID from the invite.", 400),
    "tv_power": ("TV power needs an HDMI-CEC adapter on the bar.", "", 409),
    "bar_offline": ("The console can't reach the Kastrup bar.", "Check that the Lenovo is on and on the same Wi-Fi. Kastrup keeps looking.", 502),
    "bar_not_found": ("No Kastrup bar answered at that address.", "Check the address the TV shows, then try again.", 404),
    "google_not_set": ("Google Docs isn't set up yet.", "Add the Google client ID and secret in Settings, then tap Connect.", 409),
    "google_signin": ("Google Docs isn't connected.", "Open Settings and tap Connect under Google Docs.", 401),
    "google_error": ("Google Docs turned the request down.", "The details are in the log.", 502),
    "notes_no_key": ("Speaker notes need the Claude key.", "Add ANTHROPIC_API_KEY to putte.env on this computer.", 409),
    "notes_error": ("Claude didn't finish the speaker notes this time.", "Try again in a moment.", 502),
    "ics_error": ("Kastrup couldn't read the calendar link.", "Check the link in Settings. If you published it again in Outlook, copy the new one.", 502),
    "tv_error": ("The TV didn't answer the power command.", "Check the HDMI-CEC adapter and cable.", 502),
    "settings": ("%s", "", 400),
    "settings_file": ("Kastrup couldn't save kastrup.env.", "Check that the file isn't open elsewhere and the folder is writable.", 500),
    "pin": ("This console needs the room PIN.", "", 401),
    "bad_request": ("Kastrup didn't understand that request.", "Reload the console.", 400),
    "too_large": ("That recording was too long.", "Keep voice commands to a few seconds.", 413),
    "not_found": ("There's nothing at that address.", "", 404),
    "internal": ("Something went wrong inside Kastrup.", "It's in the log as %s.", 500),
}


class KastrupError(Exception):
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
    if isinstance(exc, KastrupError):
        return record(exc, where)
    err = KastrupError("internal")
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
            raise KastrupError("offline", detail="%s: %s" % (req.full_url.split("?")[0], getattr(e, "reason", e)))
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
            warn("could not save the Microsoft 365 sign-in (%s); it lasts until Kastrup restarts" % e)

    def token(self, force=False):
        if not CLIENT_ID:
            raise KastrupError("ms365_not_set")
        if not self.tok.get("refresh_token"):
            raise KastrupError("ms365_signin")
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
                raise KastrupError("ms365_signin", detail=desc)
            raise KastrupError("ms365_down", detail=desc)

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
            raise KastrupError("ms365_not_set")
        f = self._post("devicecode", {"client_id": CLIENT_ID, "scope": self.SCOPE})
        if "device_code" not in f:
            desc = (f.get("error_description") or f.get("error") or "no answer")[:200]
            if f.get("error") in ("invalid_client", "unauthorized_client") or "AADSTS700016" in desc:
                raise KastrupError("settings", "Microsoft 365 doesn't know that app ID. Check it in Settings.", detail=desc)
            if "AADSTS7000218" in desc:
                raise KastrupError("settings", "Turn on 'Allow public client flows' in the app registration, then sign in.", detail=desc)
            raise KastrupError("ms365_error", detail=desc)
        self.pending = {"code": f["user_code"], "url": f.get("verification_uri") or "https://microsoft.com/devicelogin",
                        "expires": time.time() + int(f.get("expires_in", 900)), "error": None}

        def wait(flow, pend):
            try:
                ok, err = self._poll_flow(flow)
            except KastrupError as e:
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
            except KastrupError as e:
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
        except KastrupError as e:
            print("Microsoft 365 sign-in could not start: %s %s" % (e.message, e.hint))
            return False
        if "device_code" not in f:
            print("Microsoft 365 sign-in could not start:", f.get("error_description") or f)
            return False
        print("\n" + f.get("message", "Go to %s and enter %s" % (f.get("verification_uri"), f.get("user_code"))) + "\n")
        try:
            ok, err = self._poll_flow(f)
        except KastrupError as e:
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
                    raise KastrupError("ms365_signin", detail=e.body)
                if e.status == 403:
                    perm = "OnlineMeetings.ReadWrite" if "onlineMeetings" in path else "Calendars.Read" if "calendar" in path else "User.Read"
                    raise KastrupError("ms365_permission", perm, detail=e.body)
                if e.status == 429:
                    raise KastrupError("ms365_busy", detail=e.body)
                if e.status >= 500:
                    raise KastrupError("ms365_down", detail="%s %s" % (e.status, e.body))
                raise KastrupError("ms365_error", detail="%s %s %s" % (e.status, path.split("?")[0], e.body))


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
                ("Kastrup design review", q(250), 60, "Design team, 4 people")]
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
    req = urllib.request.Request(url, headers={"User-Agent": "Kastrup/" + VERSION, "Accept": "text/calendar"})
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
            raise KastrupError("ics_error", detail="the link didn't return a calendar (%s…)" % text[:60].replace("\n", " "))
        _ics.update(text=text, error=None, good=time.time())
    except urllib.error.HTTPError as e:
        _ics["error"] = record(KastrupError("ics_error", detail="HTTP %s" % e.code), "calendar link").to_dict()
    except KastrupError as e:
        _ics["error"] = record(e, "calendar link").to_dict()
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError) as e:
        _ics["error"] = record(KastrupError("offline", detail=str(e)), "calendar link").to_dict()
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
    (2, 14, 0, 90, "Kastrup design review", "Design team, 4 people"),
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
        raise KastrupError("bad_request", detail="date %r" % date_str)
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
    {"id": "reuters", "name": "Reuters",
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


def meet_now_url():
    now = dt.datetime.now(UTC)
    res = graph.call("POST", "/me/onlineMeetings", {
        "startDateTime": _iso(now), "endDateTime": _iso(now + dt.timedelta(hours=1)),
        "subject": "%s meeting" % ROOM})
    url = res.get("joinWebUrl") or res.get("joinUrl")
    if not url:
        raise KastrupError("ms365_error", detail="onlineMeetings answered without a join link")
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
            raise KastrupError("tv_power")
        cmd = "on 0" if on else "standby 0"
        try:
            r = subprocess.run(["cec-client", "-s", "-d", "1"], input=cmd + "\n", text=True, timeout=15, capture_output=True)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise KastrupError("tv_error", detail=str(e))
        if r.returncode != 0:
            raise KastrupError("tv_error", detail=(r.stderr or r.stdout)[-200:])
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
# Screens Teams puts in the way. Kastrup answers them so the join never stops halfway.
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
                self.fail(KastrupError("internal", detail="room worker stopped - restarted"), "watchdog")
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
            raise KastrupError("busy", detail="%s waited %ss" % (name, timeout))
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
                self.fail(KastrupError("browser_down", detail=self.browser_error), "starting the TV browser")
        while True:
            try:
