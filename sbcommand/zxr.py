# SPDX-License-Identifier: GPL-2.0-only
"""The Sound Blaster ZxR, registered at run time.

The card is normally a model in the shared kit (SbAe9-Kit's boards.py). The
vendored ``sbae9kit/`` in this repo is byte-for-byte checked by
``tests/test_kit.py``, so this module adds the ZxR from the app side instead:
it appends the model to ``boards.MODELS`` and widens the kit's PipeWire
driver-name check to accept the ZxR's ``card->driver`` (``SB-ZxR``).

The proper fix belongs in SbAe9-Kit (a ``zxr`` Model plus a ``card_driver``
field) and then a sync into ``sbae9kit/``; this file can go away when that
lands. Nothing here writes to the card or to sysfs.

Importing ``sbcommand.card`` imports this module, so the other app modules
(``pipewire``, ``ctl``, the window) see the registered model too.
"""

import re

from sbae9kit import ae9, boards

ZXR_DRIVER = "SB-ZxR"        # card->driver; the PCI driver module keeps the AE name

# Wording and capabilities the controls and PCMs can't say. Controls that
# exist decide themselves: card.has() still hides anything missing.
_FEATURES = {
    "head_unit": False,          # no external head unit
    "optical_in": True,          # capture PCM 3 (DBpro TOSLINK)
    "direct_51": False,          # Direct Stereo is stereo only
    "dsd": False,                # no native DSD
    "hp_gain": "software",       # ACM 600 Ohm Gain (a boolean)
    "hp_gain_names": ("Low (0 dB)", "600 Ohm"),
    "dsp_51_analog": True,       # 5.1 analog on PCM 0
    "optical_out": True,         # always PCM 4, no switch
    "optical_out_max": 96000,    # the ZxR optical output tops out at 96 kHz
    "dac_filters": 0,
    "lighting": False,
    "encoder": True,             # AC-3 / DTS encoded on the PC to PCM 5
    "encoder_pcm": 5,            # PCM 5 marks its own stream non-audio
    "encoder_51": True,          # What U Hear is 48 kHz stereo or 5.1 (6 ch)
    "ddl_bridge": True,          # zxr-ddl-bridge: start/stop its user-space bridge
    "aux_in": False,
    "line_in": True,            # capture PCM 6 (DBpro rear RCA)
    "input_select": False,
    "front_mic": False,
    "speaker_setup": True,       # levels, distances, bass redirect, full-range
    "scout": True,               # Scout Mode is implemented
    "output_select": True,       # one "Output Select": Headphones/Speakers/Direct Stereo
    "direct_select": True,       # Direct Mode is a value of that control
    "single_output": True,       # one PipeWire sink; PCM 0 plays every output
    "master_step": 1.0,          # Master Playback Volume: 0..90, 1 dB per step
    "master_switch": True,       # Master Playback Switch (wave 8; card.has gates older drivers)
    "eq_zero": 0,                # EQ -120..120, 0 = 0 dB
    "eq_step": 0.1,              # 0.1 dB per step
    "fixed_bits": "24-bit",      # 24 msbits in 32-bit words
    "direct_rates": (44100, 48000, 88200, 96000, 192000),
    "dsp_rates": (44100, 48000, 88200, 96000),
    "direct_channels": 2,
    "mic_rates": (16000, 44100, 48000, 88200, 96000),
    "whu_rates": (48000,),       # What U Hear is 48 kHz, stereo or 5.1
    "formats": None,
}

ZXR = boards.Model(
    "zxr", "ZxR", "Sound Blaster ZxR", "ZxR", "zxr",
    (0x0033, 0x0010),            # PCI subsystem device IDs seen on ZxRs
    True, provisional=True, pci_devices=(0x0012,), features=_FEATURES)

_OUR_DRIVERS = {boards.DRIVER, ZXR_DRIVER.replace("-", "_")}
_registered = False


def _model_by_name(text):
    """boards.model_by_name(), with the ZxR's name handled explicitly (the
    kit's AE-?N regex can't match "ZxR")."""
    t = (text or "").upper()
    if re.search(r"\bZXR\b", t) or "SOUND BLASTER ZXR" in t:
        return ZXR
    return _real_model_by_name(text)


