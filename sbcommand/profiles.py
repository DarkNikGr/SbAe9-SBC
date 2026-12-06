# SPDX-License-Identifier: GPL-2.0-only
"""SBX profiles: a full set of effect and EQ settings, applied in one go.

"Default" is what the driver (and Windows) start with. Gaming, Movie and
Music are starting points in the spirit of the Creative app's stock
profiles; users can save their own on top.

Profile JSON is additive and backward compatible. A key that is missing
leaves that setting unchanged when the profile is applied; it is never
reset to a default. On a ZxR whose driver exposes the wave-6 controls a
profile saved by this app also carries:

* ``mic.eq_sw``: the Mic EQ enable switch (bool).
* ``mic.eq``: the eight band gains, raw driver tenths of a dB, in
  ascending band order (e.g. ``[0, 30, 0, ...]`` is +3.0 dB on band 1).
* ``speaker.polarity``: ``{channel: inverted}`` for the six polarity
  switches the driver has (Front L/R, Center, Sub, Rear L/R).

Creative's 2014 ``Profile/*.xml`` has no Mic EQ gains or polarity values,
so the stock ZxR profiles below deliberately omit these keys: applying one
leaves the card's Mic EQ and polarity as they are. Mic EQ centre frequency
and width are not stored either (the driver does not expose them yet).
"""

import copy

from . import card as C
from . import commander_data as CD

FLAT = [0] * 11


def _p(name, art, author, fx, sv_mode="Normal", eq_on=False, eq_preset="Flat", eq=None,
       mic=None, speaker=None, xbass_crossover=None):
    p = {"name": name, "art": art, "author": author, "builtin": True,
         "fx": {k: list(v) for k, v in fx.items()}, "sv_mode": sv_mode,
         "eq_on": eq_on, "eq_preset": eq_preset, "eq": list(eq or FLAT)}
    if mic:
        p["mic"] = dict(mic)
    if speaker:
        p["speaker"] = dict(speaker)
    if xbass_crossover is not None:
        p["xbass_crossover"] = xbass_crossover
    return p


# Driver's preset tables (0.1 dB -> dB), used to label/draw presets exactly.
# Same order as the driver's "EQ Preset" control (newer drivers): music A-Z,
# then the game presets A-Z. The app lists whatever order the driver reports
# and keeps presets by name, so older drivers' order works too.
HW_EQ_PRESETS = {
    "Acoustic": [0, 0, 0, 2, 0, 0, 2.5, 2, 2, 2, 3],
    "Cinema": [0, 0, 0, 0, 0, 2, 3, 0, 0, 1, 1],
    "Classical": [0, 0, 0, 1.5, 2, 1, 3, 1, 0, 3, 3],
    "Concert": [0, 0, 0, 0, 0, 0, 0, 0, -1, 3, -5],
    "Country": [0, 0, 0, 0, 0, 2, 2.5, 2.5, 2, 3, 3],
    "Dance": [0, 0, 0, 1, 1.5, 0.5, 1.5, 2, 1, 2.5, 2.5],
    "Flat": FLAT,
    "Gaming": [0, 0, 0, 3, -2, 0, 3, 0, 0, 3, 2],
    "Hip Hop": [0, 0, 0, 2, 2.5, 1.5, 2.5, 0, -2.5, -1, -1.5],
    "Jazz": [0, 0, 0, 0, 2.5, 2.5, 3, 1, 1, 3, 3],
    "Night": [0, 0, 0, 0, 0, 0, 0, 0, -1, 3, -5],
    "Pop": [-1, 1.7, 2.6, 2.1, 2.7, 0.7, 3.4, 1.2, 5.6, 6, 5.2],
    "R&B": [0, 0, 0, 0, -1.5, 2.5, 1.5, 2, 0, 2, 1],
    "Rock": [0, 0, 0, 2, 1, 0, 3, 1, -1, 3, 3],
    "Stadium": [0, 3.9, 5.7, 4.3, 3, 3.6, 3.5, 3.3, 4, 6, 6.8],
    "Vocal": [0, 0, 0, -1.5, -0.5, 3, 3, 3, 0, 0, 1],
    "Project CARS": FLAT, "Racing": FLAT, "Rocket League": FLAT, "RPG": FLAT,
}
# Presets made for particular games: shown under a "Games" heading.
GAME_EQ_PRESETS = ("Project CARS", "Racing", "Rocket League", "RPG")

