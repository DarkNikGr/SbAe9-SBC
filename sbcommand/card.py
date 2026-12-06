# SPDX-License-Identifier: GPL-2.0-only
"""The AE-9 as a Qt object: named hardware features on top of the ALSA controls.

Every change made anywhere (this app, alsamixer, the head-unit knob, the
desktop volume slider) arrives as an ALSA event and is re-emitted as
`changed(name)`, so the UI never has to poll the card.
"""

import errno
import math
import os
import re
import shlex
import shutil
import subprocess
import time

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal

from sbae9kit import ae9
from . import alsa
from . import zxr as _zxr

_zxr.register()          # the ZxR is a run-time model (sbae9kit/ is vendored)

# Control names (from the snd-hda-codec-creative driver)
OUTPUT = "Head Unit Output"            # Speakers / Headphones
MASTER = "Master Playback Volume"      # 0..254, 0.5 dB steps, -127..0 dB
MASTER_SW = "Master Playback Switch"
MIC = "Capture Volume"                 # 0..99, -90 + v dB, 0 = mute
MIC_GAIN = "Mic Gain Capture Volume"   # 0/1/2 = 0/+10/+20 dB, head unit XLR/TRS + 3.5 mm mic jack
DAC_FILTER = "DAC Filter"              # 7 ES9038Q2M filters, Creative's names (driver 0.11.0; older: Default/Fast/Slow)
DIRECT = "Direct Mode Switch"
SBX = "SBX Switch"
HU_AUTO = "Head Unit Auto Switch"              # newer drivers: the 3.5 mm headphone plug switches outputs
HU_PHONES = "Head Unit 3.5mm Phones Plugged"   # read-only: head unit's 3.5 mm headphone jack
HU_MIC = "Head Unit 3.5mm Mic Plugged"         # read-only: head unit's 3.5 mm mic jack
HU_PHANTOM = "Head Unit Phantom Power"         # 48 V on the XLR/TRS jack; writable on newer drivers
# The AE-7 (driver kit 11, PROVISIONAL until 0.13.0): its own controls
HP_GAIN = "Headphone Gain"                       # Low / Normal / High (Windows' "Headphone Load")
CARD_PHONES = "Card Headphone Headset-out Plugged"   # read-only: the card's headphone jack
CARD_MIC = "Card Line-in Mic-in Plugged"             # read-only: the card's line-in / mic-in jack
HP_JACK = "Headphone Jack"                           # read-only: the ZxR's ACM pin sense (wave 4)
INPUT_SELECT = "Multipurpose Input Select"    # the AE-7 (driver 0.14): Microphone / Line-In;
                                              # EBUSY while recording
# Older names of renamed controls: released drivers' (kept for good) and some
# test builds' (until every build in use has the new ones).
ALIASES = {
    MIC_GAIN: ("XLR Gain Capture Volume",),     # its name in drivers up to 0.9.2
    HU_PHONES: ("Head Unit Phones Plugged",),
    HU_MIC: ("Head Unit Line In Plugged",),
}
OPTICAL_OUT = "Optical Out Playback Switch"   # newer drivers: optical plays what the main output plays
# Driver 0.12.0: optical out is also its own playback device (hw:AE9,4). Its
# channel status; AES0 bit 1 = non-audio (AC-3 / DTS passthrough), set by
# ae9-optical-passthrough while it plays a file. Left on, PCM is noise.
OPTICAL_IEC958 = "IEC958 Playback Default"
# Driver 0.12.1: mirror the main output to optical while nothing plays to
# hw:AE9,4 (default off: optical plays only its own stream). Older drivers
# always mirror.
OPTICAL_MIRROR = "Optical Out Mirror Switch"
IEC958_NONAUDIO = 0x02
OPTICAL_OUT_PCM = 4
# The ZxR's second optical playback PCM: the driver marks this stream non-audio
# by itself, so passthrough/encoding never touches PCM 4's IEC958 control.
OPTICAL_PASSTHROUGH_PCM = 5
BIT_DEPTH = "PCM Bit Depth"
CAP_BIT_DEPTH = "Capture Bit Depth"       # 24-bit / 32-bit recording (newer drivers), next open             # 24-bit / 32-bit (newer drivers), next stream open
SPEAKER_CFG = "Speaker Config"         # 2.0 / 2.1
SV_MODE = "FX Smart Volume Mode"       # Normal / Loud / Night
EQ_ON = "EQ Switch"
EQ_PRESET = "EQ Preset"
SCOUT = "Scout Mode Switch"

EFFECTS = ["Surround", "Crystalizer", "Bass", "Smart Volume", "Dialog Plus"]
EFFECT_LABELS = {"Surround": "Surround", "Crystalizer": "Crystalizer", "Bass": "Bass",
                 "Smart Volume": "Smart Vol", "Dialog Plus": "Dialog +"}
EQ_BANDS = ["31Hz", "62Hz", "125Hz", "250Hz", "500Hz", "1kHz", "2kHz", "4kHz", "8kHz", "16kHz"]
EQ_BAND_LABELS = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]
EQ_PREGAIN = "EQ Pre-gain Volume"

# Speaker setup (newer drivers): bass redirect and per-speaker calibration,
# done by the DSP, so inactive in Direct Mode. Raw values are the units.
BASS_REDIRECT = "Bass Redirect Switch"
BASS_XOVER = "Bass Redirect Crossover"            # Hz, 50..200 in 10s
FX_BASS_XOVER = "FX Bass Crossover (10 Hz)"       # X-Bass crossover, 1..100 = 10..1000 Hz
BASS_SUB_BOOST = "Bass Redirect Sub Boost Switch"  # on/off (driver 0.10.1+)
# Driver 0.10.0 had the boost as a -12..+12 dB int by mistake (Creative's
# BassManagement_SubwooferBoost is a bool): 0 = off, SUB_BOOST_OLD_ON = on.
BASS_SUB_GAIN_OLD = "Bass Redirect Sub Gain Volume"
# The ZxR's speaker EQ is the driver's enable/bypass bit only: Creative's
# Windows "Fine-tuned for" curves are not in the extracted data, so the app
# must not present this as a preset picker.
SPEAKER_EQ = "Speaker EQ Switch"
SUB_BOOST_OLD_ON = 6
# The ZxR's full-range pairs: on keeps a pair's own bass, off redirects it to
# the sub (only layouts with an LFE channel use them).
FULL_RANGE_FRONT = "Full-Range Front Speakers"
FULL_RANGE_REAR = "Full-Range Rear Speakers"
SPEAKER_CHANNELS = ["Front L", "Front R", "Center", "Sub", "Rear L", "Rear R"]
SPEAKER_TYPES = {"Tower": 80, "Desktop": 120, "Bookshelf": 80}  # Windows sets the crossover from these
CM_DELAY_MS = 0.0293867                           # the driver's delay per cm (sound at 340.29 m/s)


HP_PROFILE = "Headphone Profile"   # Off + SB Command's headphone models (newer drivers)
HP_VIRT = "Headphone Virtualization Switch"     # Virtual 7.1 on headphones (0.12.2)
LINE_VIRT = "Line Out Virtualization Switch"    # the headphone mix on the RCA out (0.12.2)
MIC_MONITOR = "Mic Monitor Playback Switch"     # the mic mixed in the DSP, no delay (0.12.2)
MIC_MONITOR_VOL = "Mic Monitor Playback Volume"  # 0..100 (the ZxR's wave-4 control)
# read-only (0.12.3): the monitor was on since the DSP loaded. After that, a Voice
# Clarity recording made with the monitor off comes out broken until a power cycle.
MIC_MONITOR_USED = "Mic Monitor Used Since Power-up"
# read-only, driver 0.12.9+: off (with a change event) the moment the card
# stops answering or drops off the bus. Missing on older drivers: answering.
CARD_ANSWERING = "Card Answering"
# Voice Clarity (Recording, 0.12.2): the master and its effects
VC = "Voice Clarity Capture Switch"
VC_AEC = "Acoustic Echo Cancellation Capture Switch"
VC_NR = "Noise Reduction Capture Switch"
VC_NR_VOL = "Noise Reduction Capture Volume"       # 0..100
VC_SVM = "Mic Smart Volume Capture Switch"
VC_SVM_VOL = "Mic Smart Volume Capture Volume"     # 0..100
VC_FOCUS = "Voice Focus Capture Switch"
VC_FOCUS_VOL = "Voice Focus Capture Volume"        # wedge angle, 20..180 degrees
VC_MICEQ = "Mic EQ Capture Enum"
VC_MORPH = "Voice Morphing Capture Enum"

