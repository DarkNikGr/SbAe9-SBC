# SPDX-License-Identifier: GPL-2.0-only
"""ZxR profiles carry the wave-6 Mic EQ and speaker polarity state.

The keys are additive: profiles saved before wave 6, and Creative's stock
profiles (whose XML has no Mic EQ or polarity values), leave those controls
alone when applied. The controls exist only on the ZxR, so another card's
snapshot never stores them and another card's apply never writes them even
if a profile is copied over.
"""

import unittest

import support as S
from sbae9kit import mixer as alsa
from sbcommand import card as C, profiles

GAINS = [-120, -30, 0, 10, 25, 30, 60, 120]


class ZxrCase(S.AppTestCase):
    def setup_card(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_LONGNAME[0] = S.ZXR_CARD[2]
        S.CARD_MODELS.clear()
        S.use_controls("zxr_controls.json")
        S.PARAMS.update({"version": "0.14.0"})

    def add_wave6_controls(self):
        m = self.mixer
        m.add_bool(C.MIC_EQ_SW, False)
        for i in range(C.MIC_EQ_BAND_COUNT):
            m._add(C.mic_eq_band(i), 0, type=alsa.TYPE_INTEGER,
                   min=-120, max=120, items=[])
        for ch in C.SPEAKER_CHANNELS:
            m.add_bool(C.speaker_polarity(ch), False)

    def set_wave6_values(self, gains=GAINS, eq_on=True, inverted=("Front L", "Rear R")):
        self.mixer.external(C.control_name(C.VC), True)
        self.mixer.external(C.MIC_EQ_SW, eq_on)
        for i, gain in enumerate(gains):
            self.mixer.external(C.mic_eq_band(i), gain)
        for ch in C.SPEAKER_CHANNELS:
            self.mixer.external(C.speaker_polarity(ch), ch in inverted)


class ProfileWave6Test(ZxrCase):
    def setUp(self):
        super().setUp()
        self.add_wave6_controls()

    def test_snapshot_has_the_switch_band_gains_and_six_polarity_switches(self):
        self.set_wave6_values()
        snap = self.ctx.card.snapshot()
        self.assertTrue(snap["mic"]["eq_sw"])
        self.assertEqual(snap["mic"]["eq"], GAINS)
        self.assertEqual(snap["speaker"]["polarity"],
                         {ch: ch in ("Front L", "Rear R") for ch in C.SPEAKER_CHANNELS})

    def test_save_change_and_apply_restores_every_value(self):
        self.set_wave6_values()
        snap = self.ctx.card.snapshot()
        settings = {"profiles": []}
        prof = profiles.save_user(settings, "Mic EQ test", snap)

        # Move every wave-6 value away, then apply the saved profile.
        self.set_wave6_values([0] * 8, eq_on=False, inverted=("Center", "Sub"))
        self.assertFalse(profiles.matches(prof, self.ctx.card.snapshot()))
        self.ctx.card.apply(prof)
        after = self.ctx.card.snapshot()
        self.assertEqual(after["mic"]["eq_sw"], snap["mic"]["eq_sw"])
        self.assertEqual(after["mic"]["eq"], GAINS)
        self.assertEqual(after["speaker"]["polarity"], snap["speaker"]["polarity"])
        self.assertTrue(profiles.matches(prof, after))

    def test_missing_keys_leave_the_controls_unchanged(self):
        self.set_wave6_values()
        before = self.ctx.card.snapshot()
        # "Default" is an app built-in from before wave 6: no mic.eq* or
        # speaker.polarity keys at all.
        old = profiles.find({"profiles": []}, "Default")
        self.assertNotIn("eq_sw", old.get("mic", {}))
        self.assertNotIn("eq", old.get("mic", {}))
        self.assertNotIn("polarity", old.get("speaker", {}))
        self.ctx.card.apply(old)
        after = self.ctx.card.snapshot()
        self.assertEqual(after["mic"]["eq_sw"], before["mic"]["eq_sw"])
        self.assertEqual(after["mic"]["eq"], before["mic"]["eq"])
        self.assertEqual(after["speaker"]["polarity"], before["speaker"]["polarity"])

    def test_each_missing_key_is_independent(self):
        self.set_wave6_values()
        before = self.ctx.card.snapshot()
        # Gains only: the switch keeps its current value.
        self.ctx.card.apply({"mic": {"eq": [5] * 8}})
        mid = self.ctx.card.snapshot()
        self.assertEqual(mid["mic"]["eq_sw"], before["mic"]["eq_sw"])
        self.assertEqual(mid["mic"]["eq"], [5] * 8)
        # Switch only: the gains keep the values just applied.
        self.ctx.card.apply({"mic": {"eq_sw": False}})
        after = self.ctx.card.snapshot()
        self.assertFalse(after["mic"]["eq_sw"])
        self.assertEqual(after["mic"]["eq"], [5] * 8)

    def test_stock_profiles_do_not_guess_wave6_values(self):
        # Creative's 2014 Profile/*.xml has no Mic EQ or polarity block.
        for prof in profiles.STOCK_ZXR:
            self.assertNotIn("eq_sw", prof.get("mic", {}), prof["name"])
            self.assertNotIn("eq", prof.get("mic", {}), prof["name"])
            self.assertNotIn("polarity", prof.get("speaker", {}), prof["name"])


class Wave6OnAnotherCardTest(S.AppTestCase):
    """Even if the same control names exist, only a ZxR uses profile keys."""

    def setUp(self):
        super().setUp()
        # The default fake card is an AE-9. Add the wave-6 names anyway, so
        # the test proves the model gate (not just control absence).
        m = self.mixer
        m.add_bool(C.MIC_EQ_SW, False)
        for i in range(C.MIC_EQ_BAND_COUNT):
            m._add(C.mic_eq_band(i), 0, type=alsa.TYPE_INTEGER,
                   min=-120, max=120, items=[])
        for ch in C.SPEAKER_CHANNELS:
            m.add_bool(C.speaker_polarity(ch), False)
        self.assertFalse(C.is_zxr())

    def test_snapshot_omits_wave6_keys(self):
        snap = self.ctx.card.snapshot()
        self.assertNotIn("eq_sw", snap.get("mic", {}))
        self.assertNotIn("eq", snap.get("mic", {}))
        self.assertNotIn("polarity", snap.get("speaker", {}))

    def test_apply_ignores_wave6_keys(self):
        prof = {"name": "Copied ZxR profile", "fx": {},
                "mic": {"eq_sw": True, "eq": GAINS},
                "speaker": {"polarity": {ch: True for ch in C.SPEAKER_CHANNELS}}}
        self.ctx.card.apply(prof)
        self.assertFalse(self.card(C.MIC_EQ_SW))
        self.assertEqual([self.card(C.mic_eq_band(i)) for i in range(8)], [0] * 8)
        for ch in C.SPEAKER_CHANNELS:
            self.assertFalse(self.card(C.speaker_polarity(ch)))
        written = {name for name, _value in self.mixer.writes}
        self.assertNotIn(C.MIC_EQ_SW, written)
        self.assertFalse(written & {C.mic_eq_band(i) for i in range(8)})
        self.assertFalse(written & {C.speaker_polarity(ch) for ch in C.SPEAKER_CHANNELS})


if __name__ == "__main__":
    unittest.main()