def _is_our_card(props, card=None):
    """ae9.is_our_card(), accepting the ZxR's ``SB-ZxR`` card driver too."""
    if ae9.is_app_node(props) or ae9._true(props.get("node.virtual")):
        return False
    drv = str(props.get("alsa.driver_name", "")).replace("-", "_")
    if drv and drv not in _OUR_DRIVERS:
        return False
    if card is None:
        return bool(drv) or boards.model_for_props(props) is not None
    if str(props.get("alsa.id", "")).upper() == card.id.upper():
        return True
    path = str(props.get("api.alsa.path", "")).upper()
    if path.startswith(f"HW:{card.id.upper()},"):
        return True
    if drv and path.startswith(f"HW:{card.index},"):
        return True
    if f".{card.model.node_prefix}_" in str(props.get("node.name", "")).lower():
        return True
    return bool(drv) and str(props.get("alsa.card", "")) == str(card.index)


def _our_dev(props):
    """ae9._our_dev(), accepting the ZxR's driver name."""
    path = str(props.get("api.alsa.path", ""))
    m = _OUR_HW.match(path)
    if m:
        return int(m.group(2))
    m = ae9._NUM_HW.match(path)
    if m and str(props.get("alsa.driver_name", "")).replace("-", "_") in _OUR_DRIVERS:
        return int(m.group(1))
    return None


def _model_by_card_id(card_id):
    """boards.model_by_card_id(), case-insensitively for the ZxR's mixed-case
    ALSA id ("ZxR")."""
    if card_id and str(card_id).upper() == ZXR.card_id.upper():
        return ZXR
    return _real_model_by_card_id(card_id)


# The ZxR's capture devices differ from the AE-9's (the kit's EXTRA_INPUTS):
# the DBpro puts optical in on PCM 3 and the rear RCA on PCM 6, not 1 and 3.
_ZXR_INPUT_DEVICES = {"optical_in": 3, "rear_rca": 6}


def _is_zxr_props(props):
    """The PipeWire node/device is the ZxR's (by ALSA id, driver or hw path)."""
    return (str(props.get("alsa.id", "")).upper() == ZXR.card_id.upper()
            or str(props.get("alsa.driver_name", "")).replace("-", "_")
            == ZXR_DRIVER.replace("-", "_")
            or str(props.get("api.alsa.path", "")).upper().startswith(
                f"HW:{ZXR.card_id.upper()},"))


def _input_kind(props):
    """ae9.input_kind(), with the ZxR's DBpro devices mapped correctly.

    The kit's AE-9 map has optical in on PCM 1 and rear RCA on PCM 3; on the
    ZxR PCM 3 is optical in and PCM 6 is the rear RCA, so the AE-9 map would
    call the DBpro's optical input the rear RCA."""
    if _is_zxr_props(props):
        dev = _our_dev(props)
        for key, number in _ZXR_INPUT_DEVICES.items():
            if dev == number:
                return key
        name = str(props.get("node.name", "")).lower()
        desc = str(props.get("node.description", "")).lower()
        if "optical" in name or "optical" in desc or "iec958" in name:
            return "optical_in"
        if "line_in" in name or "rear rca" in desc:
            return "rear_rca"
    return _real_input_kind(props)


def register():
    """Add the ZxR to the kit's model table and PipeWire checks (idempotent)."""
    global _registered, _real_model_by_name, _real_model_by_card_id, _OUR_HW
    global _real_input_kind
    if _registered:
        return ZXR
    boards.MODELS.setdefault("zxr", ZXR)

    _real_model_by_name = boards.model_by_name
    boards.model_by_name = _model_by_name
    _real_model_by_card_id = boards.model_by_card_id
    boards.model_by_card_id = _model_by_card_id

    # The kit builds this regex at import from MODELS: rebuild it with ZxR.
    _OUR_HW = re.compile(r"^hw:(%s),(\d+)$" % "|".join(
        re.escape(m.card_id) for m in boards.MODELS.values()), re.I)

    ae9.is_our_card = _is_our_card
    ae9._our_dev = _our_dev
    ae9._OUR_HW = _OUR_HW
    _real_input_kind = ae9.input_kind
    ae9.input_kind = _input_kind
    _registered = True
    return ZXR
