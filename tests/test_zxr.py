# SPDX-License-Identifier: GPL-2.0-only
"""The Sound Blaster ZxR: detection, control mapping, scaling, pages and ctl.

The card is a run-time model (sbcommand/zxr.py), so these tests run against
tests/fixtures/zxr_controls.json with the fake sound tree.
"""

import copy
import io
import json
import errno
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

import support as S
from sbae9kit import ae9
from sbae9kit import mixer as alsa
from sbcommand import card as C, ctl, ddl, encoder, pages, pipewire, profiles, window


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
                (0x1102, 0x9999), "snd-hda-codec-creative", ("0p",))
        S.sound_cards(card)
        self.assertEqual(C.card_id(), "Generic")
        self.assertEqual(C.card_short(), "ZxR")
        self.assertEqual(C.board().source, "longname")

    def test_subsystem_fallback(self):
        card = ("Generic", "Unknown", "Unknown at 0xfbf04000 irq 46",
                (0x1102, 0x0033), "snd-hda-codec-creative", ("0p",))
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
        self.assertTrue(C.feature("encoder_51"))    # What U Hear is 5.1 in the 5.1 profile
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

    def test_scout_mode_is_named_scout_mode(self):
        # The fixture predates Scout Mode (driver 0.14.0); the real card has it.
        self.mixer.add_bool("Scout Mode", False)
        card = self.ctx.card
        self.assertEqual(C.control_name(C.SCOUT), "Scout Mode")
        self.assertTrue(card.has(C.SCOUT))
        self.assertTrue(card.set(C.SCOUT, True))
        self.assertTrue(card.get(C.SCOUT))
        self.assertTrue(card.set(C.SCOUT, False))
        self.assertFalse(card.get(C.SCOUT))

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

    def test_commander_profiles_and_presets_imported(self):
        # 24 menu profiles (the 25 files include BaseProfile, the fallback)
        self.assertEqual(len(profiles.COMMANDER_PROFILES), 24)
        names = [p["name"] for p in profiles.COMMANDER_PROFILES]
        self.assertNotIn("BaseProfile", names)
        g = profiles.find({"profiles": []}, "Gaming")
        self.assertEqual(g["fx"]["Surround"], (True, 67))
        self.assertEqual(g["fx"]["Crystalizer"], (True, 30))
        self.assertEqual(g["fx"]["Bass"], (True, 10))
        self.assertEqual(g["fx_hp"]["Smart Volume"], (True, 74))
        self.assertEqual(g["speaker"]["bass_xover"], 80)

    def test_profiles_have_the_zxr_presets(self):
        hw = profiles.hw_eq_presets()
        self.assertIn("New Age", hw)          # the driver's own table
        self.assertIn("Cinema", hw)           # Sound Blaster Command import
        self.assertIn("Rock", hw)
        self.assertNotIn("Custom", hw)
        # Commander curves (pre-gain + ten bands, dB)
        self.assertEqual(hw["Rock"], [0, 0, 0, 2, 1, 0, 3, 1, -1, 3, 3])
        hp = profiles.hw_eq_presets(headphones=True)
        self.assertEqual(hp["LeagueOfLegends"],
                         [0, -3, 0, -3, -4, -5, -1, -3, -2, 2, 0])
        # the driver's own preset survives with its 0.1 dB values
        self.assertEqual(hw["New Age"][2:5], [2.0, 2.0, 0])


