# SPDX-License-Identifier: GPL-2.0-only
"""`sbae9-sbc ctl`: the AE-9's basics from the command line, no window.

The panel widget (plasmoid/) runs this. Changes follow the app's rules
(the same rate cap, quantum floor, bit-depth reopen and settings), and
the app, if it's open, sees them as changes made elsewhere.

  sbae9-sbc ctl status                 JSON: the state the widget shows
  sbae9-sbc ctl direct 0|1             Direct Mode off (DSP) / on
  sbae9-sbc ctl sbx 0|1
  sbae9-sbc ctl output speakers|headphones
  sbae9-sbc ctl scout 0|1              Scout Mode off / on (DSP mode)
  sbae9-sbc ctl rate 0|<Hz>            0 = automatic
  sbae9-sbc ctl depth <index>          an item of "PCM Bit Depth"
  sbae9-sbc ctl quantum 0|<frames>     8 to 8192; 0 = PipeWire decides
  sbae9-sbc ctl phantom 0|1            48 V; the caller asks the user first
  sbae9-sbc ctl preset <Hz> <frames>   rate and quantum at once
  sbae9-sbc ctl encoder off|ac3|dts    the optical encoder (driver 0.12.0+, ffmpeg)
  sbae9-sbc ctl optical own|mirror|fx|ac3|dts
                                       what optical out plays (fx: main output with effects)

  direct, sbx, output and scout also take "toggle" (the keyboard shortcuts
  use it).
  --notify shows the result as a desktop notification too.

Every command prints one JSON object; changes print {"ok": ..., "error": ...}.
"""

import errno
import json
import shutil
import subprocess
import sys

from sbae9kit import ae9

from . import alsa, config, pipewire
from . import card as C

ERRORS = {
    errno.EBUSY: "Phantom power can't be switched on yet (card just started); try again in a few seconds.",
    errno.EAGAIN: "The head unit hasn't reported in yet; try again in a moment.",
    errno.ENODEV: C.NOT_ANSWERING,
}


class Card:
    """The AE-9's mixer, opened once for one command."""

    def __init__(self):
        self.mixer = None
        idx = alsa.find_card(*C.card_hints())
        if idx >= 0:
            try:
                self.mixer = alsa.Mixer(idx)
            except OSError:
                self.mixer = None
        C.use_mixer(self.mixer)

    @property
    def present(self):
        return self.mixer is not None

    def _name(self, name):
        if self.mixer and not self.mixer.has(name):
            for old in C.ALIASES.get(name, ()):
                if self.mixer.has(old):
                    return old
            alias = C.control_name(name)
            if alias != name and self.mixer.has(alias):
                return alias
        return name

    def has(self, name):
        return bool(self.mixer and self.mixer.has(self._name(name)))

    def control(self, name):
        return self.mixer.controls.get(self._name(name)) if self.mixer else None

    def get(self, name, default=None):
        if not self.has(name):
            return default
        try:
            return self.mixer.get(self._name(name))
        except OSError:
            return default

    def items(self, name):
        c = self.control(name)
        return list(c.items) if c else []

    def inactive(self, name):
        c = self.control(name)
        return bool(c and c.inactive)

    def write(self, name, value):
        """0, or the error number."""
        if not self.has(name):
            return errno.ENOENT
        try:
            self.mixer.set(self._name(name), value)
            return 0
        except OSError as e:
            return e.errno or errno.EIO

    def close(self):
        if self.mixer:
            self.mixer.close()
            if C._LIVE is self.mixer:
                C.use_mixer(None)
            self.mixer = None


def rate_set(card, nodes, direct=None):
    """The rates the card plays now (as the app's Context.rate_set)."""
    if direct is None:
        direct = C.direct_on(card)
    surround = nodes.stream_layout() == "surround"
    return pipewire.playable_now(direct, surround)