# Wave 6 (ZxR): the driver's 8-band microphone EQ and per-speaker polarity
# invert. The driver exposes them only when its DSP knows the commands, so
# the pages show them only then (card.has / mic_eq_bands / has_polarity).
# Mic EQ: 0x95/13 enable, 0x95/14..1b band gains, 0x95/1c..23 frequencies,
# 0x95/24..2b widths. The names are the ones finding 13 proposes; the mixer
# scan below also accepts a driver that numbers the bands from 1 or spells
# "Centre".
MIC_EQ_SW = "Mic EQ Capture Switch"
MIC_EQ_BAND_COUNT = 8
_MIC_EQ_BAND_RE = re.compile(r"^Mic EQ Band\s+(\d+)\s+(.+)$")


def mic_eq_band(band, kind="gain"):
    """The driver's name for a Mic EQ band control (the finding's 0-based
    numbering). `kind`: "gain", "freq" or "width"."""
    if kind == "gain":
        return f"Mic EQ Band {band} Capture Volume"
    if kind == "freq":
        return f"Mic EQ Band {band} Center Frequency"
    return f"Mic EQ Band {band} Width"


def mic_eq_bands(card):
    """The Mic EQ bands the driver exposes: [(number, gain, freq, width)].

    Detected from the mixer's names, so a driver that numbers the bands from
    1 or spells "Centre" works too. A band without a gain is skipped: an EQ
    band needs its level. `freq` / `width` are None when the driver has no
    such control."""
    found = {}
    for c in card.all_controls():
        m = _MIC_EQ_BAND_RE.match(c.name)
        if not m:
            continue
        what = m.group(2).strip().lower()
        if "capture volume" in what or what == "volume":
            kind = "gain"
        elif "frequency" in what or what in ("freq", "centre frequency"):
            kind = "freq"
        elif what == "width":
            kind = "width"
        else:
            continue
        found.setdefault(int(m.group(1)), {})[kind] = c.name
    return [(n, d.get("gain"), d.get("freq"), d.get("width"))
            for n, d in sorted(found.items()) if d.get("gain")]


def has_mic_eq(card):
    """The driver has the wave-6 Mic EQ (a switch or at least one band)."""
    return bool(card.has(MIC_EQ_SW) or mic_eq_bands(card))


def speaker_polarity(ch):
    """The driver's per-speaker polarity invert switch (wave 6):
    "Speaker Polarity Invert Front L Switch", ... ."""
    return f"Speaker Polarity Invert {ch} Switch"


def has_polarity(card):
    """The driver has per-speaker polarity invert (some of the six)."""
    return any(card.has(speaker_polarity(ch)) for ch in SPEAKER_CHANNELS)

# The Sound Blaster ZxR (see sbcommand/zxr.py): its names for the controls the
# app shares with the AE-9/AE-7, and the two controls behind Voice Morphing.
ZXR_OUTPUT = "Output Select"                       # Headphones / Speakers / Direct Stereo
ZXR_DIRECT_OUTPUT = "Direct Output"                # Headphones / Speakers while Direct is on
ZXR_HP_GAIN = "ACM 600 Ohm Gain"                   # boolean, not an enum
ZXR_VC = "Enable InFX Capture Switch"              # Voice Clarity master
ZXR_VC_MORPH_SW = "Voice Morphing Capture Switch"
ZXR_VC_MORPH = "Voice Morphing Preset Capture Enum"

CONTROL_ALIASES = {
    "zxr": {
        OUTPUT: ZXR_OUTPUT,
        MASTER: "Master",
        HP_GAIN: ZXR_HP_GAIN,
        VC: ZXR_VC,
        VC_MORPH: ZXR_VC_MORPH,
        SCOUT: "Scout Mode",          # the ZxR's switch has no "Switch" suffix
    },
}


def control_name(name):
    """The control's name on the managed card (`name` on the AE-9/AE-7)."""
    return CONTROL_ALIASES.get(model().key, {}).get(name, name)


def vc_needs_listen(card, change=None):
    """Voice Clarity is in use on a driver before 0.12.7, where switching the
    card's mic monitor off breaks Voice Clarity recordings until a power-off:
    the Monitor uses the software Listen then. 0.12.7 fixed it in the driver."""
    return vc_in_use(card, change) and not driver_at_least(0, 12, 7)


def vc_in_use(card, change=None):
    """Voice Clarity is in use: the master, an effect, Mic EQ or a voice is on.
    `change` ({name: value}) asks what it would be after that write."""
    if not card.has(VC):
        return False
    change = change or {}
    return any(bool(change.get(n, card.get(n, 0)))
               for n in (VC, VC_AEC, VC_NR, VC_SVM, VC_FOCUS, VC_MICEQ, VC_MORPH,
                         MIC_EQ_SW))
# where ae9-get-firmware puts Creative's headphone curves (it checks the same);
# firmware/updates/ first, as the kernel does (Arch installs there: AE-5/AE-7 clash)
HP_DIRS = ("/etc/firmware", "/lib/firmware/updates", "/usr/lib/firmware/updates",
           "/lib/firmware", "/usr/lib/firmware")


# Headphone Profile items -> the file each loads (driver's hp_profiles[]):
# Creative's models by name; the last four are custom slots, named by the
# driver's hp_custom parameter (0.12.2), "Custom N" (custom<N>.bin) when empty.
HP_KEYS = {
    "AKG M220": "AKGM220", "Apple Earphone": "IP3EP", "Apple Earpod": "IP5EP",
    "audio-technica ATH-M50": "ATHM50", "CORSAIR HS50": "HS50",
    "Creative Aurvana Air": "CTAVNA", "Creative Aurvana Gold": "CTAVNG",
    "Creative Aurvana Live!": "CTAVNL", "Creative Aurvana Live!2": "CTAVNL2",
    "Creative EP-3NC": "CTEP3NC", "Creative Fatal1ty Gaming Headset": "CTFATGHS",
    "Creative Flex": "CTFlex", "Creative Outlier": "OUTLIER",
    "Creative Outlier Black": "OUTLIERB", "Creative SB Inferno Headset": "CTSBINF",
    "Creative SXFI AIR": "SXFIAIR", "Creative SXFI AIR C": "SXFIAIRC",
    "E-MU Teak": "EMUTEAK", "E-MU Walnut": "WALNUT", "HYPERX HX-HSCF": "HXHSCF",
    "Mr Speakers ETHER C": "ETHERC", "Philips Fidelio X2HR": "PFX2HR",
    "Samsung Galaxy Headset": "GS3EP", "SENNHEISER HD 201": "HD201",
    "SENNHEISER HD 280 Pro": "HD280Pro", "SENNHEISER HD 457": "HD457",
    "SONY MDR-1R": "MDR1R", "Sound Blaster Blaze": "SBBLAZE",
    "Sound BlasterX H3": "H3", "Sound BlasterX H5 TE": "H5",
    "Sound BlasterX H7 TE": "H7", "Sound BlasterX P5": "P5",
}
HP_CUSTOM_SLOTS = 4
HP_CUSTOM_PARAM = "hp_custom"


def hp_custom_slots():
    """[(key, name) or None] * 4: the driver's custom headphone slots (0.12.2)."""
    raw = module_param(HP_CUSTOM_PARAM) or ""
    slots = [None] * HP_CUSTOM_SLOTS
    for n, ent in enumerate(raw.split(";")[:HP_CUSTOM_SLOTS]):
        if "=" in ent:
            k, v = ent.split("=", 1)
            if k.strip():
                slots[n] = (k.strip(), v.strip())
    return slots