# The ZxR's EQ Preset items. Values are dB, 11 bands (pre-gain + 31 Hz ..
# 16 kHz), matching the driver's 0.1 dB controls. They were read back from a
# real ZxR (driver 0.14.0, zxr_revision 22) by selecting each preset and reading
# the EQ band controls; "Custom" has no curve of its own, as on the AE-9.
ZXR_EQ_PRESETS = {
    "Acoustic": [0, 0, 1.1, 2.0, 0, 0, 0, 0, 2.0, 2.0, 2.0],
    "Classical": [0, 0, 6.0, 6.0, 3.1, 0, 0, 0, 0, 3.1, 3.1],
    "Country": [0, -1.2, 0, 1.3, 1.3, 1.1, 0, 0, 2.0, 3.1, 4.0],
    "Dance": [0, -1.2, 2.0, 3.1, 4.2, -1.2, -1.2, 0, 0, 4.0, 4.0],
    "Flat": FLAT,
    "Jazz": [0, 0, 0, 1.1, 4.0, 4.0, 4.0, 0, 1.1, 3.1, 3.1],
    "New Age": [0, 0, 2.0, 2.0, 0, 0, 0, 1.1, 2.0, 2.0, 2.0],
    "Pop": [0, -1.6, 0, 2.0, 2.0, 0, -1.2, -1.2, 0, 3.1, 6.0],
    "Rock": [0, -1.2, -1.2, 1.1, 2.0, -1.2, -1.2, 0, 0, 4.0, 4.0],
    "Vocal": [0, -2.0, -1.2, -1.2, 0, 3.1, 4.0, 3.1, 0, 0, 1.1],
}

# Sound Blaster Command 3.4.98 ships 35 presets with separate Speaker and
# Headphone curves. Start from the driver's old tables (same name -> its
# curve on both outputs) and then add/override with the Commander data.
ZXR_EQ_PRESETS_HP = dict(ZXR_EQ_PRESETS)
ZXR_EQ_PRESETS_HP.update({n: v["Headphone"] for n, v in CD.EQ_PRESETS.items()})
ZXR_EQ_PRESETS.update({n: v["Speaker"] for n, v in CD.EQ_PRESETS.items()})


def hw_eq_presets(headphones=False):
    """The hardware EQ preset curves for the managed card.

    The Sound Blaster Command package ships the same 35 presets (with
    separate Speaker and Headphone curves) in every PCIe AE/Z product
    package; the USB G6/X3 set differs and is not managed here.
    """
    if C.is_zxr():
        return ZXR_EQ_PRESETS_HP if headphones else ZXR_EQ_PRESETS
    base = dict(HW_EQ_PRESETS)
    base.update({n: v["Headphone" if headphones else "Speaker"]
                 for n, v in CD.EQ_PRESETS.items()})
    return base


def hw_eq_curve(name, headphones=False):
    """The 11-value (pre-gain + 10 bands) curve for a hardware preset."""
    return hw_eq_presets(headphones).get(name)


def zxr_headphones(card):
    """True when the card's Output Select is the headphone mode."""
    return C.output_state(card) == "headphones"

BUILTIN = [
    _p("Default", "default", "Built-in",
       {"Surround": (True, 67), "Crystalizer": (True, 65), "Bass": (False, 50),
        "Smart Volume": (True, 74), "Dialog Plus": (False, 50)}),
    _p("Gaming", "gaming", "Built-in",
       {"Surround": (True, 60), "Crystalizer": (True, 50), "Bass": (True, 30),
        "Smart Volume": (True, 50), "Dialog Plus": (False, 50)},
       eq_on=True, eq_preset="Gaming", eq=HW_EQ_PRESETS["Gaming"]),
    _p("Movie", "movie", "Built-in",
       {"Surround": (True, 70), "Crystalizer": (True, 40), "Bass": (True, 55),
        "Smart Volume": (True, 40), "Dialog Plus": (True, 60)},
       eq_on=True, eq_preset="Cinema", eq=HW_EQ_PRESETS["Cinema"]),
    _p("Music", "music", "Built-in",
       {"Surround": (True, 30), "Crystalizer": (True, 55), "Bass": (True, 45),
        "Smart Volume": (False, 50), "Dialog Plus": (False, 50)}),
    _p("Night", "night", "Built-in",
       {"Surround": (True, 40), "Crystalizer": (False, 50), "Bass": (False, 50),
        "Smart Volume": (True, 80), "Dialog Plus": (True, 50)}, sv_mode="Night"),
]