class SpeakerSetupTest(ZxrCase):
    """Playback → Speaker Setup on the ZxR: the driver's speaker tuning plus
    the full-range front/rear pair switches."""

    def add_speaker_setup(self, cfg="5.1"):
        """The ZxR's speaker controls (driver 0.14.0's own ranges)."""
        m = self.mixer

        def add_int(name, lo, hi, value):
            m._add(name, value, type=alsa.TYPE_INTEGER, min=lo, max=hi, items=[])
        m.add_enum(C.SPEAKER_CFG, ["2.0", "2.1", "4.0", "4.1", "5.1"],
                   ["2.0", "2.1", "4.0", "4.1", "5.1"].index(cfg))
        m.add_bool(C.BASS_REDIRECT, False)
        add_int(C.BASS_XOVER, 10, 1000, 90)
        for ch in C.SPEAKER_CHANNELS:
            add_int(C.speaker_level(ch), -12, 12, 0)
            add_int(C.speaker_distance(ch), 0, 500, 0)
        m.add_bool(C.FULL_RANGE_FRONT, True)
        m.add_bool(C.FULL_RANGE_REAR, True)

    def setup_tab(self, cfg="5.1", direct=False):
        self.add_speaker_setup(cfg)
        if direct:
            C.set_direct(self.ctx.card, True)
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        return pg.setup

    def test_full_range_controls_write_and_follow_changes(self):
        st = self.setup_tab()
        self.assertFalse(st.full_range_row.isHidden())
        self.assertTrue(st.full_front.isVisible())
        self.assertTrue(st.full_rear.isVisible())
        self.assertTrue(st.full_front.isChecked())
        self.assertTrue(st.full_rear.isChecked())
        self.assertTrue(st.full_front.isEnabled())
        self.assertIn("Full-Range", st.full_front.toolTip())

        st.full_front.setChecked(False)
        self.assertFalse(self.card(C.FULL_RANGE_FRONT))
        self.mixer.external(C.FULL_RANGE_REAR, False)
        S.process(20)
        st.refresh()
        self.assertFalse(st.full_rear.isChecked())
        self.assertFalse(self.card(C.FULL_RANGE_REAR))

    def test_full_range_is_disabled_without_an_lfe_layout(self):
        st = self.setup_tab(cfg="2.0")
        self.assertFalse(st.full_range_row.isHidden())
        self.assertFalse(st.full_front.isEnabled())
        self.assertFalse(st.full_rear.isEnabled())
        self.assertIn("no sub", st.full_front.toolTip())

        self.mixer.external(C.SPEAKER_CFG, "5.1")
        S.process(20)
        st.refresh()
        self.assertTrue(st.full_front.isEnabled())
        self.assertTrue(st.full_rear.isEnabled())

    def test_full_range_is_disabled_in_direct_mode(self):
        st = self.setup_tab(cfg="5.1", direct=True)
        self.assertFalse(st.box.isEnabled())
        self.assertFalse(st.full_front.isEnabled())
        self.assertTrue(st.direct_banner.isVisible())

    def test_full_range_widgets_stay_hidden_without_the_controls(self):
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        self.assertTrue(pg.setup.full_range_row.isHidden())


