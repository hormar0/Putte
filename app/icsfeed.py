#!/usr/bin/env python3
"""
icsfeed.py — read a published Outlook (or Google) calendar.

Outlook's "publish this calendar" gives you an .ics address. This reads it,
expands the repeating meetings, honours the ones that were moved or cancelled,
and hands back a plain list of what is on.

Only stdlib, so it runs on the tablet's Termux Python.

    python icsfeed.py <ics-url>      # print the coming fortnight
"""
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).parent
CACHE = BASE / ".ics_cache.json"
CACHE_TTL = int(os.environ.get("PUTTE_ICS_TTL_MIN", "30")) * 60

try:
    import utsikt_log
    log = utsikt_log.get("ics")
except Exception:                                      # pragma: no cover
    import logging
    log = logging.getLogger("ics")
    log.addHandler(logging.NullHandler())

_MEET = re.compile(
    r"https://(?:teams\.microsoft\.com/l/meetup-join/\S+|teams\.live\.com/meet/\S+"
    r"|meet\.google\.com/[a-z\-]+|[\w.-]*zoom\.us/j/\S+|[\w.-]*whereby\.com/\S+)", re.I)
_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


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
    """A DTSTART/DTEND value -> (datetime, is_all_day). Unknown zones read as local."""
    v = value.strip()
    all_day = params.get("VALUE", "").upper() == "DATE" or (len(v) == 8 and v.isdigit())
    try:
        if all_day:
            return dt.datetime.strptime(v[:8], "%Y%m%d"), True
        if v.endswith("Z"):
            utc = dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)
            return utc.astimezone().replace(tzinfo=None), False      # show it in local time
        return dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S"), False
    except ValueError:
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


def _expand(ev, window_start, window_end):
    """Every occurrence of one event that lands inside the window."""
    start = ev.get("start")
    if not start:
        return []
    length = (ev.get("end") - start) if ev.get("end") else dt.timedelta(hours=1)
    r = _rrule(ev.get("rrule"))
    if not r:
        return [start] if window_start <= start <= window_end else []

    freq = r.get("FREQ", "").upper()
    interval = max(1, int(r.get("INTERVAL", "1") or 1))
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
            day = min(cur.day, [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28,
                                31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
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
    for (uid, _), ev in overrides.items():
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
def fetch(url, force=False):
    """The published calendar, cached so the page is instant and offline-tolerant."""
    import time
    url = (url or "").strip()
    if not url:
        return None
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    cache = {}
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        pass
    hit = cache.get(url)
    if hit and not force and time.time() - hit.get("at", 0) < CACHE_TTL:
        return hit.get("text", "")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Hemvy/1.17"})
        with urllib.request.urlopen(req, timeout=25) as r:
            text = r.read().decode("utf-8", "ignore")
        if "BEGIN:VCALENDAR" not in text.upper():
            raise RuntimeError("that address didn't return a calendar")
        cache[url] = {"text": text, "at": time.time()}
        try:
            CACHE.write_text(json.dumps(cache), encoding="utf-8")
        except Exception:
            pass
        return text
    except Exception as e:
        log.warning(f"ICS fetch failed: {e}")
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
    print(f"{len(evs)} events in the next fortnight\n")
    for e in evs[:25]:
        when = dt.datetime.fromisoformat(e["start"])
        print(f"  {when:%a %d %b %H:%M}  {e['subject'][:52]}"
              + ("   [join]" if e["join"] else ""))
