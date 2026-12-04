#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Audible Direct Stereo / PipeWire profile-switch test for the ZxR.

    ./tools/zxr_audible_test.py [--dry-run]

The ZxR plays its processed output (Speakers/Headphones) on ALSA PCM 0 and
Direct Stereo on PCM 1.  The driver gates whichever PCM is not selected, so
moving "Output Select" alone leaves PipeWire on the wrong PCM and Direct
Stereo is silent.  The card's profile set (creative-zxr.conf) exposes the two
PCMs as separate card profiles; this script switches both and plays a short
440 Hz tone through each one.

It is a temporary test, not part of the app:

  - no root and no config files: the card profile is switched at run time
    (no save), only "Output Select" is written on the mixer, and every change
    is restored even if the test fails or is interrupted;
  - the tone is quiet (12 % full scale) and the sink volume is capped at 20 %
    while it plays;
  - requires a running desktop PipeWire session (pw-dump, pw-cli, pw-play,
    wpctl) and amixer.
"""

import argparse
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import wave

OUTPUT_CONTROL = "Output Select"
DIRECT_ITEM = "Direct Stereo"
DIRECT_PROFILE = "output:direct-stereo+input:stereo-fallback"
BASIC_DIRECT_PROFILE = "basic:" + DIRECT_PROFILE
STEREO_PROFILE = "output:stereo-fallback+input:stereo-fallback"
BASIC_STEREO_PROFILE = "basic:" + STEREO_PROFILE

TONE_HZ = 440.0
TONE_SECONDS = 1.2
TONE_AMPLITUDE = 0.12        # 12 % full scale: audible, never loud
TEST_VOLUME = 0.20           # sink volume cap while the tone plays
PROFILE_TIMEOUT = 6.0
POLL_SECONDS = 0.10


class TestError(Exception):
    """A prerequisite or a step failed; the caller restores and reports it."""


# --- small command helpers ---------------------------------------------------------
def run(args, timeout=10):
    """Run a command, returning CompletedProcess; never raises for exit != 0."""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise TestError(f"{args[0]}: command not found")
    except subprocess.TimeoutExpired:
        raise TestError(f"{' '.join(map(str, args))}: timed out")
    except OSError as e:
        raise TestError(f"{' '.join(map(str, args))}: {e}")


def run_ok(args, timeout=10):
    """Run a command and return its stdout, or raise with its message."""
    p = run(args, timeout)
    if p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip()
        raise TestError(f"{' '.join(map(str, args))} failed"
                        + (f": {detail}" if detail else f" (exit {p.returncode})"))
    return p.stdout


# --- card discovery ----------------------------------------------------------------
def parse_cards(text):
    """Parse /proc/asound/cards into [{index, id, driver, longname}, ...]."""
    cards = []
    cur = None
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+\[([^\]]*)\]:\s*(.*)", line)
        if m:
            if cur:
                cards.append(cur)
            cur = {"index": int(m.group(1)), "id": m.group(2).strip(),
                   "driver": m.group(3).strip(), "longname": ""}
        elif cur and line.strip():
            cur["longname"] = (cur["longname"] + " " + line.strip()).strip()
    if cur:
        cards.append(cur)
    return cards


def zxr_card_from(cards):
    """The ZxR entry among parsed cards, or None."""
    for card in cards:
        text = (card["id"] + " " + card["driver"] + " " + card["longname"]).lower()
        if card["id"].upper() == "ZXR" or "sound blaster zxr" in text:
            return card
    return None


def find_card():
    try:
        with open("/proc/asound/cards") as f:
            text = f.read()
    except OSError as e:
        raise TestError(f"cannot read /proc/asound/cards: {e}")
    card = zxr_card_from(parse_cards(text))
    if not card:
        raise TestError("no Sound Blaster ZxR found in /proc/asound/cards")
    return card


def is_zxr_props(props, card):
    """Whether a PipeWire node belongs to that ZxR card."""
    if not props:
        return False
    if str(props.get("node.virtual", "")).lower() in ("1", "true"):
        return False
    if str(props.get("alsa.id", "")).upper() == card["id"].upper():
        return True
    if "sound blaster zxr" in str(props.get("alsa.card_name", "")).lower():
        return True
    path = str(props.get("api.alsa.path", ""))
    if path.upper().startswith(f"HW:{card['id'].upper()},"):
        return True
    if str(props.get("alsa.card", "")) == str(card["index"]):
        return True
    return False


def find_device(objs, card):
    """The ZxR's PipeWire Audio/Device object, preferring one with the direct
    profile loaded, or None."""
    found = []
    for o in objs:
        info = o.get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") == "Audio/Device" and is_zxr_props(props, card):
            found.append(o)
    if not found:
        return None
    found.sort(key=lambda d: DIRECT_PROFILE not in profile_names(d))
    return found[0]


def profile_names(device):
    params = ((device.get("info") or {}).get("params") or {})
    return [p.get("name") for p in params.get("EnumProfile") or [] if p.get("name")]


def current_profile(device):
    params = ((device.get("info") or {}).get("params") or {})
    for p in params.get("Profile") or []:
        if p.get("name"):
            return p["name"]
    return None


def is_direct_profile(name):
    return bool(name) and (name.startswith("output:direct-stereo")
                           or name.startswith("basic:output:direct-stereo"))


def pick_direct_profile(profiles):
    """The exact Direct Stereo profile the test asks for, then the basic twin,
    then whatever direct profile this card's config offers."""
    for name in (DIRECT_PROFILE, BASIC_DIRECT_PROFILE):
        if name in profiles:
            return name
    for name in profiles:
        if is_direct_profile(name):
            return name
    return None