class DbproInputTest(ZxrCase):
    """Recording → Other Input: the ZxR's DBpro optical and RCA inputs are
    PCM 3 and 6, and only exist while the driver sees the daughterboard."""

    @staticmethod
    def add_input(name, desc, device):
        props = {"node.name": name, "node.description": desc, "media.class": "Audio/Source",
                 "api.alsa.path": f"hw:ZxR,{device}", "alsa.id": "ZxR",
                 "alsa.driver_name": "SB-ZxR", "alsa.card_name": "Sound Blaster ZxR"}
        S.PW.objects.append({"id": 1200 + device, "type": "PipeWire:Interface:Node",
                             "info": {"state": "suspended", "props": props, "params": {}}})

    def other(self):
        self.snapshot()
        pg = self.page(pages.RecordingPage)
        pg.show_tab(pg.OTHER_TAB)
        S.process(20)
        return pg, {sec.key: sec for sec in pg.inputs}

    def test_dbpro_nodes_are_classified_by_the_zxr_pcms(self):
        self.add_input("alsa_input.pci-x.optical_in", "DBpro Optical In", 3)
        self.add_input("alsa_input.pci-x.line_in", "DBpro Rear RCA In", 6)
        n = pipewire.Nodes(S.PW.objects)
        self.assertEqual(n.optical_in["name"], "alsa_input.pci-x.optical_in")
        self.assertEqual(n.rear_rca["name"], "alsa_input.pci-x.line_in")
        self.assertEqual(ae9.input_kind(n.optical_in["props"]), "optical_in")
        self.assertEqual(ae9.input_kind(n.rear_rca["props"]), "rear_rca")

    def test_dbpro_inputs_are_named_and_shown(self):
        S.PCMS.update({3, 6})
        self.add_input("alsa_input.pci-x.optical_in", "DBpro Optical In", 3)
        self.add_input("alsa_input.pci-x.line_in", "DBpro Rear RCA In", 6)
        pg, secs = self.other()
        self.assertTrue(secs["optical_in"].isVisible())
        self.assertEqual(secs["optical_in"].name.text(), "DBpro Optical In")
        self.assertFalse(secs["optical_in"].rate_row.isVisible())   # fixed 48 kHz
        self.assertTrue(secs["rear_rca"].isVisible())
        self.assertEqual(secs["rear_rca"].name.text(), "DBpro Rear RCA In")
        self.assertTrue(secs["rear_rca"].meter_row.isVisible())
        self.assertFalse(pg.other_none.isVisible())

    def test_dbpro_inputs_hidden_without_the_daughterboard(self):
        # A stale PipeWire node must not keep the input visible when the
        # driver has no DBpro PCMs.
        self.add_input("alsa_input.pci-x.optical_in", "DBpro Optical In", 3)
        self.add_input("alsa_input.pci-x.line_in", "DBpro Rear RCA In", 6)
        self.assertFalse(C.has_dbpro())
        pg, secs = self.other()
        self.assertFalse(secs["optical_in"].isVisible())
        self.assertFalse(secs["rear_rca"].isVisible())
        self.assertTrue(pg.other_none.isVisible())
        self.assertIn("DBpro", pg.other_none.text())

    def test_dbpro_input_without_a_pipewire_node_is_named(self):
        S.PCMS.update({6})
        pg, secs = self.other()
        self.assertTrue(secs["rear_rca"].isVisible())
        self.assertEqual(secs["rear_rca"].title, "DBpro Rear RCA In")
        self.assertEqual(secs["rear_rca"].default_name, "DBpro Rear RCA In")
        self.assertIn("creative-zxr.conf", secs["rear_rca"].note.text())
        self.assertFalse(secs["optical_in"].isVisible())
        self.assertFalse(pg.other_none.isVisible())

    def test_optical_out_controls_follow_the_daughterboard(self):
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(2)
        pg.refresh()
        self.assertTrue(pg.optical_box.isHidden())
        self.assertTrue(pg.optical_missing.isVisible())
        self.assertIn("DBpro", pg.optical_missing.text())

        S.PLAYBACK_PCMS.update({4})          # the DBpro is present now
        pg.refresh()
        self.assertFalse(pg.optical_box.isHidden())
        self.assertEqual(pages.optical_out_name(), "DBpro Optical Out")
        self.assertIn("DBpro", pages.optical_tip())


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

    def test_scout_toggle(self):
        self.mixer.add_bool("Scout Mode", False)
        code, out = self.ctl("scout", "toggle")
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])
        self.assertTrue(self.card("Scout Mode"))
        code, out = self.ctl("scout", "toggle")
        self.assertTrue(out["ok"])
        self.assertFalse(self.card("Scout Mode"))

    def test_output_toggle_in_direct_reads_the_live_pin(self):
        self.ctl("direct", "1")
        self.assertEqual(self.ctl("output", "headphones")[1]["ok"], True)
        self.assertEqual(self.card(C.ZXR_DIRECT_OUTPUT), 0)
        code, out = self.ctl("output", "toggle")
        self.assertTrue(out["ok"])
        self.assertEqual(self.card(C.ZXR_DIRECT_OUTPUT), 1)   # Speakers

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
        rec, enc, out = encoder.commands("ac3", "alsa_input.x.what_u_hear_51", 6)
        self.assertIn("hw:ZxR,5", out)
        self.assertIn("5.1", enc)                       # 6-channel What U Hear
        self.assertIn("FL,FR,FC,LFE,RL,RR", rec)
        self.assertIn("ac3", enc)
        self.assertEqual(encoder.surround_profile(pipewire.Nodes()),
                         pipewire.SURROUND_DUPLEX)
        code, out = self.ctl("encoder", "off")
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])


