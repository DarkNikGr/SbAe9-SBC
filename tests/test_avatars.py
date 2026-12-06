# SPDX-License-Identifier: GPL-2.0-only
"""Profile avatars: a chosen image drawn on the profile card."""

import os
import unittest
from unittest import mock

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QFileDialog

import support as S
from sbcommand import config, pages, profiles, widgets


class AvatarTest(S.AppTestCase):
    def image(self):
        path = os.path.join(config.cache_dir(), "avatar-test.png")
        pm = QPixmap(24, 24)
        pm.fill(QColor("#c04040"))
        self.assertTrue(pm.save(path))
        return path

    def test_set_and_clear_avatar(self):
        path = self.image()
        settings = config.Settings()
        name = profiles.all_profiles(settings)[0]["name"]
        profiles.set_avatar(settings, name, path)
        p = profiles.find(settings, name)
        self.assertEqual(p["avatar"], path)
        card = widgets.ProfileCard(p)
        self.assertFalse(card.avatar.isNull())
        out = QPixmap(160, 184)
        out.fill(Qt.transparent)
        card.render(out)          # the art path, not the gradient

        profiles.set_avatar(settings, name, None)
        self.assertNotIn("avatar", profiles.find(settings, name))

    def test_the_sbx_page_menu_picks_an_avatar(self):
        path = self.image()
        pg = self.page(pages.SbxPage)
        texts = [a.text() for a in pg.menu.actions()]
        self.assertIn("Choose avatar…", texts)
        self.assertIn("Clear avatar", texts)
        self.assertIn("Duplicate…", texts)
        self.assertIn("Match output…", texts)
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")):
            pg.choose_avatar()
        name = pg.ctx.settings["active_profile"]
        self.assertEqual(pg.ctx.settings["avatars"][name], path)
        pg.clear_avatar()
        self.assertNotIn(name, pg.ctx.settings["avatars"])

    def test_duplicate_copies_the_profile_and_its_avatar(self):
        path = self.image()
        settings = config.Settings()
        src = profiles.all_profiles(settings)[0]
        profiles.set_avatar(settings, src["name"], path)
        dup = profiles.duplicate(settings, src["name"], "My copy")
        self.assertEqual(dup["name"], "My copy")
        self.assertFalse(dup["builtin"])
        self.assertEqual(dup["fx"], src["fx"])
        self.assertEqual(settings["avatars"]["My copy"], path)
        found = profiles.find(settings, "My copy")
        self.assertFalse(found["builtin"])
        self.assertEqual(found["avatar"], path)

    def test_match_output_copies_the_current_output(self):
        settings = config.Settings()
        settings["profiles"] = [{
            "name": "P", "builtin": False,
            "fx": {"Surround": [True, 10]},
            "fx_hp": {"Surround": [False, 20]},
        }]
        self.assertTrue(profiles.match_output(settings, "P", True))
        p = settings["profiles"][0]
        self.assertEqual(p["fx"], p["fx_hp"])
        p["fx"] = {"Surround": [True, 90]}
        self.assertTrue(profiles.match_output(settings, "P", False))
        self.assertEqual(p["fx_hp"], p["fx"])
        self.assertFalse(profiles.match_output(settings, "not there", True))

    def test_missing_image_falls_back_to_the_art(self):
        settings = config.Settings()
        name = profiles.all_profiles(settings)[0]["name"]
        profiles.set_avatar(settings, name, "/nonexistent/avatar.png")
        card = widgets.ProfileCard(profiles.find(settings, name))
        self.assertTrue(card.avatar.isNull())