def pick_comparison_profile(profiles, current):
    """The processed (PCM 0) profile to compare against.  Normally the one
    already active; if the test starts in Direct Stereo, the stock stereo
    fallback instead."""
    if current and not is_direct_profile(current) and current in profiles:
        return current
    for name in (STEREO_PROFILE, BASIC_STEREO_PROFILE):
        if name in profiles:
            return name
    for name in profiles:
        if "stereo-fallback" in name and not is_direct_profile(name):
            return name
    for name in profiles:
        if name not in ("off", "pro-audio") and not is_direct_profile(name):
            return name
    return None


def _is_optical(props):
    path = str(props.get("api.alsa.path", ""))
    text = (str(props.get("node.name", "")) + " "
            + str(props.get("node.description", ""))).lower()
    return bool(re.search(r",\s*4$", path)) or "optical" in text


def find_sink(objs, card, profile=None):
    """The ZxR's main (non-optical) sink node, or None.

    When `profile` is given, prefer the PCM that profile plays (PCM 1 for
    Direct Stereo, PCM 0 otherwise), so a stale sink left over from the old
    profile during a switch is not mistaken for the new one.
    """
    sinks = []
    for o in objs:
        info = o.get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") != "Audio/Sink" or not is_zxr_props(props, card):
            continue
        if _is_optical(props):
            continue
        sinks.append(o)
    if not sinks:
        return None

    wanted = None
    if profile:
        wanted = "1" if is_direct_profile(profile) else "0"

    def score(o):
        props = (o.get("info") or {}).get("props") or {}
        path = str(props.get("api.alsa.path", ""))
        m = re.search(r",\s*([0-9]+)$", path)
        pcm = m.group(1) if m else None
        state = (o.get("info") or {}).get("state")
        return (wanted is not None and pcm != wanted,
                wanted is None and pcm not in (None, "0"),
                state == "suspended", str(props.get("node.name", "")))
    return min(sinks, key=score)


def sink_text(node):
    """'node.name (node.description)' for a sink object."""
    if not node:
        return "(no ZxR sink)"
    props = (node.get("info") or {}).get("props") or {}
    name = props.get("node.name") or "(unnamed)"
    desc = props.get("node.description")
    return f"{name} ({desc})" if desc else name