class EncoderAutoProfileTest(ZxrCase):
    """AC-3/DTS switches the ZxR to 5.1 (never the AE-9), unless Direct
    Stereo is on, and puts the old profile back when the encoder stops."""

    NAME = "alsa_input.pci-0000_06_00.0.what_u_hear"

    def setUp(self):
        super().setUp()
        self._which = encoder.shutil.which
        encoder.shutil.which = lambda tool: "/usr/bin/" + tool
        self.addCleanup(setattr, encoder.shutil, "which", self._which)
        self._unit = encoder.UNIT_PATH
        encoder.UNIT_PATH = os.path.join(S._TMP, "systemd", encoder.UNIT)
        os.makedirs(os.path.dirname(encoder.UNIT_PATH), exist_ok=True)
        open(encoder.UNIT_PATH, "w").close()
        self.addCleanup(setattr, encoder, "UNIT_PATH", self._unit)
        self._script = ddl.script
        ddl.script = lambda: None                     # never the machine's bridge
        self.addCleanup(setattr, ddl, "script", self._script)
        S.PLAYBACK_PCMS.add(encoder.optical_pcm_device())
        S.PW.add_input(self.NAME, "ZxR What U Hear", 2, 996, False, True)

    def page(self):
        self.snapshot()
        return super().page(pages.EncoderPage)

    def test_zxr_switches_to_51_and_restores_on_stop(self):
        pg = self.page()
        self.assertEqual(S.PW.profile(), S.STEREO)
        pg.group.button(1).click()                    # AC-3
        self.assertEqual(S.PW.profile(), S.SURROUND)
        self.assertTrue(S.ENCODER["active"])
        self.assertEqual(self.ctx.settings["encoder_profile"], [S.STEREO, S.SURROUND])
        pg.group.button(0).click()                    # No Encoder
        self.assertFalse(S.ENCODER["active"])
        self.settle()
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def ctl(self, *args):
        with mock.patch.object(ctl.alsa, "Mixer", lambda idx: self.mixer), \
                mock.patch.object(ctl.Card, "close", lambda self: None):
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = ctl.main(list(args))
        return code, json.loads(buf.getvalue())

    def test_ctl_switches_and_restores_too(self):
        code, out = self.ctl("encoder", "ac3")
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(S.PW.profile(), S.SURROUND)
        code, out = self.ctl("encoder", "off")
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(S.PW.profile(), S.STEREO)

    def test_direct_stereo_skips_the_switch_and_encodes_2_0(self):
        self.mixer.external(C.ZXR_OUTPUT, 2)           # Direct Stereo
        pg = self.page()
        self.assertIsNone(encoder.surround_profile(pipewire.Nodes(), direct=True))
        pg.group.button(1).click()                    # AC-3
        self.assertEqual(S.PW.profile(), S.STEREO)    # 6 ch would kill the sink
        self.assertTrue(S.ENCODER["active"])
        self.assertIn("(stereo)", pg.status.text())
        self.assertIn("Direct Mode", pg.why.text())
        self.assertFalse(pg.surround_row.isVisible())
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_ctl_direct_stereo_also_skips_the_switch(self):
        self.mixer.external(C.ZXR_OUTPUT, 2)           # Direct Stereo
        code, out = self.ctl("encoder", "ac3")
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_missing_ffmpeg_does_not_switch_the_profile(self):
        S.ENCODER["ffmpeg"] = {"ac3"}                 # no DTS encoder
        pg = self.page()
        pg._pick(2)                                   # DTS
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIn("no DTS encoder", pg.why.text())
        self.assertFalse(S.ENCODER["active"])

    def digital(self):
        """Playback > Digital, with the driver's mirror switch present."""
        S.PLAYBACK_PCMS.add(C.OPTICAL_OUT_PCM)
        self.mixer.add_bool(C.OPTICAL_OUT, True)
        self.mixer.add_bool(C.OPTICAL_MIRROR, False)
        self.snapshot()
        pg = S.AppTestCase.page(self, pages.PlaybackPage)
        pg.show_tab(2)
        S.process(20)
        pg.refresh()
        return pg

    def test_existing_51_source_needs_no_profile_switch(self):
        S.PW.add_input("alsa_input.pci-0000_06_00.0.what_u_hear_51",
                       "ZxR What U Hear", 2, 995, False, True)
        pg = self.page()
        pg.group.button(1).click()                    # AC-3
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertTrue(S.ENCODER["active"])
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_output_only_profile_switches_and_restores_the_same_name(self):
        """The switch keeps an output-only profile output-only (18c)."""
        S.PW.set_profile("output:analog-stereo")
        pg = self.page()
        pg.group.button(1).click()                    # AC-3
        self.assertEqual(S.PW.profile(), "output:analog-surround-51")
        self.assertEqual(self.ctx.settings["encoder_profile"],
                         ["output:analog-stereo", "output:analog-surround-51"])
        pg.group.button(0).click()
        self.settle()
        self.assertEqual(S.PW.profile(), "output:analog-stereo")
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_digital_page_stop_restores(self):
        """Stopping from Playback > Digital is a stop path too (18a)."""
        pg = self.page()
        pg.group.button(1).click()                    # AC-3
        self.assertEqual(S.PW.profile(), S.SURROUND)
        digital = self.digital()
        digital._pick_plays(digital.plays.findData("own"))
        self.assertFalse(S.ENCODER["active"])
        self.settle()
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_ctl_optical_own_and_mirror_restore(self):
        """ctl optical own|mirror stop the encoder and restore (18a)."""
        for choice in ("own", "mirror"):
            with self.subTest(choice=choice):
                code, out = self.ctl("encoder", "ac3")
                self.assertEqual((code, out["ok"]), (0, True))
                self.assertEqual(S.PW.profile(), S.SURROUND)
                code, out = self.ctl("optical", choice)
                self.assertEqual((code, out["ok"]), (0, True))
                self.assertFalse(S.ENCODER["active"])
                self.assertEqual(S.PW.profile(), S.STEREO)
                self.assertIsNone(self.ctx.settings["encoder_profile"])

    def _hold_applier(self):
        """Keep one change unsettled so the next ones queue behind it."""
        from sbcommand.applier import Change
        self.ctx.applier.submit(Change("hold", "Hold", lambda: None, 10 ** 9))
        self.assertTrue(self.ctx.applier.busy)

    def _release_applier(self):
        self.ctx.applier._current.min_ms = 0

    def test_stop_while_the_switch_is_queued_leaves_stereo_and_no_pair(self):
        """18b: stop before the queued switch runs must cancel the start."""
        pg = self.page()
        self._hold_applier()
        pg.group.button(1).click()                    # AC-3, queued behind hold
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertFalse(S.ENCODER["active"])
        pg.group.button(0).click()                    # No Encoder, still queued
        self._release_applier()
        self.settle()
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertFalse(S.ENCODER["active"])
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_start_waits_for_a_queued_switch(self):
        pg = self.page()
        self._hold_applier()
        pg.group.button(1).click()                    # AC-3, queued behind hold
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertFalse(S.ENCODER["active"])
        self._release_applier()
        self.settle()
        self.assertEqual(S.PW.profile(), S.SURROUND)
        self.assertTrue(S.ENCODER["active"])
        self.assertEqual(self.ctx.settings["encoder_profile"], [S.STEREO, S.SURROUND])

    def test_stop_during_the_switch_settle_restores_after_it(self):
        """18b: the restore waits for the switch to settle, then puts it back."""
        pg = self.page()
        pg.group.button(1).click()                    # AC-3
        self.assertEqual(S.PW.profile(), S.SURROUND)
        self.assertTrue(self.ctx.applier.busy)        # still settling
        pg.group.button(0).click()                    # No Encoder, immediately
        self.assertFalse(S.ENCODER["active"])
        self.settle()
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_startup_reconciles_a_crashed_pair(self):
        """18d: a pair left by a crash is put back at startup, deliberately."""
        self.ctx.settings["encoder_profile"] = [S.STEREO, S.SURROUND]
        S.PW.set_profile(S.SURROUND)
        self.snapshot()
        self.assertTrue(self.ctx.reconcile_encoder_profile())
        self.settle()
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_startup_drops_a_pair_when_the_card_moved(self):
        self.ctx.settings["encoder_profile"] = [S.STEREO, S.SURROUND]
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.snapshot()
        self.assertFalse(self.ctx.reconcile_encoder_profile())
        self.assertEqual(S.PW.profile(), S.STEREO)
        self.assertIsNone(self.ctx.settings["encoder_profile"])

    def test_startup_keeps_the_pair_while_the_encoder_runs(self):
        self.ctx.settings["encoder_profile"] = [S.STEREO, S.SURROUND]
        S.PW.set_profile(S.SURROUND)
        S.ENCODER["active"] = True
        self.snapshot()
        self.assertFalse(self.ctx.reconcile_encoder_profile())
        self.assertEqual(S.PW.profile(), S.SURROUND)
        self.assertEqual(self.ctx.settings["encoder_profile"], [S.STEREO, S.SURROUND])

