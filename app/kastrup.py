#!/usr/bin/env python3
"""kastrup.py — the Putte meeting-room console code (PTE-CPH-01), from Hemvy.

Extracted verbatim from Hemvy's refresh.py (the "Kastrup" tab there renders this
same room view inside the Hemvy dashboard). Kept here as the source of truth for
the room console that runs on the Windows PC by the TV (C:\\putte, port 8770).

Env keys (putte.env):
    KASTRUP_URL   address of the bar console (shown as "Open the Kastrup bar")
    KASTRUP_PORT  port the console iframe uses locally (default 8770)

Only stdlib. Never raises into the page — a missing calendar just shows "clear".
"""
import html
import logging
import os
import urllib.parse
from datetime import datetime

log = logging.getLogger("kastrup")

_DEFAULT_PORT = 8770


def _escape(val):
    return html.escape(str(val), quote=True)


def _safe_port():
    raw = (os.environ.get("KASTRUP_PORT") or "").strip()
    try:
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    except (ValueError, TypeError):
        pass
    if raw:
        log.warning("Invalid KASTRUP_PORT %r, falling back to %d", raw, _DEFAULT_PORT)
    return _DEFAULT_PORT


def _kastrup_url():
    u = (os.environ.get("KASTRUP_URL") or "").strip().rstrip("/")
    if not u:
        return ""
    # Only treat as having a scheme if "://" is present. Otherwise prepend
    # https:// (handles bare hosts and host:port like "example.com:8770").
    if "://" not in u:
        u = "https://" + u
    try:
        parsed = urllib.parse.urlparse(u)
    except ValueError:
        log.warning("Unparseable KASTRUP_URL %r", u)
        return ""
    if parsed.scheme not in ("http", "https"):
        log.warning("KASTRUP_URL %r has disallowed scheme %r", u, parsed.scheme)
        return ""
    if not parsed.netloc or not parsed.hostname:
        log.warning("KASTRUP_URL %r has no host", u)
        return ""
    try:
        _ = parsed.port
    except ValueError:
        log.warning("KASTRUP_URL %r has an invalid port", u)
        return ""
    return u


def _parse_start(raw):
    """Parse an ISO-8601 timestamp without truncating tz info. Returns None on failure."""
    s = (raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def render_kastrup(gcal, ms365):
    """The room, from the sofa: today's meetings with Join, and the console itself."""
    url = _kastrup_url()
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")

    rows = []
    for src_name, events in (("Google", gcal or []), ("MS365", ms365 or [])):
        for e in events:
            if e.get("all_day"):
                continue
            when = _parse_start(e.get("start"))
            if when is None or when.strftime("%Y-%m-%d") != today:
                continue
            rows.append({"when": when, "subject": e.get("subject", "(no title)"),
                         "join": e.get("join", ""), "source": src_name,
                         "location": e.get("location", "")})
    rows.sort(key=lambda r: r["when"])

    def card(r):
        mins = (r["when"] - now).total_seconds() / 60
        if -90 < mins <= 5:
            state, label = "now", "now"
        elif 0 < mins <= 60:
            state, label = "soon", f"in {int(mins)} min"
        elif mins < 0:
            state, label = "past", "earlier"
        else:
            state, label = "later", ""          # the time above already says it
        join_url = str(r["join"] or "")
        join = (f'<a class="ks-join" href="{_escape(join_url)}" target="_blank" rel="noopener">Join</a>'
                if join_url else '<span class="ks-nojoin">no link</span>')
        loc = str(r["location"] or "")
        where = loc if loc and not loc.startswith(("http://", "https://")) else ""
        return (f'<div class="ks-row {_escape(state)}">'
                f'<div class="ks-time">{_escape(r["when"].strftime("%H:%M"))}'
                + (f'<span>{_escape(label)}</span>' if label else '') + '</div>'
                f'<div class="ks-what"><div class="ks-subject">{_escape(r["subject"])}</div>'
                + (f'<div class="ks-where">{_escape(where)}</div>' if where else "")
                + f'</div>{join}</div>')

    meetings = ("".join(card(r) for r in rows)
                if rows else '<div class="ks-empty">Nothing in the calendar today.</div>')

    port = _safe_port()
    link = (f'<a class="ks-console" href="{_escape(url)}" target="_blank" rel="noopener">'
            f'<span class="ks-console-label">Open the Kastrup bar</span>'
            f'<span class="ks-console-url">{_escape(url)}</span></a>') if url else ""
    iframe_src = _escape(f"http://127.0.0.1:{port}/?embed=1")
    return f"""<div class="meeting">
<div class="mt-frame" id="meetingWrap" hidden>
<iframe id="meetingFrame" title="Meeting" allow="microphone; autoplay; clipboard-write" data-src="{iframe_src}"></iframe>
</div>
<div class="kastrup" id="meetingOff">
<div class="card">
<div class="card-header"><div class="card-title">Meeting &middot; Kastrup</div>
<div class="card-meta" id="meetingState">connecting&hellip;</div></div>
<div class="card-body">
<div class="ks-setup" id="meetingHint">Opening the meeting console&hellip;</div>
{link}
<div class="ks-list">{meetings}</div>
</div></div>
</div>
</div>"""
