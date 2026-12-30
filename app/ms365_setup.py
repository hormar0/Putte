#!/usr/bin/env python3
"""
ms365_setup.py — one-time Microsoft 365 authentication via device flow.

Uses Microsoft's public "Graph PowerShell" client ID so you don't need to
register an Azure app. Requests minimal scopes: Calendars.Read + offline_access.

Run once:
    python ms365_setup.py

Follow the prompt (visit microsoft.com/devicelogin on your phone, paste code).
Token cached to .ms365_token next to this script (mode 0o600 on POSIX).
"""
import contextlib
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).parent
TOKEN_FILE = BASE / ".ms365_token"

# Public client ID used by Microsoft Graph PowerShell — no Azure app registration needed.
# Override with MS365_CLIENT_ID env var if Microsoft revokes this one.
CLIENT_ID = os.environ.get("MS365_CLIENT_ID", "14d82eec-204b-4c2f-b7e8-296a70dab67e")
TENANT = os.environ.get("MS365_TENANT", "common")
SCOPES = os.environ.get("MS365_SCOPES", "Calendars.Read offline_access")

DEFAULT_DEVICE_TIMEOUT = 900  # seconds; overridden by the server's expires_in


def _post(url, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body,
        headers={"content-type": "application/x-www-form-urlencoded"})
    return urllib.request.urlopen(req, timeout=15)


def _write_token_atomic(path, token_dict):
    """Write the token file atomically with owner-only permissions on POSIX."""
    data = json.dumps(token_dict)
    dir_name = str(path.parent)
    fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".ms365_token.", suffix=".tmp")
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, str(path))
        if hasattr(os, "chmod"):
            os.chmod(str(path), 0o600)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def main():
    print("Requesting device code...\n")
    try:
        r = _post(
            f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/devicecode",
            {"client_id": CLIENT_ID, "scope": SCOPES})
        dc = json.loads(r.read())
    except Exception as e:
        print(f"Failed to get device code: {e}", file=sys.stderr)
        return 1

    if "user_code" not in dc or "device_code" not in dc:
        print("Unexpected response from Microsoft (no user_code/device_code).", file=sys.stderr)
        return 1

    print("=" * 60)
    print(f"  Open   : {dc.get('verification_uri') or 'https://microsoft.com/devicelogin'}")
    print(f"  Enter  : {dc['user_code']}")
    print("=" * 60)
    print("\nWaiting for you to sign in...")

    interval = max(1, int(dc.get("interval", 5)))
    expires_in = int(dc.get("expires_in", DEFAULT_DEVICE_TIMEOUT))
    deadline = time.monotonic() + expires_in

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print("\nTimed out waiting for sign-in — run this script again.", file=sys.stderr)
            return 1
        time.sleep(min(interval, remaining))
        try:
            r = _post(
                f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token",
                {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                 "client_id": CLIENT_ID, "device_code": dc["device_code"]})
            tok = json.loads(r.read())
            if "access_token" not in tok:
                print("\nUnexpected token response (no access_token).", file=sys.stderr)
                return 1
            tok["expires_at"] = int(time.time() + int(tok.get("expires_in", 3600)))
            _write_token_atomic(TOKEN_FILE, tok)
            print(f"\n✓ Signed in. Token saved → {TOKEN_FILE}")
            if os.name == "nt":
                print(f"Windows: run 'icacls {TOKEN_FILE} /inheritance:r /grant:r \"%USERNAME%\":F' "
                      "to restrict ACLs to your user.")
            else:
                print("Token file permissions set to 0o600 (owner only).")
            return 0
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
                print("\nCode expired — run this script again.", file=sys.stderr)
                return 1
            if err == "authorization_declined":
                print("\nSign-in was declined.", file=sys.stderr)
                return 1
            if err == "bad_verification_code":
                print("\nBad verification code — run this script again.", file=sys.stderr)
                return 1
            print(f"\nAuth error: {err}", file=sys.stderr)
            return 1
        except (urllib.error.URLError, OSError) as e:
            print(f"\nNetwork error: {e}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main())
