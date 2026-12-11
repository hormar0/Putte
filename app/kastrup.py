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
import os
from datetime import datetime


def _kastrup_url():
    u = (os.environ.get("KASTRUP_URL") or "").strip().rstrip("/")
    if u and not u.startswith("http"):
        u = "https://" + u
    return u


def render_kastrup(gcal, ms365):
    """The room, from the sofa: today's meetings with Join, and the console itself."""
    url = _kastrup_url()
    today = datetime.now().strftime("%Y-%m-%d")
    now = datetime.now()

    rows = []
    for src_name, events in (("Google", gcal or []), ("MS365", ms365 or [])):
        for e in events:
            start = (e.get("start") or "")[:19]
            if not start.startswith(today) or e.get("all_day"):
                continue
            try:
                when = datetime.fromisoformat(start)
            except ValueError:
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
        join = (f'<a class="ks-join" href="{html.escape(r["join"])}" target="_blank" rel="noopener">Join</a>'
                if r["join"] else '<span class="ks-nojoin">no link</span>')
        where = r["location"] if r["location"] and not r["location"].startswith("http") else ""
        return (f'<div class="ks-row {state}">'
                f'<div class="ks-time">{r["when"].strftime("%H:%M")}'
                + (f'<span>{label}</span>' if label else '') + '</div>'
                f'<div class="ks-what"><div class="ks-subject">{html.escape(r["subject"])}</div>'
                + (f'<div class="ks-where">{html.escape(where)}</div>' if where else "")
                + f'</div>{join}</div>')

    if rows:
        meetings = "".join(card(r) for r in rows)
        meta = f"{len(rows)} today"
    else:
        meetings = '<div class="ks-empty">Nothing in the calendar today.</div>'
        meta = "clear"

    port = (os.environ.get("KASTRUP_PORT") or "8770").strip() or "8770"
    link = (f'<a class="ks-console" href="{html.escape(url)}" target="_blank" rel="noopener">'
            f'<span class="ks-console-label">Open the Kastrup bar</span>'
            f'<span class="ks-console-url">{html.escape(url)}</span></a>') if url else ""
    return f"""<div class="meeting">
<div class="mt-frame" id="meetingWrap" hidden>
<iframe id="meetingFrame" title="Meeting" allow="microphone; autoplay; clipboard-write" data-src="http://127.0.0.1:{port}/?embed=1"></iframe>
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
