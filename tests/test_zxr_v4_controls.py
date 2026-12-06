# SPDX-License-Identifier: GPL-2.0-only
"""ZxR wave-4 driver controls: mic monitor level, sub boost, Speaker EQ,
the read-only Headphone Jack, and the DDL bridge start/stop.

The wave-4 controls are added to the fixture's wave-3 snapshot here, so the
same tests also cover older drivers that lack them (the widgets stay hidden).
"""

import os
import unittest
from unittest import mock

from PySide6.QtCore import QObject, QProcess, Signal

import support as S
from sbae9kit import mixer as alsa
from sbcommand import card as C, ddl, pages


class ZxrCase(S.AppTestCase):
    def setup_card(self):
        S.sound_cards(S.ZXR_CARD)
        S.CARD_LONGNAME[0] = S.ZXR_CARD[2]
        S.CARD_MODELS.clear()
        S.use_controls("zxr_controls.json")
        S.PARAMS.update({"version": "0.14.0"})


class MicMonitorLevelTest(ZxrCase):
    def add_controls(self, level=100, switch=False):
        m = self.mixer
        m.add_bool(C.MIC_MONITOR, switch)
        m._add(C.MIC_MONITOR_VOL, level, type=alsa.TYPE_INTEGER,
               min=0, max=100, items=[])

    def recording(self):
        pg = self.page(pages.RecordingPage)
        pg.show_tab(0)
        S.process(20)
        pg.refresh()
        return pg

    def test_shown_with_its_control_and_disabled_while_the_monitor_is_off(self):
        self.add_controls()
        pg = self.recording()
        self.assertFalse(pg.mon_level.isHidden())
        self.assertFalse(pg.mon_level_lbl.isHidden())
        self.assertEqual((pg.mon_level.minimum(), pg.mon_level.maximum()), (0, 100))
        self.assertEqual(pg.mon_level.value(), 100)
        self.assertEqual(pg.mon_level_val.text(), "100")
        self.assertFalse(pg.mon_level.isEnabled())
        self.assertFalse(pg.listen.isHidden())          # the switch stays

        pg.listen.setChecked(True)
        S.process(20)
        pg.refresh()
        self.assertTrue(self.card(C.MIC_MONITOR))
        self.assertTrue(pg.mon_level.isEnabled())

    def test_slider_writes_the_monitor_level(self):
        self.add_controls()
        pg = self.recording()
        pg.listen.setChecked(True)
        S.process(20)
        pg.refresh()
        self.mixer.writes.clear()
        pg.mon_level.setValue(40)
        S.process(100)
        self.assertIn((C.MIC_MONITOR_VOL, 40), self.mixer.writes)
        self.assertEqual(pg.mon_level_val.text(), "40")

    def test_external_change_updates_without_writing_back(self):
        self.add_controls(level=75, switch=True)
        pg = self.recording()
        self.mixer.writes.clear()
        self.mixer.external(C.MIC_MONITOR_VOL, 35)
        S.process(20)
        pg.refresh()
        self.assertEqual(pg.mon_level.value(), 35)
        self.assertEqual(pg.mon_level_val.text(), "35")
        self.assertEqual(self.mixer.writes, [])

    def test_hidden_without_the_level_control(self):
        self.mixer.add_bool(C.MIC_MONITOR, False)
        pg = self.recording()
        self.assertTrue(pg.mon_level.isHidden())
        self.assertTrue(pg.mon_level_lbl.isHidden())
        self.assertFalse(pg.listen.isHidden())

    def test_disabled_in_direct_mode(self):
        self.add_controls(switch=True)
        self.mixer.external(C.ZXR_OUTPUT, 2)            # Direct Stereo
        pg = self.recording()
        self.assertFalse(pg.mon_level.isHidden())
        self.assertFalse(pg.mon_level.isEnabled())

    def test_enabled_only_with_the_switch_and_the_dsp(self):
        self.add_controls(level=60)
        self.mixer.external(C.MIC_MONITOR, True)
        pg = self.recording()
        self.assertTrue(pg.mon_level.isEnabled())
        self.mixer.external(C.MIC_MONITOR, False)
        S.process(20)
        pg.refresh()
        self.assertFalse(pg.mon_level.isEnabled())