# The five profiles Creative ships with the Z-Series control panel, for the
# ZxR. Every value is from the 2014 CD's Profile/*.xml (version 2.0), including
# the CrystalVoice and bass-management blocks the app's other built-ins omit.
# Levels are the panel's 0..1 values as 0..100, EQ bands are dB (pre-gain 0).
# The XML has no Mic EQ gains or speaker polarity, so those are not guessed:
# see the module docstring.
_ZXR_GAME_MIC = {"nr": True, "aec": False, "svm": True, "svm_level": 74,
                 "focus": False, "focus_width": 30, "morph": 0}
_ZXR_GAME_SPEAKER = {"bass_redirect": False, "bass_xover": 80, "sub_boost": False}


def _game(name, art, fx, eq, mic=None):
    return _p(name, art, "Creative", fx, eq_on=True, eq_preset="Custom",
              eq=[0] + list(eq), mic=mic or _ZXR_GAME_MIC,
              speaker=_ZXR_GAME_SPEAKER, xbass_crossover=80)


STOCK_ZXR = [
    _game("Adventure and Action", "default",
          {"Surround": (True, 55), "Crystalizer": (True, 40), "Bass": (False, 50),
           "Smart Volume": (False, 74), "Dialog Plus": (False, 50)},
          [4, 4, 0, -2, 2, 2, 1, 2, 4, 2]),
    _game("Driving Simulation", "custom",
          {"Surround": (True, 20), "Crystalizer": (False, 65), "Bass": (False, 50),
           "Smart Volume": (False, 74), "Dialog Plus": (True, 35)},
          [4, 4, 2, -1, 2, 2, 1, 2, 4, 2]),
    _game("Fatal1ty", "gaming",
          {"Surround": (True, 10), "Crystalizer": (True, 38), "Bass": (False, 50),
           "Smart Volume": (True, 80), "Dialog Plus": (False, 50)},
          [4, 4, -2, 0, 0, 0, 2, 2, 4, 2]),
    _game("First Person Shooter", "gaming",
          {"Surround": (True, 30), "Crystalizer": (False, 65), "Bass": (False, 50),
           "Smart Volume": (True, 60), "Dialog Plus": (False, 50)},
          [6, 0, -3, -3, 0, 0, 0, 3, 3, 0]),
    _game("Real Time Strategy", "gaming",
          {"Surround": (True, 32), "Crystalizer": (True, 50), "Bass": (False, 50),
           "Smart Volume": (False, 74), "Dialog Plus": (True, 35)},
          [0, 2, -3, -3, -2, -2, -2, 2, 3, 0]),
]


def _commander(p):
    """A Sound Blaster Command 3.4.98 profile (Speaker and Headphone sets).

    The Commander profile JSON carries no EQ and no mic chain, so applying
    one leaves the card's EQ and microphone settings untouched.
    """
    return {"name": p["name"], "art": "default", "author": "Creative",
            "builtin": True, "order": p["order"],
            "fx": dict(p["fx"]), "fx_hp": dict(p["fx_hp"]),
            "sv_mode": p["sv_mode"], "speaker": dict(p["speaker"])}


# The 25 profiles the Sound Blaster Command package installs (BaseProfile is
# the factory fallback, not a menu entry).  Verified byte-identical in the
# ZxR, AE5, AE5Plus, AE7, AE9, AE9PE, Z, ZSE and Zx packages; the USB G6/X3
# packages are a different, smaller set and are not managed here.
COMMANDER_PROFILES = [_commander(p) for p in CD.PROFILES if p["name"] != "BaseProfile"]

# Settings -> Device -> Reset to factory default, as captured from Windows:
# 0x96/00=1 0.667, 07=1 0.65, 15=0, 16=80, 18=0, 19=0.1; 0x95/00=1 (AEC),
# 04=1 0.5 (NR), 08=30 (Focus), 2c=0 (SVM), 0a=0 (Morph); EQ off.
FACTORY = _p("Factory", "default", "Creative",
             {"Surround": (True, 67), "Crystalizer": (True, 65),
              "Bass": (False, 10), "Smart Volume": (False, 74),
              "Dialog Plus": (False, 50)},
             sv_mode="Normal", eq_on=False, eq=FLAT,
             mic={"nr": True, "nr_level": 50, "aec": True, "svm": False,
                  "svm_level": 74, "focus": False, "focus_width": 30,
                  "morph": 0},
             speaker={"bass_redirect": False, "bass_xover": 80,
                      "sub_boost": False})


