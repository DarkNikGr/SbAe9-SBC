# SPDX-License-Identifier: GPL-2.0-only
"""The ZxR audible test script: parsing and profile/sink choices, no audio.

The script itself is a developer tool, not part of the app.  These tests only
exercise its pure helpers (and its WAV writer); they never run pw-dump, amixer
or pw-play.
"""

import importlib.util
import os
import struct
import tempfile
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "zxr_audible_test", os.path.join(ROOT, "tools", "zxr_audible_test.py"))
Z = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(Z)


CARDS = """\
 3 [AE9            ]: snd-hda-codec-c - Sound Blaster AE-9
                      Creative Labs Sound Blaster AE-9 at 0xf7204000 irq 24
 4 [ZxR            ]: SB-ZxR - Sound Blaster ZxR
                      Creative Labs Sound Blaster ZxR at 0xf7e04000 irq 98
"""


def node(i, media, **props):
    props.setdefault("alsa.id", "ZxR")
    return {"id": i, "type": "PipeWire:Interface:Node",
            "info": {"state": "idle", "props": {"media.class": media, **props},
                     "params": {}}}


def device(i, profiles, current):
    return {"id": i, "type": "PipeWire:Interface:Device",
            "info": {"props": {"media.class": "Audio/Device", "alsa.id": "ZxR",
                               "alsa.card_name": "Sound Blaster ZxR",
                               "device.name": "alsa_card.pci-0000_06_00.0"},
                     "params": {"EnumProfile": [{"index": n, "name": p}
                                                for n, p in enumerate(profiles)],
                                "Profile": [{"index": profiles.index(current),
                                             "name": current}]}}}


class ParseTest(unittest.TestCase):
    def test_cards(self):
        cards = Z.parse_cards(CARDS)
        self.assertEqual([c["index"] for c in cards], [3, 4])
        self.assertEqual(cards[1]["id"], "ZxR")
        self.assertIn("Sound Blaster ZxR", cards[1]["longname"])

    def test_picks_zxr_not_ae9(self):
        self.assertEqual(Z.zxr_card_from(Z.parse_cards(CARDS))["index"], 4)

    def test_name_only_fallback(self):
        cards = Z.parse_cards(" 7 [Generic]: HDA-Intel - Sound Blaster ZxR\n")
        self.assertEqual(Z.zxr_card_from(cards)["index"], 7)

    def test_amixer_enum(self):
        text = ("Simple mixer control 'Output Select',0\n"
                "  Capabilities: enum\n"
                "  Items: 'Headphones' 'Speakers' 'Direct Stereo'\n"
                "  Item0: 'Speakers'\n")
        self.assertEqual(Z.parse_amixer(text),
                         ("Speakers", ["Headphones", "Speakers", "Direct Stereo"]))


class ProfileTest(unittest.TestCase):
    NAMES = ["output:stereo-fallback+input:stereo-fallback",
             "basic:output:stereo-fallback+input:stereo-fallback",
             "output:stereo-fallback+output:optical_out+input:stereo-fallback",
             "output:direct-stereo+input:stereo-fallback",
             "basic:output:direct-stereo+input:stereo-fallback"]

    def test_direct_is_the_exact_profile(self):
        self.assertEqual(Z.pick_direct_profile(self.NAMES),
                         "output:direct-stereo+input:stereo-fallback")

    def test_direct_basic_fallback(self):
        names = [n for n in self.NAMES if n != "output:direct-stereo+input:stereo-fallback"]
        self.assertEqual(Z.pick_direct_profile(names),
                         "basic:output:direct-stereo+input:stereo-fallback")

    def test_no_direct_profile(self):
        self.assertIsNone(Z.pick_direct_profile(self.NAMES[:2]))

    def test_comparison_keeps_the_active_profile(self):
        self.assertEqual(
            Z.pick_comparison_profile(self.NAMES, self.NAMES[2]), self.NAMES[2])

    def test_comparison_from_direct_uses_stereo(self):
        self.assertEqual(
            Z.pick_comparison_profile(self.NAMES, self.NAMES[3]), self.NAMES[0])

    def test_comparison_from_direct_with_only_basic_stereo(self):
        names = ["basic:output:stereo-fallback+input:stereo-fallback"] + self.NAMES[3:]
        self.assertEqual(Z.pick_comparison_profile(names, names[1]), names[0])

    def test_is_direct(self):
        self.assertTrue(Z.is_direct_profile(self.NAMES[3]))
        self.assertTrue(Z.is_direct_profile(self.NAMES[4]))
        self.assertFalse(Z.is_direct_profile(self.NAMES[0]))