class SpeakerSubBoostTest(ZxrCase):
    def add_speaker_setup(self, cfg="2.1", boost=True):
        m = self.mixer
        m.add_enum(C.SPEAKER_CFG, ["2.0", "2.1", "4.0", "4.1", "5.1"],
                   ["2.0", "2.1", "4.0", "4.1", "5.1"].index(cfg))
        m.add_bool(C.BASS_REDIRECT, True)
        m._add(C.BASS_XOVER, 80, type=alsa.TYPE_INTEGER, min=10, max=1000, items=[])
        if boost:
            m.add_bool(C.BASS_SUB_BOOST, False)

    def setup_tab(self, cfg="2.1"):
        self.add_speaker_setup(cfg)
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        return pg.setup

    def test_visible_and_writable_with_an_lfe_layout(self):
        st = self.setup_tab("5.1")
        self.assertFalse(st.sub_boost.isHidden())
        self.assertTrue(st.sub_boost.isEnabled())
        self.assertFalse(st.sub_boost.isChecked())
        st.sub_boost.setChecked(True)
        self.assertTrue(self.card(C.BASS_SUB_BOOST))
        self.mixer.external(C.BASS_SUB_BOOST, False)
        S.process(20)
        st.refresh()
        self.assertFalse(st.sub_boost.isChecked())

    def test_hidden_without_an_lfe_layout(self):
        st = self.setup_tab("2.0")
        self.assertTrue(st.sub_boost.isHidden())
        self.assertFalse(st.sub_boost.isEnabled())
        self.mixer.external(C.SPEAKER_CFG, "4.1")
        S.process(20)
        st.refresh()
        self.assertFalse(st.sub_boost.isHidden())
        self.assertTrue(st.sub_boost.isEnabled())

    def test_hidden_without_the_control(self):
        self.add_speaker_setup("5.1", boost=False)
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        self.assertTrue(pg.setup.sub_boost.isHidden())


class SpeakerEqTest(ZxrCase):
    def add_speaker_setup(self, eq=True, value=False):
        m = self.mixer
        m.add_enum(C.SPEAKER_CFG, ["2.0", "2.1", "4.0", "4.1", "5.1"], 1)
        m.add_bool(C.BASS_REDIRECT, True)
        m._add(C.BASS_XOVER, 80, type=alsa.TYPE_INTEGER, min=10, max=1000, items=[])
        if eq:
            m.add_bool(C.SPEAKER_EQ, value)

    def setup_tab(self, direct=False):
        self.add_speaker_setup()
        if direct:
            C.set_direct(self.ctx.card, True)
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        return pg.setup

    def test_label_is_enable_not_a_preset_picker(self):
        st = self.setup_tab()
        self.assertFalse(st.speaker_eq_row.isHidden())
        self.assertIn("enable", st.speaker_eq.text().lower())
        self.assertNotIn("preset", st.speaker_eq.text().lower())
        self.assertIn("not a preset", st.speaker_eq.toolTip().lower())

    def test_writes_the_bypass_bit_and_follows_external_changes(self):
        st = self.setup_tab()
        self.assertFalse(st.speaker_eq.isChecked())
        st.speaker_eq.setChecked(True)
        self.assertTrue(self.card(C.SPEAKER_EQ))
        self.mixer.external(C.SPEAKER_EQ, False)
        S.process(20)
        st.refresh()
        self.assertFalse(st.speaker_eq.isChecked())

    def test_disabled_in_direct_mode(self):
        st = self.setup_tab(direct=True)
        self.assertFalse(st.speaker_eq.isEnabled())

    def test_hidden_without_the_control(self):
        self.add_speaker_setup(eq=False)
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(1)
        S.process(20)
        pg.refresh()
        self.assertTrue(pg.setup.speaker_eq_row.isHidden())