def apply_rate(settings, card, nodes, direct=None):
    """Write the saved rate pick, capped to what the card plays (nothing
    for automatic, unless PipeWire still forces a rate)."""
    mode = settings["rate_mode"] or 0
    if not mode:
        cap = max(rate_set(card, nodes, direct))
        now = pipewire.current_force_rate()
        live = pipewire.card_stream()
        live_rate = live[0] if live else 0
        if not now and not live_rate:
            return
        # Leaving Direct Mode must not keep 192 kHz on the DSP (96 max);
        # otherwise Automatic clears the forced rate.
        eff = cap if (cap and max(now, live_rate) > cap and not direct) else 0
    else:
        eff = pipewire.effective_rate(mode, rate_set(card, nodes, direct))
    pipewire.set_rate_mode(eff, pipewire.allowed_now(),
                           settings["quantum"] or 0)


def _pcm_open(pcm):
    return ae9.pcm_open_at(pcm, C.card_id()) is not None


def status(card, settings):
    nodes = pipewire.Nodes()
    out = {"present": card.present, "pipewire": nodes.sink is not None,
           "card": C.card_short(), "card_name": C.model().name}
    if not card.present:
        return out
    clock = pipewire.clock_settings()

    def num(key):
        try:
            return int(clock.get(key, "0"))
        except ValueError:
            return 0
    direct = C.direct_on(card)
    live = pipewire.card_stream()
    own_streams_free = settings["encoder"] == "off"
    offered = pipewire.offered_rates()
    depths = card.items(C.BIT_DEPTH)
    out.update({
        "direct": direct,
        "has_direct": C.has_direct(card),
        "sbx": bool(card.get(C.SBX, False)),
        "sbx_enabled": not direct and not card.inactive(C.SBX),
        "output": C.shown_output(card),
        "rate_pick": settings["rate_mode"] or 0,
        "rate_forced": num("clock.force-rate"),
        "rates": offered,
        "playable": rate_set(card, nodes, direct),
        "depths": depths,
        "depth": card.get(C.BIT_DEPTH, 0) if depths else None,
        "depth_fixed": None if depths else C.fixed_bits(),
        "quantum_pick": settings["quantum"] or 0,
        "quantum_forced": num("clock.force-quantum"),
        "quantum_default": num("clock.quantum"),
        "quantum_max": num("clock.max-quantum"),
        "quanta": list(pipewire.QUANTA),
        "quantum_floor": pipewire.QUANTUM,
        "live": {"rate": live[0], "channels": live[1]} if live else None,
        # for the panel icon: playing (yellow) / recording (red). The optical
        # service's own streams (effects loop, encoder: What U Hear in, optical
        # out) run on their own, so they don't count.
        "playing": bool(live) or _pcm_open(C.playback_pcm(card))
                   or (own_streams_free and _pcm_open("pcm4p")),
        "recording": any(_pcm_open(p) for p in ("pcm0c", "pcm1c", "pcm3c"))
                     or (own_streams_free and _pcm_open("pcm2c")),
        "phantom": None,
    })
    if card.has(C.HU_PHANTOM):
        c = card.control(C.HU_PHANTOM)
        out["phantom"] = {"on": bool(card.get(C.HU_PHANTOM)), "writable": bool(c and c.writable)}
    return out