def pw_dump():
    out = run_ok(["pw-dump"], timeout=10)
    try:
        objs = json.loads(out)
    except json.JSONDecodeError as e:
        raise TestError(f"pw-dump returned invalid JSON: {e}")
    if not isinstance(objs, list):
        raise TestError("pw-dump did not return a list")
    return objs


# --- profile / mixer / volume ------------------------------------------------------
def switch_profile(device, name):
    """Change the card profile at run time (no save: nothing persists)."""
    profiles = profile_names(device)
    if name not in profiles:
        raise TestError(f"profile {name!r} is not offered; available: "
                        + ", ".join(profiles))
    index = next(p.get("index") for p in
                 (((device.get("info") or {}).get("params") or {}).get("EnumProfile") or [])
                 if p.get("name") == name)
    p = run(["pw-cli", "set-param", str(device["id"]), "Profile",
             f"{{ index: {index} }}"], timeout=8)
    if p.returncode == 0:
        return
    devname = ((device.get("info") or {}).get("props") or {}).get("device.name")
    if devname:
        q = run(["pactl", "set-card-profile", devname, name], timeout=8)
        if q.returncode == 0:
            return
    detail = (p.stderr or p.stdout or "").strip()
    raise TestError(f"could not switch card profile to {name!r}"
                    + (f": {detail}" if detail else ""))


def wait_profile(card, name, timeout=PROFILE_TIMEOUT):
    """Wait until the card profile is `name` and its sink exists."""
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        objs = pw_dump()
        device = find_device(objs, card)
        last = current_profile(device) if device else None
        sink = find_sink(objs, card, name)
        if last == name and sink:
            return device, sink
        time.sleep(POLL_SECONDS)
    raise TestError(f"card profile did not become {name!r} (still {last!r})")


def parse_amixer(text):
    """(current item, items) from `amixer sget` output."""
    m = re.search(r"^\s*Items:\s*(.+)$", text, re.M)
    items = re.findall(r"'([^']*)'", m.group(1)) if m else []
    m = re.search(r"^\s*Item0:\s*'([^']*)'", text, re.M)
    return (m.group(1) if m else None), items


def amixer_get(card, control=OUTPUT_CONTROL):
    text = run_ok(["amixer", "-c", str(card["index"]), "sget", control])
    return parse_amixer(text)


def amixer_set(card, value, control=OUTPUT_CONTROL):
    run_ok(["amixer", "-c", str(card["index"]), "sset", control, value])


def wait_output(card, item, timeout=3.0):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last, _ = amixer_get(card)
        if last == item:
            return
        time.sleep(POLL_SECONDS)
    raise TestError(f"'{OUTPUT_CONTROL}' did not become {item!r} (still {last!r})")


def wpctl_volume(identifier):
    """(volume, muted) from `wpctl get-volume`, or (None, False)."""
    p = run(["wpctl", "get-volume", str(identifier)], timeout=5)
    if p.returncode != 0:
        return None, False
    m = re.search(r"Volume:\s*([0-9.]+)", p.stdout)
    return (float(m.group(1)) if m else None), "MUTED" in p.stdout


def wpctl_set_volume(identifier, volume):
    run_ok(["wpctl", "set-volume", str(identifier), f"{max(0.0, volume):.3f}"])


def wpctl_set_mute(identifier, muted):
    run_ok(["wpctl", "set-mute", str(identifier), "1" if muted else "0"])


def quiet_volume(volume, muted):
    """The volume to use for the test: never louder than the user had it,
    unless it was muted/zero, in which case use the 20 % cap."""
    if muted or volume is None or volume <= 0.001:
        return TEST_VOLUME
    return min(volume, TEST_VOLUME)


def cap_sink_volume(sink, volume, muted):
    if not sink:
        return None
    target = quiet_volume(volume, muted)
    wpctl_set_volume(sink["id"], target)
    if muted:
        wpctl_set_mute(sink["id"], False)
    return target