class HeadphoneJackTest(ZxrCase):
    def playback(self):
        pg = self.page(pages.PlaybackPage)
        pg.show_tab(0)
        S.process(20)
        pg.refresh()
        return pg

    def test_read_only_plug_state_and_no_auto_switch_tooltip(self):
        self.mixer.add_bool(C.HP_JACK, False, writable=False)
        pg = self.playback()
        self.assertEqual(pg.hp_sub.text(), "Headphone Jack: Unplugged")
        self.assertIn("does not switch", pg.hp_sub.toolTip())
        self.assertIn("yourself", pg.hp_sub.toolTip())
        self.assertFalse(self.ctx.card.control(C.HP_JACK).writable)

        self.mixer.external(C.HP_JACK, True)
        S.process(20)
        pg.refresh()
        self.assertEqual(pg.hp_sub.text(), "Headphone Jack: Plugged")
        self.assertEqual(C.output_state(self.ctx.card), "speakers")   # never switches

    def test_absent_control_keeps_the_old_wording(self):
        pg = self.playback()
        self.assertEqual(pg.hp_sub.text(), "Headphone jack")
        self.assertNotIn("Headphone Jack: ", pg.hp_sub.text())


class DdlBridgeTest(ZxrCase):
    def setUp(self):
        super().setUp()
        test = self
        self.running = False
        self.fail_start = ""
        self.calls = []
        self._old_script = ddl.script
        self._old_status = ddl.Status
        self._old_action = ddl.Action
        ddl.script = lambda: "/usr/bin/zxr-ddl-bridge"

        class FakeStatus(QObject):
            done = Signal(bool, bool, str)

            def __init__(self, parent=None):
                super().__init__(parent)
                self.busy = False

            def request(self):
                if ddl.script() is None:
                    self.done.emit(False, False, "Not installed")
                    return True
                test.calls.append(("--status",))
                self.done.emit(True, test.running,
                               "running (pid 123)" if test.running else "stopped")
                return True

        class FakeAction(QObject):
            done = Signal(bool, str)

            def __init__(self, parent=None):
                super().__init__(parent)
                self.busy = False

            def start_bridge(self, on):
                test.calls.append(("--start", "--codec", "ac3") if on else ("--stop",))
                if on and test.fail_start:
                    self.done.emit(False, test.fail_start)
                    return True
                test.running = bool(on)
                self.done.emit(True, "")
                return True

        ddl.Status = FakeStatus
        ddl.Action = FakeAction
        self.addCleanup(setattr, ddl, "script", self._old_script)
        self.addCleanup(setattr, ddl, "Status", self._old_status)
        self.addCleanup(setattr, ddl, "Action", self._old_action)

    def page(self):
        self.snapshot()
        return super().page(pages.EncoderPage)

    def test_status_is_asked_in_the_background(self):
        with mock.patch.object(ddl, "status", side_effect=AssertionError("blocking status")), \
                mock.patch.object(ddl, "start", side_effect=AssertionError("blocking start")), \
                mock.patch.object(ddl, "stop", side_effect=AssertionError("blocking stop")):
            pg = self.page()
            self.assertEqual(pg.ddl_lbl.text(), "stopped")
            pg.ddl_switch.setChecked(True)
            self.assertEqual(pg.ddl_lbl.text(), "running (pid 123)")

    def test_shows_status_and_does_not_start_by_itself(self):
        pg = self.page()
        self.assertFalse(pg.ddl_box.isHidden())
        self.assertFalse(pg.ddl_switch.isChecked())
        self.assertTrue(pg.ddl_switch.isEnabled())
        self.assertEqual(pg.ddl_lbl.text(), "stopped")
        self.assertIn("nothing starts it by itself", pg.ddl_note.text())
        self.assertTrue(self.calls)
        self.assertTrue(all("--status" in c for c in self.calls))
        self.assertFalse(any("--start" in c for c in self.calls))

    def test_toggle_starts_and_stops_the_bridge(self):
        pg = self.page()
        self.calls.clear()
        pg.ddl_switch.setChecked(True)
        self.assertTrue(self.running)
        self.assertTrue(any("--start" in c and "--codec" in c and "ac3" in c
                            for c in self.calls))
        self.assertTrue(pg.ddl_switch.isChecked())
        self.assertEqual(pg.ddl_lbl.text(), "running (pid 123)")

        self.calls.clear()
        pg.ddl_switch.setChecked(False)
        self.assertFalse(self.running)
        self.assertTrue(any("--stop" in c for c in self.calls))
        self.assertFalse(pg.ddl_switch.isChecked())
        self.assertEqual(pg.ddl_lbl.text(), "stopped")

    def test_start_failure_keeps_the_reason(self):
        pg = self.page()
        self.fail_start = "hw:ZxR,2 is BUSY"
        pg.ddl_switch.setChecked(True)
        self.assertFalse(self.running)
        self.assertFalse(pg.ddl_switch.isChecked())
        self.assertEqual(pg.ddl_note.text(), "hw:ZxR,2 is BUSY")

    def test_absent_script_is_shown_gracefully(self):
        ddl.script = lambda: None
        pg = self.page()
        self.assertFalse(pg.ddl_box.isHidden())
        self.assertFalse(pg.ddl_switch.isEnabled())
        self.assertFalse(pg.ddl_switch.isChecked())
        self.assertEqual(pg.ddl_lbl.text(), "Not installed")
        self.assertIn("Not installed", pg.ddl_note.text())
        self.assertEqual(self.calls, [])


