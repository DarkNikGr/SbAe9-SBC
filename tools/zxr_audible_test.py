#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Audible Direct Mode test for the ZxR (ALSA control only).

    ./tools/zxr_audible_test.py [--dry-run]

The ZxR is one PipeWire output/sink: ALSA PCM 0 plays both the processed
output (Speakers/Headphones) and Direct Stereo.  Direct Mode is the
"Direct Stereo" value of "Output Select"; leaving it returns to the remembered
Speakers/Headphones value.  The script moves that one control and plays a
short 440 Hz tone through both states.  It never switches the card profile, so
the desktop sink stays in place and the audio should follow the control with
only a brief gap.

It is a temporary test, not part of the app:

  - no root and no config files: only "Output Select" is written on the
    mixer, no PipeWire card profile is changed, and every change is restored
    even if the test fails or is interrupted;
  - it checks that both tones go to the same PipeWire sink (same node);
  - the tone is quiet (12 % full scale) and the sink volume is capped at 20 %
    while it plays;
  - requires a running desktop PipeWire session (pw-dump, pw-play, wpctl)
    and amixer.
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
PROCESSED_ITEMS = ("Speakers", "Headphones")

TONE_HZ = 440.0
TONE_SECONDS = 1.2
TONE_AMPLITUDE = 0.12        # 12 % full scale: audible, never loud
TEST_VOLUME = 0.20           # sink volume cap while the tone plays
OUTPUT_TIMEOUT = 3.0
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


def _is_optical(props):
    path = str(props.get("api.alsa.path", ""))
    text = (str(props.get("node.name", "")) + " "
            + str(props.get("node.description", ""))).lower()
    return bool(re.search(r",\s*4$", path)) or "optical" in text


def find_sink(objs, card):
    """The ZxR's main (non-optical) sink node, or None.

    With one output there should be a single sink.  If an old configuration
    still leaves a second one, prefer PCM 0 (the one that plays both outputs)
    and then a sink that is not suspended.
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

    def score(o):
        props = (o.get("info") or {}).get("props") or {}
        path = str(props.get("api.alsa.path", ""))
        m = re.search(r",\s*([0-9]+)$", path)
        pcm = m.group(1) if m else None
        state = (o.get("info") or {}).get("state")
        return (pcm not in (None, "0"), state == "suspended",
                str(props.get("node.name", "")))
    return min(sinks, key=score)


def same_sink(before, after):
    """Whether both objects are the same PipeWire node (the sink stayed put)."""
    return bool(before) and bool(after) and before.get("id") == after.get("id")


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


# --- mixer / volume ----------------------------------------------------------------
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


def wait_output(card, item, timeout=OUTPUT_TIMEOUT):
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
def take_snapshot(card, sink):
    output, items = amixer_get(card)
    volume, muted = wpctl_volume(sink["id"]) if sink else (None, False)
    return {
        "output": output,
        "items": items,
        "sink_name": (((sink or {}).get("info") or {}).get("props") or {}).get("node.name"),
        "volume": volume,
        "muted": muted,
    }


def restore(card, snapshot):
    """Put back Output Select, sink volume and mute state.  Returns a list of
    human-readable errors (empty when fully restored).  The card profile is
    never touched, so there is nothing to restore there."""
    errors = []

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
            sink = find_sink(objs, card)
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
    leave the card on the test output.  Returns the previous handlers."""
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
def print_state(label, card, sink):
    output, _ = amixer_get(card)
    print(f"{label} {OUTPUT_CONTROL}: {output or '(unknown)'}")
    print(f"{label} sink:    {sink_text(sink)}")


def run_test(args):
    for tool in ("pw-dump", "pw-play", "amixer", "wpctl"):
        if not shutil.which(tool):
            raise TestError(f"{tool} not found; is the desktop PipeWire session up?")

    card = find_card()
    print(f"ZxR: {card['id']} (card {card['index']}, {card['longname']})")

    objs = pw_dump()
    sink = find_sink(objs, card)
    if not sink:
        raise TestError("the ZxR has no main audio sink in PipeWire")

    output, items = amixer_get(card)
    if DIRECT_ITEM not in items:
        raise TestError(f"'{OUTPUT_CONTROL}' has no {DIRECT_ITEM!r} item (has: "
                        + ", ".join(items) + ")")
    remembered = output if output and output != DIRECT_ITEM else next(
        (i for i in PROCESSED_ITEMS if i in items),
        next((i for i in items if i != DIRECT_ITEM), None))
    if not remembered:
        raise TestError(f"'{OUTPUT_CONTROL}' has no remembered (Speakers/Headphones) item")

    snapshot = take_snapshot(card, sink)
    print(f"current {OUTPUT_CONTROL}: {snapshot['output']!r}")
    print(f"current sink: {sink_text(sink)}")
    print(f"Direct Mode off returns to: {remembered}")
    print("mode: ALSA Output Select only (no card-profile switch)")
    print(f"tone: {TONE_HZ:g} Hz, {TONE_SECONDS:g} s, amplitude {TONE_AMPLITUDE:.0%}; "
          f"volume capped at {TEST_VOLUME:.0%}")
    if args.dry_run:
        print("dry run: no mixer or volume change, and no tone played.")
        return 0

    tone = os.path.join(tempfile.gettempdir(), f"zxr-audible-{os.getpid()}.wav")
    try:
        make_tone(tone)
        cap_sink_volume(sink, snapshot["volume"], snapshot["muted"])

        print("\n-- Direct Mode on (Direct Stereo, same sink) --")
        if output != DIRECT_ITEM:
            amixer_set(card, DIRECT_ITEM)
            wait_output(card, DIRECT_ITEM)
        after = find_sink(pw_dump(), card)
        if not same_sink(sink, after):
            raise TestError("the sink changed after Output Select moved: "
                            f"{sink_text(sink)} -> {sink_text(after)}")
        sink = after
        cap_sink_volume(sink, snapshot["volume"], snapshot["muted"])
        print_state("now", card, sink)
        print("playing 440 Hz tone through Direct Stereo...")
        play_tone(sink, tone)

        print("\n-- Direct Mode off (remembered output, same sink) --")
        amixer_set(card, remembered)
        wait_output(card, remembered)
        after = find_sink(pw_dump(), card)
        if not same_sink(sink, after):
            raise TestError("the sink changed after Output Select moved: "
                            f"{sink_text(sink)} -> {sink_text(after)}")
        sink = after
        cap_sink_volume(sink, snapshot["volume"], snapshot["muted"])
        print_state("now", card, sink)
        print(f"playing 440 Hz tone through the remembered output ({remembered})...")
        play_tone(sink, tone)

        print("\nBoth tones finished through the same sink.")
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
            print(f"Restore by hand: '{OUTPUT_CONTROL}' {snapshot['output']!r}.",
                  file=sys.stderr)
        else:
            print(f"Restored '{OUTPUT_CONTROL}' {snapshot['output']!r} "
                  "and the sink volume.")


def _sigterm(_signum, _frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Play a tone with ZxR Direct Mode on and off on the same "
                    "sink, moving only Output Select.")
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