def all_builtins():
    """The built-in profiles: the Commander set first (its values win for
    shared names), then Creative's five 2014 stock ZxR profiles on a ZxR,
    then this app's own."""
    src = list(COMMANDER_PROFILES)
    if C.is_zxr():
        src += STOCK_ZXR
    src += BUILTIN
    merged, seen = [], set()
    for p in src:
        if p["name"] in seen:
            continue
        seen.add(p["name"])
        merged.append(p)
    return merged


def all_profiles(settings):
    profiles = ([copy.deepcopy(p) for p in all_builtins()]
                + [copy.deepcopy(p) for p in settings["profiles"]])
    try:
        avatars = settings["avatars"] or {}
    except KeyError:                 # tests and older callers pass a bare dict
        avatars = {}
    for p in profiles:
        if avatars.get(p["name"]):
            p["avatar"] = avatars[p["name"]]
    return profiles


def set_avatar(settings, name, path):
    """Give a profile a custom image (any profile, built-in or user)."""
    avatars = dict(settings["avatars"] or {})
    if path:
        avatars[name] = path
    else:
        avatars.pop(name, None)
    settings["avatars"] = avatars


def find(settings, name):
    for p in all_profiles(settings):
        if p["name"] == name:
            return p
    return None


def eq_equal(a, b):
    """Band lists equal within the driver's whole-dB read-back."""
    return len(a) == len(b) and all(abs(x - y) <= 0.55 for x, y in zip(a, b))


def matches(profile, snap):
    """True when the card's current settings equal the profile."""
    if not profile:
        return False
    fx = profile.get("fx", {})
    if snap.get("output") == "headphones" and profile.get("fx_hp"):
        fx = profile["fx_hp"]
    for e in C.EFFECTS:
        want = fx.get(e)
        have = snap["fx"].get(e)
        if want and have and (bool(want[0]) != have[0] or int(want[1]) != have[1]):
            return False
    if profile.get("sv_mode") != snap.get("sv_mode"):
        return False
    if "eq_on" in profile and bool(profile["eq_on"]) != snap.get("eq_on"):
        return False
    if profile.get("eq") is not None and not eq_equal(profile["eq"], snap["eq"]):
        return False
    # the mic chain and bass management, when the profile stores them
    # (Creative's stock profiles and any profile saved by this app)
    for key, val in (profile.get("mic") or {}).items():
        have = (snap.get("mic") or {}).get(key)
        if have is not None and have != val:
            return False
    for key, val in (profile.get("speaker") or {}).items():
        have = (snap.get("speaker") or {}).get(key)
        if have is not None and have != val:
            return False
    if "xbass_crossover" in profile:
        have = snap.get("xbass_crossover")
        if have is not None and have != profile["xbass_crossover"]:
            return False
    return True


def save_user(settings, name, snap, art="custom"):
    users = [p for p in settings["profiles"] if p["name"] != name]
    p = {"name": name, "art": art, "author": "Personal", "builtin": False}
    p.update(copy.deepcopy(snap))
    users.append(p)
    settings["profiles"] = users
    return p


def match_output(settings, name, headphones):
    """Copy the current output's SBX settings to the other output, as the
    2021 Commander's profile "Match output" does. User profiles only."""
    for p in settings["profiles"]:
        if p["name"] != name:
            continue
        src = p.get("fx_hp") if headphones else p.get("fx")
        if not src:
            return False
        if headphones:
            p["fx"] = copy.deepcopy(src)
        else:
            p["fx_hp"] = copy.deepcopy(src)
        settings["profiles"] = list(settings["profiles"])
        return True
    return False


def duplicate(settings, name, new_name):
    """Copy a profile (built-in or user) into a new user profile."""
    src = find(settings, name)
    if not src:
        return None
    p = copy.deepcopy(src)
    p["name"] = new_name
    p["builtin"] = False
    p["author"] = "Personal"
    users = [x for x in settings["profiles"] if x["name"] != new_name]
    users.append(p)
    settings["profiles"] = users
    avatars = dict(settings["avatars"] or {})
    if avatars.get(name):
        avatars[new_name] = avatars[name]
        settings["avatars"] = avatars
    return p


def delete_user(settings, name):
    settings["profiles"] = [p for p in settings["profiles"] if p["name"] != name]


def rename_user(settings, old, new):
    users = settings["profiles"]
    for p in users:
        if p["name"] == old:
            p["name"] = new
    settings["profiles"] = users
