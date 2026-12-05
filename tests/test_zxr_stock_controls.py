# SPDX-License-Identifier: GPL-2.0-only
"""ZxR: the Windows panel's CrystalVoice levels and its five stock profiles.

The ZxR driver exposes the Noise Reduction, Smart Volume and Voice Focus
levels; the panel's stock profiles also carry the mic chain and bass
management, all of which the app now saves and applies.
"""

import unittest

import support as S
from sbae9kit import mixer as alsa
from sbcommand import card as C, pages, profiles


class ZxrCase(S.AppTestCase):
    def setup_card(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_LONGNAME[0] = S.ZXR_CARD[2]
        S.CARD_MODELS.clear()
        S.use_controls("zxr_controls.json")
        S.PARAMS.update({"version": "0.14.0"})


class VoiceClarityLevelsTest(ZxrCase):
    """The three levels the Windows panel puts next to the effect switches."""

    def setUp(self):
        super().setUp()
        self.mixer.external(C.control_name(C.VC), True)
        self.mixer.external(C.VC_NR, True)
        self.mixer.external(C.VC_SVM, True)
        self.mixer.external(C.VC_FOCUS, True)

    def tab(self):
        pg = self.page(pages.RecordingPage)
        pg.show_tab(1)
        pg.refresh()
        return pg.vc

    def slider(self, vc, name):
        return vc.levels[name][0]

    def test_ranges_come_from_the_card(self):
        vc = self.tab()
        nr = self.slider(vc, C.VC_NR)
        svm = self.slider(vc, C.VC_SVM)
        focus = self.slider(vc, C.VC_FOCUS)
        self.assertEqual((nr.minimum(), nr.maximum()), (0, 100))
        self.assertEqual((svm.minimum(), svm.maximum()), (0, 100))
        self.assertEqual((focus.minimum(), focus.maximum()), (20, 180))
        self.assertEqual(nr.value(), 10)
        self.assertEqual(svm.value(), 74)
        self.assertEqual(focus.value(), 20)
        self.assertEqual(vc.levels[C.VC_FOCUS][1].text(), "20°")

    def test_each_level_writes_its_control(self):
        vc = self.tab()
        self.slider(vc, C.VC_NR).setValue(55)
        self.assertIn((C.VC_NR_VOL, 55), self.mixer.writes)
        self.assertEqual(vc.levels[C.VC_NR][1].text(), "55")
        self.slider(vc, C.VC_SVM).setValue(33)
        self.assertIn((C.VC_SVM_VOL, 33), self.mixer.writes)
        self.slider(vc, C.VC_FOCUS).setValue(90)
        self.assertIn((C.VC_FOCUS_VOL, 90), self.mixer.writes)
        self.assertEqual(vc.levels[C.VC_FOCUS][1].text(), "90°")

    def test_levels_follow_a_change_from_elsewhere(self):
        vc = self.tab()
        self.mixer.external(C.VC_SVM_VOL, 41)
        S.process(20)
        vc.refresh()
        self.assertEqual(self.slider(vc, C.VC_SVM).value(), 41)
        self.assertEqual(vc.levels[C.VC_SVM][1].text(), "41")

    def test_levels_are_disabled_with_their_effect(self):
        vc = self.tab()
        self.assertTrue(self.slider(vc, C.VC_NR).isEnabled())
        self.mixer.external(C.VC_NR, False)
        S.process(20)
        vc.refresh()
        self.assertFalse(self.slider(vc, C.VC_NR).isEnabled())
        self.assertTrue(self.slider(vc, C.VC_SVM).isEnabled())

    def test_focus_switch_is_shown(self):
        vc = self.tab()
        self.assertTrue(vc.fx[C.VC_FOCUS][0].isVisible())
        vc.fx[C.VC_FOCUS][0].setChecked(False)
        self.assertIn((C.VC_FOCUS, False), self.mixer.writes)


class VoiceClarityLevelsMissingTest(S.AppTestCase):
    """A card with the effect switches but no level controls hides the sliders."""

    def setUp(self):
        super().setUp()
        for name in (C.VC, C.VC_NR, C.VC_SVM, C.VC_FOCUS):
            self.mixer.add_bool(name, True)

    def test_sliders_stay_hidden(self):
        pg = self.page(pages.RecordingPage)
        pg.show_tab(1)
        pg.refresh()
        vc = pg.vc
        self.assertFalse(vc.fx[C.VC_NR][0].isHidden())
        for name in (C.VC_NR, C.VC_SVM, C.VC_FOCUS):
            self.assertTrue(vc.levels[name][0].isHidden())
            self.assertTrue(vc.levels[name][1].isHidden())


class StockProfilesTest(ZxrCase):
    """Creative's five shipped game profiles, values from Profile/*.xml."""

    NAMES = ["Adventure and Action", "Driving Simulation", "Fatal1ty",
             "First Person Shooter", "Real Time Strategy"]

    def setUp(self):
        super().setUp()
        m = self.mixer
        m.add_bool(C.BASS_REDIRECT, True)
        m._add(C.BASS_XOVER, 90, type=alsa.TYPE_INTEGER, min=10, max=1000, items=[])
        m.add_bool(C.BASS_SUB_BOOST, True)

    def test_they_are_zxr_builtins(self):
        settings = {"profiles": []}
        names = [p["name"] for p in profiles.all_profiles(settings)]
        for name in self.NAMES:
            self.assertIn(name, names)
        self.assertEqual(self.NAMES,
                         [p["name"] for p in profiles.STOCK_ZXR])
        self.assertIsNotNone(profiles.find(settings, "Fatal1ty"))

    def test_values_are_the_panels(self):
        fatal = profiles.find({"profiles": []}, "Fatal1ty")
        self.assertTrue(fatal["fx"]["Surround"][0])
        self.assertEqual(fatal["fx"]["Surround"][1], 10)
        self.assertEqual(fatal["fx"]["Crystalizer"], [True, 38])
        self.assertEqual(fatal["fx"]["Bass"], [False, 50])
        self.assertEqual(fatal["fx"]["Smart Volume"], [True, 80])
        self.assertEqual(fatal["fx"]["Dialog Plus"], [False, 50])
        self.assertEqual(fatal["eq"], [0, 4, 4, -2, 0, 0, 0, 2, 2, 4, 2])
        self.assertTrue(fatal["eq_on"])
        self.assertEqual(fatal["mic"],
                         {"nr": True, "aec": False, "svm": True, "svm_level": 74,
                          "focus": False, "focus_width": 30, "morph": 0})
        self.assertEqual(fatal["speaker"],
                         {"bass_redirect": False, "bass_xover": 80, "sub_boost": False})
        self.assertEqual(fatal["xbass_crossover"], 80)

    def test_apply_writes_the_effects_the_mic_and_bass_management(self):
        self.ctx.card.apply(profiles.find({"profiles": []}, "Fatal1ty"))
        self.assertEqual(self.card("FX Surround Volume"), 10)
        self.assertTrue(self.card("FX Surround Switch"))
        self.assertEqual(self.card("FX Crystalizer Volume"), 38)
        self.assertEqual(self.card("FX Smart Volume Volume"), 80)
        self.assertFalse(self.card("FX Dialog Plus Switch"))
        self.assertFalse(self.card("FX Bass Switch"))
        self.assertEqual(self.card("FX Bass Crossover (10 Hz)"), 8)
        self.assertTrue(self.card("Noise Reduction Capture Switch"))
        self.assertFalse(self.card("Acoustic Echo Cancellation Capture Switch"))
        self.assertTrue(self.card("Mic Smart Volume Capture Switch"))
        self.assertEqual(self.card("Mic Smart Volume Capture Volume"), 74)
        self.assertFalse(self.card("Voice Focus Capture Switch"))
        self.assertEqual(self.card("Voice Focus Capture Volume"), 30)
        self.assertFalse(self.card("Voice Morphing Capture Switch"))
        self.assertFalse(self.card(C.BASS_REDIRECT))
        self.assertEqual(self.card(C.BASS_XOVER), 80)
        self.assertFalse(self.card(C.BASS_SUB_BOOST))
        self.assertTrue(self.card(C.EQ_ON))
        self.assertEqual(self.card("EQ 31Hz Volume"), 40)
        self.assertEqual(self.card("EQ 62Hz Volume"), 40)
        self.assertEqual(self.card("EQ 125Hz Volume"), -20)
        self.assertEqual(self.card("EQ 250Hz Volume"), 0)

    def test_a_stock_profile_matches_the_card_after_applying_it(self):
        prof = profiles.find({"profiles": []}, "First Person Shooter")
        self.ctx.card.apply(prof)
        self.assertTrue(profiles.matches(prof, self.ctx.card.snapshot()))

    def test_snapshot_stores_the_mic_chain(self):
        self.mixer.external(C.control_name(C.VC), True)
        self.mixer.external(C.VC_NR_VOL, 30)
        self.mixer.external(C.VC_SVM_VOL, 60)
        self.mixer.external(C.VC_FOCUS, True)
        self.mixer.external(C.VC_FOCUS_VOL, 45)
        self.mixer.external(C.ZXR_VC_MORPH_SW, True)
        self.mixer.external(C.ZXR_VC_MORPH, 5)
        snap = self.ctx.card.snapshot()
        self.assertEqual(snap["mic"]["nr_level"], 30)
        self.assertEqual(snap["mic"]["svm_level"], 60)
        self.assertTrue(snap["mic"]["focus"])
        self.assertEqual(snap["mic"]["focus_width"], 45)
        self.assertEqual(snap["mic"]["morph"], 5)
        self.assertIn("bass_redirect", snap["speaker"])


class SbxStockProfileTest(ZxrCase):
    """Picking a Creative stock profile on the SBX Profile page applies it."""

    def test_pick_applies_and_records_the_profile(self):
        pg = self.page(pages.SbxPage)
        pg.pick("Fatal1ty")
        self.assertEqual(self.ctx.settings["active_profile"], "Fatal1ty")
        self.assertEqual(self.card("FX Surround Volume"), 10)
        self.assertTrue(self.card("Mic Smart Volume Capture Switch"))
        self.assertEqual(self.card("Mic Smart Volume Capture Volume"), 74)
        self.assertIn("Fatal1ty", [pg.combo.itemText(k) for k in range(pg.combo.count())])


class StockProfilesAE9Test(S.AppTestCase):
    """Creative's Z-Series stock profiles are not offered on other cards."""

    def test_not_on_an_ae9(self):
        settings = {"profiles": []}
        names = [p["name"] for p in profiles.all_profiles(settings)]
        self.assertNotIn("Fatal1ty", names)
        self.assertIsNone(profiles.find(settings, "Fatal1ty"))
        self.assertIn("Default", names)


if __name__ == "__main__":
    unittest.main()
