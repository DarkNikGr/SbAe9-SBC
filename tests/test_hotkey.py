# SPDX-License-Identifier: GPL-2.0-only
"""Scout Mode's global hotkey: GNOME keybinding glue and the Scout page."""

import ast
import os
import unittest
from unittest import mock

from PySide6.QtGui import QKeySequence

import support as S
from sbcommand import config, hotkey, pages


class Response:
    def __init__(self, code=0, out=""):
        self.returncode = code
        self.stdout = out
        self.stderr = ""


class FakeGsettings:
    """Stands in for the `gsettings` process: the custom-keybindings list and
    the three keys of our entry, kept in memory."""

    def __init__(self):
        self.paths = []
        self.values = {}

    def __call__(self, *args):
        if args[0] == "get" and args[1] == hotkey.SCHEMA:
            text = repr(self.paths) if self.paths else "@as []"
            return Response(0, text + "\n")
        if args[0] == "set" and args[1] == hotkey.SCHEMA:
            self.paths = list(ast.literal_eval(args[3]))
            return Response()
        if args[0] == "set":
            self.values[(args[1], args[2])] = args[3]
            return Response()
        if args[0] == "reset":
            self.values.pop((args[1], args[2]), None)
            return Response()
        return Response(1)


class AcceleratorTest(unittest.TestCase):
    def test_qt_text_becomes_a_gnome_accelerator(self):
        self.assertEqual(hotkey.accelerator("Ctrl+Alt+S"), "<Control><Alt>s")
        self.assertEqual(hotkey.accelerator("Meta+Shift+F5"), "<Super><Shift>F5")
        self.assertEqual(hotkey.accelerator("Ctrl+Alt+Space"), "<Control><Alt>space")
        self.assertEqual(hotkey.accelerator("Ctrl+Alt+1"), "<Control><Alt>1")
        self.assertEqual(hotkey.accelerator(""), "")

    def test_command_runs_the_cli_toggle(self):
        self.assertTrue(hotkey.command().endswith(" ctl scout toggle --notify"))


class RegisterTest(unittest.TestCase):
    def setUp(self):
        self.gs = FakeGsettings()
        p = mock.patch.object(hotkey, "_gsettings", self.gs)
        p.start()
        self.addCleanup(p.stop)
        try:
            os.remove(hotkey._marker())
        except FileNotFoundError:
            pass

    def test_register_adds_and_refreshes_our_entry(self):
        self.assertTrue(hotkey.register("Ctrl+Alt+S"))
        self.assertEqual(self.gs.paths, [hotkey.OUR_PATH])
        schema = hotkey.CUSTOM + ":" + hotkey.OUR_PATH
        self.assertEqual(self.gs.values[(schema, "name")], "Scout Mode")
        self.assertEqual(self.gs.values[(schema, "binding")], "<Control><Alt>s")
        self.assertIn("ctl scout toggle --notify",
                      self.gs.values[(schema, "command")])
        self.assertTrue(os.path.exists(hotkey._marker()))

        # a new key only rewrites the binding, not the list
        self.assertTrue(hotkey.register("Ctrl+Alt+Z"))
        self.assertEqual(self.gs.paths, [hotkey.OUR_PATH])
        self.assertEqual(self.gs.values[(schema, "binding")], "<Control><Alt>z")

    def test_unregister_removes_only_ours(self):
        other = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/other/"
        self.gs.paths = [other, hotkey.OUR_PATH]
        hotkey.register("Ctrl+Alt+S")
        self.assertTrue(hotkey.unregister())
        self.assertEqual(self.gs.paths, [other])
        self.assertFalse(os.path.exists(hotkey._marker()))

    def test_unregister_without_a_marker_leaves_the_desktop_alone(self):
        self.assertFalse(hotkey.unregister())
        self.assertEqual(self.gs.paths, [])

    def test_no_shortcut_means_no_registration(self):
        self.assertFalse(hotkey.register(""))
        self.assertEqual(self.gs.paths, [])
        self.assertFalse(os.path.exists(hotkey._marker()))


class ScoutPageHotkeyTest(S.AppTestCase):
    def test_enabling_registers_and_stores_the_shortcut(self):
        with mock.patch.object(pages.hotkey, "register", return_value=True) as reg, \
                mock.patch.object(pages.hotkey, "unregister") as unreg:
            page = self.page(pages.ScoutPage)
            self.assertEqual(page.ctx.settings["scout_hotkey"], "Ctrl+Alt+S")
            self.assertFalse(page.ctx.settings["scout_hotkey_enabled"])
            page.hk_on.setChecked(True)
            reg.assert_called_once_with("Ctrl+Alt+S")
            self.assertTrue(page.ctx.settings["scout_hotkey_enabled"])
            self.assertEqual(page.shortcut.key(), QKeySequence("Ctrl+Alt+S"))
            self.assertIn("from anywhere", page.hk_note.text())

            page.hk_edit.setKeySequence(QKeySequence("Ctrl+Shift+Q"))
            page._hotkey_changed()
            self.assertEqual(page.ctx.settings["scout_hotkey"], "Ctrl+Shift+Q")
            reg.assert_called_with("Ctrl+Shift+Q")
            self.assertEqual(page.shortcut.key(), QKeySequence("Ctrl+Shift+Q"))

            page.hk_on.setChecked(False)
            unreg.assert_called()
            self.assertFalse(page.ctx.settings["scout_hotkey_enabled"])
            self.assertTrue(page.shortcut.key().isEmpty())
            self.assertIn("Off.", page.hk_note.text())

    def test_no_gnome_falls_back_to_the_window_shortcut(self):
        with mock.patch.object(pages.hotkey, "register", return_value=False), \
                mock.patch.object(pages.hotkey, "unregister"):
            page = self.page(pages.ScoutPage)
            page.hk_on.setChecked(True)
            self.assertIn("while this window has the focus", page.hk_note.text())
            self.assertEqual(page.shortcut.key(), QKeySequence("Ctrl+Alt+S"))
