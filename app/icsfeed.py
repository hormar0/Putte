#!/usr/bin/env python3
"""
icsfeed.py — read a published Outlook (or Google) calendar.

Outlook's "publish this calendar" gives you an .ics address. This reads it,
expands the repeating meetings, honours the ones that were moved or cancelled,
and hands back a plain list of what is on.

Only stdlib, so it runs on the tablet's Termux Python.

    python icsfeed.py <ics-url>      # print the coming fortnight

SSRF protection: only http/https schemes are allowed. Loopback, link-local,
cloud-metadata, multicast, unspecified, and private RFC1918/ULA addresses are
blocked by default. Set PUTTE_ICS_ALLOW_PRIVATE=1 to allow private LAN hosts
(e.g. a calendar published on a home server).
"""
import contextlib
import datetime as dt
import ipaddress
import json
import logging
import os
import re
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger("ics")
log.addHandler(logging.NullHandler())

BASE = Path(__file__).parent
CACHE = BASE / ".ics_cache.json"

try:
    CACHE_TTL = max(0, int(os.environ.get("PUTTE_ICS_TTL_MIN", "30"))) * 60
except (ValueError, TypeError):
    CACHE_TTL = 30 * 60

ALLOW_PRIVATE = os.environ.get("PUTTE_ICS_ALLOW_PRIVATE", "").lower() in ("1", "true", "yes")
MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MB
FETCH_TIMEOUT = 25
USER_AGENT = "Putte/1.3.1"

_MEET = re.compile(
    r"https://(?:teams\.microsoft\.com/l/meetup-join/\S+|teams\.live\.com/meet/\S+"
    r"|meet\.google\.com/[a-z\-]+|[\w.-]*zoom\.us/j/\S+|[\w.-]*whereby\.com/\S+)", re.IGNORECASE)
_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


# ───────────────────────────── SSRF protection ─────────────────────────────
def _is_blocked_ip(ip):
    """Return True if the IP address must not be fetched (SSRF protection)."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return True
    if addr.is_reserved:
        return True
    if isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("169.254.169.254/32"):
        return True
    return bool(not ALLOW_PRIVATE and addr.is_private)


def _validate_url(url):
    """Validate scheme and resolve+check host. Returns normalized URL or raises ValueError."""
    url = (url or "").strip()
    if not url:
        raise ValueError("empty URL")
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError as e:
        raise ValueError(f"unparseable URL: {e}") from e
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"scheme {parsed.scheme!r} not allowed (http/https only)")
    host = parsed.hostname
    if not host:
        raise ValueError("URL has no host")
    # Resolve and check every address the hostname maps to
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise ValueError(f"cannot resolve host {host!r}: {e}") from e
    if not infos:
        raise ValueError(f"host {host!r} resolved to no addresses")
    for info in infos:
        ip = info[4][0]
        if _is_blocked_ip(ip):
            raise ValueError(f"host {host!r} resolves to blocked address {ip}")
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Don't follow redirects automatically — we re-validate each target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _fetch_validated(url):
    """Fetch a URL, manually following up to MAX_REDIRECTS redirects with
    re-validation of every target. Enforces timeout and response size limit."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        current = _validate_url(current)
        req = urllib.request.Request(current, headers={"User-Agent": USER_AGENT})
        try:
            resp = _opener.open(req, timeout=FETCH_TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                location = e.headers.get("Location")
                if not location:
                    raise RuntimeError(f"redirect {e.code} without Location header") from e
                current = urllib.parse.urljoin(current, location)
                continue
            raise
        with resp:
            chunks = []
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise RuntimeError(f"response exceeds {MAX_RESPONSE_BYTES} bytes")
                chunks.append(chunk)
            return b"".join(chunks).decode("utf-8", "ignore")
    raise RuntimeError(f"too many redirects (max {MAX_REDIRECTS})")


# ───────────────────────────── the file itself ─────────────────────────────
def _unfold(text):
    """RFC 5545 folds long lines by starting the next one with a space."""
    out = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        else:
            out.append(raw)
    return out


def _unescape(v):
    return (v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
             .replace("\\;", ";").replace("\\\\", "\\")).strip()


def _parse_dt(value, params):
    """A DTSTART/DTEND value -> (datetime, is_all_day). Unknown zones read as local.

    Returns (None, False) on malformed input — callers treat None as 'no date'.
    """
    v = (value or "").strip()
    if not v:
        return None, False
    all_day = params.get("VALUE", "").upper() == "DATE" or (len(v) == 8 and v.isdigit())
    try:
        if all_day:
            if len(v) < 8 or not v[:8].isdigit():
                return None, False
            return dt.datetime.strptime(v[:8], "%Y%m%d"), True
        # Date-time values must be at least YYYYMMDDTHHMMSS (15 chars)
        if len(v) < 15:
            log.warning("Skipping short DT value: %r", v)
            return None, False
        if v.endswith("Z"):
            utc = dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)
            return utc.astimezone().replace(tzinfo=None), False      # show it in local time
        return dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S"), False
    except ValueError:
        log.warning("Unparseable DT value: %r", v)
        return None, False


