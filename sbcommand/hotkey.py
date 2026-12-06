# SPDX-License-Identifier: GPL-2.0-only
"""Scout Mode's global hotkey.

The Windows Commander installs a desktop-wide shortcut for Scout Mode
(`HotKeyMgr`/`HotKeyDialog`; pure software, no driver path). On Linux the
shortcut belongs to the desktop, not the app, so on GNOME the app registers
a custom keybinding with the media-keys plugin that runs

    sbae9-sbc ctl scout toggle --notify

and the window keeps a QShortcut for desktops that don't take media-keys
shortcuts (it then works while the app has the focus).

Nothing is written to the desktop's settings unless the user ticks the
Scout page's checkbox: `scout_hotkey_enabled` is off by default.
"""

import ast
import os
import shlex
import shutil
import subprocess

from . import config

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM = SCHEMA + ".custom-keybinding"
OUR_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/sbae9-sbc-scout/"
NAME = "Scout Mode"

# Qt's portable shortcut text -> the XDG/GNOME accelerator names.
_MODS = {"Ctrl": "Control", "Alt": "Alt", "Shift": "Shift", "Meta": "Super"}
_KEYS = {
    "Space": "space", "Tab": "Tab", "Backspace": "BackSpace",
    "Del": "Delete", "Ins": "Insert", "Esc": "Escape",
    "Return": "Return", "Enter": "Return", "Home": "Home", "End": "End",
    "PgUp": "Page_Up", "PgDown": "Page_Down",
    "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
    "Print": "Print", "Pause": "Pause", "Menu": "Menu",
    "+": "plus", "-": "minus",
}


def accelerator(sequence):
    """`Ctrl+Alt+S` (Qt portable text) -> `<Control><Alt>s` (GNOME)."""
    if not sequence:
        return ""
    if sequence.endswith("++"):        # the plus key itself
        parts = sequence[:-2].split("+") + ["+"]
    else:
        parts = sequence.split("+")
    mods, key = parts[:-1], parts[-1]
    out = "".join("<%s>" % _MODS.get(m, m) for m in mods)
    if key in _KEYS:
        return out + _KEYS[key]
    if len(key) == 1:
        return out + key.lower()
    return out + key


def launcher():
    """The installed `sbae9-sbc` script next to this package."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, config.APP_ID)
    return path if os.path.exists(path) else shutil.which(config.APP_ID) or config.APP_ID


def command():
    return "%s ctl scout toggle --notify" % shlex.quote(launcher())


def _gsettings(*args):
    if not shutil.which("gsettings"):
        return None
    try:
        return subprocess.run(("gsettings",) + args, capture_output=True,
                              text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None


def available():
    """Whether this desktop exposes GNOME media-keys custom shortcuts."""
    r = _gsettings("get", SCHEMA, "custom-keybindings")
    return bool(r and r.returncode == 0)


def _paths():
    r = _gsettings("get", SCHEMA, "custom-keybindings")
    if not r or r.returncode != 0:
        return []
    text = r.stdout.strip()
    if text.startswith("@as "):
        text = text[len("@as "):]
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return []
    if not isinstance(value, list):
        return []
    return [p for p in value if isinstance(p, str)]


def _set_paths(paths):
    value = "[" + ", ".join(repr(p) for p in paths) + "]"
    _gsettings("set", SCHEMA, "custom-keybindings", value)


def _binding_schema():
    return CUSTOM + ":" + OUR_PATH


def _marker():
    """A note that we put the keybinding there, so we only take back ours.

    It also keeps a running app that started with the feature off from
    touching the desktop's settings at all (and lets the tests run without
    gsettings). A crash after registering leaves it behind, so the next
    start can still clean up."""
    return os.path.join(config.cache_dir(), "scout-hotkey")


def register(sequence):
    """Install/refresh our custom keybinding. True when it's active."""
    if not sequence or not available():
        return False
    paths = _paths()
    if OUR_PATH not in paths:
        paths.append(OUR_PATH)
        _set_paths(paths)
    for key, value in (("name", NAME), ("command", command()),
                       ("binding", accelerator(sequence))):
        r = _gsettings("set", _binding_schema(), key, value)
        if not r or r.returncode != 0:
            return False
    try:
        with open(_marker(), "w") as f:
            f.write(sequence)
    except OSError:
        pass
    return True


def unregister():
    """Remove our keybinding, leaving any other custom entries alone."""
    if not os.path.exists(_marker()):
        return False
    try:
        os.remove(_marker())
    except OSError:
        pass
    if not shutil.which("gsettings"):
        return False
    paths = _paths()
    if OUR_PATH in paths:
        paths.remove(OUR_PATH)
        _set_paths(paths)
    for key in ("name", "command", "binding"):
        _gsettings("reset", _binding_schema(), key)
    return True


def sync(enabled, sequence):
    """Bring the desktop keybinding in line with the saved settings."""
    return register(sequence) if enabled else unregister()
