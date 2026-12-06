# SPDX-License-Identifier: GPL-2.0-only
"""ZxR wave-6 driver controls: the 8-band Mic EQ and per-speaker polarity.

The driver exposes these only when its DSP has the commands, so the widgets
stay hidden on a driver without them. Centre position is deliberately not
exposed by the driver (the Above/Below encoding is unproven), so the app has
no enum for it; that is checked by the absence of any such control here.
"""

import unittest

import support as S
from sbae9kit import mixer as alsa
from sbcommand import card as C, pages


class ZxrCase(S.AppTestCase):
    def setup_card(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_LONGNAME[0] = S.ZXR_CARD[2]
        S.CARD_MODELS.clear()
        S.use_controls("zxr_controls.json")
        S.PARAMS.update({"version": "0.14.0"})


class MicEqTest(ZxrCase):
    def add_mic_eq(self, freq=True, width=True):
        """The wave-6 driver's controls: enable, eight gains and optionally
        each band's centre frequency and width (raw units are the driver's)."""
        m = self.mixer
        m.add_bool(C.MIC_EQ_SW, False)
        for i in range(C.MIC_EQ_BAND_COUNT):
            m._add(C.mic_eq_band(i), 0, type=alsa.TYPE_INTEGER,
                   min=-120, max=120, items=[])
            if freq:
                m._add(C.mic_eq_band(i, "freq"), 500, type=alsa.TYPE_INTEGER,
                       min=20, max=20000, items=[])
            if width:
                m._add(C.mic_eq_band(i, "width"), 50, type=alsa.TYPE_INTEGER,
                       min=5, max=200, items=[])

    def tab(self):
        pg = self.page(pages.RecordingPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        return pg

    def test_hidden_without_the_drivers_controls(self):
        pg = self.tab()
        self.assertTrue(pg.vc.mic_eq_box.isHidden())
        self.assertTrue(pg.vc.mic_eq_sw.isHidden())
        self.assertEqual(pg.vc.mic_eq_rows, {})

    def test_shown_with_the_controls_and_waiting_for_voice_clarity(self):
        self.add_mic_eq()
        pg = self.tab()
        self.assertFalse(pg.vc.mic_eq_box.isHidden())
        self.assertFalse(pg.vc.mic_eq_sw.isHidden())
        self.assertEqual(len(pg.vc.mic_eq_rows), 8)
        self.assertFalse(pg.vc.mic_eq_sw.isEnabled())      # the master is off
        self.assertFalse(pg.vc.mic_eq_rows[0][0].isEnabled())

        pg.vc.master.setChecked(True)
        self.assertIn((C.control_name(C.VC), True), self.mixer.writes)
        S.process(20)
        pg.refresh()
        self.assertTrue(pg.vc.mic_eq_sw.isEnabled())
        self.assertFalse(pg.vc.mic_eq_rows[0][0].isEnabled())

        pg.vc.mic_eq_sw.setChecked(True)
        self.assertIn((C.MIC_EQ_SW, True), self.mixer.writes)
        S.process(20)
        pg.refresh()
        self.assertTrue(pg.vc.mic_eq_rows[0][0].isEnabled())

        pg.vc.mic_eq_sw.setChecked(False)
        S.process(20)
        pg.refresh()
        self.assertFalse(pg.vc.mic_eq_rows[0][0].isEnabled())

    def test_band_gain_frequency_and_width_write_the_card(self):
        self.add_mic_eq()
        self.mixer.external(C.control_name(C.VC), True)
        self.mixer.external(C.MIC_EQ_SW, True)
        pg = self.tab()
        sl, val, fs, ws, _g, _f, _w = pg.vc.mic_eq_rows[0]
        sl.setValue(30)                     # 3.0 dB: the driver's tenths
        S.process(100)
        self.assertEqual(self.card(C.mic_eq_band(0)), 30)
        self.assertEqual(val.text(), "+3.0 dB")
        fs.setValue(1000)
        self.assertEqual(self.card(C.mic_eq_band(0, "freq")), 1000)
        ws.setValue(80)
        self.assertEqual(self.card(C.mic_eq_band(0, "width")), 80)

    def test_gain_only_driver_hides_frequency_and_width(self):
        self.add_mic_eq(freq=False, width=False)
        self.mixer.external(C.control_name(C.VC), True)
        pg = self.tab()
        self.assertFalse(pg.vc.mic_eq_box.isHidden())
        self.assertEqual(len(pg.vc.mic_eq_rows), 8)
        for _sl, _val, fs, ws, _g, _f, _w in pg.vc.mic_eq_rows.values():
            self.assertIsNone(fs)
            self.assertIsNone(ws)

    def test_changes_from_elsewhere_show_without_writing_back(self):
        self.add_mic_eq()
        self.mixer.external(C.control_name(C.VC), True)
        self.mixer.external(C.MIC_EQ_SW, True)
        pg = self.tab()
        self.mixer.writes.clear()
        self.mixer.external(C.mic_eq_band(2), -60)
        self.mixer.external(C.mic_eq_band(2, "freq"), 2000)
        self.mixer.external(C.mic_eq_band(2, "width"), 120)
        S.process(20)
        pg.refresh()
        sl, val, fs, ws, _g, _f, _w = pg.vc.mic_eq_rows[2]
        self.assertEqual(sl.value(), -60)
        self.assertEqual(val.text(), "-6.0 dB")
        self.assertEqual(fs.value(), 2000)
        self.assertEqual(ws.value(), 120)
        self.assertEqual(self.mixer.writes, [])


class PolarityTest(ZxrCase):
    def add_polarity(self, channels=C.SPEAKER_CHANNELS):
        for ch in channels:
            self.mixer.add_bool(C.speaker_polarity(ch), False)

    def add_speaker_setup(self, cfg="5.1"):
        """The speaker-setup controls the polarity row needs to be shown:
        bass redirect and a Speaker Config with every channel."""
        m = self.mixer
        m.add_bool(C.BASS_REDIRECT, False)
        m._add(C.BASS_XOVER, 80, type=alsa.TYPE_INTEGER, min=50, max=200, items=[])
        if not m.has(C.SPEAKER_CFG):
            m.add_enum(C.SPEAKER_CFG, ["2.0", "2.1", "4.0", "4.1", "5.1"],
                       ["2.0", "2.1", "4.0", "4.1", "5.1"].index(cfg))

    def setup_tab(self, cfg="5.1", direct=False):
        self.add_speaker_setup(cfg)
        # The ZxR has no Direct Mode Switch: Direct Stereo is Output Select.
        self.mixer.external(C.control_name(C.OUTPUT), 2 if direct else 1)
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        return pg.setup

    def test_hidden_without_the_drivers_controls(self):
        st = self.setup_tab()
        self.assertTrue(st.polarity_row.isHidden())
        for box in st.polarity.values():
            self.assertTrue(box.isHidden())

    def test_six_switches_write_the_card(self):
        self.add_polarity()
        st = self.setup_tab()
        self.assertFalse(st.polarity_row.isHidden())
        self.assertEqual(len(st.polarity), 6)
        for ch in C.SPEAKER_CHANNELS:
            self.assertFalse(st.polarity[ch].isHidden())
        st.polarity["Front L"].setChecked(True)
        self.assertIn((C.speaker_polarity("Front L"), True), self.mixer.writes)
        st.polarity["Rear R"].setChecked(True)
        self.assertIn((C.speaker_polarity("Rear R"), True), self.mixer.writes)

    def test_only_speakers_in_the_layout_are_editable(self):
        self.add_polarity()
        st = self.setup_tab(cfg="2.1")
        self.assertTrue(st.polarity["Front L"].isEnabled())
        self.assertTrue(st.polarity["Sub"].isEnabled())
        self.assertFalse(st.polarity["Center"].isEnabled())
        self.assertFalse(st.polarity["Rear L"].isEnabled())

    def test_direct_mode_disables_the_whole_block(self):
        self.add_polarity()
        st = self.setup_tab(direct=True)
        self.assertFalse(st.box.isEnabled())
        self.assertFalse(st.polarity["Front L"].isEnabled())

    def test_only_the_controls_the_driver_has_are_shown(self):
        self.add_polarity(("Front L", "Rear R"))
        st = self.setup_tab()
        self.assertFalse(st.polarity["Front L"].isHidden())
        self.assertFalse(st.polarity["Rear R"].isHidden())
        self.assertTrue(st.polarity["Front R"].isHidden())

    def test_values_from_elsewhere_show_without_writing_back(self):
        self.add_polarity()
        st = self.setup_tab()
        self.mixer.writes.clear()
        self.mixer.external(C.speaker_polarity("Center"), True)
        S.process(20)
        st.refresh()
        self.assertTrue(st.polarity["Center"].isChecked())
        self.assertEqual(self.mixer.writes, [])


if __name__ == "__main__":
    unittest.main()
