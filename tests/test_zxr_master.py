# SPDX-License-Identifier: GPL-2.0-only
"""ZxR wave 8: the Master Playback Switch in the app's volume areas.

The switch is on = sound, off = muted. The volume slider keeps working while
muted, an outside change is shown without writing back, and an older driver
without the switch keeps the mute button hidden.
"""

import unittest

import support as S
from sbcommand import card as C, pages, profiles


class ZxrCase(S.AppTestCase):
    def setup_card(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_LONGNAME[0] = S.ZXR_CARD[2]
        S.CARD_MODELS.clear()
        S.use_controls("zxr_controls.json")
        S.PARAMS.update({"version": "0.14.0"})


class MasterSwitchTest(ZxrCase):
    def add_switch(self, on=True):
        self.mixer.add_bool(C.MASTER_SW, on)

    def test_shown_in_the_bottom_bar_and_mixer(self):
        self.add_switch()
        w = self.window()
        self.assertFalse(w.vol.btn.isHidden())
        self.assertTrue(w.vol.btn.isCheckable())
        self.assertEqual(w.vol.btn.toolTip(), "Mute")
        # The same switch on the Mixer page's Master row.
        pg = self.page(pages.MixerPage)
        self.assertFalse(pg.master.btn.isHidden())
        self.assertEqual(pg.master.btn.toolTip(), "Mute")

    def test_toggle_writes_the_switch(self):
        self.add_switch()
        w = self.window()
        self.mixer.writes.clear()

        w.vol.btn.setChecked(True)
        S.process(20)
        self.assertIn((C.MASTER_SW, False), self.mixer.writes)
        self.assertFalse(self.card(C.MASTER_SW))
        self.assertTrue(w.vol.btn.isChecked())
        self.assertEqual(w.vol.btn.toolTip(), "Unmute")

        self.mixer.writes.clear()
        w.vol.btn.setChecked(False)
        S.process(20)
        self.assertIn((C.MASTER_SW, True), self.mixer.writes)
        self.assertTrue(self.card(C.MASTER_SW))
        self.assertFalse(w.vol.btn.isChecked())
        self.assertEqual(w.vol.btn.toolTip(), "Mute")

    def test_volume_slider_works_while_muted(self):
        self.add_switch()
        w = self.window()
        w.vol.btn.setChecked(True)
        S.process(20)
        self.assertFalse(self.card(C.MASTER_SW))

        self.mixer.writes.clear()
        w.vol.slider.setValue(400)
        S.process(100)
        want = C.master_pct_to_raw(0.4, self.ctx.card.master_max())
        self.assertIn((C.MASTER, want), self.mixer.writes)
        self.assertFalse(any(name == C.MASTER_SW for name, _ in self.mixer.writes))
        self.assertEqual(self.card(C.MASTER), want)
        self.assertFalse(self.card(C.MASTER_SW))
        self.assertTrue(w.vol.btn.isChecked())

        # Unmuting keeps the level the slider set while muted.
        self.mixer.writes.clear()
        w.vol.btn.setChecked(False)
        S.process(20)
        self.assertEqual(self.card(C.MASTER), want)
        self.assertTrue(self.card(C.MASTER_SW))

    def test_external_change_updates_without_writing_back(self):
        self.add_switch(True)
        w = self.window()
        self.assertFalse(w.vol.btn.isChecked())

        self.mixer.writes.clear()
        self.mixer.external(C.MASTER_SW, False)
        S.process(20)
        self.assertTrue(w.vol.btn.isChecked())
        self.assertEqual(w.vol.btn.toolTip(), "Unmute")
        self.assertEqual(self.mixer.writes, [])

    def test_output_and_profile_changes_keep_the_mute_state(self):
        self.add_switch()
        w = self.window()
        w.vol.btn.setChecked(True)
        S.process(20)
        self.assertFalse(self.card(C.MASTER_SW))

        C.set_output(self.ctx.card, "headphones")
        S.process(20)
        self.assertTrue(w.vol.btn.isChecked())
        self.assertFalse(self.card(C.MASTER_SW))

        self.ctx.card.apply(profiles.find({"profiles": []}, "Movie"))
        w.refresh()
        self.assertTrue(w.vol.btn.isChecked())
        self.assertFalse(self.card(C.MASTER_SW))

    def test_app_start_reads_an_existing_mute(self):
        self.add_switch(False)
        w = self.window()
        self.assertTrue(w.vol.btn.isChecked())
        self.assertEqual(w.vol.btn.toolTip(), "Unmute")
        self.assertFalse(self.card(C.MASTER_SW))

    def test_hidden_without_the_control(self):
        # Driver 0.14.0: the fixture has no Master Playback Switch.
        w = self.window()
        self.assertTrue(w.vol.btn.isHidden())
        w.refresh()                    # must not raise or show the button
        self.assertTrue(w.vol.btn.isHidden())

        pg = self.page(pages.MixerPage)
        self.assertTrue(pg.master.btn.isHidden())
        pg.refresh()
        self.assertTrue(pg.master.btn.isHidden())


if __name__ == "__main__":
    unittest.main()
