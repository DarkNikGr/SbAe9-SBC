# SPDX-License-Identifier: GPL-2.0-only
"""The Sound Blaster ZxR's user-space DDL bridge.

Creative's Windows Dolby Digital Live / DTS Connect path is a licensed
encoder.  `zxr-ddl-bridge` is the open, user-space equivalent: 6-channel
What U Hear -> ffmpeg AC-3/DTS -> IEC 61937 on the passthrough PCM.  It is
not Creative's DDL and makes no Dolby/DTS certification claim.

The bridge is a shell script with a start/stop/status interface.  This
module only runs those commands; it never starts the bridge on its own.
"""

import os
import shutil
import subprocess

SCRIPT = "zxr-ddl-bridge"
# Where the development tree keeps it.  The installed command in PATH wins.
FALLBACK = "/home/darknik/work/zxr-final/scripts/zxr-ddl-bridge.sh"
CODEC = "ac3"


def script():
    """The bridge command to run, or None when it isn't installed."""
    found = shutil.which(SCRIPT)
    if found:
        return found
    if os.path.isfile(FALLBACK) and os.access(FALLBACK, os.X_OK):
        return FALLBACK
    return None


def _run(*args, timeout=5):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired):
        return -1, "", ""


def _last_line(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def status():
    """(available, running, text): read-only state from the bridge's status."""
    path = script()
    if not path:
        return False, False, "Not installed"
    rc, out, err = _run(path, "--status", timeout=4)
    text = ""
    for line in (out or "").splitlines():
        if line.startswith("zxr-ddl-bridge:"):
            text = line.split(":", 1)[1].strip()
            break
    if rc == 0:
        return True, True, text or "Running"
    if rc == 3:
        return True, False, text or "Stopped"
    return True, False, text or _last_line(err) or _last_line(out) or "Status unavailable"


def start(codec=CODEC):
    """Start the bridge; (ok, message).  Never called at page startup."""
    path = script()
    if not path:
        return False, "The DDL bridge isn't installed."
    rc, out, err = _run(path, "--start", "--codec", codec, timeout=20)
    if rc == 0:
        return True, ""
    return False, _last_line(err) or _last_line(out) or "The DDL bridge didn't start."


def stop():
    """Stop the bridge; (ok, message)."""
    path = script()
    if not path:
        return False, "The DDL bridge isn't installed."
    rc, out, err = _run(path, "--stop", timeout=15)
    if rc == 0:
        return True, ""
    return False, _last_line(err) or _last_line(out) or "The DDL bridge didn't stop."