class NodesTest(unittest.TestCase):
    CARD = {"index": 4, "id": "ZxR"}

    def test_finds_device_and_prefers_direct_profile(self):
        names = ProfileTest.NAMES
        plain = device(55, names[:2], names[0])
        rich = device(56, names, names[0])
        self.assertEqual(Z.find_device([plain, rich], self.CARD)["id"], 56)

    def test_skips_ae9_nodes(self):
        ae9 = node(1, "Audio/Sink", **{"alsa.id": "AE9",
                                       "alsa.card_name": "Sound Blaster AE-9",
                                       "api.alsa.path": "hw:AE9,0"})
        self.assertIsNone(Z.find_sink([ae9], self.CARD))

    def test_skips_optical_and_virtual(self):
        main = node(2, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,0",
                                       "node.name": "alsa_output.pci-x.stereo-fallback",
                                       "node.description": "Analog Stereo"})
        direct = node(3, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,1",
                                         "node.name": "alsa_output.pci-x.direct-stereo",
                                         "node.description": "RCA Direct Stereo"})
        optical = node(4, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,4",
                                          "node.name": "alsa_output.pci-x.optical_out",
                                          "node.description": "Optical Out"})
        virtual = node(5, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,0",
                                          "node.name": "virtual",
                                          "node.virtual": "true"})
        self.assertEqual(Z.find_sink([optical, virtual, main, direct], self.CARD)["id"], 2)
        self.assertEqual(Z.find_sink([optical, direct], self.CARD)["id"], 3)

    def test_find_sink_follows_the_profile(self):
        main = node(2, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,0",
                                       "node.name": "sink-stereo"})
        direct = node(3, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,1",
                                         "node.name": "sink-direct"})
        self.assertEqual(
            Z.find_sink([main, direct], self.CARD, Z.STEREO_PROFILE)["id"], 2)
        self.assertEqual(
            Z.find_sink([main, direct], self.CARD, Z.DIRECT_PROFILE)["id"], 3)

    def test_sink_text(self):
        main = node(2, "Audio/Sink", **{"api.alsa.path": "hw:ZxR,0",
                                       "node.name": "sink", "node.description": "RCA Direct Stereo"})
        self.assertEqual(Z.sink_text(main), "sink (RCA Direct Stereo)")
        self.assertEqual(Z.sink_text(None), "(no ZxR sink)")


class VolumeTest(unittest.TestCase):
    def test_never_raises_the_volume(self):
        self.assertEqual(Z.quiet_volume(0.10, False), 0.10)
        self.assertEqual(Z.quiet_volume(0.90, False), Z.TEST_VOLUME)

    def test_muted_or_zero_gets_the_quiet_cap(self):
        self.assertEqual(Z.quiet_volume(0.90, True), Z.TEST_VOLUME)
        self.assertEqual(Z.quiet_volume(0.0, False), Z.TEST_VOLUME)
        self.assertEqual(Z.quiet_volume(None, False), Z.TEST_VOLUME)


class ToneTest(unittest.TestCase):
    def test_wav_is_short_quiet_stereo_440(self):
        with tempfile.TemporaryDirectory() as d:
            path = Z.make_tone(os.path.join(d, "tone.wav"))
            with wave.open(path) as w:
                self.assertEqual(w.getnchannels(), 2)
                self.assertEqual(w.getsampwidth(), 2)
                self.assertEqual(w.getframerate(), 48000)
                self.assertEqual(w.getnframes(), int(48000 * Z.TONE_SECONDS))
                frames = w.readframes(w.getnframes())
        samples = [abs(v) for v in struct.unpack(f"<{len(frames) // 2}h", frames)]
        self.assertGreater(max(samples), 1000)
        self.assertLessEqual(max(samples), int(Z.TONE_AMPLITUDE * 32767) + 2)


if __name__ == "__main__":
    unittest.main()