def change(card, settings, cmd, arg, extra=()):
    """Run one change; (ok, error message)."""
    if not card.present:
        return False, C.for_card("The AE-9 isn't there.")
    try:
        n = int(arg) if cmd not in ("output",) else None
    except (TypeError, ValueError):
        return False, f"{cmd}: expected a number, got {arg!r}"
    if cmd == "direct":
        if not C.has_direct(card):
            return False, C.for_card("The AE-9 has no Direct Mode Switch on this driver (DSP mode only).")
        on = bool(n)
        if not on:
            C.remember_output(settings["last_output"] or "speakers")
        err = C.set_direct(card, on)
        if not err:
            if on:
                settings["last_output"] = C.last_output_state()
            apply_rate(settings, card, pipewire.Nodes(), direct=on)
    elif cmd == "sbx":
        # two stages, as in the app: Direct Mode off (DSP) first, then SBX
        if C.direct_on(card) or card.inactive(C.SBX):
            return False, "SBX works with Direct Mode off: switch to DSP first."
        err = card.write(C.SBX, bool(n))
    elif cmd == "scout":
        if not card.has(C.SCOUT):
            return False, "This driver has no Scout Mode control."
        if C.direct_on(card):
            return False, "Scout Mode works with Direct Mode off: switch to DSP first."
        err = card.write(C.SCOUT, bool(n))
    elif cmd == "output":
        if C.single_output() and C.direct_on(card):
            if card.has(C.ZXR_DIRECT_OUTPUT) and arg in ("speakers", "headphones"):
                err = card.write(C.ZXR_DIRECT_OUTPUT,
                                 0 if arg == "headphones" else 1)
                if not err:
                    settings["last_output"] = arg
                    C.remember_output(arg)
                return (not err), ("" if not err else "output: cannot switch Direct output")
            return False, "output: Direct Mode is on; turn it off to choose speakers or headphones"
        if arg == "direct" and C.single_output():
            return False, "output: speakers or headphones (use direct for Direct Mode)"
        if arg == "direct" and not C.feature("direct_select", False):
            return False, "output: speakers or headphones"
        if arg not in ("speakers", "headphones", "direct"):
            return False, "output: speakers, headphones or direct"
        err = C.set_output(card, arg)
    elif cmd == "rate":
        rates = pipewire.offered_rates()
        if n and n not in rates:
            return False, C.for_card(f"rate: the AE-9 doesn't play {n} Hz")
        settings["rate_mode"] = n
        nodes = pipewire.Nodes()
        if not n:
            cap = max(rate_set(card, nodes))
            now = pipewire.current_force_rate()
            live = pipewire.card_stream()
            live_rate = live[0] if live else 0
            eff = cap if (cap and max(now, live_rate) > cap
                          and not C.direct_on(card)) else 0
        else:
            eff = pipewire.effective_rate(n, rate_set(card, nodes))
        pipewire.set_rate_mode(eff, pipewire.allowed_now(),
                               settings["quantum"] or 0)
        return True, ""
    elif cmd == "depth":
        items = card.items(C.BIT_DEPTH)
        if not items:
            return False, (f"depth: fixed at {C.fixed_bits()} on this card "
                           "(the driver has no PCM Bit Depth control)")
        if not 0 <= n < len(items):
            return False, "depth: this driver sets the bit depth with its pcm_bits option"
        err = card.write(C.BIT_DEPTH, n)
        if not err and not pipewire.card_held_by_other():
            pipewire.reopen_sink(pipewire.Nodes())    # taken when the card opens
    elif cmd == "preset":
        # rate and quantum at once (the widget's quick preset): "preset <Hz> <frames>"
        try:
            q = int(extra[0]) if extra else 0
        except ValueError:
            return False, "preset: <rate> <quantum>"
        if q and not pipewire.QUANTUM_MIN <= q <= pipewire.QUANTUM_MAX:
            return False, f"quantum: {pipewire.QUANTUM_MIN} to {pipewire.QUANTUM_MAX}, or 0"
        settings["quantum"] = q
        return change(card, settings, "rate", str(n))
    elif cmd == "quantum":
        if n and not pipewire.QUANTUM_MIN <= n <= pipewire.QUANTUM_MAX:
            return False, f"quantum: {pipewire.QUANTUM_MIN} to {pipewire.QUANTUM_MAX}, or 0"
        settings["quantum"] = n
        pipewire.set_quantum(pipewire.quantum_for(pipewire.current_force_rate(), n))
        return True, ""
    elif cmd == "phantom":
        if not card.has(C.HU_PHANTOM):
            return False, "This driver has no phantom power control."
        err = card.write(C.HU_PHANTOM, bool(n))
        if err in ERRORS:
            return False, ERRORS[err]
    else:
        return False, f"unknown command {cmd!r}"
    if not err and C.is_zxr() and not C.single_output() and cmd in ("direct", "output"):
        # Fallback for a ZxR model without the single_output feature: its
        # processed and Direct Stereo outputs were different PipeWire PCMs, so
        # move the card profile with Output Select (no-op without the
        # creative-zxr.conf profile set). The registered ZxR is single_output:
        # PCM 0 plays Direct Stereo too, and only the ALSA control moves.
        pipewire.switch_zxr_output(C.direct_on(card))
    return (True, "") if not err else (False, f"{cmd}: {errno.errorcode.get(err, err)}")


TOGGLES = ("direct", "sbx", "output", "scout")