def _line(raw):
    """'DTSTART;TZID=W. Europe Standard Time:20260924T090000' -> name, params, value"""
    if ":" not in raw:
        return None, {}, ""
    head, _, value = raw.partition(":")
    bits = head.split(";")
    name = bits[0].upper()
    params = {}
    for b in bits[1:]:
        if "=" in b:
            k, _, v = b.partition("=")
            params[k.upper()] = v.strip('"')
    return name, params, value


def parse(text):
    """Every VEVENT in the file, still unexpanded."""
    events, cur = [], None
    for raw in _unfold(text):
        u = raw.strip().upper()
        if u == "BEGIN:VEVENT":
            cur = {"exdate": [], "rrule": ""}
            continue
        if u == "END:VEVENT":
            if cur and cur.get("start"):
                events.append(cur)
            cur = None
            continue
        if cur is None:
            continue
        name, params, value = _line(raw)
        if name == "SUMMARY":
            cur["summary"] = _unescape(value)
        elif name == "DTSTART":
            cur["start"], cur["all_day"] = _parse_dt(value, params)
        elif name == "DTEND":
            cur["end"], _ = _parse_dt(value, params)
        elif name == "LOCATION":
            cur["location"] = _unescape(value)
        elif name == "DESCRIPTION":
            cur["description"] = _unescape(value)
        elif name == "RRULE":
            cur["rrule"] = value.strip()
        elif name == "UID":
            cur["uid"] = value.strip()
        elif name == "EXDATE":
            for piece in value.split(","):
                d, _ = _parse_dt(piece, params)
                if d:
                    cur["exdate"].append(d)
        elif name == "RECURRENCE-ID":
            d, _ = _parse_dt(value, params)
            cur["recurrence_id"] = d
        elif name == "STATUS":
            cur["status"] = value.strip().upper()
    return events


# ────────────────────────── repeating meetings ──────────────────────────
def _rrule(spec):
    out = {}
    for part in (spec or "").split(";"):
        if "=" in part:
            k, _, v = part.partition("=")
            out[k.upper()] = v
    return out


def _days_in_month(year, month):
    if month == 2:
        return 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28
    return [31, 0, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]


def _expand(ev, window_start, window_end):
    """Every occurrence of one event that lands inside the window."""
    start = ev.get("start")
    if not start:
        return []
    r = _rrule(ev.get("rrule"))
    if not r:
        return [start] if window_start <= start <= window_end else []

    freq = r.get("FREQ", "").upper()
    try:
        interval = max(1, int(r.get("INTERVAL", "1") or 1))
    except (ValueError, TypeError):
        interval = 1
    count = int(r["COUNT"]) if r.get("COUNT", "").isdigit() else None
    until = None
    if r.get("UNTIL"):
        until, _ = _parse_dt(r["UNTIL"], {})
    byday = [_DAYS[d[-2:]] for d in r.get("BYDAY", "").split(",")
             if d and d[-2:] in _DAYS] if r.get("BYDAY") else []

    hits, n, guard = [], 0, 0
    cur = start
    hard_stop = min(window_end, until or window_end) + dt.timedelta(days=1)
    while cur <= hard_stop and guard < 2000:
        guard += 1
        if freq == "WEEKLY" and byday:
            week0 = cur - dt.timedelta(days=cur.weekday())
            for wd in sorted(byday):
                occ = week0 + dt.timedelta(days=wd)
                occ = occ.replace(hour=start.hour, minute=start.minute, second=start.second)
                if occ < start or occ > hard_stop:
                    continue
                if until and occ > until:
                    continue
                hits.append(occ)
                n += 1
                if count and n >= count:
                    break
            if count and n >= count:
                break
            cur += dt.timedelta(weeks=interval)
            continue

        if until and cur > until:
            break
        hits.append(cur)
        n += 1
        if count and n >= count:
            break
        if freq == "DAILY":
            cur += dt.timedelta(days=interval)
        elif freq == "WEEKLY":
            cur += dt.timedelta(weeks=interval)
        elif freq == "MONTHLY":
            y, m = cur.year, cur.month + interval
            y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
            day = min(cur.day, _days_in_month(y, m))
            cur = cur.replace(year=y, month=m, day=day)
        elif freq == "YEARLY":
            try:
                cur = cur.replace(year=cur.year + interval)
            except ValueError:                       # 29 Feb
                cur = cur.replace(year=cur.year + interval, day=28)
        else:
            break

    ex = {d.replace(second=0, microsecond=0) for d in ev.get("exdate", [])}
    return sorted(h for h in hits
                  if window_start <= h <= window_end
                  and h.replace(second=0, microsecond=0) not in ex)