def hp_file(key):
    """Where the driver would find hp/<key>.bin, or None."""
    for d in HP_DIRS:
        f = os.path.join(d, "creative-ae9", "hp", f"{key}.bin")
        if os.path.exists(f):
            return f
    return None


def hp_item_files(items):
    """For each Headphone Profile item: (key, installed). Off is (None, True);
    an item SBC doesn't know is (None, True) too (shown as is)."""
    out = []
    # Off + Creative's models + the custom slots (driver 0.12.2)
    custom0 = 1 + len(HP_KEYS) if len(items) == 1 + len(HP_KEYS) + HP_CUSTOM_SLOTS else None
    slots = hp_custom_slots() if custom0 is not None else []
    for i, name in enumerate(items):
        if custom0 is not None and i >= custom0:
            n = i - custom0
            key = slots[n][0] if slots[n] else f"custom{n + 1}"
        else:
            key = HP_KEYS.get(name)
        out.append((key, True if key is None else hp_file(key) is not None))
    return out


# a DSP-mode stream bind (the format code follows the stream's rate, bits and channels)
DSP_PATH_LOG = (r"switching the running stream to DSP mode"
                r"|router chip stream format (0x[0-9a-f]{2} ok|now 0x)")
# what undoes it: a DSP (re)load (driver reload, wake) or Direct Mode on
DSP_PATH_RESET_LOG = r"DSP firmware downloaded and running|Direct Mode on"