# --- tone --------------------------------------------------------------------------
def make_tone(path):
    """Write a short, quiet 440 Hz stereo WAV with click-free fades."""
    rate = 48000
    n = int(rate * TONE_SECONDS)
    fade = max(1, int(rate * 0.03))
    frames = bytearray()
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        sample = TONE_AMPLITUDE * env * math.sin(2 * math.pi * TONE_HZ * i / rate)
        value = int(max(-1.0, min(1.0, sample)) * 32767)
        frames += struct.pack("<hh", value, value)   # same tone in both ears
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


def play_tone(sink, path):
    name = (((sink or {}).get("info") or {}).get("props") or {}).get("node.name")
    if not name:
        raise TestError("no ZxR sink to play to")
    p = run(["pw-play", "--target", name, path], timeout=15)
    if p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip()
        raise TestError(f"pw-play failed on {name!r}"
                        + (f": {detail}" if detail else ""))


# --- snapshot / restore ------------------------------------------------------------
def take_snapshot(card, device, sink):
    output, items = amixer_get(card)
    volume, muted = wpctl_volume(sink["id"]) if sink else (None, False)
    return {
        "profile": current_profile(device),
        "output": output,
        "items": items,
        "sink_name": (((sink or {}).get("info") or {}).get("props") or {}).get("node.name"),
        "volume": volume,
        "muted": muted,
    }


def restore(card, snapshot):
    """Put back profile, Output Select, sink volume and mute state.  Returns a
    list of human-readable errors (empty when fully restored)."""
    errors = []
    try:
        objs = pw_dump()
        device = find_device(objs, card)
        if device and snapshot["profile"] and current_profile(device) != snapshot["profile"]:
            switch_profile(device, snapshot["profile"])
            wait_profile(card, snapshot["profile"])
    except TestError as e:
        errors.append(f"profile: {e}")

    try:
        current, items = amixer_get(card)
        if snapshot["output"] in items and current != snapshot["output"]:
            amixer_set(card, snapshot["output"])
            wait_output(card, snapshot["output"])
    except TestError as e:
        errors.append(f"{OUTPUT_CONTROL}: {e}")

    try:
        if snapshot["volume"] is not None:
            objs = pw_dump()
            device = find_device(objs, card)
            profile = current_profile(device) if device else snapshot["profile"]
            sink = find_sink(objs, card, profile)
            if sink and snapshot["sink_name"]:
                for o in objs:
                    props = ((o.get("info") or {}).get("props") or {})
                    if props.get("node.name") == snapshot["sink_name"]:
                        sink = o
                        break
            if sink:
                wpctl_set_volume(sink["id"], snapshot["volume"])
                wpctl_set_mute(sink["id"], snapshot["muted"])
    except TestError as e:
        errors.append(f"volume: {e}")

    return errors


def block_interrupts():
    """Ignore Ctrl-C / SIGTERM while restoring, so a second interrupt cannot
    leave the card on the test profile.  Returns the previous handlers."""
    old = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            old.append((sig, signal.getsignal(sig)))
            signal.signal(sig, signal.SIG_IGN)
        except (ValueError, OSError):
            old.append((sig, None))
    return old


def unblock_interrupts(old):
    for sig, handler in old:
        if handler is not None:
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass


# --- main --------------------------------------------------------------------------
def print_state(label, device, sink):
    print(f"{label} profile: {current_profile(device) or '(unknown)'}")
    print(f"{label} sink:    {sink_text(sink)}")


