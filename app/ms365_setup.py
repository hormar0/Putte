#!/usr/bin/env python3
"""
ms365_setup.py — one-time Microsoft 365 authentication via device flow.

Uses Microsoft's public "Graph PowerShell" client ID so you don't need to
register an Azure app. Only needs Calendars.Read for the calendar card.

Run once:
    python ms365_setup.py

Follow the prompt (visit microsoft.com/devicelogin on your phone, paste code).
Token cached to ~/portfolio/.ms365_token — refresh.py picks it up automatically.
"""
import json
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path

BASE = Path(__file__).parent
TOKEN_FILE = BASE / ".ms365_token"

# Public client ID used by Microsoft Graph PowerShell — no Azure app registration needed
CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"
TENANT = "common"  # works for personal + work/school accounts
SCOPES = "Calendars.Read Mail.Read offline_access"


def _post(url, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body,
        headers={"content-type": "application/x-www-form-urlencoded"})
    return urllib.request.urlopen(req, timeout=15)


def main():
    print("Requesting device code...\n")
    try:
        r = _post(
            f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/devicecode",
            {"client_id": CLIENT_ID, "scope": SCOPES})
        dc = json.loads(r.read())
    except Exception as e:
        print(f"Failed: {e}")
        sys.exit(1)

    print("=" * 60)
    print(f"  Open   : {dc.get('verification_uri') or 'https://microsoft.com/devicelogin'}")
    print(f"  Enter  : {dc['user_code']}")
    print("=" * 60)
    print("\nWaiting for you to sign in...")

    interval = int(dc.get("interval", 5))
    while True:
        time.sleep(interval)
        try:
            r = _post(
                f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token",
                {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                 "client_id": CLIENT_ID, "device_code": dc["device_code"]})
            tok = json.loads(r.read())
            tok["expires_at"] = int(time.time() + tok["expires_in"])
            TOKEN_FILE.write_text(json.dumps(tok))
            print(f"\n✓ Signed in. Token saved → {TOKEN_FILE}")
            print("Run 'refresh' — the Calendar tab will show your MS365 events.")
            return
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read()).get("error", "")
            except Exception:
                err = "unknown"
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += 2
                continue
            if err == "expired_token":
                print("\nCode expired — run this script again.")
                return
            print(f"\nAuth error: {err}")
            return


if __name__ == "__main__":
    main()