def dsp_path_ready():
    """True if the DSP's output path is set up: a playback stream ran in DSP
    mode since the DSP last loaded and since Direct Mode was last switched
    on. The driver's mic monitor is silent until then. From the kernel log;
    None when it can't be read."""
    try:
        r = subprocess.run(["journalctl", "-k", "-b", "-q", "--no-pager", "-o", "cat",
                            "-g", f"{DSP_PATH_LOG}|{DSP_PATH_RESET_LOG}"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode not in (0, 1):
        return None
    return dsp_path_from_log(r.stdout)


def dsp_path_from_log(text):
    """The latest of those kernel log lines says whether the path is up."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return bool(lines) and re.search(DSP_PATH_LOG, lines[-1]) is not None


def headphone_curves():
    """How many headphone curves are installed (0: the profiles stay off)."""
    for d in HP_DIRS:
        try:
            n = sum(1 for f in os.listdir(os.path.join(d, "creative-ae9", "hp")) if f.endswith(".bin"))
        except OSError:
            continue
        if n:
            return n
    return 0


def speaker_level(ch):
    return f"Speaker Level {ch} Volume"           # dB, -12..+12


def speaker_distance(ch):
    return f"Speaker Distance {ch}"               # cm, 0..500: delays that speaker


def fx_switch(effect):
    return f"FX {effect} Switch"


def fx_level(effect):
    return f"FX {effect} Volume"


def eq_band(band):
    return f"EQ {band} Volume"


EQ_CONTROLS = [EQ_PREGAIN] + [eq_band(b) for b in EQ_BANDS]

MODULE_PARAMS = ae9.MODULE_PARAMS


# --- volume curves ------------------------------------------------------------
# The desktop (PipeWire) maps its slider cubically: amplitude = pct^3. Using the
# same curve keeps our slider at the same spot as the KDE/GNOME one.
MASTER_MAX = 254   # the AE-9's Master: 0..254 = -127..0 dB (the AE-7's: 0..180, -90..0 dB)


def master_step():
    """Master's dB per raw step: 0.5 on the AE-9/AE-7, 1.0 on the ZxR."""
    return float(feature("master_step", 0.5))


def master_raw_to_pct(raw, top=MASTER_MAX, step=None):
    if raw <= 0:
        return 0.0
    db = (raw - top) * (master_step() if step is None else step)
    return min(1.0, 10 ** (db / 60.0))


def master_pct_to_raw(pct, top=MASTER_MAX, step=None):
    if pct <= 0.0005:
        return 0
    st = master_step() if step is None else step
    db = 60.0 * math.log10(pct)
    return max(0, min(top, int(round(top + db / st))))


def master_raw_to_db(raw, top=MASTER_MAX, step=None):
    """Master's dB steps, 0 dB at the control's own maximum."""
    return (raw - top) * (master_step() if step is None else step)


def mic_raw_to_db(raw):
    return raw - 90  # 99 -> +9 dB


NOT_ANSWERING = ("The sound card stopped answering, so changes don't reach it. Reload the driver "
                 "(Sound Blaster Command shows the steps) or power the PC off and on.")
# Reloading the driver: everything that holds the card's ALSA devices has to
# let go first, or modprobe -r says the module is in use. The app lets go by
# itself while the card isn't answering.
_UNITS = "pipewire.socket pipewire-pulse.socket pipewire pipewire-pulse wireplumber"
_OURS = "sbae9-sbc-encoder.service ae9-headroom.service"
RELOAD_TOOL = "ae9-reload"     # driver 0.12.9+: the whole sequence below in one command


def reload_tool():
    """The driver's ae9-reload, if it's installed (driver 0.12.9+)."""
    return shutil.which(RELOAD_TOOL)


# ae9-reload (driver 0.12.13+) writes its PID while it reloads (the rules
# live in the kit: sbae9kit.ae9.reload_notice_*); every app holding the card
# lets go, so a healthy card can be reloaded too. The timings are this app's.
RELOAD_NOTICE_MAX_S = ae9.RELOAD_NOTICE_MAX_S
RELOAD_NOTICE_POLL_MS = 250   # ae9-reload waits 5 s for the card to be let go
RELOAD_BACK_WAIT_S = 30       # after the notice: how long to watch for the card to come back
RELOAD_SETTLE_MS = 1000       # the card is back: settle, then reopen


def reload_notice_path():
    return ae9.reload_notice_path()


def reload_notice_active():
    """ae9-reload is reloading the driver (see sbae9kit.ae9.reload_notice_active)."""
    return ae9.reload_notice_active(reload_notice_path())


RELOAD_STEPS = (
    f"systemctl --user stop {_OURS} {_UNITS}\n"
    "sudo systemctl stop alsa-state\n"
    "sudo modprobe -r snd-hda-codec-creative && sudo modprobe snd-hda-codec-creative\n"
    "sleep 25    # the DSP firmware loads\n"
    "sudo systemctl start alsa-state\n"
    f"systemctl --user start {_UNITS} {_OURS}")


class AE9(QObject):
    changed = Signal(str)         # control name whose value changed
    info_changed = Signal(str)    # control name whose active state changed
    connection_changed = Signal(bool)
    answering_changed = Signal(bool)
    reloading_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mixer = None
        self.card_index = -1
        self.longname = ""
        self.answering = True     # False: writes fail with ENODEV (driver 0.12.8: codecs
                                  # stopped answering, or the card dropped off the bus)
        self._reload_seen = False  # while not answering: the driver went away since
        self._notifier = None
        self._retry = QTimer(self, interval=3000)
        self._retry.timeout.connect(self._try_open)
        # ae9-reload's notice (driver 0.12.13+): let go of the card while it reloads
        self.reloading = False
        self._back_by = None      # after the notice: watch for the card until then
        self._notice = QTimer(self, interval=RELOAD_NOTICE_POLL_MS)
        self._notice.timeout.connect(self._check_notice)
        self._notice.start()
        if reload_notice_active():
            self._start_reloading()
        else:
            self._try_open()

    # --- connection ---------------------------------------------------------
    @property
    def present(self):
        return self.mixer is not None

    def _check_notice(self):
        active = reload_notice_active()
        if active and not self.reloading:
            self._start_reloading()
        elif not active and self.reloading:
            self._set_reloading(False)
            self._reload_seen = True      # the driver went away and is coming back
            self._back_by = time.monotonic() + RELOAD_BACK_WAIT_S
        if self._back_by is not None and not self.reloading:
            if driver_loaded() and card_listed():
                self._back_by = None
                QTimer.singleShot(RELOAD_SETTLE_MS, self._try_open)
            elif time.monotonic() > self._back_by:
                self._back_by = None      # not back: the usual retry looks from now on
                self._retry.start()

    def _start_reloading(self):
        """ae9-reload is reloading: close everything, touch nothing until it's done."""
        self._back_by = None
        self._retry.stop()
        had = self.mixer is not None
        self._close()
        self._set_reloading(True)
        if had:
            self.connection_changed.emit(False)

    def _set_reloading(self, on):
        if on != self.reloading:
            self.reloading = on
            self.reloading_changed.emit(on)

    def _try_open(self):
        if self.reloading or self.mixer is not None:
            return
        if not self.answering:
            # Not answering: the card's devices stay closed (an open one keeps
            # modprobe -r from unloading the driver), and only /sys and /proc
            # are looked at until the driver has gone away and come back.
            here = driver_loaded() and card_listed()
            if not self._reload_seen:
                self._reload_seen = not here
                return
            if not here:
                return
        redetect()          # the card (or which one) may have changed since
        idx = alsa.find_card(*card_hints())
        if idx < 0:
            self._retry.start()
            return
        try:
            self.mixer = alsa.Mixer(idx)
        except OSError:
            self._retry.start()
            return
        use_mixer(self.mixer)
        if not self._card_answering():
            # already stopped (e.g. "Try again" too early): let go at once
            self._close()
            self._reload_seen = False
            self._set_answering(False)
            return
        self._retry.stop()
        self._set_answering(True)
        self.card_index = idx
        self.longname = alsa.card_longname(idx)
        fd = self.mixer.subscribe()
        self._notifier = QSocketNotifier(fd, QSocketNotifier.Read, self)
        self._notifier.activated.connect(self._on_events)
        self.connection_changed.emit(True)

    def _close(self):
        if self._notifier:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        if self.mixer:
            self.mixer.close()
            if _LIVE is self.mixer:
                use_mixer(None)
        self.mixer = None

    def _lost(self):
        self._close()
        self.connection_changed.emit(False)
        if not self.reloading:
            self._retry.start()

    def _card_answering(self):
        """The driver's "Card Answering" (0.12.9+); True without it."""
        if not (self.mixer and self.mixer.has(CARD_ANSWERING)):
            return True
        try:
            return bool(self.mixer.get(CARD_ANSWERING))
        except OSError:
            return True       # a failed read: the ENODEV write path still catches it

    def _stopped_answering(self):
        """ENODEV: let go of the card so the driver can be reloaded."""
        self._reload_seen = False
        self._set_answering(False)
        self._lost()

    def switch_to(self, card_id):
        """Manage another card (two cards in the machine): let go of this one
        and open that one. Returns False while the driver reloads."""
        if self.reloading:
            return False
        select(card_id)
        had = self.mixer is not None
        self._close()
        self._retry.stop()
        self.card_index = -1
        self.longname = ""
        self._reload_seen = True
        self._set_answering(True)
        if had:
            self.connection_changed.emit(False)
        self._try_open()
        return True

    def retry(self):
        """The user's "Try again": open the card now, reloaded or not."""
        if self.reloading:
            return
        self._reload_seen = True
        self._try_open()

    def _on_events(self, *_):
        if not self.mixer:
            return
        try:
            events = self.mixer.read_events()
        except OSError:
            self._lost()
            return
        if not events:
            # readable but nothing to read: card went away
            try:
                self.mixer.get(MASTER)
            except (OSError, KeyError):
                self._lost()
            return
        for numid, mask in events:
            if mask == alsa.EVENT_MASK_REMOVE:
                self._lost()
                return
            if mask & alsa.EVENT_MASK_ADD:
                self.mixer.rescan()
            c = self.mixer.by_numid.get(numid)
            if not c:
                continue
            if mask & alsa.EVENT_MASK_INFO:
                self.mixer.refresh_info(numid)
                self.info_changed.emit(c.name)
            if mask & alsa.EVENT_MASK_VALUE:
                if c.name == CARD_ANSWERING and not self._card_answering():
                    self._stopped_answering()
                    return
                self.changed.emit(c.name)

    # --- generic access ----------------------------------------------------------
    def _name(self, name):
        """The control's name on this driver: `name`, an older name for it,
        or the managed card's own name (the ZxR's "Output Select")."""
        if self.mixer and not self.mixer.has(name):
            for old in ALIASES.get(name, ()):
                if self.mixer.has(old):
                    return old
            alias = control_name(name)
            if alias != name and self.mixer.has(alias):
                return alias
        return name

    def has(self, name):
        return bool(self.mixer and self.mixer.has(self._name(name)))

    def get(self, name, default=None):
        # The ZxR's Voice Morphing is a switch plus a preset: off means 0.
        if name == VC_MORPH and is_zxr() and self.has(ZXR_VC_MORPH_SW):
            if not bool(self.get(ZXR_VC_MORPH_SW, False)):
                return 0
        name = self._name(name)
        if not self.has(name):
            return default
        try:
            return self.mixer.get(name)
        except OSError:
            return default

    def set(self, name, value, force=False):
        if name == VC_MORPH and is_zxr() and self.has(ZXR_VC_MORPH_SW):
            items = self.items(ZXR_VC_MORPH)
            if isinstance(value, str):
                try:
                    value = items.index(value)
                except ValueError:
                    return False
            try:
                value = int(value)
            except (TypeError, ValueError):
                return False
            ok = self.set(ZXR_VC_MORPH_SW, value != 0, force=force)
            return self.set(ZXR_VC_MORPH, value, force=force) and ok
        name = self._name(name)
        if not self.has(name):
            return False
        try:
            if isinstance(value, str):
                value = self.mixer.controls[name].items.index(value)
            if not force and self.mixer.get(name) == value:
                return True
            self.mixer.set(name, value)
            self._set_answering(True)
            return True
        except OSError as e:
            self._write_failed(e)
            return False

    def write(self, name, value):
        """Write a control and say why it failed: 0, or the error number
        (e.g. EBUSY: phantom power right after the card started)."""
        name = self._name(name)
        if not self.has(name):
            return errno.ENOENT
        try:
            self.mixer.set(name, value)
            self._set_answering(True)
            return 0
        except OSError as e:
            self._write_failed(e)
            return e.errno or errno.EIO

    def _write_failed(self, e):
        if e.errno == errno.ENODEV and self.answering:
            # after the caller's write returns: it may still use the mixer
            QTimer.singleShot(0, self._stopped_answering)
            self._set_answering(False)

    def _set_answering(self, ok):
        if ok != self.answering:
            self.answering = ok
            self.answering_changed.emit(ok)

    def iec958(self, name):
        """An IEC958 control's 24 channel-status bytes, or None."""
        name = self._name(name)
        if not self.has(name):
            return None
        try:
            return self.mixer.get_iec958(name)
        except OSError:
            return None

    def passthrough(self):
        """Optical out sends non-audio (AC-3 / DTS): None without the control."""
        st = self.iec958(OPTICAL_IEC958)
        return None if st is None else bool(st[0] & IEC958_NONAUDIO)

    def clear_passthrough(self):
        """Back to PCM audio on optical out (a stuck passthrough)."""
        st = self.iec958(OPTICAL_IEC958)
        if st is None or not st[0] & IEC958_NONAUDIO:
            return True
        try:
            self.mixer.set_iec958(OPTICAL_IEC958, bytes([st[0] & ~IEC958_NONAUDIO]) + st[1:])
            return True
        except OSError:
            return False

    def writable(self, name):
        c = self.control(name)
        return bool(c and c.writable)

    def control(self, name):
        return self.mixer.controls.get(self._name(name)) if self.mixer else None

    def items(self, name):
        c = self.control(name)
        return list(c.items) if c else []

    def get_item(self, name):
        c = self.control(name)
        v = self.get(name)
        if c is None or v is None or v >= len(c.items):
            return None
        return c.items[v]

    def inactive(self, name):
        c = self.control(name)
        return bool(c and c.inactive)

    def all_controls(self):
        return list(self.mixer.controls.values()) if self.mixer else []

    # --- feature helpers --------------------------------------------------------
    def master_max(self):
        """Master's top raw value, 0 dB: 254 on the AE-9, 180 on the AE-7."""
        c = self.control(MASTER)
        return c.max if c and c.max > 0 else MASTER_MAX

    def has_direct(self):
        """The card can switch Direct Mode (a Direct Mode Switch, or the ZxR's
        Output Select)."""
        return has_direct(self)

    def is_direct(self, default=True):
        return direct_on(self, default)

    @property
    def dsp_active(self):
        """True when audio runs through the DSP with SBX on (effects audible)."""
        return self.present and not self.is_direct() and bool(self.get(SBX, False))

    @property
    def eq_path(self):
        """True when the EQ is in the DSP's path (heard, if it's on). With SBX
        on, as dsp_active. With SBX off, only where the driver leaves the EQ
        controls active (the AE-9 from driver 0.14, the ZxR); older drivers and
        the AE-7 mark them inactive there, and so does Scout Mode with SBX off."""
        if not self.present or self.is_direct():
            return False
        if self.get(SBX, False):
            return True
        return self.has(EQ_ON) and not self.inactive(EQ_ON)

    def eq_db(self):
        """[pre-gain, 31Hz .. 16kHz] in dB."""
        return [eq_raw_to_db(self.get(n, eq_zero()) or 0) for n in EQ_CONTROLS]

    def set_eq_db(self, values):
        for name, db in zip(EQ_CONTROLS, values):
            self.set(name, eq_db_to_raw(db))

    def snapshot(self):
        """Everything an SBX profile stores."""
        snap = {
            "fx": {e: [bool(self.get(fx_switch(e), False)), int(self.get(fx_level(e), 50))] for e in EFFECTS},
            "sv_mode": self.get_item(SV_MODE) or "Normal",
            "eq_on": bool(self.get(EQ_ON, False)),
            "eq_preset": self.get_item(EQ_PRESET),
            "eq": self.eq_db(),
        }
        # The mic chain and bass management belong in a ZxR profile only:
        # the AE-9 keeps those outside SBX profiles, so changing Voice
        # Clarity there must not mark its profile modified or re-apply it.
        mic = {}
        if is_zxr() and self.has(VC):
            for key, name in (("aec", VC_AEC), ("nr", VC_NR), ("svm", VC_SVM),
                              ("focus", VC_FOCUS)):
                if self.has(name):
                    mic[key] = bool(self.get(name, False))
            for key, name in (("nr_level", VC_NR_VOL), ("svm_level", VC_SVM_VOL),
                              ("focus_width", VC_FOCUS_VOL)):
                if self.has(name):
                    mic[key] = int(self.get(name, 0) or 0)
            if self.has(VC_MORPH):
                mic["morph"] = int(self.get(VC_MORPH, 0) or 0)
        # Wave 6 (ZxR): the driver's Mic EQ enable switch and band gains.
        # Gains are the driver's raw tenths of a dB, in ascending band order.
        # Profiles saved before wave 6 have neither key; apply() leaves the
        # controls alone then (and on a card without them).
        if is_zxr():
            if self.has(MIC_EQ_SW):
                mic["eq_sw"] = bool(self.get(MIC_EQ_SW, False))
            bands = mic_eq_bands(self)
            if bands:
                mic["eq"] = [int(self.get(gain, 0) or 0)
                             for _num, gain, _freq, _width in bands]
        if mic:
            snap["mic"] = mic
        speaker = {}
        if is_zxr():
            if self.has(BASS_REDIRECT):
                speaker["bass_redirect"] = bool(self.get(BASS_REDIRECT, False))
            if self.has(BASS_XOVER):
                speaker["bass_xover"] = int(self.get(BASS_XOVER, 0) or 0)
            if self.has(BASS_SUB_BOOST):
                speaker["sub_boost"] = bool(self.get(BASS_SUB_BOOST, False))
            elif self.has(BASS_SUB_GAIN_OLD):
                speaker["sub_boost"] = bool(self.get(BASS_SUB_GAIN_OLD, 0))
            # Wave 6 (ZxR): per-speaker polarity invert, only for the channels
            # the driver exposes. Older profiles have no "polarity" key:
            # applying one leaves the switches unchanged.
            polarity = {ch: bool(self.get(speaker_polarity(ch), False))
                        for ch in SPEAKER_CHANNELS if self.has(speaker_polarity(ch))}
            if polarity:
                speaker["polarity"] = polarity
        if speaker:
            snap["speaker"] = speaker
        if is_zxr() and self.has(FX_BASS_XOVER):
            snap["xbass_crossover"] = int(self.get(FX_BASS_XOVER, 0) or 0) * 10
        snap["output"] = output_state(self)
        return snap

    def apply(self, profile, include_eq=True):
        fx = profile.get("fx", {})
        if output_state(self) == "headphones" and profile.get("fx_hp"):
            fx = profile["fx_hp"]
        for e, (on, lvl) in fx.items():
            self.set(fx_level(e), int(lvl))
            self.set(fx_switch(e), bool(on))
        if profile.get("sv_mode") in self.items(SV_MODE):
            self.set(SV_MODE, profile["sv_mode"])
        # The mic chain and bass management are profile state only on the
        # ZxR; on other cards applying a copied profile leaves them alone.
        mic = profile.get("mic", {})
        speaker = profile.get("speaker", {})
        if is_zxr():
            for key, name in (("aec", VC_AEC), ("nr", VC_NR), ("svm", VC_SVM),
                              ("focus", VC_FOCUS)):
                if key in mic and self.has(name):
                    self.set(name, bool(mic[key]))
            for key, name in (("nr_level", VC_NR_VOL), ("svm_level", VC_SVM_VOL),
                              ("focus_width", VC_FOCUS_VOL)):
                if key in mic and self.has(name):
                    self.set(name, int(mic[key]))
            if "morph" in mic and self.has(VC_MORPH):
                self.set(VC_MORPH, int(mic["morph"]))
            # Wave 6 (ZxR): Mic EQ gains then its enable switch. Turning it
            # off goes first; turning it on last, so the first frame never
            # uses the previous band values (the driver's wave-6 ordering).
            bands = mic_eq_bands(self)
            if "eq_sw" in mic and not bool(mic["eq_sw"]) and self.has(MIC_EQ_SW):
                self.set(MIC_EQ_SW, False)
            if "eq" in mic:
                for (_num, gain, _freq, _width), value in zip(bands, mic["eq"]):
                    self.set(gain, int(value))
            if "eq_sw" in mic and bool(mic["eq_sw"]) and self.has(MIC_EQ_SW):
                self.set(MIC_EQ_SW, True)
            # Wave 6 (ZxR): only the polarity switches the driver exposes.
            for ch, on in (speaker.get("polarity") or {}).items():
                name = speaker_polarity(ch)
                if self.has(name):
                    self.set(name, bool(on))
            if "bass_redirect" in speaker and self.has(BASS_REDIRECT):
                self.set(BASS_REDIRECT, bool(speaker["bass_redirect"]))
            if "bass_xover" in speaker and self.has(BASS_XOVER):
                self.set(BASS_XOVER, int(speaker["bass_xover"]))
            if "sub_boost" in speaker:
                if self.has(BASS_SUB_BOOST):
                    self.set(BASS_SUB_BOOST, bool(speaker["sub_boost"]))
                elif self.has(BASS_SUB_GAIN_OLD):
                    self.set(BASS_SUB_GAIN_OLD,
                             SUB_BOOST_OLD_ON if speaker["sub_boost"] else 0)
            if "xbass_crossover" in profile and self.has(FX_BASS_XOVER):
                self.set(FX_BASS_XOVER, max(1, int(round(profile["xbass_crossover"] / 10))))
        if include_eq and "eq" in profile:
            preset = profile.get("eq_preset")
            if preset in self.items(EQ_PRESET):
                # The preset carries 0.1 dB values the band controls can't; only
                # write bands when the profile edited them.
                self.set(EQ_PRESET, preset, force=True)
            if any(abs(a - b) > 0.55 for a, b in zip(self.eq_db(), profile["eq"])):
                self.set_eq_db(profile["eq"])
            self.set(EQ_ON, bool(profile.get("eq_on", True)))


def _item_name(card, name):
    """The selected enum item of `name`, or None (works for AE9 and ctl.Card)."""
    items = card.items(name)
    v = card.get(name)
    if v is None or not 0 <= int(v) < len(items):
        return None
    return str(items[int(v)])


def _output_from_name(name, value=None):
    """Map an Output Select item name to "speakers" / "headphones" / "direct"."""
    n = (name or "").lower()
    if "direct" in n:
        return "direct"
    if "headphone" in n:
        return "headphones"
    if "speaker" in n or "line" in n:
        return "speakers"
    return "headphones" if value == 1 else "speakers"


def output_state(card):
    """The card's output: "speakers", "headphones" or "direct".

    Reads the item name, so the ZxR's Headphones/Speakers/Direct Stereo order
    and the AE-9's Speakers/Headphones order both work.
    """
    if card is None or not getattr(card, "present", False):
        return "speakers"
    if not card.has(OUTPUT):
        return "speakers"
    name = _item_name(card, OUTPUT)
    value = card.get(OUTPUT)
    return _output_from_name(name, value)


def output_index(card, state):
    """The index of `state` in Output Select / Head Unit Output, by name."""
    if card is None or not card.has(OUTPUT):
        return None
    items = [str(i).lower() for i in card.items(OUTPUT)]
    for i, item in enumerate(items):
        if state == "direct" and "direct" in item:
            return i
        if state == "headphones" and "headphone" in item:
            return i
        if state == "speakers" and ("speaker" in item or "line" in item):
            return i
    if state not in ("speakers", "headphones", "direct"):
        return None
    fallback = {"speakers": 0, "headphones": 1, "direct": 2}[state]
    return fallback if fallback < len(items) else None


def _write_output(card, name, value):
    """Write an output/direct control and refresh the UI if it is refused.

    A failed ALSA write produces no change event, so a page that showed the
    user's pick would keep it while the card stayed on the old output (the
    ZxR refuses to leave Direct while a >96 kHz stream is open). Read the
    control back and emit `changed` so every view follows the card.
    """
    err = card.write(name, value)
    if err:
        try:
            card.get(name)
        except (OSError, KeyError):
            pass
        changed = getattr(card, "changed", None)
        if changed is not None:
            changed.emit(name)
    return err


def set_output(card, state):
    """Pick an output by name; 0, or an errno."""
    idx = output_index(card, state)
    if idx is None:
        return errno.ENOENT
    return _write_output(card, OUTPUT, idx)


# The output to go back to when Direct Stereo is left (the ZxR).
_last_output = ["speakers"]


def last_output_state():
    """The output remembered before Direct Stereo (the ZxR)."""
    return _last_output[0]


def remember_output(state):
    """Remember speakers/headphones before Direct Stereo (the ZxR)."""
    if state in ("speakers", "headphones"):
        _last_output[0] = state


def shown_output(card):
    """The output to show as selected: Direct Stereo is Direct Mode, not a
    third output. With a Direct Output control, show the live pin."""
    state = output_state(card)
    if state == "direct" and card.has(ZXR_DIRECT_OUTPUT):
        return "headphones" if card.get(ZXR_DIRECT_OUTPUT) == 0 else "speakers"
    return _last_output[0] if state == "direct" else state


def has_direct(card):
    """The card can switch Direct Mode: a Direct Mode Switch (AE-9/AE-7) or a
    Direct Stereo value of the ZxR's Output Select."""
    return bool(card.has(DIRECT) or (feature("direct_select") and card.has(OUTPUT)))


def direct_on(card, default=True):
    """Direct Mode is on, for any card object with present / has / get. On the
    ZxR that means Output Select = Direct Stereo. An AE-7 without the switch
    plays through the DSP (no ae7=4): False. The AE-9 reads a missing switch
    as Direct Mode, as it always has. `default` is for no card at all."""
    if not getattr(card, "present", False):
        return default
    if feature("direct_select") and card.has(OUTPUT):
        return output_state(card) == "direct"
    if not card.has(DIRECT):
        return is_ae9()
    return bool(card.get(DIRECT, True))


def set_direct(card, on, return_to=None):
    """Turn Direct Mode on or off; 0, or an errno. The ZxR switches Output
    Select (remembering Speakers/Headphones for when Direct is left)."""
    if card.has(DIRECT):
        return _write_output(card, DIRECT, bool(on))
    if feature("direct_select") and card.has(OUTPUT):
        if on:
            state = return_to if return_to in ("speakers", "headphones") \
                    else output_state(card)
            remember_output(state)
            err = set_output(card, "direct")
            if not err and card.has(ZXR_DIRECT_OUTPUT):
                card.write(ZXR_DIRECT_OUTPUT,
                           0 if state == "headphones" else 1)
            return err
        return set_output(card, _last_output[0])
    return errno.ENOENT


def playback_pcm(card=None):
    """The playback PCM the card's main stream is on.

    A single-output card (the ZxR) plays every output on pcm0p, including
    Direct Stereo, so its stream never moves. Otherwise: pcm1p while the ZxR
    plays Direct Stereo (models without the single_output feature), else
    pcm0p."""
    if feature("single_output"):
        return "pcm0p"
    if card is not None:
        return "pcm1p" if feature("direct_select") and direct_on(card) else "pcm0p"
    if not feature("direct_select") or _LIVE is None:
        return "pcm0p"
    name = control_name(OUTPUT)
    c = _LIVE.controls.get(name)
    if not c:
        return "pcm0p"
    try:
        v = _LIVE.get(name)
    except (OSError, KeyError):
        return "pcm0p"
    item = c.items[int(v)] if 0 <= int(v) < len(c.items) else ""
    return "pcm1p" if _output_from_name(item, v) == "direct" else "pcm0p"


def no_direct(card):
    """A card that plays through the DSP only: an AE-7 without the Direct
    Mode Switch (no ae7=4). Never the AE-9 or the ZxR."""
    return card.present and not has_direct(card) and not is_ae9()


def dsp_waiting_rate(card, live):
    """Direct Mode is off but the stream still plays direct, at this rate (Hz):
    the driver puts only 48 kHz streams (and 96 kHz with dsp_96k) through
    the DSP, so DSP mode and the effects start with the next 48 kHz stream.
    None when DSP mode is on, Direct Mode is on, or nothing plays (the
    switch then happens at the next stream by itself)."""
    if not live or not card.present or card.is_direct():
        return None
    rate = live[0]
    if rate == 48000 or (rate == 96000 and dsp_96k()):
        return None
    return rate


# --- which card (sbae9kit's board detection) ------------------------------------
# The AE-9 now, the AE-7 later: the ALSA id, names and wording come from the
# picked card. With none found they fall back to the AE-9's, so an AE-9
# machine looks exactly as before. What a card can do is still decided by its
# controls and PCMs (AE9.has(), has_playback_pcm()); the card's profile (its
# model's features) only says what controls can't: wording, which head-unit
# texts make sense, the DAC filter count.
#
# With two cards in the machine the user picks one (the title bar's menu,
# settings["card"]): select() takes its ALSA id, which stays put across boots
# (card numbers don't).
AE9_SHORT = "AE-9"
_found = []        # [cards] once looked (find_cards()), until redetect()
_pick = [None]     # the picked card's ALSA id; None: the first


def cards():
    """Every card on our driver (sbae9kit Cards, by ALSA card number). The
    driver's "Card Model" names each card when it has one (0.13.0+, read by
    the kit); the ALSA id, names and PCI subsystem are the fallback."""
    if not _found:
        _found.append(ae9.detect_cards())
    return _found[0]


# An AE-7 our driver doesn't run (0.13.0: experimental, opt-in): the kit's
# ae9.ae7_waiting() says "kernel", "parked" or "unbound", and
# ae9.AE7_WAITING[state] gives the words and the command.


def select(card_id):
    """Manage this card (its ALSA id, "AE9" / "AE7"); None: the first one."""
    _pick[0] = card_id or None


def picked():
    """The ALSA id select() was given (None: the first card)."""
    return _pick[0]


def board():
    """The card to manage (sbae9kit Card: .id, .short, .name, .key, .hw(n)):
    the picked one if it's here, else the first. None if there's none."""
    found = cards()
    pick = (_pick[0] or "").lower()
    for c in found:
        if pick and pick in (c.id.lower(), c.key):
            return c
    return found[0] if found else None


def card_label(c, among=None):
    """A card's name in the card menu: "AE-9"; "AE-9 (card 2)" when another
    card has the same name."""
    among = cards() if among is None else among
    twin = sum(1 for o in among if o.short == c.short) > 1
    return f"{c.short} (card {c.index})" if twin else c.short


def card_id():
    """The managed card's ALSA id ("AE9", "AE7"); "AE9" when none is found."""
    b = board()
    return b.id if b else "AE9"


def _this_id():
    """card_id() for functions whose `card_id` argument hides it."""
    return card_id()


def card_short():
    """ "AE-9" / "AE-7": the title bar and labels."""
    b = board()
    return b.short if b else AE9_SHORT


def card_hints():
    """What alsa.find_card looks for: the ALSA id, the full name, the short name."""
    b = board()
    return (b.id, b.name, b.short) if b else ("AE9", "Sound Blaster AE-9", AE9_SHORT)


def for_card(text):
    """`text` written for the AE-9, worded for the managed card ("AE-9" ->
    "AE-7"); unchanged on an AE-9. Module and command names (ae9-reload,
    snd-hda-codec-creative) are lower case and stay."""
    short = card_short()
    return text if short == AE9_SHORT else text.replace(AE9_SHORT, short)


def redetect():
    """Look for the cards again (after a driver reload). Returns board()."""
    _found.clear()
    ae9.refresh()
    return board()


# --- the card's profile ------------------------------------------------------------
def model():
    """The managed card's model (sbae9kit Model); the AE-9's with no card, so
    an AE-9 machine words everything as before."""
    b = board()
    return b.model if b else ae9.MODELS["ae9"]


def feature(name, default=None):
    """A profile feature of the managed card (see sbae9kit.boards: head_unit,
    optical_in, direct_51, dsd, hp_gain, optical_out_max, dac_filters, lighting,
    speaker_setup, single_output, and the rate model: direct_rates, dsp_rates,
    mic_rates, whu_rates, formats; the AE-7's are driver kit 11's, provisional
    until 0.13.0)."""
    return model().features.get(name, default)


def is_ae9():
    """The managed card is an AE-9 (or none is found: worded as the AE-9).
    For the AE-9's own texts and warnings, and to keep its behaviour as is."""
    return model().key == "ae9"


def is_zxr():
    """The managed card is a Sound Blaster ZxR."""
    return model().key == "zxr"


def single_output():
    """The card has one PipeWire output/sink: picking Speakers, Headphones or
    Direct Stereo writes only the ALSA control (the ZxR). No card-profile move
    is needed, so the desktop keeps the same sink and only the stream reopens."""
    return bool(feature("single_output", False))


def eq_zero():
    """The EQ control's 0 dB raw value: 12 on the AE-9/AE-7, 0 on the ZxR."""
    return float(feature("eq_zero", 12))


def eq_step():
    """The EQ control's dB per raw step: 1 on the AE-9/AE-7, 0.1 on the ZxR."""
    return float(feature("eq_step", 1.0))


def eq_raw_to_db(raw):
    return round((raw - eq_zero()) * eq_step(), 1)


def eq_db_to_raw(db):
    return int(round(eq_zero() + db / eq_step()))


def fixed_bits():
    """The bit depth when the driver has no PCM Bit Depth control: the card's
    fixed depth (the ZxR's 24-bit), its one format ("32-bit" on the AE-7), else
    the pcm_bits option (24 by default)."""
    fixed = feature("fixed_bits")
    if fixed:
        return fixed
    fmts = feature("formats")
    if fmts:
        m = re.search(r"\d+", fmts[0])
        if m:
            return f"{m.group()}-bit"
    return f"{module_param('pcm_bits') or '24'}-bit"


def hp_gain_boolean(card):
    """The Headphone Gain control is a boolean (the ZxR's ACM 600 Ohm Gain)."""
    c = card.control(HP_GAIN)
    return bool(c and c.type == alsa.TYPE_BOOLEAN)


def hp_gain_choices(card):
    """[(value, label)] for the Headphone Gain combo."""
    if hp_gain_boolean(card):
        return [(0, "Low (0 dB)"), (1, "600 Ohm (ACM)")]
    items = card.items(HP_GAIN)
    return list(enumerate(hp_gain_labels(items)))


def hp_gain_labels(items):
    """Headphone Gain's choices as Windows words them ("Low (16 - 31 ohm)"),
    when the profile's names match the control's items; else the items."""
    names = feature("hp_gain_names") or ()
    if len(names) == len(items) and all(n.startswith(i) for n, i in zip(names, items)):
        return list(names)
    return list(items)


# Controls a card has that nobody has tried on it yet: shown, marked untested.
# (The AE-7's headphone profiles were, until one was tested on a real card.)
# driver 0.14: speaker setup, optical out, and Line-In on the Input Select
UNTESTED = {"ae7": (BASS_REDIRECT, OPTICAL_OUT, INPUT_SELECT)}


# Switches a card keeps on: an off write snaps back (the driver's choice). The
# AE-7 (0.13.0): Headphone Virtualization stays on; Creative's software turns
# it off there with SBX Surround off or Direct Mode.
LOCKED_ON = {"ae7": (HP_VIRT,)}


def locked_on(name):
    """The managed card keeps this switch on (shown on, greyed out)."""
    return name in LOCKED_ON.get(model().key, ())


def untested(name):
    """The control is there on the managed card but untested on it."""
    return name in UNTESTED.get(model().key, ())


def has_head_unit():
    """The card has the AE-9's external head unit (jacks, knob, phantom button)."""
    return bool(feature("head_unit"))


def phones_jacks():
    """Where headphones plug in, for sentences: "the head unit's headphone jacks"."""
    return "the head unit's headphone jacks" if has_head_unit() else "the card's headphone jack"


def volume_tip(db=None):
    """The volume slider's tooltip."""
    head = "Volume" if db is None else f"Volume {db:.1f} dB"
    return head + (" (same as the head unit knob)" if has_head_unit() else "")


# Rates at which a card holds optical silent while Direct Mode plays: the
# AE-7's S/PDIF transmitter feeds its DAC then (driver 0.14). Not the AE-9.
OPTICAL_SILENT_DIRECT = {"ae7": (44100, 88200)}


def optical_silent_direct(rate):
    """Optical is silent on this card while Direct Mode plays at `rate`."""
    return bool(rate) and rate in OPTICAL_SILENT_DIRECT.get(model().key, ())


def has_encoder():
    """The card can send encoded AC-3 / DTS over optical (on the PC): the AE-9
    (5.1 from its 6-channel What U Hear) and the ZxR (2.0: its What U Hear is
    stereo; the kernel's PCM 5 sets the non-audio bit). The AE-7 has PCM 4 but
    no encoder."""
    return bool(feature("encoder", True))


def optical_out_max():
    """The optical output's top rate (Hz), from the profile; None: not known."""
    return feature("optical_out_max")


def card_listed(card_id=None):
    """The card is in /proc/asound (looked up without opening a device)."""
    return os.path.exists(f"/proc/asound/{card_id or _this_id()}")


def driver_loaded():
    """The AE-9 driver module is loaded (the card can still be missing)."""
    return os.path.isdir(ae9.MODULE)


def module_param(name):
    return ae9.module_param(name)


# Native DSD64 (driver 0.12.14+, its pcm_dsd option; off by default on
# 0.12.14, on by default from 0.12.15): the card also offers DSD_U32_BE at
# "88200" to players that open hw:AE9,0 directly. Set live through /sys, and
# kept for the next boot in DSD_CONF (the file the driver's docs/USING.md
# names) as an explicit pcm_dsd=1 or 0: removing the file would bring back
# the driver's default, which is on from 0.12.15.
PCM_DSD = "pcm_dsd"
DSD_CONF = "/etc/modprobe.d/ae9-dsd.conf"


def dsd_conf_text(on):
    return ("# Written by Sound Blaster Command: native DSD64 on the AE-9 (driver 0.12.14+)\n"
            f"options snd-hda-codec-creative pcm_dsd={1 if on else 0}\n")


def has_native_dsd():
    """The driver can play native DSD64 on this card (it has the pcm_dsd
    option, and the card plays DSD: not the AE-7)."""
    return bool(feature("dsd", True)) and module_param(PCM_DSD) is not None


def native_dsd_on():
    return module_param(PCM_DSD) in ("Y", "1")


def native_dsd_script(on):
    """The root shell script that turns native DSD on or off now and for the
    next boot (run through pkexec)."""
    path = os.path.join(MODULE_PARAMS, PCM_DSD)
    v = 1 if on else 0
    return f"echo {v} > {path} && printf %s {shlex.quote(dsd_conf_text(on))} > {DSD_CONF}"


def set_native_dsd(on):
    """Turn native DSD on or off (asks for the password). True if it took."""
    if not shutil.which("pkexec"):
        return False
    try:
        subprocess.run(["pkexec", "sh", "-c", native_dsd_script(on)], timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return native_dsd_on() == on


def has_playback_pcm(device, card_id=None):
    """The driver offers playback device `device` (4 = the separate optical out)."""
    return os.path.exists(f"/proc/asound/{card_id or _this_id()}/pcm{device}p")


def has_capture_pcm(device, card_id=None):
    """The driver offers capture device `device` (1 = optical in, 2 = What U Hear,
    3 = head unit rear RCA; the ZxR's DBpro: 3 = optical in, 6 = rear RCA)."""
    return ae9.has_capture_pcm(device, card_id or _this_id())


# The ZxR's DBpro PCMs (the driver registers them only when the daughterboard
# was present at probe): optical in 3, optical out 4, rear RCA in 6.
ZXR_DBPRO_PCMS = ((False, 3), (True, 4), (False, 6))


def has_dbpro(card_id=None):
    """The ZxR's DBpro daughterboard is present: any of its PCMs exists.

    Always True on other cards: they have no DBpro to gate their inputs and
    optical output on. A DBpro first connected after the driver loaded needs
    a reload (the driver registers its PCMs at probe)."""
    if not is_zxr():
        return True
    return any(has_playback_pcm(n, card_id) if play else has_capture_pcm(n, card_id)
               for play, n in ZXR_DBPRO_PCMS)


def module_version():
    return ae9.module_version()


def driver_at_least(*want):
    """True if the loaded driver's version is want (e.g. 0, 7, 0) or newer."""
    return ae9.driver_at_least(*want, version=module_version() or "")


# The open mixer (the app's or a ctl command's), for the few module-level
# checks that go by a control; None while no card is open.
_LIVE = None


def use_mixer(mixer):
    global _LIVE
    _LIVE = mixer


# The AE-7's DSP mode at 44.1-96 kHz came in the same driver change as its
# Multipurpose Input Select (driver kit 12, 0.14): without that control
# (0.13.0 / 0.13.1) DSP mode plays 48 kHz only. The version can't tell:
# 0.14's test builds still say 0.13.1.
AE7_DSP_OLD = (48000,)


def board_rates(kind):
    """The managed card's own rate list (the AE-7: "direct_rates",
    "dsp_rates", "mic_rates", "whu_rates"), or None: the AE-9, whose rates
    follow the driver's version and options (the functions below)."""
    r = feature(kind)
    if (r and kind == "dsp_rates" and model().key == "ae7"
            and _LIVE is not None and not _LIVE.has(INPUT_SELECT)):
        return AE7_DSP_OLD
    return tuple(r) if r else None


def all_rates_on():
    """Every rate feature is on in driver 0.12.11+ (5.1 at 96 and 192 kHz,
    DSP mode at 96 kHz, 176.4 kHz, 44.1 / 88.2 kHz, live headphone-profile
    upload): the version says so, and the driver will drop the options that
    used to. Older drivers: read the options."""
    return driver_at_least(0, 12, 11)


def surround_96k_stable():
    """Driver 0.7.0 fixed 5.1 at 96 kHz and turned it on by default
    (surround_96k=1). Before that the option was an unstable experiment."""
    if board_rates("dsp_rates"):
        return True
    if all_rates_on():
        return True
    return driver_at_least(0, 7, 0) and module_param("surround_96k") == "1"


def surround_max():
    """The highest rate 5.1 plays at: 192 kHz with the driver's surround_192k
    option on (0.9.4+), 96 kHz with a stable surround_96k (0.7.0+), else 48."""
    dsp = board_rates("dsp_rates")
    if dsp:
        return max(dsp)       # the AE-7: 5.1 in DSP mode only
    if all_rates_on():
        return 192000
    if not surround_96k_stable():
        return 48000
    return 192000 if module_param("surround_192k") == "1" else 96000


def hp_live_upload():
    """Headphone profiles load while audio plays (driver 0.12.10's default,
    its hp_live_upload option). N or missing (0.11.0-0.12.9): a new curve
    waits until every stream has stopped."""
    return all_rates_on() or module_param("hp_live_upload") in ("Y", "1")


# Driver 0.12.11 routes all of the DSP's DAC lanes: DSP mode (Direct Mode
# off) plays at Direct Mode's level. Before, it played 6 dB low.
DSP_LOUDER = ("DSP mode is 6 dB louder than before (driver 0.12.11+), on the headphones "
              "too: lower the volume before switching.")


def dsp_full_level():
    """DSP mode plays at the same level as Direct Mode (driver 0.12.11+);
    older drivers play it 6 dB low. The AE-9's change only (its warnings)."""
    return is_ae9() and driver_at_least(0, 12, 11)


def dsp_96k():
    """DSP mode (Direct Mode off) takes 96 kHz as well as 48 (driver 0.9.4+,
    its dsp_96k option, on by default)."""
    dsp = board_rates("dsp_rates")
    if dsp:
        return 96000 in dsp
    return all_rates_on() or module_param("dsp_96k") in ("Y", "1")


def wuh_96k():
    """What U Hear can record at 96 kHz as well as 48 (driver 0.9.5+, its
    wuh_96k option, on by default; always on in 0.12.11+, and 0.12.14 drops
    the option)."""
    whu = board_rates("whu_rates")
    if whu:
        return 96000 in whu
    return all_rates_on() or module_param("wuh_96k") in ("Y", "1")


def plays_176k4():
    """The driver plays 176.4 kHz (0.9.7+, its pcm_176k4 option)."""
    direct = board_rates("direct_rates")
    if direct:
        return 176400 in direct
    return all_rates_on() or module_param("pcm_176k4") in ("Y", "1")


def plays_cd_rates():
    """The driver can play 44.1 and 88.2 kHz (0.9.4+, its dac_441 option)."""
    direct = board_rates("direct_rates")
    if direct:
        return 44100 in direct
    return all_rates_on() or module_param("dac_441") is not None


def restarts_stream_on_direct():
    """Drivers with surround_192k (0.9.4+) restart a playing stream when
    Direct Mode turns on, so no pause and play is needed; the ZxR switches
    its Output Select and restarts the stream too."""
    if is_zxr():
        return True
    return all_rates_on() or module_param("surround_192k") is not None
