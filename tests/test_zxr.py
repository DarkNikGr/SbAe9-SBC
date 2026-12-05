# SPDX-License-Identifier: GPL-2.0-only
"""The Sound Blaster ZxR: detection, control mapping, scaling, pages and ctl.

The card is a run-time model (sbcommand/zxr.py), so these tests run against
tests/fixtures/zxr_controls.json with the fake sound tree.
"""

import io
import json
import errno
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

import support as S
from sbae9kit import ae9
from sbcommand import card as C, ctl, encoder, pages, pipewire, profiles, window


class ZxrCase(S.AppTestCase):
    def setup_card(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_LONGNAME[0] = S.ZXR_CARD[2]
        S.CARD_MODELS.clear()
        S.use_controls("zxr_controls.json")
        S.PARAMS.update({"version": "0.14.0"})


class DetectionTest(ZxrCase):
    def test_detection(self):
        self.assertEqual(C.card_id(), "ZxR")
        self.assertEqual(C.card_short(), "ZxR")
        self.assertEqual(C.card_hints(), ("ZxR", "Sound Blaster ZxR", "ZxR"))
        self.assertEqual(C.model().name, "Sound Blaster ZxR")
        self.assertEqual(C.board().subsystem, 0x0033)
        self.assertEqual(C.board().source, "card_id")
        self.assertTrue(C.board().model.provisional)
        self.assertEqual(C.for_card("Please connect a Sound Blaster AE-9."),
                         "Please connect a Sound Blaster ZxR.")

    def test_alternate_subsystem(self):
        S.sound_cards(S.ZXR_CARD_ALT)
        self.assertEqual(C.card_id(), "ZxR")

    def test_name_fallback(self):
        card = ("Generic", "Sound Blaster ZxR", "Creative Labs Sound Blaster ZxR at 0xfbf04000 irq 46",
                (0x1102, 0x9999), "snd-hda-codec-creative-ae9", ("0p",))
        S.sound_cards(card)
        self.assertEqual(C.card_id(), "Generic")
        self.assertEqual(C.card_short(), "ZxR")
        self.assertEqual(C.board().source, "longname")

    def test_subsystem_fallback(self):
        card = ("Generic", "Unknown", "Unknown at 0xfbf04000 irq 46",
                (0x1102, 0x0033), "snd-hda-codec-creative-ae9", ("0p",))
        S.sound_cards(card)
        self.assertEqual(C.card_short(), "ZxR")
        self.assertEqual(C.board().source, "subsys")

    def test_card_model_control_wins(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_MODELS.update({0: "Sound Blaster ZxR"})
        C.redetect()
        self.assertEqual(C.board().source, "card_model")

    def test_features(self):
        self.assertTrue(C.is_zxr())
        self.assertFalse(C.is_ae9())
        self.assertTrue(C.feature("direct_select"))
        self.assertTrue(C.feature("single_output"))
        self.assertTrue(C.single_output())
        self.assertTrue(C.feature("optical_out"))
        self.assertTrue(C.feature("optical_in"))
        self.assertTrue(C.feature("line_in"))
        self.assertTrue(C.feature("speaker_setup"))
        self.assertTrue(C.feature("scout"))
        self.assertTrue(C.feature("dsp_51_analog"))
        self.assertTrue(C.has_encoder())            # encoded on the PC to PCM 5
        self.assertEqual(C.feature("encoder_pcm"), 5)
        self.assertFalse(C.feature("encoder_51"))   # What U Hear is stereo
        self.assertFalse(C.has_native_dsd())
        self.assertFalse(C.has_head_unit())
        self.assertEqual(C.fixed_bits(), "24-bit")
        self.assertTrue(C.restarts_stream_on_direct())


class ControlMapTest(ZxrCase):
    def test_fixture_matches_the_real_card(self):
        """The fake fixture is the real card's control set (driver 0.14.0)."""
        card = self.ctx.card
        names = {c.name for c in card.all_controls()}
        self.assertEqual(len(names), 46)
        self.assertEqual(card.control(C.OUTPUT).items,
                         ["Headphones", "Speakers", "Direct Stereo"])
        self.assertEqual(card.control(C.ZXR_DIRECT_OUTPUT).items,
                         ["Headphones", "Speakers"])
        self.assertEqual(card.control(C.MASTER).max, 90)
        self.assertEqual(card.control(C.MASTER).count, 2)
        self.assertEqual(card.control(C.MIC_GAIN).max, 3)
        self.assertEqual(card.control(C.MIC).max, 99)
        self.assertEqual(card.control(C.EQ_CONTROLS[0]).min, -120)
        self.assertEqual(card.control(C.EQ_CONTROLS[0]).max, 120)
        self.assertEqual(card.items(C.EQ_PRESET),
                         ["Flat", "Acoustic", "Classical", "Country", "Dance", "Jazz",
                          "New Age", "Pop", "Rock", "Vocal", "Custom"])
        self.assertEqual(len(card.items(C.VC_MORPH)), 18)
        self.assertEqual(card.items(C.VC_MORPH)[5], "Deep Voice")
        self.assertFalse(card.has("Speaker Config"))
        self.assertFalse(card.has("Optical Out Playback Switch"))
        self.assertEqual(card.control("Card Model").items, ["Sound Blaster ZxR"])

    def test_names(self):
        self.assertEqual(C.control_name(C.OUTPUT), "Output Select")
        self.assertEqual(C.control_name(C.HP_GAIN), "ACM 600 Ohm Gain")
        self.assertEqual(C.control_name(C.VC), "Enable InFX Capture Switch")
        self.assertEqual(C.control_name(C.VC_MORPH), "Voice Morphing Preset Capture Enum")
        self.assertTrue(C.has_direct(self.ctx.card))
        self.assertEqual(C.direct_on(self.ctx.card), False)

    def test_output_select_by_name(self):
        card = self.ctx.card
        self.assertEqual(C.output_state(card), "speakers")
        self.assertEqual(C.set_output(card, "headphones"), 0)
        self.assertEqual(self.card("Output Select"), 0)
        self.assertEqual(C.output_state(card), "headphones")
        self.assertEqual(C.set_output(card, "speakers"), 0)
        self.assertEqual(self.card("Output Select"), 1)
        # Direct Stereo is Direct Mode internally, not a third output choice.
        self.assertEqual(C.set_direct(card, True), 0)
        self.assertEqual(self.card("Output Select"), 2)
        self.assertEqual(C.output_state(card), "direct")
        self.assertTrue(C.direct_on(card))

    def test_direct_remembers_the_output(self):
        card = self.ctx.card
        C.set_output(card, "headphones")
        self.assertEqual(C.set_direct(card, True), 0)
        self.assertEqual(self.card("Output Select"), 2)
        self.assertTrue(C.direct_on(card))
        self.assertEqual(C.last_output_state(), "headphones")
        self.assertEqual(C.shown_output(card), "headphones")   # not a third output
        self.assertEqual(C.playback_pcm(card), "pcm0p")   # PCM 0 plays Direct too
        self.assertEqual(C.playback_pcm(), "pcm0p")       # the open mixer
        self.assertEqual(C.set_direct(card, False), 0)
        self.assertEqual(self.card("Output Select"), 0)   # headphones came back
        self.assertFalse(C.direct_on(card))
        self.assertEqual(C.shown_output(card), "headphones")
        self.assertEqual(C.playback_pcm(card), "pcm0p")

    def test_master_scale(self):
        card = self.ctx.card
        self.assertEqual(card.master_max(), 90)
        self.assertEqual(C.master_raw_to_db(90, 90), 0)
        self.assertEqual(C.master_raw_to_db(0, 90), -90)
        self.assertEqual(C.master_pct_to_raw(1.0, 90), 90)
        self.assertAlmostEqual(C.master_raw_to_pct(90, 90), 1.0)

    def test_eq_scale(self):
        card = self.ctx.card
        self.assertEqual(C.eq_zero(), 0)
        self.assertAlmostEqual(C.eq_step(), 0.1)
        self.assertEqual(C.eq_raw_to_db(0), 0)
        self.assertEqual(C.eq_raw_to_db(120), 12)
        self.assertEqual(C.eq_raw_to_db(-120), -12)
        self.assertEqual(C.eq_db_to_raw(12), 120)
        card.set_eq_db([12] + [0] * 10)
        self.assertEqual(self.card("EQ Pre-gain Volume"), 120)
        self.assertEqual(card.eq_db()[0], 12)

    def test_failed_output_write_refreshes_from_the_card(self):
        card = mock.Mock()
        card.has.return_value = True
        card.items.return_value = ["Headphones", "Speakers", "Direct Stereo"]
        card.write.return_value = errno.EBUSY
        card.get.return_value = 2
        self.assertEqual(C.set_output(card, "headphones"), errno.EBUSY)
        card.get.assert_called_with(C.OUTPUT)
        card.changed.emit.assert_called_once_with(C.OUTPUT)

    def test_hp_gain_is_boolean(self):
        card = self.ctx.card
        self.assertTrue(C.hp_gain_boolean(card))
        self.assertEqual(C.hp_gain_choices(card),
                         [(0, "Low (0 dB)"), (1, "600 Ohm (ACM)")])
        self.assertTrue(card.set(C.HP_GAIN, 1))
        self.assertTrue(self.card("ACM 600 Ohm Gain"))
        self.assertTrue(card.set(C.HP_GAIN, 0))
        self.assertFalse(self.card("ACM 600 Ohm Gain"))

    def test_voice_morph_writes_switch_and_preset(self):
        card = self.ctx.card
        card.set(C.VC_MORPH, 5)
        writes = [w for w in self.mixer.writes if w[0].startswith("Voice Morphing")]
        self.assertEqual(writes[-2:], [("Voice Morphing Capture Switch", True),
                                       ("Voice Morphing Preset Capture Enum", 5)])
        self.assertEqual(card.get(C.VC_MORPH), 5)
        card.set(C.VC_MORPH, 0)
        self.assertFalse(self.card("Voice Morphing Capture Switch"))
        self.assertEqual(card.get(C.VC_MORPH), 0)

    def test_profiles_have_the_zxr_presets(self):
        hw = profiles.hw_eq_presets()
        self.assertIn("New Age", hw)
        self.assertNotIn("Cinema", hw)
        self.assertNotIn("Custom", hw)
        self.assertEqual(list(hw), ["Acoustic", "Classical", "Country", "Dance", "Flat",
                                    "Jazz", "New Age", "Pop", "Rock", "Vocal"])
        # read back from the real card: 0.1 dB steps, not the AE-9's whole dB
        self.assertEqual(hw["Classical"][2:5], [6.0, 6.0, 3.1])
        self.assertEqual(hw["Pop"][-1], 6.0)


class ProfileSwitchTest(ZxrCase):
    """The ZxR is one PipeWire output/sink: PCM 0 plays both the processed
    outputs and Direct Stereo, so Output Select must move without switching
    the card profile. The old per-PCM profile helpers stay for models without
    the single_output feature."""

    NAMES = ["output:stereo-fallback+input:stereo-fallback",
             "basic:output:stereo-fallback+input:stereo-fallback",
             "output:stereo-fallback+output:optical_out+input:stereo-fallback",
             "output:direct-stereo+input:stereo-fallback",
             "basic:output:direct-stereo+input:stereo-fallback"]

    class Node:
        def __init__(self, current):
            self.current = current
            self.sink = None

        def card_profiles(self):
            return ProfileSwitchTest.NAMES

        def card_profile(self):
            return self.current

        def refresh(self):
            pass

    def test_helpers_pick_the_matching_pcm(self):
        n = self.Node(self.NAMES[0])
        self.assertEqual(pipewire.zxr_direct_profile(n), self.NAMES[3])
        self.assertEqual(pipewire.zxr_stereo_profile(n), self.NAMES[0])
        n.current = self.NAMES[2]           # optical out: keep it when leaving
        self.assertEqual(pipewire.zxr_stereo_profile(n), self.NAMES[2])
        n.current = self.NAMES[3]
        self.assertTrue(pipewire.zxr_is_direct_profile(n.current))
        self.assertFalse(pipewire.zxr_is_direct_profile(self.NAMES[0]))
        # no creative-zxr.conf: nothing to switch
        empty = mock.Mock(card_profiles=lambda: [], card_profile=lambda: "off", sink=None)
        self.assertIsNone(pipewire.zxr_direct_profile(empty))

    def test_context_leaves_the_profile_alone(self):
        n = self.Node(self.NAMES[2])        # stereo + optical out
        switched = []

        def switch(nodes, name):
            switched.append(name)
            n.current = name
            return True

        pw = mock.Mock()
        pw.nodes = n
        with mock.patch.object(self.ctx, "pw", pw), \
                mock.patch.object(self.ctx, "switch_card_profile", side_effect=switch):
            self.ctx.set_direct(True)
            self.settle()
            self.assertEqual(n.current, self.NAMES[2])   # no profile move
            self.assertTrue(C.direct_on(self.ctx.card))
            self.assertEqual(self.card("Output Select"), 2)
            self.ctx.set_direct(False)
            self.settle()
            self.assertEqual(n.current, self.NAMES[2])
            self.assertFalse(C.direct_on(self.ctx.card))
            self.assertEqual(self.card("Output Select"), 1)   # speakers came back
        self.assertEqual(switched, [])

    def test_direct_off_returns_to_headphones_across_a_profile_switch(self):
        class N:
            def __init__(self):
                self.current = pipewire.SURROUND_DUPLEX
                self.sink = None
            def card_profiles(self):
                return [pipewire.STEREO_OUT + "+" + pipewire.STEREO_IN,
                        pipewire.SURROUND_DUPLEX]
            def card_profile(self):
                return self.current
            def can_switch_layout(self):
                return True
            def stream_layout(self):
                return "surround" if "surround-51" in self.current else "stereo"
            def refresh(self):
                pass

        n = N()
        pw = mock.Mock()
        pw.nodes = n
        with mock.patch.object(self.ctx, "pw", pw),                 mock.patch.object(self.ctx, "switch_card_profile") as switch:
            # ACP resets Output Select to Speakers when it recreates the card.
            def side_effect(nodes, name):
                n.current = name
                C.set_output(self.ctx.card, "speakers")
                return True
            switch.side_effect = side_effect
            C.set_output(self.ctx.card, "headphones")
            self.ctx.set_direct(True)
            self.settle()
            self.assertTrue(C.direct_on(self.ctx.card))
            self.assertEqual(C.last_output_state(), "headphones")
            self.ctx.set_direct(False)
            self.settle()
            self.assertFalse(C.direct_on(self.ctx.card))
            self.assertEqual(C.output_state(self.ctx.card), "headphones")
            self.assertEqual(C.last_output_state(), "headphones")

    def test_set_output_while_direct_is_read_only(self):
        n = self.Node(self.NAMES[2])        # stereo + optical out
        switched = []

        def switch(nodes, name):
            switched.append(name)
            n.current = name
            return True

        pw = mock.Mock()
        pw.nodes = n
        with mock.patch.object(self.ctx, "pw", pw), \
                mock.patch.object(self.ctx, "switch_card_profile", side_effect=switch):
            self.ctx.set_direct(True)
            self.settle()
            self.assertEqual(self.card("Output Select"), 2)
            self.ctx.set_output("speakers")
            self.settle()
            self.assertEqual(self.card("Output Select"), 2)   # still Direct Stereo
            self.ctx.set_direct(False)
            self.settle()
        self.assertEqual(self.card("Output Select"), 1)       # speakers came back
        self.assertEqual(n.current, self.NAMES[2])            # optical out left alone
        self.assertEqual(switched, [])


class PipeWireTest(ZxrCase):
    def test_driver_name_is_accepted(self):
        props = {"node.name": "alsa_output.pci-0000_06_00.0.analog-stereo",
                 "api.alsa.path": "hw:ZxR,0", "alsa.id": "ZxR",
                 "alsa.driver_name": "SB-ZxR", "media.class": "Audio/Sink"}
        self.assertTrue(pipewire._is_ae9(props))

    def test_numeric_path_with_zxr_driver(self):
        props = {"node.name": "alsa_output.pci-0000_06_00.0.analog-stereo",
                 "api.alsa.path": "hw:1,0", "alsa.card": "1",
                 "alsa.driver_name": "SB-ZxR", "media.class": "Audio/Sink"}
        self.assertTrue(pipewire._is_ae9(props))
        self.assertEqual(ae9.output_kind(props), "main")

    def test_inputs_and_optical(self):
        u = {"api.alsa.path": "hw:ZxR,2", "alsa.driver_name": "SB-ZxR",
             "node.name": "alsa_input.pci-0000_06_00.0.what_u_hear"}
        self.assertEqual(ae9.input_kind(u), "what_u_hear")
        o = {"api.alsa.path": "hw:ZxR,4", "alsa.driver_name": "SB-ZxR",
             "node.name": "alsa_output.pci-0000_06_00.0.optical_out"}
        self.assertEqual(ae9.output_kind(o), "optical_out")

    def test_nodes(self):
        def node(i, cls, name, desc, path):
            props = {"node.name": name, "node.description": desc, "media.class": cls,
                     "api.alsa.path": path, "alsa.id": "ZxR",
                     "alsa.driver_name": "SB-ZxR", "alsa.card_name": "Sound Blaster ZxR"}
            return {"id": i, "type": "PipeWire:Interface:Node",
                    "info": {"state": "idle", "props": props, "params": {}}}
        objs = [node(1, "Audio/Sink", "alsa_output.pci-x.analog-stereo", "ZxR ACM", "hw:ZxR,0"),
                node(2, "Audio/Source", "alsa_input.pci-x.analog-stereo", "ZxR Mic", "hw:ZxR,0"),
                node(3, "Audio/Source", "alsa_input.pci-x.what_u_hear", "ZxR What U Hear", "hw:ZxR,2"),
                node(4, "Audio/Sink", "alsa_output.pci-x.optical_out", "Sound Blaster ZxR DBpro Optical Out", "hw:ZxR,4")]
        n = pipewire.Nodes(objs)
        self.assertEqual(n.sink["description"], "ZxR ACM")
        self.assertEqual(n.what_u_hear["description"], "ZxR What U Hear")
        self.assertEqual(n.optical_out["description"], "Sound Blaster ZxR DBpro Optical Out")


class CtlTest(ZxrCase):
    def setUp(self):
        super().setUp()
        p1 = mock.patch.object(ctl.alsa, "Mixer", lambda idx: self.mixer)
        p2 = mock.patch.object(ctl.Card, "close", lambda self: None)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def ctl(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ctl.main(list(args))
        return code, json.loads(buf.getvalue())

    def test_status(self):
        code, st = self.ctl("status")
        self.assertEqual(code, 0)
        self.assertEqual(st["card"], "ZxR")
        self.assertEqual(st["card_name"], "Sound Blaster ZxR")
        self.assertTrue(st["has_direct"])
        self.assertFalse(st["direct"])
        self.assertEqual(st["output"], "speakers")
        self.assertIn(192000, st["rates"])
        self.assertNotIn(384000, st["rates"])
        self.assertNotIn(176400, st["rates"])
        self.assertEqual(st["depth_fixed"], "24-bit")

    def test_direct_and_output(self):
        self.assertEqual(self.ctl("direct", "1")[1]["ok"], True)
        self.assertEqual(self.card("Output Select"), 2)
        # Direct has its own output pin; switch it without leaving Direct.
        code, out = self.ctl("output", "speakers")
        self.assertTrue(out["ok"])
        self.assertEqual(self.card("Direct Output"), 1)
        self.assertEqual(self.card("Output Select"), 2)   # still Direct Stereo
        code, st = self.ctl("status")
        self.assertTrue(st["direct"])
        self.assertEqual(st["output"], "speakers")   # live Direct pin
        self.assertEqual(self.ctl("output", "headphones")[1]["ok"], True)
        self.assertEqual(self.card("Direct Output"), 0)
        self.assertEqual(self.card("Output Select"), 2)
        self.assertEqual(self.ctl("direct", "0")[1]["ok"], True)
        self.assertFalse(self.ctl("status")[1]["direct"])
        self.assertEqual(self.ctl("output", "speakers")[1]["ok"], True)
        self.assertEqual(self.card("Output Select"), 1)
        code, out = self.ctl("output", "direct")
        self.assertFalse(out["ok"])
        self.assertIn("speakers or headphones", out["error"])
        self.assertEqual(self.card("Output Select"), 1)
        self.assertEqual(self.ctl("output", "headphones")[1]["ok"], True)
        self.assertEqual(self.card("Output Select"), 0)

    def test_rates_are_the_zxr_set(self):
        self.assertTrue(self.ctl("rate", "192000")[1]["ok"])
        code, out = self.ctl("rate", "384000")
        self.assertFalse(out["ok"])
        self.assertIn("doesn't play", out["error"])

    def test_depth_is_fixed(self):
        code, out = self.ctl("depth", "1")
        self.assertFalse(out["ok"])
        self.assertIn("24-bit", out["error"])

    def test_playing_reads_pcm0p_in_direct(self):
        proc = os.path.join(C.ae9.boards.ROOT, "proc", "asound", "ZxR",
                            "pcm0p", "sub0")
        os.makedirs(proc, exist_ok=True)
        with open(os.path.join(proc, "hw_params"), "w") as f:
            f.write("rate: 48000\nchannels: 2\nformat: S32_LE\n")
        self.ctl("direct", "1")
        code, st = self.ctl("status")
        self.assertTrue(st["playing"])

    def test_direct_does_not_move_the_zxr_profile(self):
        with mock.patch.object(ctl.pipewire, "switch_zxr_output") as switch:
            self.ctl("direct", "1")
            self.ctl("output", "speakers")
        switch.assert_not_called()

    def test_encoder_uses_the_passthrough_pcm(self):
        """The ZxR encodes on the PC like the AE-9, but to PCM 5: the driver,
        not the PCM 4 IEC958 control, marks that stream non-audio."""
        self.assertEqual(encoder.optical_pcm(), "hw:ZxR,5")
        self.assertTrue(encoder.driver_sets_nonaudio())
        self.assertTrue(encoder.set_nonaudio(True))     # leaves PCM 4's flag alone
        rec, enc, out = encoder.commands("ac3", "alsa_input.x.what_u_hear", 2)
        self.assertIn("hw:ZxR,5", out)
        self.assertIn("stereo", enc)                    # no 6-channel What U Hear
        self.assertIn("ac3", enc)
        self.assertIsNone(encoder.surround_profile(pipewire.Nodes()))
        code, out = self.ctl("encoder", "off")
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])


class UiTest(ZxrCase):
    def test_title_and_nav(self):
        w = self.window()
        self.assertEqual(w.windowTitle(), "Sound Blaster Command — ZxR")
        self.assertEqual(w.device_name.text(), "ZxR")
        offered = {e[0] for e in window.NAV if e and window.page_offered(e)}
        self.assertIn("Encoder", offered)          # AC-3/DTS on the PC, 2.0
        self.assertIn("Scout Mode", offered)
        self.assertIn("Playback", offered)
        self.assertIn("Equalizer", offered)
        self.assertFalse(w.direct_switch.isHidden())
        self.assertTrue(w.vol.btn.isHidden())

    def test_playback_tabs_and_controls(self):
        pg = self.page(pages.PlaybackPage)
        self.assertFalse(pg.tab_bar.buttons[1].isHidden())   # Speaker Setup
        self.assertTrue(pg.filters_box.isHidden())           # DAC filters
        self.assertTrue(pg.spk_cfg.isHidden())               # Speaker Config
        self.assertTrue(pg.optical.isHidden())               # always-on optical
        self.assertFalse(pg.optical_box.isHidden())
        self.assertEqual(len(pg.group.buttons()), 2)         # Speakers / Headphones
        self.assertFalse(hasattr(pg, "r_direct"))            # Direct is a switch
        self.assertFalse(pg.direct.isHidden())
        self.assertEqual([pg.hp_gain.itemText(i) for i in range(pg.hp_gain.count())],
                         ["Low (0 dB)", "600 Ohm (ACM)"])

    def test_600_ohm_switches_to_headphones_without_lowering_master(self):
        pg = self.page(pages.PlaybackPage)
        card = pg.ctx.card
        C.set_output(card, "speakers")
        card.set(C.MASTER, 76)
        pg._set_hp_gain(1)
        self.assertEqual(C.output_state(card), "headphones")
        self.assertTrue(card.get(C.HP_GAIN))
        self.assertEqual(card.get(C.MASTER), 76)   # a relay, not a gain boost

    def test_direct_switch_writes_the_control_and_keeps_two_outputs(self):
        pg = self.page(pages.PlaybackPage)
        C.set_output(pg.ctx.card, "headphones")
        pg.refresh()
        self.assertTrue(pg.r_hp.isChecked())

        pg.direct.setChecked(True)
        self.settle()
        self.assertEqual(self.card("Output Select"), 2)
        self.assertTrue(pg.direct.isChecked())
        pg.refresh()
        self.assertTrue(pg.r_hp.isChecked())      # shows the live Direct pin
        self.assertFalse(pg.r_spk.isChecked())
        self.assertTrue(pg.r_spk.isEnabled())     # Direct Output can switch
        self.assertTrue(pg.r_hp.isEnabled())
        pg.ctx.set_output("speakers")
        pg.refresh()
        self.assertTrue(pg.r_spk.isChecked())
        self.assertEqual(self.card("Direct Output"), 1)
        self.assertEqual(self.card("Output Select"), 2)   # still Direct
        pg.ctx.set_output("headphones")
        pg.refresh()
        self.assertTrue(pg.r_hp.isChecked())
        self.assertEqual(self.card("Direct Output"), 0)
        self.assertEqual(self.card("Output Select"), 2)

        pg.direct.setChecked(False)
        self.settle()
        self.assertEqual(self.card("Output Select"), 0)
        self.assertFalse(pg.direct.isChecked())
        pg.refresh()
        self.assertTrue(pg.r_hp.isChecked())
        self.assertTrue(pg.r_spk.isEnabled())
        self.assertTrue(pg.r_hp.isEnabled())

    def test_bottom_bar_keeps_two_outputs_while_direct(self):
        w = self.window()
        C.set_output(self.ctx.card, "headphones")
        C.set_direct(self.ctx.card, True)
        w.refresh()
        self.assertFalse(w.output_switch.right())   # headphones
        self.assertTrue(w.output_switch.isEnabled())   # Direct Output can switch
        self.assertFalse(w.direct_switch.right())   # Direct on
        self.assertTrue(w.direct_switch.isVisibleTo(w))
        w.output_switch.toggle()
        w.refresh()
        self.assertTrue(w.output_switch.right())    # speakers
        self.assertEqual(self.card("Direct Output"), 1)
        self.assertEqual(self.card("Output Select"), 2)   # still Direct
        w.output_switch.toggle()
        w.refresh()
        self.assertFalse(w.output_switch.right())   # headphones
        self.assertEqual(self.card("Direct Output"), 0)
        C.set_direct(self.ctx.card, False)
        w.refresh()
        self.assertTrue(w.output_switch.isEnabled())
        self.assertFalse(w.output_switch.right())   # headphones restored

    def test_digital_names_the_zxr(self):
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(2)
        pg.refresh()
        self.assertIn("ZxR", pg.optical_lbl.text() or pg.optical_note.text())

    def test_voice_clarity(self):
        pg = self.page(pages.RecordingPage)
        self.assertFalse(pg.vc.master.isHidden())
        self.assertTrue(pg.vc.miceq.isHidden())       # no Mic EQ on the ZxR
        self.assertFalse(pg.vc.morph_title.isHidden())  # switch + preset
        for name, (sw, t) in pg.vc.fx.items():
            self.assertFalse(sw.isHidden(), name)
        self.assertTrue(pg.inputs[0].isHidden())      # no optical in
        self.assertTrue(pg.inputs[2].isHidden())      # no rear RCA

    def test_mixer(self):
        pg = self.page(pages.MixerPage)
        self.assertEqual(pg.out_name.text(), "Speakers")
        self.assertTrue(pg.master.btn.isHidden())
        C.set_output(pg.ctx.card, "headphones")
        C.set_direct(pg.ctx.card, True)
        pg.refresh()
        self.assertEqual(pg.out_name.text(), "Headphones")   # not Direct Stereo
        C.set_direct(pg.ctx.card, False)
        pg.refresh()
        self.assertEqual(pg.out_name.text(), "Headphones")

    def test_settings(self):
        pg = self.page(pages.SettingsPage)
        self.assertTrue(pg.dsd_box.isHidden())
        self.assertTrue(pg.phantom_box.isHidden())
        self.assertIn("5.1 rates", pg.info.text())
        self.assertNotIn("Driver options", pg.info.text())   # the AE-9's module options
        self.assertIn("24", pg.info.text())


if __name__ == "__main__":
    unittest.main()
