#!/usr/bin/env python3
import json
import os
import pathlib
import re
import tempfile
import uuid
import subprocess
import sys
import time

os.umask(0o077)

def private_write(path, text):
    # Atomic replacement in the installed private state, never following an
    # existing log/session symlink or taking destinations from CLI arguments.
    fd, temporary = tempfile.mkstemp(prefix=".warp_guard_write_", dir=state_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)

# The launcher installs this script in the same private user-state directory.
# Arguments 3 and 4 are identity assertions, never destinations to open.
if len(sys.argv) != 5 or not re.fullmatch(r"[0-9a-f]{32}", sys.argv[1]):
    raise SystemExit("WARP_GUARD_TRIAL_IDENTITY_INVALID")
token = sys.argv[1]
seconds = int(sys.argv[2])
if seconds < 0 or seconds > 600:
    raise SystemExit("WARP_GUARD_DEADLINE_INVALID")
state_dir = pathlib.Path(__file__).resolve().parent
# Fixed leaf paths keep the CLI token out of all filesystem destinations.
# The token is verified as *content* before a keep request is accepted.
keep = state_dir / "warp_keep.ok"
log = state_dir / "warp_guard.log"
if sys.argv[3] != str(keep) or sys.argv[4] != str(log):
    raise SystemExit("WARP_GUARD_DESTINATION_NOT_CANONICAL")
session_path = state_dir / "session.json"

def keep_requested():
    if keep.is_symlink() or not keep.is_file():
        return False
    try:
        return keep.read_text(encoding="utf-8").strip() == token
    except (OSError, UnicodeError):
        return False

def read_session():
    try:
        return json.loads(session_path.read_text(encoding="utf-8"))
    except Exception:
        return {}

def trial_is_current():
    current = read_session()
    return current.get("mode") == "WARP_TRIAL" and (current.get("detail") or {}).get("guard_token") == token

def clear_trial_session():
    try:
        if not trial_is_current():
            return
        tmp = state_dir / ("session_" + uuid.uuid4().hex + ".json.tmp")
        private_write(tmp, json.dumps({
            "mode": None,
            "provider": None,
            "detail": {},
            "updated": time.time(),
        }, indent=2) + "\n")
        os.replace(tmp, session_path)
    except Exception:
        pass

deadline = time.monotonic() + seconds
while time.monotonic() < deadline:
    if keep_requested():
        private_write(log, "KEEP " + token + "\n")
        try:
            keep.unlink()
        except Exception:
            pass
        raise SystemExit(0)
    time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))

if keep_requested():
    private_write(log, "KEEP " + token + "\n")
    try:
        keep.unlink()
    except Exception:
        pass
    raise SystemExit(0)

if not trial_is_current():
    private_write(log, "STALE_NO_ACTION " + token + "\n")
    raise SystemExit(0)

try:
    p = subprocess.run(
        ["warp-cli", "disconnect"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=20,
    )
    clear_trial_session()
    private_write(log, f"AUTO_DISCONNECT rc={p.returncode}\n{p.stdout}")
except Exception as e:
    private_write(log, "AUTO_DISCONNECT_ERROR " + repr(e) + "\n")
