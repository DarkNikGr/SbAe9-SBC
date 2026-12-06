# SPDX-License-Identifier: GPL-2.0-only
"""The Sound Blaster ZxR's user-space DDL bridge.

Creative's Windows Dolby Digital Live / DTS Connect path is a licensed
encoder.  `zxr-ddl-bridge` is the open, user-space equivalent: 6-channel
What U Hear -> ffmpeg AC-3/DTS -> IEC 61937 on the passthrough PCM.  It is
not Creative's DDL and makes no Dolby/DTS certification claim.

The bridge is a shell script with a start/stop/status interface.  This
module only runs those commands; it never starts the bridge on its own.
The window uses the QProcess classes below, so a slow status or start
never blocks its event loop.
"""

import shutil
import subprocess

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

SCRIPT = "zxr-ddl-bridge"
CODEC = "ac3"
STATUS_TIMEOUT_MS = 4000
START_TIMEOUT_MS = 20000
STOP_TIMEOUT_MS = 15000

# One sequence for status and actions: a result older than a switch the user
# just made must not change what the page shows.
_sequence = 0


def _next_generation():
    global _sequence
    _sequence += 1
    return _sequence


def script():
    """The bridge command to run, or None when it isn't installed."""
    return shutil.which(SCRIPT)


def _run(*args, timeout=5):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired):
        return -1, "", ""


def _last_line(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _status_result(rc, out, err):
    text = ""
    for line in (out or "").splitlines():
        if line.startswith("zxr-ddl-bridge:"):
            text = line.split(":", 1)[1].strip()
            break
    if rc == -1:
        return False, False, text or "Status timed out"
    if rc == 0:
        return True, True, text or "Running"
    if rc == 3:
        return True, False, text or "Stopped"
    return True, False, text or _last_line(err) or _last_line(out) or "Status unavailable"


def status():
    """(available, running, text): read-only state from the bridge's status."""
    path = script()
    if not path:
        return False, False, "Not installed"
    rc, out, err = _run(path, "--status", timeout=STATUS_TIMEOUT_MS / 1000)
    return _status_result(rc, out, err)


def start(codec=CODEC):
    """Start the bridge; (ok, message).  Never called at page startup."""
    path = script()
    if not path:
        return False, "The DDL bridge isn't installed."
    rc, out, err = _run(path, "--start", "--codec", codec, timeout=START_TIMEOUT_MS / 1000)
    if rc == 0:
        return True, ""
    return False, _last_line(err) or _last_line(out) or "The DDL bridge didn't start."


def stop():
    """Stop the bridge; (ok, message)."""
    path = script()
    if not path:
        return False, "The DDL bridge isn't installed."
    rc, out, err = _run(path, "--stop", timeout=STOP_TIMEOUT_MS / 1000)
    if rc == 0:
        return True, ""
    return False, _last_line(err) or _last_line(out) or "The DDL bridge didn't stop."


class _Command(QObject):
    """One bridge command in a QProcess, with a hard timeout.  The window
    never waits for it: the callback runs from its own event loop."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc = None
        self._callback = None
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._timed_out)
        self.generation = 0        # a ddl-wide sequence value (see the page)

    @property
    def busy(self):
        return self._proc is not None

    def _run(self, path, args, timeout_ms, callback):
        if self._proc is not None:
            return False
        self._callback = callback
        proc = self._proc = QProcess(self)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._failed)
        self._timer.start(timeout_ms)
        proc.start(path, args)
        return True

    def _finish(self, code, out="", err="", disconnect=True):
        proc, self._proc = self._proc, None
        self._timer.stop()
        if proc is not None:
            if disconnect:
                try:
                    proc.finished.disconnect(self._finished)
                    proc.errorOccurred.disconnect(self._failed)
                except (RuntimeError, TypeError):
                    pass
            proc.deleteLater()
        callback, self._callback = self._callback, None
        if callback:
            callback(code, out, err)

    def _finished(self, code, _status):
        proc = self._proc
        out = bytes(proc.readAllStandardOutput()).decode(errors="replace") if proc else ""
        err = bytes(proc.readAllStandardError()).decode(errors="replace") if proc else ""
        self._finish(code, out, err)

    def _failed(self, _error):
        # The process could not start (or died): `finished` may never come.
        self._finish(-1)

    def _timed_out(self):
        if self._proc is None:
            return
        proc = self._proc
        try:
            proc.finished.disconnect(self._finished)
            proc.errorOccurred.disconnect(self._failed)
        except (RuntimeError, TypeError):
            pass
        proc.kill()
        proc.waitForFinished(200)
        self._finish(-1, disconnect=False)


class Status(_Command):
    """A background `--status` (the page asks every 2 s)."""
    done = Signal(bool, bool, str)   # available, running, text

    def request(self):
        if self.busy:
            return False
        self.generation = _next_generation()
        path = script()
        if not path:
            self.done.emit(False, False, "Not installed")
            return True
        return self._run(path, ["--status"], STATUS_TIMEOUT_MS, self._got)

    def _got(self, code, out, err):
        self.done.emit(*_status_result(code, out, err))


class Action(_Command):
    """A background start/stop (a slow start is still bounded)."""
    done = Signal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._starting = False

    def start_bridge(self, on):
        if self.busy:
            return False
        self.generation = _next_generation()
        path = script()
        if not path:
            self.done.emit(False, "The DDL bridge isn't installed.")
            return True
        self._starting = bool(on)
        args = ["--start", "--codec", CODEC] if on else ["--stop"]
        timeout = START_TIMEOUT_MS if on else STOP_TIMEOUT_MS
        return self._run(path, args, timeout, self._got)

    def _got(self, code, out, err):
        if code == 0:
            self.done.emit(True, "")
            return
        why = (_last_line(err) or _last_line(out)
               or ("The DDL bridge didn't start." if self._starting
                   else "The DDL bridge didn't stop."))
        self.done.emit(False, why)