class DdlHiddenTest(S.AppTestCase):
    def test_no_ddl_box_on_other_cards(self):
        pg = self.page(pages.EncoderPage)
        self.assertTrue(pg.ddl_box.isHidden())


class DdlModuleTest(unittest.TestCase):
    def setUp(self):
        self._old_script = ddl.script
        self._old_run = ddl._run
        ddl.script = lambda: "/usr/bin/zxr-ddl-bridge"
        self.addCleanup(setattr, ddl, "script", self._old_script)
        self.addCleanup(setattr, ddl, "_run", self._old_run)

    def test_status_parses_running_and_stopped(self):
        ddl._run = lambda *a, **k: (0, "zxr-ddl-bridge: running (pid 9)\n", "")
        self.assertEqual(ddl.status(), (True, True, "running (pid 9)"))
        ddl._run = lambda *a, **k: (3, "zxr-ddl-bridge: stopped\n", "")
        self.assertEqual(ddl.status(), (True, False, "stopped"))

    def test_status_reports_an_unknown_failure(self):
        ddl._run = lambda *a, **k: (2, "", "card 'ZxR': not present\n")
        self.assertEqual(ddl.status(), (True, False, "card 'ZxR': not present"))

    def test_absent_script(self):
        ddl.script = lambda: None
        self.assertEqual(ddl.status(), (False, False, "Not installed"))
        self.assertEqual(ddl.start(), (False, "The DDL bridge isn't installed."))
        self.assertEqual(ddl.stop(), (False, "The DDL bridge isn't installed."))

    def test_start_and_stop_use_the_script_interface(self):
        calls = []

        def run(*args, timeout=5):
            calls.append(args)
            return 0, "", ""

        ddl._run = run
        self.assertEqual(ddl.start(), (True, ""))
        self.assertIn("--start", calls[-1])
        self.assertIn("--codec", calls[-1])
        self.assertEqual(ddl.stop(), (True, ""))
        self.assertIn("--stop", calls[-1])

    def test_start_failure_returns_the_script_message(self):
        ddl._run = lambda *a, **k: (1, "", "hw:ZxR,2 is BUSY\n")
        self.assertEqual(ddl.start(), (False, "hw:ZxR,2 is BUSY"))

    def test_script_comes_from_path_only(self):
        with mock.patch.object(ddl.shutil, "which", return_value=None):
            self.assertIsNone(self._old_script())