def _join_link(*fields):
    for f in fields:
        if not f:
            continue
        m = _MEET.search(str(f))
        if m:
            return m.group(0).rstrip(">\"' ,")
    return ""


def events(text, days=14, from_day=None):
    """The calendar as a flat list, repeats expanded, moved meetings honoured."""
    raw = parse(text)
    start_day = from_day or dt.date.today()
    w0 = dt.datetime.combine(start_day, dt.time.min)
    w1 = w0 + dt.timedelta(days=days)

    # a VEVENT with RECURRENCE-ID replaces that one occurrence
    overrides = {}
    for ev in raw:
        if ev.get("recurrence_id") and ev.get("uid"):
            overrides[(ev["uid"], ev["recurrence_id"].replace(second=0, microsecond=0))] = ev

    out = []
    for ev in raw:
        if ev.get("recurrence_id"):
            continue                                  # handled as an override below
        if (ev.get("status") or "") == "CANCELLED":
            continue
        if not ev.get("start"):
            continue
        length = (ev.get("end") - ev["start"]) if ev.get("end") else dt.timedelta(hours=1)
        for occ in _expand(ev, w0, w1):
            use = overrides.get((ev.get("uid", ""), occ.replace(second=0, microsecond=0)), ev)
            if (use.get("status") or "") == "CANCELLED":
                continue
            when = use["start"] if use is not ev else occ
            out.append({
                "subject": use.get("summary", "(no title)"),
                "start": when.isoformat(),
                "end": (when + length).isoformat(),
                "location": use.get("location", ""),
                "all_day": bool(use.get("all_day")),
                "join": _join_link(use.get("location"), use.get("description")),
                "status": "busy",
            })
    # an override can move a meeting into the window from outside it
    for ev in overrides.values():
        if (ev.get("status") or "") == "CANCELLED" or not ev.get("start"):
            continue
        if w0 <= ev["start"] <= w1 and not any(
                o["subject"] == ev.get("summary") and o["start"] == ev["start"].isoformat() for o in out):
            length = (ev.get("end") - ev["start"]) if ev.get("end") else dt.timedelta(hours=1)
            out.append({
                "subject": ev.get("summary", "(no title)"),
                "start": ev["start"].isoformat(),
                "end": (ev["start"] + length).isoformat(),
                "location": ev.get("location", ""),
                "all_day": bool(ev.get("all_day")),
                "join": _join_link(ev.get("location"), ev.get("description")),
                "status": "busy",
            })
    out.sort(key=lambda e: e["start"])
    return out


# ───────────────────────────── fetching ─────────────────────────────
def _write_cache_atomic(cache):
    """Write the cache file atomically with owner-only permissions on POSIX."""
    data = json.dumps(cache)
    fd, tmp_path = tempfile.mkstemp(dir=str(CACHE.parent), prefix=".ics_cache.", suffix=".tmp")
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, str(CACHE))
        if hasattr(os, "chmod"):
            os.chmod(str(CACHE), 0o600)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def fetch(url, force=False):
    """The published calendar, cached so the page is instant and offline-tolerant.

    Only http/https URLs are fetched. Private/loopback/link-local/metadata
    addresses are blocked unless PUTTE_ICS_ALLOW_PRIVATE=1.
    """
    url = (url or "").strip()
    if not url:
        return None
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    cache = {}
    with contextlib.suppress(Exception):
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    hit = cache.get(url)
    if hit and not force and time.time() - hit.get("at", 0) < CACHE_TTL:
        return hit.get("text", "")
    try:
        text = _fetch_validated(url)
        if "BEGIN:VCALENDAR" not in text.upper():
            raise RuntimeError("that address didn't return a calendar")
        cache[url] = {"text": text, "at": time.time()}
        with contextlib.suppress(Exception):
            _write_cache_atomic(cache)
        return text
    except Exception as e:
        log.warning("ICS fetch failed: %s", e)
        if hit:
            return hit.get("text", "")                # stale beats blank
        raise


if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("OUTLOOK_ICS_URL", "")
    if not url:
        print("usage: python icsfeed.py <published-calendar-url>")
        raise SystemExit(1)
    evs = events(fetch(url, force=True))
    total = len(evs)
    print(f"{total} events in the next fortnight\n")
    shown = evs[:25]
    for e in shown:
        when = dt.datetime.fromisoformat(e["start"])
        print(f"  {when:%a %d %b %H:%M}  {e['subject'][:52]}"
              + ("   [join]" if e["join"] else ""))
    if total > len(shown):
        print(f"  ... and {total - len(shown)} more")