def run_test(args):
    for tool in ("pw-dump", "pw-cli", "pw-play", "amixer", "wpctl"):
        if not shutil.which(tool):
            raise TestError(f"{tool} not found; is the desktop PipeWire session up?")

    card = find_card()
    print(f"ZxR: {card['id']} (card {card['index']}, {card['longname']})")

    objs = pw_dump()
    device = find_device(objs, card)
    if not device:
        raise TestError("the ZxR is not in PipeWire; is its card profile loaded?")
    profiles = profile_names(device)
    active = current_profile(device)
    sink = find_sink(objs, card, active)
    if not sink:
        raise TestError("the ZxR has no main audio sink in PipeWire")

    output, items = amixer_get(card)
    if DIRECT_ITEM not in items:
        raise TestError(f"'{OUTPUT_CONTROL}' has no {DIRECT_ITEM!r} item (has: "
                        + ", ".join(items) + ")")
    direct = pick_direct_profile(profiles)
    if not direct:
        raise TestError("the card's profile set has no Direct Stereo profile (is "
                        "creative-zxr.conf loaded?)")
    comparison = pick_comparison_profile(profiles, active)
    if not comparison:
        raise TestError("the card has no processed (stereo-fallback) profile to compare")
    comparison_output = output if output and output != DIRECT_ITEM else next(
        (i for i in ("Speakers", "Headphones") if i in items),
        next((i for i in items if i != DIRECT_ITEM), None))

    snapshot = take_snapshot(card, device, sink)
    print(f"current profile: {snapshot['profile'] or '(unknown)'}")
    print(f"current {OUTPUT_CONTROL}: {snapshot['output']!r}")
    print(f"current sink: {sink_text(sink)}")
    print(f"comparison profile: {comparison}")
    print(f"Direct Stereo profile: {direct}")
    print(f"tone: {TONE_HZ:g} Hz, {TONE_SECONDS:g} s, amplitude {TONE_AMPLITUDE:.0%}; "
          f"volume capped at {TEST_VOLUME:.0%}")
    if args.dry_run:
        print("dry run: no profile, mixer or volume change, and no tone played.")
        return 0

    tone = os.path.join(tempfile.gettempdir(), f"zxr-audible-{os.getpid()}.wav")
    try:
        make_tone(tone)
        cap_sink_volume(sink, snapshot["volume"], snapshot["muted"])

        print("\n-- Direct Stereo (PCM 1) --")
        if active != direct:
            switch_profile(device, direct)
            device, sink = wait_profile(card, direct)
        if output != DIRECT_ITEM:
            amixer_set(card, DIRECT_ITEM)
            wait_output(card, DIRECT_ITEM)
        cap_sink_volume(sink, snapshot["volume"], snapshot["muted"])
        print_state("now", device, sink)
        print("playing 440 Hz tone through Direct Stereo...")
        play_tone(sink, tone)

        print("\n-- processed output (PCM 0) --")
        if comparison != current_profile(device):
            switch_profile(device, comparison)
            device, sink = wait_profile(card, comparison)
        if comparison_output:
            amixer_set(card, comparison_output)
            wait_output(card, comparison_output)
        cap_sink_volume(sink, snapshot["volume"], snapshot["muted"])
        print_state("now", device, sink)
        print("playing 440 Hz tone through the processed output...")
        play_tone(sink, tone)

        print("\nBoth tones finished.")
        return 0
    finally:
        old = block_interrupts()
        try:
            errors = restore(card, snapshot)
        finally:
            unblock_interrupts(old)
        try:
            os.unlink(tone)
        except OSError:
            pass
        if errors:
            print("WARNING: could not restore everything:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            print(f"Restore by hand: profile {snapshot['profile']!r}, "
                  f"'{OUTPUT_CONTROL}' {snapshot['output']!r}.", file=sys.stderr)
        else:
            print(f"Restored profile {snapshot['profile']!r}, "
                  f"'{OUTPUT_CONTROL}' {snapshot['output']!r}, and the sink volume.")


def _sigterm(_signum, _frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Play a tone through the ZxR's Direct Stereo and processed "
                    "outputs, switching the card profile and Output Select.")
    parser.add_argument("--dry-run", action="store_true",
                        help="check detection and print the plan; change nothing")
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, _sigterm)
    try:
        return run_test(args)
    except KeyboardInterrupt:
        print("\ninterrupted; restoring...", file=sys.stderr)
        return 130
    except TestError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