class DdlQProcessTest(ZxrCase):
    """The real QProcess path: a fast/slow/non-executable stub, not fakes."""

    def setUp(self):
        super().setUp()
        self._old_script = ddl.script
        self.addCleanup(setattr, ddl, "script", self._old_script)
        old_start = QProcess.start
        QProcess.start = S.REAL_QPROCESS_START
        self.addCleanup(setattr, QProcess, "start", old_start)

    def script(self, body, name="bridge", executable=True):
        folder = os.path.join(S._TMP, "ddl-bin", self.id().rsplit(".", 1)[-1])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755 if executable else 0o644)
        ddl.script = lambda: path
        return path

    def timeout(self, name, ms):
        old = getattr(ddl, name)
        setattr(ddl, name, ms)
        self.addCleanup(setattr, ddl, name, old)

    def results(self, obj, signal):
        out = []
        signal.connect(lambda *a: out.append(a))
        return out

    def test_status_runs_a_real_qprocess(self):
        self.script('echo "zxr-ddl-bridge: running (pid 7)"\nexit 0')
        status = ddl.Status()
        got = self.results(status, status.done)
        self.assertTrue(status.request())
        self.assertTrue(S.wait_until(lambda: got, 2))
        self.assertEqual(got[-1], (True, True, "running (pid 7)"))
        self.assertFalse(status.busy)

    def test_status_timeout_is_unavailable_not_stopped(self):
        self.script("sleep 5")
        self.timeout("STATUS_TIMEOUT_MS", 100)
        status = ddl.Status()
        got = self.results(status, status.done)
        status.request()
        self.assertTrue(S.wait_until(lambda: got, 2))
        self.assertEqual(got[-1], (False, False, "Status timed out"))
        self.assertFalse(status.busy)

    def test_action_timeout_reports_failure(self):
        self.script("sleep 5")
        self.timeout("START_TIMEOUT_MS", 100)
        action = ddl.Action()
        got = self.results(action, action.done)
        action.start_bridge(True)
        self.assertTrue(S.wait_until(lambda: got, 2))
        self.assertEqual(got[-1], (False, "The DDL bridge didn't start."))
        self.assertFalse(action.busy)

    def test_error_occurred_ends_a_status_and_an_action(self):
        path = self.script("exit 0", executable=False)
        self.assertTrue(os.path.exists(path))
        self.timeout("STATUS_TIMEOUT_MS", 2000)
        status = ddl.Status()
        got = self.results(status, status.done)
        status.request()
        self.assertTrue(S.wait_until(lambda: got, 2))
        self.assertEqual(got[-1], (False, False, "Status timed out"))
        self.assertFalse(status.busy)

        self.timeout("START_TIMEOUT_MS", 2000)
        action = ddl.Action()
        got = self.results(action, action.done)
        action.start_bridge(True)
        self.assertTrue(S.wait_until(lambda: got, 2))
        self.assertEqual(got[-1], (False, "The DDL bridge didn't start."))
        self.assertFalse(action.busy)

    def test_a_stale_status_does_not_overwrite_the_toggle(self):
        self.script('case "$1" in\n'
                    '  --status) sleep 0.4; echo "zxr-ddl-bridge: stopped"; exit 3 ;;\n'
                    '  --start) echo "zxr-ddl-bridge: running"; exit 0 ;;\n'
                    '  --stop) exit 0 ;;\n'
                    'esac')
        self.timeout("STATUS_TIMEOUT_MS", 4000)
        pg = self.page(pages.EncoderPage)
        self.assertTrue(S.wait_until(lambda: pg._ddl_status.busy, 2))
        pg.ddl_switch.setChecked(True)                 # the user starts it
        self.assertTrue(S.wait_until(lambda: pg._ddl_action.generation
                                     and not pg._ddl_action.busy, 2))
        self.assertTrue(S.wait_until(lambda: not pg._ddl_status.busy, 2))
        S.process(20)
        self.assertTrue(pg.ddl_switch.isChecked())     # not the old "stopped"
        self.assertNotEqual(pg.ddl_lbl.text(), "stopped")


if __name__ == "__main__":
    unittest.main()