def toggled_arg(card, cmd):
    """The argument that flips `cmd` from its state now."""
    if cmd == "direct":
        return "0" if C.direct_on(card) else "1"
    if cmd == "sbx":
        return "0" if card.get(C.SBX, False) else "1"
    if cmd == "scout":
        return "0" if card.get(C.SCOUT, False) else "1"
    # In Direct Mode this is the live Direct Output when the driver has one,
    # else the output remembered before Direct (shown_output), not the
    # unloaded default.
    state = C.shown_output(card)
    return "speakers" if state == "headphones" else "headphones"


def state_text(card, cmd):
    """How a toggle left things, for the notification."""
    if cmd == "direct":
        return "Direct Mode on" if C.direct_on(card) else "DSP on (Direct Mode off)"
    if cmd == "sbx":
        return "SBX on" if card.get(C.SBX, False) else "SBX off"
    if cmd == "output":
        return "Headphones" if C.shown_output(card) == "headphones" else "Speakers"
    if cmd == "scout":
        return "Scout Mode on" if card.get(C.SCOUT, False) else "Scout Mode off"
    return "Done"


def notify(text, error=False):
    """A short desktop notification (the shortcuts have no window)."""
    if not shutil.which("notify-send"):
        return
    try:
        name = C.for_card("Sound Blaster AE-9")
        subprocess.run(["notify-send", "-a", name, "-i", "audio-card",
                        "-u", "normal" if error else "low", "-t", "4000" if error else "1500",
                        "-e", "-h", "string:x-canonical-private-synchronous:sbae9-sbc",
                        name, text], timeout=3, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass


def main(argv):
    show = "--notify" in argv
    argv = [a for a in argv if a != "--notify"]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    settings = config.Settings()
    C.select(settings["card"])    # the card picked in the window (two in the machine)
    C.remember_output(settings["last_output"] or "speakers")
    card = Card()
    try:
        if argv[0] == "status":
            print(json.dumps(status(card, settings)))
            return 0
        if argv[0] in ("encoder", "encoder-run", "encoder-cleanup", "optical"):
            if not C.has_encoder():
                print(json.dumps({"ok": False,
                                  "error": C.for_card("This card has no optical encoder.")}))
                return 1
            card.close()          # the encoder opens the mixer itself
            from . import encoder
            if argv[0] == "encoder-run":
                return encoder.run()
            if argv[0] == "encoder-cleanup":
                return encoder.cleanup()
            arg = argv[1] if len(argv) > 1 else ""
            if argv[0] == "optical":
                ok, msg = encoder.set_optical(arg)
            elif arg == encoder.FX:
                ok, msg = False, "encoder: off, ac3, dts (the effects loop is ctl optical fx)"
            else:
                # Only the ZxR switches to 5.1 automatically, and never in
                # Direct Stereo (the driver refuses 6 ch there). Check ffmpeg
                # first, then pause the encoder before rebuilding the profile.
                if (arg in encoder.ENCODERS and C.is_zxr()
                        and not C.direct_on(card) and not encoder.missing(arg)):
                    n = pipewire.Nodes()
                    target = encoder.surround_profile(n)
                    if target:
                        encoder.remember_profile(n.card_profile(), target)
                        encoder.pause()
                        pipewire.set_card_profile(n, target)
                ok, msg = encoder.set_mode(arg)
                if ok and arg == "off":
                    n = pipewire.Nodes()
                    before = encoder.profile_to_restore(n)
                    encoder.forget_profile()
                    if before:
                        pipewire.set_card_profile(n, before)
            print(json.dumps({"ok": ok, "error": msg}))
            return 0 if ok else 1
        cmd, arg = argv[0], argv[1] if len(argv) > 1 else None
        if arg == "toggle" and cmd in TOGGLES and card.present:
            arg = toggled_arg(card, cmd)
        ok, msg = change(card, settings, cmd, arg, argv[2:])
        print(json.dumps({"ok": ok, "error": msg}))
        if show:
            text = state_text(card, cmd) if ok else msg
            if (ok and cmd == "direct" and not C.direct_on(card)
                    and C.dsp_full_level() and not settings["dsp_louder_seen"]):
                # a shortcut can't ask first: say it once, as it switches
                text += "\n" + C.DSP_LOUDER
                settings["dsp_louder_seen"] = True
            notify(text, error=not ok)
            return 0      # a shortcut: the notification said what happened
        return 0 if ok else 1
    finally:
        card.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