class MixerEndpointsTest(ZxrCase):
    """The Windows Mixer's other rows: Digital Out/In and What U Hear."""

    def add_node(self, media_class, name):
        base = next(o for o in S.PW.objects
                    if ((o.get("info") or {}).get("props") or {}).get("media.class") == media_class)
        node = copy.deepcopy(base)
        node["id"] = max(o["id"] for o in S.PW.objects) + 1
        node["info"]["props"]["node.name"] = name
        node["info"]["props"]["node.description"] = name
        S.PW.objects.append(node)
        return node

    def test_rows_follow_the_nodes(self):
        out = self.add_node("Audio/Sink", "alsa_output.ae9_optical")
        inn = self.add_node("Audio/Source", "alsa_input.ae9_optical")
        wuh = self.add_node("Audio/Source", "alsa_input.ae9_what_u_hear")
        self.ctx.pw.refresh()
        pg = self.page(pages.MixerPage)
        self.assertTrue(pg.digital_out.isEnabled())
        self.assertTrue(pg.digital_in.isEnabled())
        self.assertTrue(pg.what_u_hear.isEnabled())

        pg._endpoint_volume("optical_out", 0.5)
        self.assertIn(("wpctl", "set-volume", str(out["id"]), "0.125"), S.PW.calls)
        pg._endpoint_volume("optical_in", 1.0)
        self.assertIn(("wpctl", "set-volume", str(inn["id"]), "1.000"), S.PW.calls)
        pg._endpoint_mute("what_u_hear", True)
        self.assertIn(("wpctl", "set-mute", str(wuh["id"]), "1"), S.PW.calls)

    def test_rows_are_disabled_without_the_nodes(self):
        pg = self.page(pages.MixerPage)
        self.assertFalse(pg.digital_out.isEnabled())
        self.assertFalse(pg.digital_in.isEnabled())
        self.assertFalse(pg.what_u_hear.isEnabled())
        pg._endpoint_volume("optical_out", 0.5)     # no node: nothing happens
        pg._endpoint_mute("what_u_hear", True)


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
        S.PLAYBACK_PCMS.update({4})          # the DBpro optical out is present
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

    def test_600_ohm_is_live_and_only_enabled_on_headphones(self):
        pg = self.page(pages.PlaybackPage)
        card = pg.ctx.card
        C.set_output(card, "headphones")
        card.set(C.HP_GAIN, 1)
        pg.refresh()
        self.assertTrue(pg.hp_gain.isEnabled())
        self.assertEqual(pg.hp_gain.currentData(), 1)
        # The driver keeps the relay setting across output changes now: the
        # app must show the live value, not a remembered one, and disable it.
        C.set_output(card, "speakers")
        pg.refresh()
        self.assertTrue(pg.hp_gain.isVisible())
        self.assertFalse(pg.hp_gain.isEnabled())
        self.assertEqual(pg.hp_gain.currentData(), 1)
        self.assertEqual(card.get(C.HP_GAIN), 1)
        # A change from elsewhere (a driver reload, a profile, alsamixer) is
        # picked up on the next refresh.
        self.mixer.external(C.control_name(C.HP_GAIN), 0)
        pg._on_pw()
        self.assertEqual(pg.hp_gain.currentData(), 0)
        # Direct Stereo is not the ACM headphones output either.
        C.set_direct(card, True)
        pg.refresh()
        self.assertFalse(pg.hp_gain.isEnabled())

    def test_direct_radios_and_bottom_bar_follow_the_live_direct_output(self):
        pg = self.page(pages.PlaybackPage)
        card = pg.ctx.card
        C.set_output(card, "headphones")
        C.set_direct(card, True)
        pg.refresh()
        self.assertTrue(pg.r_hp.isChecked())        # the live Direct pin
        self.assertFalse(pg.r_spk.isChecked())

        # Something else (the driver, another app) changes the Direct pin.
        self.mixer.external(C.ZXR_DIRECT_OUTPUT, 1)
        S.process(20)
        pg.refresh()
        self.assertTrue(pg.r_spk.isChecked())
        self.assertEqual(self.card("Output Select"), 2)   # still Direct Stereo

        # The radio switches the Direct pin without leaving Direct.
        pg.r_hp.click()
        S.process(20)
        self.assertEqual(self.card(C.ZXR_DIRECT_OUTPUT), 0)
        self.assertEqual(self.card("Output Select"), 2)
        pg.refresh()
        self.assertTrue(pg.r_hp.isChecked())

        w = self.window()
        self.mixer.external(C.ZXR_DIRECT_OUTPUT, 1)
        w.refresh()
        self.assertTrue(w.output_switch.right())    # live Direct Output
        self.assertEqual(self.card("Output Select"), 2)
        w.output_switch.toggle()
        w.refresh()
        self.assertFalse(w.output_switch.right())
        self.assertEqual(self.card(C.ZXR_DIRECT_OUTPUT), 0)
        self.assertEqual(self.card("Output Select"), 2)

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
        S.PLAYBACK_PCMS.update({4})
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
