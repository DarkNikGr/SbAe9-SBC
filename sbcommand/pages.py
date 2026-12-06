# SPDX-License-Identifier: GPL-2.0-only
"""The app's pages, one per sidebar entry."""

import errno
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QKeySequenceEdit, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QRadioButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from . import __version__
from . import card as C
from . import config, ddl, encoder, hotkey, icons, pipewire, profiles
from . import theme as T
from .widgets import (TabBar, Dial, EffectControl, EqGraph, LevelBar, PaletteCard, ProfileCarousel, Segmented,
                      SpeakerDiagram, Throttle, ToggleSwitch, VolumeRow, label)


def tool(icon_name, tip, size=24):
    b = QToolButton()
    b.setIcon(icons.icon(icon_name, active=T.ACCENT, size=size))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def info_button(text, tip=None):
    """An (i) button: `text` in a popup. `text` can be a function, for texts
    worded by the managed card's profile when clicked."""
    def body():
        return C.for_card(text() if callable(text) else text)
    b = tool("info", tip or body(), 18)
    b.clicked.connect(lambda: QMessageBox.information(b.window(), "About this setting", body()))
    return b


def hline():
    f = QFrame()
    f.setObjectName("sideSep")
    return f


class Banner(QFrame):
    """Inline notice with an optional action button."""

    def __init__(self, text="", action=None, warn=False):
        super().__init__()
        self.setObjectName("warnBanner" if warn else "banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("info", T.DANGER if warn else T.ACCENT_HI, 18))
        lay.addWidget(ic)
        self.text = label(text, wrap=True)
        lay.addWidget(self.text, 1)
        self.button = None
        if action:
            self.button = QPushButton(action)
            self.button.setObjectName("accentButton")
            self.button.setCursor(Qt.PointingHandCursor)
            lay.addWidget(self.button)


class TabPages(QWidget):
    """The pages behind a TabBar. Only the shown one is visible, so only it
    counts toward the height (a short tab doesn't scroll because a long one
    is behind it, as it would in a QStackedWidget)."""

    def __init__(self):
        super().__init__()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._pages, self._current = [], -1

    def addWidget(self, w):
        self._pages.append(w)
        self._lay.addWidget(w)
        w.setVisible(False)
        return len(self._pages) - 1

    def count(self):
        return len(self._pages)

    def widget(self, i):
        return self._pages[i]

    def currentIndex(self):
        return self._current

    def currentWidget(self):
        return self._pages[self._current] if 0 <= self._current < len(self._pages) else None

    def setCurrentIndex(self, i):
        self._current = i
        for k, w in enumerate(self._pages):
            w.setVisible(k == i)


class Page(QWidget):
    title = ""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.card = ctx.card
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(26, 14, 26, 18)
        self.lay.setSpacing(12)
        self.card.changed.connect(self._changed)
        self.card.info_changed.connect(self._changed)
        self.card.connection_changed.connect(self._on_connection)

    # Slots for long-lived signals are methods (not lambdas) so Qt drops the
    # connection when the page is deleted, e.g. when the palette changes.
    def _on_connection(self, *_):
        self.refresh()

    def _on_pw(self, *_):
        if self.isVisible():
            self.refresh()

    def header(self, text, switch=None, extra=()):
        row = QHBoxLayout()
        row.setSpacing(14)
        if switch is not None:
            row.addWidget(switch)
        row.addWidget(label(text, "pageTitle"))
        for w in extra:
            row.addWidget(w) if isinstance(w, QWidget) else row.addLayout(w)
        row.addStretch()
        self.lay.addLayout(row)
        return row

    def add_tabs(self, names):
        """Tabs under the page title. Returns one layout per tab; the last
        tab picked on this page comes back next time."""
        self.tab_bar = TabBar(names)
        self.tab_stack = TabPages()
        lays = []
        for _ in names:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 6, 0, 0)
            lay.setSpacing(12)
            self.tab_stack.addWidget(w)
            lays.append(lay)
        self.lay.addWidget(self.tab_bar)
        self.lay.addWidget(self.tab_stack, 1)
        saved = (self.ctx.settings["tabs"] or {}).get(self.title, 0)
        self.show_tab(saved if isinstance(saved, int) and 0 <= saved < len(names) else 0, save=False)
        self.tab_bar.changed.connect(self.show_tab)
        return lays

    def show_tab(self, i, save=True):
        self.tab_bar.set_current(i)
        self.tab_stack.setCurrentIndex(i)
        if save:
            tabs = dict(self.ctx.settings["tabs"] or {})
            tabs[self.title] = i
            self.ctx.settings["tabs"] = tabs
            if self.isVisible():
                self.refresh()

    def _changed(self, name):
        if self.isVisible():
            self.refresh()
        else:
            self._dirty = True

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def refresh(self):
        pass


# =====================================================================================
class SbxPage(Page):
    title = "SBX Profile"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.sbx = ToggleSwitch()
        self.sbx.setToolTip("SBX on/off")
        self.sbx.toggled.connect(lambda on: self.card.set(C.SBX, on))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(360)
        self.combo.activated.connect(lambda i: self.pick(self.combo.itemText(i)))
        self.modified = label("", "muted")
        plus = tool("plus", "Save the current settings as a new profile", 28)
        plus.clicked.connect(self.save_as)
        dots = tool("dots", "More", 28)
        dots.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.act_save = self.menu.addAction("Save", self.save)
        self.menu.addAction("Save as new…", self.save_as)
        self.act_revert = self.menu.addAction("Revert", self.revert)
        self.menu.addSeparator()
        self.act_rename = self.menu.addAction("Rename…", self.rename)
        self.menu.addAction("Duplicate…", self.duplicate)
        self.menu.addAction("Match output…", self.match_output)
        self.act_delete = self.menu.addAction("Delete", self.delete)
        self.menu.addSeparator()
        self.menu.addAction("Choose avatar…", self.choose_avatar)
        self.act_avatar_clear = self.menu.addAction("Clear avatar", self.clear_avatar)
        self.menu.addSeparator()
        self.menu.addAction("Export profile…", self.export_profile)
        self.menu.addAction("Import profile…", self.import_profile)
        dots.setMenu(self.menu)
        self.header("SBX Profile", self.sbx, [self.combo, plus, dots, self.modified])

        self.banner = Banner("", "Turn Direct Mode off", warn=True)
        self.banner.button.clicked.connect(lambda: set_direct_checked(self, self.ctx, False))
        self.lay.addWidget(self.banner)

        self.carousel = ProfileCarousel()
        self.carousel.picked.connect(self.pick)
        self.lay.addWidget(self.carousel)

        cap = QHBoxLayout()
        cap.addStretch()
        cap.addWidget(label("Acoustic Engine", "subTitle"))
        cap.addStretch()
        cap.addWidget(info_button(
            "Surround widens the sound stage beyond your speakers or headphones.\n"
            "Crystalizer restores detail lost to compression (cymbals, effects).\n"
            "Bass adds low-end weight.\n"
            "Smart Volume evens out loud and quiet passages: Night keeps peaks down, "
            "Loud lifts quiet sounds.\n"
            "Dialog+ brings voices forward.\n\n"
            "All of these run on the AE-9's own DSP. They are heard when Direct Mode "
            "is off and SBX is on."))
        self.lay.addLayout(cap)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.effects = {}
        for e in C.EFFECTS:
            ec = EffectControl(C.EFFECT_LABELS[e])
            ec.levelChanged.connect(Throttle(lambda v, e=e: self.card.set(C.fx_level(e), v), 60))
            ec.toggled.connect(lambda on, e=e: self.card.set(C.fx_switch(e), on))
            self.effects[e] = ec
            row.addStretch()
            row.addWidget(ec)
        row.addStretch()
        self.svmode = Segmented(["Night", "Normal", "Loud"])
        self.svmode.selected.connect(lambda m: self.card.set(C.SV_MODE, m))
        self.effects["Smart Volume"].layout().addWidget(self.svmode, 0, Qt.AlignHCenter)
        self.lay.addLayout(row)
        self.lay.addStretch()
        self._profiles_shown = None

    # --- profiles ----------------------------------------------------------------
    def _active(self):
        return profiles.find(self.ctx.settings, self.ctx.settings["active_profile"])

    def pick(self, name):
        prof = profiles.find(self.ctx.settings, name)
        if not prof:
            return
        self.card.apply(prof)
        self.ctx.settings["active_profile"] = name
        self.ctx.profile_changed.emit()
        self.refresh()

    def _ask_name(self, title, default=""):
        name, ok = QInputDialog.getText(self, title, "Profile name:", text=default)
        name = name.strip()
        if not ok or not name:
            return None
        if any(p["name"] == name and p.get("builtin") for p in profiles.all_builtins()):
            QMessageBox.warning(self, title, f"“{name}” is a built-in profile. Pick another name.")
            return None
        return name

    def save_as(self):
        name = self._ask_name("New profile", "New Profile 1")
        if name:
            profiles.save_user(self.ctx.settings, name, self.card.snapshot())
            self.ctx.settings["active_profile"] = name
            self.ctx.profile_changed.emit()
            self.refresh(force=True)

    def save(self):
        p = self._active()
        if p and not p.get("builtin"):
            profiles.save_user(self.ctx.settings, p["name"], self.card.snapshot(), p.get("art", "custom"))
            self.refresh(force=True)
        else:
            self.save_as()

    def revert(self):
        p = self._active()
        if p:
            self.pick(p["name"])

    def rename(self):
        p = self._active()
        if not p or p.get("builtin"):
            return
        new = self._ask_name("Rename profile", p["name"])
        if new and new != p["name"]:
            profiles.rename_user(self.ctx.settings, p["name"], new)
            self.ctx.settings["active_profile"] = new
            self.ctx.profile_changed.emit()
            self.refresh(force=True)

    def duplicate(self):
        p = self._active()
        if not p:
            return
        new = self._ask_name("Duplicate profile", f"{p['name']} copy")
        if not new or new == p["name"]:
            return
        if any(x["name"] == new for x in self.ctx.settings["profiles"]):
            QMessageBox.warning(self, "Duplicate profile",
                                f"“{new}” already exists. Pick another name.")
            return
        profiles.duplicate(self.ctx.settings, p["name"], new)
        self.ctx.settings["active_profile"] = new
        self.ctx.profile_changed.emit()
        self.refresh(force=True)

    def match_output(self):
        p = self._active()
        if not p:
            return
        if p.get("builtin"):
            QMessageBox.information(self, "Match output",
                                    "This is a built-in profile. Duplicate it first, then match the output.")
            return
        hp = C.shown_output(self.card) == "headphones"
        this, other = ("headphone", "speaker") if hp else ("speaker", "headphone")
        if QMessageBox.question(
                self, "Match output",
                f"Copy the {this} settings to the {other} output of “{p['name']}”?") != QMessageBox.Yes:
            return
        if profiles.match_output(self.ctx.settings, p["name"], hp):
            self.ctx.profile_changed.emit()
            self.refresh(force=True)

    def delete(self):
        p = self._active()
        if not p or p.get("builtin"):
            return
        if QMessageBox.question(self, "Delete profile", f"Delete “{p['name']}”?") == QMessageBox.Yes:
            profiles.delete_user(self.ctx.settings, p["name"])
            self.ctx.settings["active_profile"] = "Default"
            self.ctx.profile_changed.emit()
            self.refresh(force=True)

    def choose_avatar(self):
        p = self._active()
        if not p:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose profile avatar", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            profiles.set_avatar(self.ctx.settings, p["name"], path)
            self.ctx.profile_changed.emit()
            self.refresh(force=True)

    def clear_avatar(self):
        p = self._active()
        if p:
            profiles.set_avatar(self.ctx.settings, p["name"], None)
            self.ctx.profile_changed.emit()
            self.refresh(force=True)

    def export_profile(self):
        p = profiles.find(self.ctx.settings, self.combo.currentText())
        if not p:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export profile", f"{p['name']}.json", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(p, f, indent=2)
        except OSError as e:
            QMessageBox.warning(self, "Export profile", f"Cannot write: {e}")

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import profile", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                p = json.load(f)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Import profile", f"Cannot read: {e}")
            return
        if not isinstance(p, dict) or not p.get("name") or not isinstance(p.get("fx"), dict):
            QMessageBox.warning(self, "Import profile", "Not a profile file.")
            return
        p = dict(p)
        p["builtin"] = False
        p["author"] = "Imported"
        p.setdefault("art", "custom")
        names = {x["name"] for x in profiles.all_profiles(self.ctx.settings)}
        if p["name"] in names:
            p["name"] = f"{p['name']} (imported)"
        self.ctx.settings["profiles"].append(p)
        self.ctx.settings["active_profile"] = p["name"]
        self.ctx.profile_changed.emit()
        self.refresh(force=True)

    # --- state -----------------------------------------------------------------
    def refresh(self, force=False):
        s = self.ctx.settings
        all_p = profiles.all_profiles(s)
        names = [p["name"] for p in all_p]
        active = s["active_profile"] if s["active_profile"] in names else "Default"
        if force or self._profiles_shown != names:
            self._profiles_shown = names
            self.combo.blockSignals(True)
            self.combo.clear()
            self.combo.addItems(names)
            self.combo.blockSignals(False)
            self.carousel.set_profiles(all_p, active)
        self.combo.setCurrentText(active)
        if self.carousel.current != active:
            self.carousel.set_current(active)
        prof = profiles.find(s, active)
        if not self.card.present:
            return
        snap = self.card.snapshot()
        dirty = not profiles.matches(prof, snap)
        self.modified.setText("● modified" if dirty else "")
        self.act_revert.setEnabled(dirty)
        user = bool(prof and not prof.get("builtin"))
        self.act_rename.setEnabled(user)
        self.act_delete.setEnabled(user)
        self.act_save.setEnabled(user and dirty)

        direct = C.direct_on(self.card)
        sbx = bool(self.card.get(C.SBX, False))
        self.sbx.setCheckedSilently(sbx)
        self.sbx.setEnabled(not direct)
        if direct:
            self.banner.text.setText("Direct Mode is on: audio goes straight to the DAC and the SBX "
                                     "effects are bypassed. Changes here are kept for when it's off.")
            self.banner.button.show()
        self.banner.setVisible(direct)
        for e, ec in self.effects.items():
            on, lvl = snap["fx"][e]
            ec.set_state(on, lvl)
        self.svmode.set_value(snap["sv_mode"])


# =====================================================================================
class EqPage(Page):
    title = "Equalizer"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.sw = ToggleSwitch()
        self.sw.setToolTip("Equalizer on/off")
        self.sw.toggled.connect(lambda on: self.card.set(C.EQ_ON, on))
        self.header("Equalizer", self.sw, [info_button(lambda: (
            f"A 10-band graphic EQ on the AE-9's DSP, with Creative's "
            f"{len(self.card.items(C.EQ_PRESET))} presets.\n\n"
            "Drag a point (or scroll over it) to change a band by 1 dB. Pre-gain, on the left, "
            "lowers the level going into the EQ so boosts don't clip.\n\n"
            "Save your own curves with +. The EQ is heard when Direct Mode is off and SBX is on "
            "(from driver 0.14, with SBX off too)."))])

        row = QHBoxLayout()
        row.setSpacing(10)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(320)
        self.combo.activated.connect(self._picked)
        plus = tool("plus", "Save this curve as a preset", 26)
        plus.clicked.connect(self.save_as)
        flat = tool("refresh", "Reset to flat", 24)
        flat.clicked.connect(lambda: self._apply_hw("Flat"))
        dots = tool("dots", "More", 26)
        dots.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(self)
        self.act_rename = m.addAction("Rename", self.rename)
        self.act_delete = m.addAction("Delete", self.delete)
        dots.setMenu(m)
        row.addWidget(self.combo)
        row.addWidget(plus)
        row.addWidget(flat)
        row.addWidget(dots)
        row.addStretch()
        self.lay.addLayout(row)

        self.banner = Banner("", warn=True)
        self.lay.addWidget(self.banner)

        self.graph = EqGraph(C.EQ_BAND_LABELS)
        self.graph.setMinimumHeight(300)
        self._band_set = Throttle(self._set_band, 40)
        self.graph.bandChanged.connect(self._band_set)
        self.lay.addWidget(self.graph, 1)
        self.lay.addWidget(label("Values are whole dB. Creative's presets use finer steps internally; "
                                 "editing a band rounds it.", "hint", wrap=True))
        self.user_name = None

    def _set_band(self, idx, db):
        self.card.set(C.EQ_CONTROLS[idx], C.eq_db_to_raw(db))
        if not self.card.get(C.EQ_ON):
            self.card.set(C.EQ_ON, True)

    def _apply_hw(self, name):
        # Apply the actual curve (the Commander data can differ from the
        # driver's own table), then keep a matching enum label if there is one.
        curve = profiles.hw_eq_curve(name, profiles.zxr_headphones(self.card))
        if name in self.card.items(C.EQ_PRESET):
            self.card.set(C.EQ_PRESET, name, force=True)
        if curve is not None:
            self.card.set_eq_db(curve)
        self.card.set(C.EQ_ON, True)
        self.refresh()

    def _picked(self, i):
        kind, name = self.combo.itemData(i) or (None, None)
        if kind == "hw":
            self._apply_hw(name)
        elif kind == "user":
            self.card.set_eq_db(self.ctx.settings["eq_presets"][name])
            self.card.set(C.EQ_ON, True)
            self.refresh()

    def save_as(self):
        name, ok = QInputDialog.getText(self, "Save EQ preset", "Preset name:", text="My EQ")
        name = name.strip()
        if ok and name:
            if name in profiles.hw_eq_presets():
                QMessageBox.warning(self, "Save EQ preset", "That name belongs to a built-in preset.")
                return
            presets = dict(self.ctx.settings["eq_presets"])
            presets[name] = self.card.eq_db()
            self.ctx.settings["eq_presets"] = presets
            self.refresh()

    def rename(self):
        if not self.user_name:
            return
        new, ok = QInputDialog.getText(self, "Rename EQ preset", "Preset name:", text=self.user_name)
        new = new.strip()
        if ok and new and new not in profiles.hw_eq_presets():
            presets = dict(self.ctx.settings["eq_presets"])
            presets[new] = presets.pop(self.user_name)
            self.ctx.settings["eq_presets"] = presets
            self.refresh()

    def delete(self):
        if not self.user_name:
            return
        presets = dict(self.ctx.settings["eq_presets"])
        presets.pop(self.user_name, None)
        self.ctx.settings["eq_presets"] = presets
        self.refresh()

    def refresh(self):
        if not self.card.present:
            return
        vals = self.card.eq_db()
        users = self.ctx.settings["eq_presets"]
        hw_presets = profiles.hw_eq_presets(profiles.zxr_headphones(self.card))
        current = None
        for n, curve in hw_presets.items():
            if profiles.eq_equal(curve, vals):
                current = ("hw", n)
                vals = curve  # show the 0.1 dB curve
                break
        if current is None:
            for n, v in users.items():
                if profiles.eq_equal(v, vals):
                    current = ("user", n)
                    break
        self.user_name = current[1] if current and current[0] == "user" else None
        self.act_rename.setEnabled(bool(self.user_name))
        self.act_delete.setEnabled(bool(self.user_name))

        self.combo.blockSignals(True)
        self.combo.clear()
        items = list(self.card.items(C.EQ_PRESET))
        for k, n in enumerate(items):
            # newer drivers list the game presets last: give them a heading
            if n in profiles.GAME_EQ_PRESETS and k > 0 and items[k - 1] not in profiles.GAME_EQ_PRESETS \
                    and all(m in profiles.GAME_EQ_PRESETS for m in items[k:]):
                self.combo.insertSeparator(self.combo.count())
                self.combo.addItem("Games", ("heading", None))
                head = self.combo.model().item(self.combo.count() - 1)
                head.setEnabled(False)
                f = head.font()
                f.setBold(True)
                head.setFont(f)
            self.combo.addItem(n, ("hw", n))
        # Commander presets the driver's enum does not list (game curves).
        for n in hw_presets:
            if n not in items:
                self.combo.addItem(n, ("hw", n))
        if users:
            self.combo.insertSeparator(self.combo.count())
            for n in users:
                self.combo.addItem(icons.icon("star", T.ACCENT_HI, size=16), n, ("user", n))
        if current is None:
            self.combo.insertSeparator(self.combo.count())
            self.combo.addItem("Custom (unsaved)", ("none", None))
            self.combo.setCurrentIndex(self.combo.count() - 1)
        else:
            for i in range(self.combo.count()):
                if self.combo.itemData(i) == current:
                    self.combo.setCurrentIndex(i)
        self.combo.blockSignals(False)

        on = bool(self.card.get(C.EQ_ON))
        self.sw.setCheckedSilently(on)
        self.graph.set_values(vals)
        audible = on and self.card.eq_path
        self.graph.setActive(audible)
        sbx = bool(self.card.get(C.SBX))
        if self.card.get(C.SCOUT) and not sbx and not C.direct_on(self.card):
            msg = "Scout Mode is on with SBX off, so neither its EQ curve nor yours is heard."
        elif self.card.get(C.SCOUT):
            msg = "Scout Mode is on and is using the EQ. Turn it off to get your EQ back."
        elif C.direct_on(self.card):
            msg = "Direct Mode is on, so the EQ is bypassed (Playback page)."
        elif not sbx and not self.card.eq_path:
            msg = "SBX is off, so the EQ is bypassed (SBX Profile page)."
        else:
            msg = ""
        self.banner.text.setText(msg)
        self.banner.setVisible(bool(msg))


# =====================================================================================
class PlaybackPage(Page):
    title = "Playback"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.header("Playback")
        self.lay, setup, digital = self.add_tabs(["Speakers/Headphones", "Speaker Setup", "Digital"])
        self.setup = SpeakerSetup(ctx)
        setup.addWidget(self.setup)
        # The ZxR has no speaker setup controls: no tab, not a "needs a newer
        # driver" page. (The AE-9/AE-7 keep it.)
        if not C.feature("speaker_setup", True):
            self.tab_bar.buttons[1].setVisible(False)
            self.tab_stack.widget(1).setVisible(False)
            if self.tab_stack.currentIndex() == 1:
                self.show_tab(0, save=False)

        grid = QGridLayout()
        grid.setHorizontalSpacing(30)
        grid.setVerticalSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(10)

        dev = QHBoxLayout()
        dcol = QVBoxLayout()
        dcol.setSpacing(0)
        dcol.addWidget(label("Playback device:", "sectionTitle"))
        self.dev_name = label("—", "sectionTitle")
        dcol.addWidget(self.dev_name)
        dev.addLayout(dcol)
        dev.addStretch()
        self.set_default = QPushButton("Set Default")
        self.set_default.setMinimumWidth(150)
        self.set_default.clicked.connect(self._make_default)
        self.default_ok = QLabel()
        dev.addWidget(self.set_default)
        dev.addWidget(self.default_ok)
        left.addLayout(dev)

        left.addWidget(label("Output", "sectionTitle"))
        # headphones in the head unit's 3.5 mm jack while it plays on speakers:
        # silent headphones are easy to mistake for a broken install
        self.hp_hint = Banner("Headphones are plugged into the head unit, but the card plays "
                              "on Speakers.", "Use Headphones")
        self.hp_hint.button.clicked.connect(lambda: self.ctx.set_output("headphones"))
        later = QPushButton("Not now")
        later.setCursor(Qt.PointingHandCursor)
        later.clicked.connect(self._hp_hint_later)
        self.hp_hint.layout().addWidget(later)
        self.hp_hint.hide()
        self._hp_hint_off = False      # "Not now": hidden until the next plug-in
        left.addWidget(self.hp_hint)
        self.group = QButtonGroup(self)
        self.r_spk = QRadioButton()
        self.r_hp = QRadioButton()
        self.group.addButton(self.r_spk, 0)
        self.group.addButton(self.r_hp, 1)
        self._output_states = {0: "speakers", 1: "headphones"}
        self.group.idClicked.connect(
            lambda i: self.ctx.set_output(self._output_states.get(i, "speakers")))

        def out_row(radio, icon_name, title):
            w = QWidget()
            g = QGridLayout(w)
            g.setContentsMargins(0, 4, 0, 4)
            g.setHorizontalSpacing(12)
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, T.TEXT, 22))
            g.addWidget(radio, 0, 0)
            g.addWidget(ic, 0, 1)
            t = label(title)
            t.setStyleSheet("font-size:15px;")
            g.addWidget(t, 0, 2)
            sub = label("", "muted", wrap=True)
            g.addWidget(sub, 1, 2, 1, 2)
            g.setColumnStretch(3, 1)
            return w, g, sub

        w, g, self.spk_sub = out_row(self.r_spk, "speaker", "Speakers")
        self.spk_cfg = QComboBox()
        self.spk_cfg.setToolTip("Speaker setup the DSP mixes for (used when Direct Mode is off)")
        self.spk_cfg.setMinimumWidth(150)
        self.spk_cfg.activated.connect(self._speaker_cfg)
        g.addWidget(self.spk_cfg, 0, 4)
        # PipeWire profile: stereo or 5.1 stream. Offered only with the driver's
        # profile set; usable in Direct Mode too, where Speaker Config is greyed.
        self.stream = QComboBox()
        self.stream.setMinimumWidth(150)
        self.stream.addItem("Stereo Stream", False)
        self.stream.addItem("5.1 Stream", True)
        self.stream.setToolTip(STREAM_TIP)
        self.stream.activated.connect(lambda i: self._switch_stream(self.stream.itemData(i)))
        g.addWidget(self.stream, 1, 4)
        self._stream_pending = None
        left.addWidget(w)
        w, g, self.hp_sub = out_row(self.r_hp, "headphones", "Headphones")
        # Headphone Gain (the AE-7's; the AE-9's is the head unit's switch)
        self.hp_gain = QComboBox()
        self.hp_gain.setMinimumWidth(150)
        self.hp_gain.setToolTip("Headphone gain: match it to your headphones' impedance")
        self.hp_gain.activated.connect(
            lambda i: self._set_hp_gain(self.hp_gain.itemData(i)))
        g.addWidget(self.hp_gain, 0, 4)
        self.hp_gain.setVisible(False)
        # auto switch on the head unit's 3.5 mm headphone jack (newer drivers)
        self.hp_auto_row = QWidget()
        ar = QHBoxLayout(self.hp_auto_row)
        ar.setContentsMargins(0, 4, 0, 0)
        ar.setSpacing(10)
        self.hp_auto = ToggleSwitch()
        self.hp_auto.toggled.connect(lambda on: self.card.set(C.HU_AUTO, on))
        ar.addWidget(self.hp_auto)
        ar.addWidget(label("Auto switch on headphone plug", "muted"))
        ar.addWidget(info_button(
            "Plug headphones into the head unit's 3.5 mm headphone jack and the card switches to "
            "headphones; unplug and it goes back to speakers, about a second and a half "
            "after the plug settles. Same switch as holding the knob, and each output keeps "
            "its own volume.\n\n"
            "It acts once per plug change: switch back yourself afterwards and it stays that "
            "way until the next plug or unplug.\n\n"
            "Only the 3.5 mm headphone jack reports plugs: the 1/4\" headphone jack can't "
            "switch outputs by itself."))
        ar.addStretch()
        g.addWidget(self.hp_auto_row, 2, 2, 1, 3)
        self.hp_auto_row.setVisible(False)
        # headphone profile: Creative's EQ curve per headphone model (newer drivers)
        self.hp_prof_row = QWidget()
        pr = QGridLayout(self.hp_prof_row)
        pr.setContentsMargins(0, 4, 0, 0)
        pr.setHorizontalSpacing(10)
        pr.addWidget(label("Headphone Profile", "muted"), 0, 0)
        self.hp_prof = QComboBox()
        self.hp_prof.setMinimumWidth(250)
        self.hp_prof.activated.connect(self._pick_hp_profile)
        pr.addWidget(self.hp_prof, 0, 1)
        pr.addWidget(info_button(hp_profile_tip()), 0, 2)
        self.hp_make = QPushButton("Make custom profile…")
        self.hp_make.clicked.connect(self._make_hp_profile)
        pr.addWidget(self.hp_make, 1, 1, Qt.AlignLeft)
        pr.setColumnStretch(3, 1)
        self.hp_prof_note = label("", "hint", wrap=True)
        pr.addWidget(self.hp_prof_note, 2, 0, 1, 4)
        g.addWidget(self.hp_prof_row, 3, 2, 1, 3)
        self.hp_prof_row.setVisible(False)
        self._hp_sig = None
        # driver 0.12.2: the DSP's headphone virtualization, and that mix on the line out
        self.virt_row = QWidget()
        vr = QGridLayout(self.virt_row)
        vr.setContentsMargins(0, 4, 0, 0)
        vr.setHorizontalSpacing(10)
        self.hp_virt = ToggleSwitch()
        self.hp_virt.toggled.connect(lambda on: self.card.set(C.HP_VIRT, on))
        vr.addWidget(self.hp_virt, 0, 0)
        vr.addWidget(label("Headphone virtualization (Virtual 7.1)", "muted"), 0, 1)
        vr.addWidget(info_button(HP_VIRT_TIP), 0, 2)
        self.line_virt = ToggleSwitch()
        self.line_virt.toggled.connect(self._line_virt)
        vr.addWidget(self.line_virt, 1, 0)
        self.line_virt_parts = (self.line_virt, label("Apply headphone virtualization to Line Out", "muted"),
                                info_button(LINE_VIRT_TIP))
        vr.addWidget(self.line_virt_parts[1], 1, 1)
        vr.addWidget(self.line_virt_parts[2], 1, 2)
        vr.setColumnStretch(3, 1)
        self.virt_note = label("", "hint", wrap=True)
        vr.addWidget(self.virt_note, 2, 0, 1, 4)
        g.addWidget(self.virt_row, 4, 2, 1, 3)
        self.virt_row.setVisible(False)
        self.hp_sub.setText(hp_where())
        self.hp_sub.setToolTip(headphones_tip())
        left.addWidget(w)

        left.addSpacing(6)
        dm = QHBoxLayout()
        dm.addWidget(label("Direct Mode", "sectionTitle"))
        dm.addWidget(info_button(DIRECT_TIP + ("" if C.restarts_stream_on_direct() else DIRECT_PAUSE_TIP)
                                 + (DIRECT_LEVEL_TIP if C.dsp_full_level() else "")))
        dm.addStretch()
        left.addLayout(dm)
        dmr = QHBoxLayout()
        self.direct = ToggleSwitch()
        self.direct.toggled.connect(self._direct_toggled)
        self.direct_lbl = label("", "bigValue")
        dmr.addWidget(self.direct)
        dmr.addWidget(self.direct_lbl)
        dmr.addStretch()
        left.addLayout(dmr)

        # optical (S/PDIF) out, on drivers that have it (Digital tab)
        self.optical_box = QWidget()
        ob = QVBoxLayout(self.optical_box)
        ob.setContentsMargins(0, 0, 0, 0)
        ob.setSpacing(8)
        oh = QHBoxLayout()
        oh.addWidget(label("Optical Out (S/PDIF)", "sectionTitle"))
        oh.addWidget(info_button(optical_tip))
        oh.addStretch()
        ob.addLayout(oh)
        self.optical_switch_row = QWidget()
        orow = QHBoxLayout(self.optical_switch_row)
        orow.setContentsMargins(0, 0, 0, 0)
        self.optical = ToggleSwitch()
        self.optical.toggled.connect(lambda on: self.card.set(C.OPTICAL_OUT, on))
        self.optical_lbl = label("", "bigValue")
        orow.addWidget(self.optical)
        orow.addWidget(self.optical_lbl)
        orow.addStretch()
        ob.addWidget(self.optical_switch_row)
        self.optical_note = label("", "hint", wrap=True)
        ob.addWidget(self.optical_note)
        self.optical_untested = label("", "hint", wrap=True)
        self.optical_untested.setVisible(False)
        ob.addWidget(self.optical_untested)

        # driver 0.12.0: optical is also its own output (hw:AE9,4)
        self.oo_box = QWidget()
        sb = QVBoxLayout(self.oo_box)
        sb.setContentsMargins(0, 6, 0, 0)
        sb.setSpacing(6)
        sb.addWidget(label("Its own output", "subTitle"))
        srow = QHBoxLayout()
        self.oo_name = label("", "sectionTitle")
        srow.addWidget(self.oo_name)
        srow.addStretch()
        self.oo_default = QPushButton("Set Default")
        self.oo_default.setMinimumWidth(150)
        self.oo_default.clicked.connect(self._optical_default)
        self.oo_ok = QLabel()
        srow.addWidget(self.oo_default)
        srow.addWidget(self.oo_ok)
        sb.addLayout(srow)
        self.oo_note = label("", "hint", wrap=True)
        sb.addWidget(self.oo_note)
        # what optical plays: one choice (mirror switch, effects loop, encoder)
        self.plays_row = QWidget()
        mr = QHBoxLayout(self.plays_row)
        mr.setContentsMargins(0, 4, 0, 0)
        mr.setSpacing(12)
        mr.addWidget(label("Optical out plays"))
        self.plays = QComboBox()
        self.plays.setMinimumWidth(340)
        self.plays.activated.connect(self._pick_plays)
        mr.addWidget(self.plays)
        mr.addWidget(info_button(lambda: (
            OPTICAL_PLAYS_TIP if C.is_ae9() else
            OPTICAL_PLAYS_TIP + (
                "\n\nThe ZxR's What U Hear is stereo, so its encoder sends 2.0. For 5.1, "
                "play a pre-encoded AC-3/DTS file with ae9-optical-passthrough.") if C.is_zxr()
            else OPTICAL_PLAYS_TIP + (
                "\n\nThe AE-7 has no mirror with driver 0.14.0, and no encoder yet: those two "
                "aren't offered on it."))))
        mr.addStretch()
        sb.addWidget(self.plays_row)
        self.plays_note = label("", "hint", wrap=True)
        sb.addWidget(self.plays_note)
        # passthrough: shown, not switched (ae9-optical-passthrough sets it per file)
        self.pt_row = QWidget()
        pr = QHBoxLayout(self.pt_row)
        pr.setContentsMargins(0, 4, 0, 0)
        pr.setSpacing(12)
        pr.addWidget(label("Passthrough"))
        self.pt_lbl = label("", "bigValue")
        pr.addWidget(self.pt_lbl)
        pr.addWidget(info_button(PASSTHROUGH_TIP))
        self.pt_clear = QPushButton("Back to PCM")
        self.pt_clear.setToolTip("Clears the non-audio flag, if a passthrough was left on: "
                                 "normal audio plays as noise or silence until it's cleared")
        self.pt_clear.clicked.connect(self._clear_passthrough)
        pr.addWidget(self.pt_clear)
        pr.addStretch()
        sb.addWidget(self.pt_row)
        self.oo_box.setVisible(False)
        ob.addWidget(self.oo_box)

        ob.addSpacing(6)
        ob.addWidget(label("Audio Quality", "sectionTitle"))
        self.optical_quality = label("", "bigValue")
        ob.addWidget(self.optical_quality)
        self.optical_quality_note = label("", "hint", wrap=True)
        ob.addWidget(self.optical_quality_note)
        self.optical_box.setVisible(False)
        digital.addWidget(self.optical_box)
        self.optical_missing = label("Optical out and in need driver v0.8.0 or newer.", "muted", wrap=True)
        digital.addWidget(self.optical_missing)
        digital.addStretch()

        right = QVBoxLayout()
        right.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self.diagram = SpeakerDiagram()
        right.addWidget(self.diagram, 0, Qt.AlignHCenter)
        self.test = QPushButton("Test")
        self.test.setFixedWidth(120)
        self.test.clicked.connect(self._test)
        right.addWidget(self.test, 0, Qt.AlignHCenter)
        self.diagram.clicked.connect(self._test_one)
        self.test_hint = label("", "muted")
        self.test_hint.setAlignment(Qt.AlignCenter)
        right.addWidget(self.test_hint, 0, Qt.AlignHCenter)
        ctx.tone.step.connect(self._tone_step)

        grid.addLayout(left, 0, 0)
        grid.addLayout(right, 0, 1)

        # Filters / quality
        fl = QVBoxLayout()
        self.filters_box = QWidget()
        fb = QVBoxLayout(self.filters_box)
        fb.setContentsMargins(0, 0, 0, 0)
        fb.setSpacing(6)
        fh = QHBoxLayout()
        fh.addWidget(label("Filters", "sectionTitle"))
        fh.addStretch()
        fh.addWidget(info_button(dac_filter_tip, "About the DAC filter"))
        fb.addLayout(fh)
        self.filter = QComboBox()
        self.filter.activated.connect(lambda i: self.card.set(C.DAC_FILTER, self.filter.itemData(i)))
        fb.addWidget(self.filter)
        fl.addWidget(self.filters_box)
        ql = QVBoxLayout()
        qh = QHBoxLayout()
        qh.addWidget(label("Audio Quality", "sectionTitle"))
        qh.addStretch()
        qh.addWidget(info_button(
            "The sample rate PipeWire runs the card at, and the bit depth the card plays.\n\n"
            "Automatic follows what's playing. A fixed rate resamples everything to it.\n\n"
            "Direct Mode plays up to 384 kHz in stereo (44.1 and 88.2 kHz with driver "
            "0.9.4+, 176.4 kHz with 0.9.7+) and up to 192 kHz on a 5.1 stream. With "
            "Direct Mode off the DSP runs at 48 or 96 kHz (48 kHz only before driver "
            "0.9.4). A rate the card can't play right now moves to the nearest one it can, "
            "and your pick comes back when it can. 176.4 kHz and up also use a bigger "
            "buffer (PipeWire quantum), so they don't crackle.\n\n"
            "The bit depth applies when the card is opened; the app reopens it for you "
            "(a short gap).\n\n"
            "The rate is PipeWire's global clock (written to "
            "~/.config/pipewire/pipewire.conf.d/90-sbae9-sbc-rates.conf)."))
        ql.addLayout(qh)
        qrow = QHBoxLayout()
        self.quality = QComboBox()
        # the long "experimental" label shouldn't widen the column
        self.quality.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.quality.setMinimumContentsLength(15)
        self.quality.view().setMinimumWidth(300)
        self.quality.activated.connect(self._quality)
        qrow.addWidget(self.quality, 1)
        self.depth = QComboBox()
        self.depth.activated.connect(self._depth)
        self.depth.setMaximumWidth(110)
        qrow.addWidget(self.depth, 0)
        ql.addLayout(qrow)
        self.rate_note = label("", "muted", wrap=True)
        ql.addWidget(self.rate_note)
        self.now_playing = label("", "muted")
        ql.addWidget(self.now_playing)
        fl.addWidget(label("", "muted"))
        grid.addLayout(fl, 1, 0, Qt.AlignTop)
        grid.addLayout(ql, 1, 1, Qt.AlignTop)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        self.lay.addLayout(grid)
        self.lay.addStretch()
        ctx.pw.updated.connect(self._on_pw)

    def _speaker_cfg(self, i):
        """User picked a speaker layout: set it on the card, then match the stream.
        Only user picks switch the profile; driver changes to Speaker Config
        (it follows the stream itself) just refresh the view."""
        k = self.spk_cfg.itemData(i)
        if k != self.card.get(C.SPEAKER_CFG):
            self.ctx.set_speaker_cfg(k)
        items = self.card.items(C.SPEAKER_CFG)
        if 0 <= k < len(items):
            self._switch_stream(items[k] in SURROUND_CFGS)

    def _switch_stream(self, surround):
        if self.ctx.set_stream_layout(surround):
            # the dump lags behind; hold the shown choice until it catches up
            self._stream_pending = (surround, time.monotonic())

    def _make_default(self):
        n = self.ctx.pw.nodes
        if n.sink:
            pipewire.set_default(n.sink["id"])
            self.ctx.pw.refresh()

    def _test(self):
        if self.ctx.tone.running:
            self.ctx.tone.stop()
            return
        self._play_test(self.test_channels())

    def _test_one(self, ch):
        self._play_test([ch])

    def _play_test(self, chans):
        n = self.ctx.pw.nodes
        self.ctx.tone.start(n.sink["name"] if n.sink else None, chans,
                            n.stream_layout() == "surround")

    def test_channels(self):
        """Speakers that can be tested on their own: all of the layout on a 5.1
        stream; left and right on a stereo one (the DSP makes the rest)."""
        if self.ctx.pw.nodes.stream_layout() == "surround" or self.diagram.mode == "headphones":
            spk = self.diagram_speakers() if self.diagram.mode != "headphones" else {"left", "right"}
            return [c for c in TONE_ORDER if c in spk]
        return ["left", "right"]

    def diagram_speakers(self):
        cfg = self.diagram.config or "2.0"
        spk = {"left", "right"}
        if cfg == "5.1":
            spk.add("center")
        if cfg in SURROUND_CFGS:
            spk |= {"rear-left", "rear-right"}
        if cfg.endswith(".1"):
            spk.add("sub")
        return spk

    def _tone_step(self, ch):
        self.diagram.set_state(playing=ch)
        self.test.setText("Stop" if ch else "Test")

    def _quality(self, i):
        self.ctx.settings["rate_mode"] = self.quality.itemData(i)
        self.ctx.apply_rate(user=True)
        self.refresh()

    def _depth(self, i):
        k = self.depth.itemData(i)
        if k is None or not self.card.has(C.BIT_DEPTH) or k == self.card.get(C.BIT_DEPTH):
            return
        self.ctx.set_bit_depth(k)

    def _refresh_quality(self, n):
        ctx = self.ctx
        rates = ctx.active_rates()
        dragons = ctx.dragons_available()
        choice = ctx.settings["rate_mode"] or 0
        # show what PipeWire is forced to now, whoever set it (0 = Automatic)
        eff = pipewire.current_force_rate()
        offered = pipewire.offered_rates()
        if C.module_param("pcm_rates") == "0" and C.is_ae9():
            offered = pipewire.RATES      # listed, greyed out: Settings can turn them on
        if [self.quality.itemData(k) for k in range(1, self.quality.count())] != offered:
            self.quality.clear()
            self.quality.addItem("", 0)
            for r in offered:
                self.quality.addItem(f"{r / 1000:g} kHz", r)
        model = self.quality.model()
        auto = ctx.rate_set()       # Automatic never reaches the experimental rate
        span = f"{min(auto) / 1000:g}" if len(auto) == 1 else f"{min(auto) / 1000:g}–{max(auto) / 1000:g}"
        self.quality.setItemText(0, f"Auto ({span} kHz)")
        for k in range(1, self.quality.count()):
            r = self.quality.itemData(k)
            exp = dragons and r == 96000
            stereo_only = r in pipewire.CD_RATES or r == 384000
            self.quality.setItemText(k, f"{r / 1000:g} kHz" + (" (experimental: here be dragons)" if exp else ""))
            model.item(k).setEnabled(r in rates or exp)
            model.item(k).setToolTip("Stereo only" if stereo_only and n.stream_layout() == "surround" else "")
        i = self.quality.findData(eff)
        self.quality.setCurrentIndex(i if i >= 0 else 0)

        direct = C.direct_on(self.card)
        note = ""
        if C.module_param("pcm_rates") == "0" and C.is_ae9():
            note = "High rates are off in the driver (pcm_rates=0; see Settings → Device)."
        elif not direct:
            note = "DSP mode runs at 48 or 96 kHz." if C.dsp_96k() else "DSP mode runs at 48 kHz."
        elif n.stream_layout() == "surround":
            note = f"5.1 plays at {'/'.join(f'{r / 1000:g}' for r in ctx.rate_set())} kHz"
            stereo = [r for r in offered if r not in ctx.rate_set()]
            note += (f"; {'/'.join(f'{r / 1000:g}' for r in stereo)} kHz are stereo only." if stereo else ".")
            if dragons:
                note += (" 96 kHz is experimental: it stutters more and more as it plays, "
                         "and needs a Windows capture to fix.")
        outside = bool(eff) and eff != pipewire.effective_rate(choice, rates)
        if choice and choice not in rates and note and not outside:
            note += f" Your {choice / 1000:g} kHz comes back when it can."
        if outside:
            note = (note + " " if note else "") + f"PipeWire is set to {eff / 1000:g} kHz outside the app."
        if self.ctx.depth_pending:
            other = pipewire.card_held_by_other()
            note = (note + " " if note else "") + (
                f"New bit depth applies once {other} lets go of the card." if other
                else "New bit depth applies to the next stream.")
        self.rate_note.setText(note)
        self.rate_note.setVisible(bool(note))

        # bit depth: a card control on newer drivers, else the module option
        items = self.card.items(C.BIT_DEPTH) if self.card.has(C.BIT_DEPTH) else []
        if items:
            if [self.depth.itemText(k) for k in range(self.depth.count())] != items:
                self.depth.clear()
                for k, it in enumerate(items):
                    self.depth.addItem(it, k)
            self.depth.setCurrentIndex(self.card.get(C.BIT_DEPTH, 0) or 0)
            self.depth.setEnabled(True)
            self.depth.setToolTip("Bit depth the card plays; the app reopens the card to apply it")
            bits = items[self.card.get(C.BIT_DEPTH, 0) or 0]
        else:
            bits = C.fixed_bits()
            self.depth.clear()
            self.depth.addItem(bits, None)
            self.depth.setEnabled(False)
            self.depth.setToolTip(C.for_card("The AE-9 plays 32-bit only") if C.feature("formats")
                                  else "Set by the driver's pcm_bits option; newer drivers let you "
                                  "change it here")

        live = pipewire.card_stream()
        dsd = None if live else pipewire.card_dsd()
        if dsd:
            self.now_playing.setText(f"Running now: {dsd_text(dsd)}")
        elif live:
            rate, ch = live
            chans = {1: "mono", 2: "stereo", 6: "5.1"}.get(ch, f"{ch} ch")
            self.now_playing.setText(f"Running now: {rate / 1000:g} kHz · {bits} · {chans}")
        else:
            self.now_playing.setText("Idle")

    def refresh(self):
        n = self.ctx.pw.nodes
        self.dev_name.setText(output_name(n.sink) if n.sink else C.for_card("AE-9 not found in PipeWire"))
        self.set_default.setEnabled(bool(n.sink) and not n.sink_is_default)
        self.set_default.setText("Default device" if n.sink_is_default else "Set Default")
        self.default_ok.setPixmap(icons.pixmap("check", T.ACCENT_HI if n.sink_is_default else T.DIM, 22))
        self._refresh_quality(n)

        layout = n.stream_layout()
        if self._stream_pending:
            want, t = self._stream_pending
            if (layout == "surround") == want or time.monotonic() - t > 6:
                self._stream_pending = None
            else:
                layout = "surround" if want else "stereo"
        self.stream.setVisible(n.can_switch_layout() and C.feature("speaker_setup", True))
        self.stream.setEnabled(layout is not None)
        self.stream.setCurrentIndex(1 if layout == "surround" else 0)
        self.stream.setToolTip(STREAM_TIP if layout or not n.card_profile() else
                               f"Card profile: {n.card_profile()} (set elsewhere; left alone)")

        if not self.card.present:
            return
        state = C.shown_output(self.card)
        out = 1 if state == "headphones" else 0
        (self.r_hp if out else self.r_spk).setChecked(True)
        plugged = self.card.has(C.HU_PHONES) and bool(self.card.get(C.HU_PHONES))
        self._refresh_hp_gain()
        card_jack = not self.card.has(C.HU_PHONES) and self.card.has(C.CARD_PHONES)
        if card_jack:
            # the AE-7's own headphone jack reports plugs
            plugged = bool(self.card.get(C.CARD_PHONES))
            self.hp_hint.text.setText("Headphones are plugged into the card, but it plays "
                                      "on Speakers.")
            self.hp_sub.setText("Headphone jack: plugged in" if plugged
                                else "Headphone jack: nothing plugged in")
            self.hp_sub.setToolTip(headphones_tip())
        elif self.card.has(C.HP_JACK):
            # read-only pin sense (wave 4): never switches the output
            self.hp_sub.setText("Headphone Jack: " + (
                "Plugged" if self.card.get(C.HP_JACK) else "Unplugged"))
            self.hp_sub.setToolTip(HP_JACK_TIP)
        elif self.card.has(C.HU_PHONES):
            self.hp_sub.setText("3.5 mm jack: plugged in" if plugged else "3.5 mm jack: nothing plugged in")
            self.hp_sub.setToolTip("Only the head unit's 3.5 mm headphone jack reports plugs, "
                                   "not the 1/4\" jack")
        else:
            self.hp_sub.setText(hp_where())
            self.hp_sub.setToolTip(headphones_tip())
        if not plugged:
            self._hp_hint_off = False
        self.hp_hint.setVisible(plugged and out == 0 and not self._hp_hint_off
                                and bool(self.ctx.settings["hp_plug_notice"]))
        self.hp_auto_row.setVisible(self.card.has(C.HU_AUTO))
        if self.card.has(C.HU_AUTO):
            self.hp_auto.setCheckedSilently(bool(self.card.get(C.HU_AUTO)))
        self._refresh_hp_profile(out)
        self._refresh_virt(out)
        has_cfg = self.card.has(C.SPEAKER_CFG)
        self.spk_cfg.setVisible(has_cfg)
        cfg = self.card.get_item(C.SPEAKER_CFG) or ("2.1" if has_cfg else "2.0")
        if has_cfg and self.spk_cfg.count() != len(self.card.items(C.SPEAKER_CFG)):
            self.spk_cfg.clear()
            for k, it in enumerate(self.card.items(C.SPEAKER_CFG)):
                self.spk_cfg.addItem(f"{it} Speakers", k)
        if has_cfg:
            self.spk_cfg.setCurrentIndex(self.card.get(C.SPEAKER_CFG, 0) or 0)
        direct = C.direct_on(self.card)
        self.spk_cfg.setEnabled(has_cfg and not direct)
        if C.single_output():
            # The ZxR's Direct Stereo uses Output Select, but the driver also
            # has a Direct Output pin: the two radios switch it in Direct.
            direct_out = self.card.has(C.ZXR_DIRECT_OUTPUT)
            for r in (self.r_spk, self.r_hp):
                r.setEnabled(not direct or direct_out)
        # In Direct Mode the DSP (and Speaker Config) is bypassed: the stream's
        # channels go straight to the outputs.
        shown = ("5.1" if layout == "surround" else "2.0") if direct else cfg
        stream_txt = "5.1 Stream" if layout == "surround" else "Stereo Stream" if layout else ""
        self.spk_sub.setText(" · ".join(x for x in (
            SPEAKER_TEXT.get(shown, shown), stream_txt) if x))
        self.spk_sub.setToolTip(SPEAKER_JACKS.get(shown, ""))
        self.diagram.set_state(mode="headphones" if out == 1 else "speakers", config=shown)
        self.diagram.clickable = set(self.test_channels())
        what = "says each speaker's name" if pipewire.voices_available() else "plays a tone on each speaker"
        hint = f"Test {what};\nclick a speaker to test just that one"
        if not pipewire.voices_available():
            hint += "\n(install alsa-utils for spoken names)"
        self.test_hint.setText(hint)
        self.direct.setCheckedSilently(direct)
        self.direct_lbl.setText("On — DSP bypassed" if direct else "Off — SBX / EQ active")
        dsp_only = C.no_direct(self.card)
        self.direct.setEnabled(not dsp_only)
        if dsp_only:
            self.direct_lbl.setText("Off — DSP only (this card has no Direct Mode Switch yet)")
        self._refresh_optical(layout)
        self.setup.refresh()
        has_filter = self.card.has(C.DAC_FILTER)
        self.filters_box.setVisible(has_filter)
        names = {"Apodizing Fast Roll Off": "Apodizing Fast Roll Off (Windows default)",
                 "Default": "Default (Windows startup filter)", "Fast": "Fast Roll Off",
                 "Slow": "Slow Roll Off"}
        if has_filter:
            if self.filter.count() != len(self.card.items(C.DAC_FILTER)):
                self.filter.clear()
                for k, it in enumerate(self.card.items(C.DAC_FILTER)):
                    self.filter.addItem(names.get(it, it), k)
            self.filter.setCurrentIndex(self.card.get(C.DAC_FILTER, 0) or 0)

    def _set_hp_gain(self, value):
        """Pick the headphone gain. The ZxR's 600 Ohm switch only takes while
        Headphones is selected, so prepare that first instead of letting the
        write fail."""
        if value and C.hp_gain_boolean(self.card):
            # GPIO pin 1 is a relay for a 600 ohm headphone load, not a
            # volume boost (upstream patch_ca0132.c). It only needs the
            # headphone output selected.
            if C.output_state(self.card) != "headphones":
                C.set_output(self.card, "headphones")
        self.card.set(C.HP_GAIN, value)
        self.refresh()

    def _refresh_hp_gain(self):
        has = self.card.has(C.HP_GAIN)
        self.hp_gain.setVisible(has)
        if not has:
            return
        choices = C.hp_gain_choices(self.card)
        boolean = C.hp_gain_boolean(self.card)
        if boolean:
            self.hp_gain.setToolTip("600 Ohm ACM relay (headphone load). Only while Output is "
                                   "Headphones; it changes the load, not the volume.")
        else:
            self.hp_gain.setToolTip("Headphone gain: match it to your headphones' impedance")
        labels = [text for _value, text in choices]
        if [self.hp_gain.itemText(k) for k in range(self.hp_gain.count())] != labels:
            self.hp_gain.clear()
            for value, text in choices:
                self.hp_gain.addItem(text, value)
        # Read the live value: the ZxR keeps the 600 Ohm relay setting across
        # output and Direct changes now, so never show a remembered one.
        value = self.card.get(C.HP_GAIN, 0) or 0
        if boolean:
            value = 1 if value else 0
            # The relay only applies to the ACM headphones. Speakers and
            # Direct Stereo don't have that load; the value is kept for later.
            self.hp_gain.setEnabled(C.output_state(self.card) == "headphones")
        else:
            self.hp_gain.setEnabled(True)
        self.hp_gain.setCurrentIndex(max(0, self.hp_gain.findData(value)))

    def _hp_hint_later(self):
        self._hp_hint_off = True
        self.hp_hint.hide()

    def _refresh_hp_profile(self, out):
        has = self.card.has(C.HP_PROFILE)
        self.hp_prof_row.setVisible(has)
        if not has:
            return
        items = self.card.items(C.HP_PROFILE)
        k = self.card.get(C.HP_PROFILE, 0) or 0
        files = C.hp_item_files(items)
        custom0 = len(items) - C.HP_CUSTOM_SLOTS if len(items) == 1 + len(C.HP_KEYS) + C.HP_CUSTOM_SLOTS else None
        rows = []
        for i, (name, (key, ok)) in enumerate(zip(items, files)):
            empty_slot = custom0 is not None and i >= custom0 and name == f"Custom {i - custom0 + 1}"
            if empty_slot and not ok and i != k:
                continue                    # an empty custom slot: nothing to pick
            rows.append((i, name if ok else f"{name} (file missing)", ok))
        if rows != self._hp_sig:
            self._hp_sig = rows
            self.hp_prof.clear()
            for i, text, ok in rows:
                self.hp_prof.addItem(text, i)
                if not ok:
                    it = self.hp_prof.model().item(self.hp_prof.count() - 1)
                    it.setEnabled(False)
                    it.setToolTip(f"No {key_file(files[i][0])}: reinstall it (ae9-get-firmware for "
                                  "Creative's, ae9-hp-profile for your own)")
        self.hp_prof.setCurrentIndex(max(0, self.hp_prof.findData(k)))
        # shown with the driver's custom slots (0.12.2+); the command comes with
        # the driver's packages, but a source install before 0.12.7 lacks it
        self.hp_make.setVisible(custom0 is not None)
        self.hp_make.setToolTip("Makes a profile for your headphones from AutoEQ's published "
                                "measurements and installs it in a free custom slot"
                                if shutil.which("ae9-hp-profile") else
                                "The driver's ae9-hp-profile command isn't installed: click for how")
        curves = C.headphone_curves()
        direct = C.direct_on(self.card) or self.card.inactive(C.HP_PROFILE)
        self.hp_prof.setEnabled(bool(curves) and not direct)
        live = pipewire.card_stream()
        if not curves:
            note = ("Needs Creative's headphone curves: run sudo ae9-get-firmware "
                    "AECMDMasterInstaller_3.4.92.00.exe (Creative's Sound Blaster Command "
                    "installer for the AE-9).")
        elif direct:
            note = "Works with Direct Mode off."
        elif k and out != 1:
            note = "Acts when the output is Headphones."
        elif k and live and live[0] != 48000:
            note = f"Acts at 48 kHz; the card is playing at {live[0] / 1000:g} kHz now."
        else:
            note = ""
        if (curves and self.ctx.settings["encoder"] in encoder.ENCODERS and encoder.active()
                and not C.hp_live_upload()):
            note = (note + "\n" if note else "") + (
                "While the encoder runs, a new headphone profile loads only after you switch "
                "the encoder off (profiles load when every stream is stopped).")
        if not files[k][1] and k:
            note = (note + "\n" if note else "") + (
                f"{items[k]}: its file is missing, so the profile stays off.")
        if C.untested(C.HP_PROFILE):
            note = (note + "\n" if note else "") + C.for_card(
                "Experimental: headphone profiles haven't been tested on the AE-9 yet.")
        self.hp_prof_note.setText(note)
        self.hp_prof_note.setVisible(bool(note))

    def _pick_hp_profile(self, row):
        i = self.hp_prof.itemData(row)
        if i is not None:
            self.card.set(C.HP_PROFILE, i)

    def _make_hp_profile(self):
        if not shutil.which("ae9-hp-profile"):
            box = QMessageBox(QMessageBox.Information, "Make custom profile",
                              HP_TOOL_MISSING, QMessageBox.Ok, self)
            box.setTextInteractionFlags(Qt.TextSelectableByMouse)
            box.exec()
            return
        dlg = HpProfileDialog(self)
        if dlg.exec() and dlg.installed:
            self._reload_hp_slot(dlg.installed)

    def _reload_hp_slot(self, name):
        """A file installed for the profile already picked loads only on a
        new pick: Off, then it again (the driver's rule)."""
        items = self.card.items(C.HP_PROFILE)
        k = self.card.get(C.HP_PROFILE, 0) or 0
        if 0 < k < len(items) and items[k] == name:
            self.card.set(C.HP_PROFILE, 0)
            QTimer.singleShot(1500, lambda: self.card.set(C.HP_PROFILE, k))

    def _line_virt(self, on):
        if on and QMessageBox.question(
                self, "Headphone virtualization on Line Out",
                "The headphone mix will play from the card's line out (your speakers), at the "
                "headphone volume, and the headphone jack goes silent.\n\n"
                "Turn the head unit's volume knob down first.\n\nSwitch it on now?") != QMessageBox.Yes:
            self.line_virt.setCheckedSilently(False)
            return
        self.card.set(C.LINE_VIRT, on)

    def _refresh_virt(self, out):
        has = self.card.has(C.HP_VIRT) or self.card.has(C.LINE_VIRT)
        self.virt_row.setVisible(has)
        if not has:
            return
        direct = C.direct_on(self.card)
        hp_virt = bool(self.card.get(C.HP_VIRT, True))
        line = bool(self.card.get(C.LINE_VIRT, False))
        self.hp_virt.setCheckedSilently(hp_virt)
        self.line_virt.setCheckedSilently(line)
        self.hp_virt.setEnabled(self.card.has(C.HP_VIRT) and not direct)
        locked = C.locked_on(C.HP_VIRT)
        if locked:
            self.hp_virt.setCheckedSilently(True)
            self.hp_virt.setEnabled(False)
        # (after a switch to another card: no tooltip, as before)
        self.hp_virt.setToolTip(C.for_card(HP_VIRT_LOCKED) if locked else "")
        self.line_virt.setEnabled(self.card.has(C.LINE_VIRT) and not direct)
        if not C.is_ae9():
            # a card without it (the AE-7): left out, not greyed
            for x in self.line_virt_parts:
                x.setVisible(self.card.has(C.LINE_VIRT))
        if direct:
            note = "Direct Mode off only: they're done in the DSP."
        elif out != 1:
            note = "Act when the output is Headphones."
        elif line:
            note = ("Playing from the line out (speakers), not the headphone jack: "
                    "the headphone jack is muted.")
        else:
            note = ""
        if locked and not direct:
            note = (note + " " if note else "") + C.for_card(HP_VIRT_LOCKED)
        self.virt_note.setText(note)
        self.virt_note.setVisible(bool(note))
        if out == 1 and line and not direct:
            self.hp_sub.setText("On Line Out")

    def optical_silent_because(self, layout):
        """Why optical out is silent right now, though switched on: the
        driver feeds it only from a stereo, 24-bit stream at up to 192 kHz."""
        why = []
        if self.card.has(C.BIT_DEPTH) and (self.card.get_item(C.BIT_DEPTH) or "").startswith("32"):
            why.append("32-bit")
        live = pipewire.card_stream()
        rate = live[0] if live else pipewire.current_force_rate()
        if rate and rate > (C.optical_out_max() or 192000):
            why.append(f"{rate / 1000:g} kHz")
        if layout == "surround" or (live and live[1] > 2):
            why.append("5.1 stream")
        if not live and pipewire.card_dsd():
            why.append("native DSD")      # RCA out and headphones only
        if self._direct_silence():
            why.append(f"Direct Mode at {rate / 1000:g} kHz")
        return why

    def _optical_default(self):
        n = self.ctx.pw.nodes
        if n.optical_out:
            pipewire.set_default(n.optical_out["id"])
            self.ctx.pw.refresh()

    def _clear_passthrough(self):
        self.card.clear_passthrough()
        self.refresh()

    def _refresh_separate(self, n):
        """Driver 0.12.0's separate optical output: its sink, and passthrough.
        Returns (rate, channels, format) while something plays to it."""
        has = bool(n.optical_out) or C.has_playback_pcm(C.OPTICAL_OUT_PCM)
        self.oo_box.setVisible(has)
        if not has:
            return None
        node = n.optical_out
        self.oo_name.setText((node.get("description") or optical_out_name()) if node
                             else "Not set up in PipeWire")
        self.oo_default.setVisible(bool(node))
        self.oo_ok.setVisible(bool(node))
        self._refresh_plays(n)
        about = (f"Apps can play to optical on its own, as a second output: 44.1–{optical_top_khz()} kHz, "
                 "16 or 24-bit stereo, with the main output carrying on as before. "
                 + ("While nothing plays to it, optical mirrors the main output. "
                    if self._mirroring() else
                    "While nothing plays to it, optical stays quiet (mirroring is off). ")
                 + "The switch above turns optical off altogether.")
        if node:
            default = n.optical_out_is_default
            self.oo_default.setEnabled(not default)
            self.oo_default.setText("Default device" if default else "Set Default")
            self.oo_ok.setPixmap(icons.pixmap("check", T.ACCENT_HI if default else T.DIM, 22))
            if n.optical_out_count > 1:
                about += ("\n\nPipeWire lists it twice: the driver adds it by itself now, so "
                          "delete ~/.config/pipewire/pipewire.conf.d/ae9-optical-out.conf and "
                          "restart PipeWire (systemctl --user restart pipewire).")
            self.oo_note.setText(about)
        else:
            self.oo_note.setText(
                "The driver has it, but PipeWire doesn't list it yet. The driver's card "
                "profile (config/creative-ae9.conf, installed with its packages) adds it: "
                "update or reinstall the driver package, then restart PipeWire "
                "(systemctl --user restart pipewire).")
        pt = self.card.passthrough()
        self.pt_row.setVisible(pt is not None)
        if pt is not None:
            self.pt_lbl.setText("Active — AC-3 / DTS (non-audio)" if pt else "Off — PCM audio")
            self.pt_lbl.setStyleSheet(f"color:{T.DANGER};" if pt else "")
            self.pt_clear.setVisible(bool(pt))
        return pipewire.optical_out_stream()

    PLAYS = {
        "own": "Its own output",
        "mirror": "Mirror of the main output (bit-exact, no effects)",
        encoder.FX: "Main output with effects (SBX / EQ)",
        "enc": "Encoder: {}",
    }

    def _plays_choice(self):
        mode = self.ctx.settings["encoder"]
        if mode == encoder.FX:
            return encoder.FX
        if mode in encoder.ENCODERS and C.has_encoder():
            return "enc"
        return "mirror" if self._mirroring() and self.card.has(C.OPTICAL_MIRROR) else "own"

    def _refresh_plays(self, n):
        has_mirror = self.card.has(C.OPTICAL_MIRROR)
        cur = self._plays_choice()
        last = self.ctx.settings["encoder_last"]
        last = last if last in encoder.ENCODERS else "ac3"
        enc = self.ctx.settings["encoder"] if cur == "enc" else last
        keys = ["own"] + (["mirror"] if has_mirror else [])
        if (n.what_u_hear and n.optical_out) or cur == encoder.FX:
            keys.append(encoder.FX)
        if C.has_encoder():
            keys.append("enc")
        texts = [self.PLAYS[k].format(encoder.ENCODERS[enc][0]) for k in keys]
        if not has_mirror and self._mirroring():
            texts[0] = "Its own output (mirrors the main output while idle)"
        if [self.plays.itemText(k) for k in range(self.plays.count())] != texts:
            self.plays.clear()
            for k, t in zip(keys, texts):
                self.plays.addItem(t, k)
        self.plays.setCurrentIndex(max(0, self.plays.findData(cur)))
        if cur == "own":
            note = C.for_card("Optical plays only what apps send to AE-9 Optical Out."
                              if has_mirror or not self._mirroring() else
                              "Optical plays what apps send to AE-9 Optical Out, and copies the main "
                              "output while nothing does (driver 0.12.1 makes that a choice).")
        elif cur == "mirror":
            note = C.for_card("While nothing plays to AE-9 Optical Out, optical copies the main output "
                              "as sent: before SBX and EQ, bit for bit.")
        elif cur == encoder.FX:
            playing = encoder.active() and pipewire.optical_out_stream() is not None
            note = ("Optical plays the card's mix with SBX and EQ (What U Hear), "
                    + ("now." if playing else "while the main output plays.")
                    + " It runs about 20–45 ms behind the main output: with both audible "
                    "you'll hear an echo. The headphone profile isn't in it.")
            if C.untested(C.OPTICAL_OUT):
                note += C.for_card(" On the AE-7 it runs at 44.1 or 48 kHz (What U Hear's "
                                   "rates). Not tested on an AE-7 yet.")
            if not encoder.active():
                note = (encoder.missing(encoder.FX, n)
                        or f"Picked, but not running: see journalctl --user -u {encoder.UNIT}.")
        else:
            note = ("Surround to a receiver, encoded on the PC: the Encoder page has the "
                    "details and the DTS choice." if C.feature("encoder_51", True) else
                    "AC-3 / DTS to a receiver, encoded on the PC; the ZxR's What U Hear is "
                    "stereo, so it sends 2.0. For 5.1, use ae9-optical-passthrough with an "
                    "AC-3/DTS file.")
        self.plays_note.setText(note)

    def _pick_plays(self, i):
        choice = self.plays.itemData(i)
        if choice == self._plays_choice():
            return
        if choice == "enc":
            last = self.ctx.settings["encoder_last"]
            choice = last if last in encoder.ENCODERS else "ac3"
        self.plays_note.setText("Switching…")
        QApplication.processEvents()
        ok, msg = encoder.set_optical(
            choice, mirror=lambda on: (
                self.card.has(C.OPTICAL_MIRROR) and self.card.set(C.OPTICAL_MIRROR, on)),
            restore=self.ctx.restore_encoder_profile)
        self.refresh()
        if not ok:
            self.plays_note.setText(msg)

    def _mirroring(self):
        """Optical copies the main output while nothing plays to it: on the
        AE-9 always before driver 0.12.1, then only with its Mirror switch on.
        No switch on another card (the AE-7 on 0.14.0): no mirror at all."""
        if self.card.has(C.OPTICAL_MIRROR):
            return bool(self.card.get(C.OPTICAL_MIRROR))
        return C.is_ae9()

    def _mirror_off(self):
        """Why optical doesn't copy the main output, for "(...)" in a sentence."""
        if self.card.has(C.OPTICAL_MIRROR) or C.is_ae9():
            return "mirroring is off"
        return C.for_card("the AE-9 has no mirror with this driver")

    def _direct_silence(self):
        """The main output's rate while this card holds optical silent for it
        (the AE-7 in Direct Mode at 44.1 / 88.2 kHz), or None."""
        if not C.direct_on(self.card):
            return None
        live = pipewire.card_stream()
        rate = live[0] if live else pipewire.current_force_rate()
        return rate if C.optical_silent_direct(rate) else None

    def _direct_toggled(self, on):
        if not set_direct_checked(self, self.ctx, on):
            self.direct.setCheckedSilently(True)

    def _refresh_optical(self, layout):
        switch = self.card.has(C.OPTICAL_OUT)
        has = switch or bool(C.feature("optical_out", False))
        # The ZxR's optical out is the DBpro's (PCM 4, and PCM 5 for
        # passthrough): without the daughterboard the driver registers
        # neither, so don't offer a control that can't play anything.
        dbpro_missing = C.is_zxr() and not C.has_dbpro()
        if dbpro_missing:
            has = False
        self.optical_box.setVisible(has)
        self.optical_missing.setText(
            "Optical out and in are on the DBpro: connect it and reload the driver."
            if dbpro_missing else "Optical out and in need driver v0.8.0 or newer.")
        self.optical_missing.setVisible(not has)
        self.optical_switch_row.setVisible(has)
        self.optical.setVisible(switch)
        untested = switch and C.untested(C.OPTICAL_OUT)
        self.optical_untested.setVisible(untested)
        if untested:
            self.optical_untested.setText(C.for_card(
                "Experimental: optical out hasn't been tested on the AE-9 yet."))
        if not has:
            return
        sep = self._refresh_separate(self.ctx.pw.nodes)
        live = pipewire.card_stream()
        bits = (self.card.get_item(C.BIT_DEPTH) or "") if self.card.has(C.BIT_DEPTH) else ""
        if sep:
            depth = {"S16_LE": "16-bit", "S24_LE": "24-bit", "S32_LE": "24-bit"}.get(sep[2], sep[2])
            ch = {1: "mono", 2: "stereo"}.get(sep[1], f"{sep[1]} ch")
            self.optical_quality.setText(" · ".join(x for x in (f"{sep[0] / 1000:g} kHz", depth, ch) if x)
                                         + " (its own stream)")
            self.optical_quality_note.setText(
                "Something plays to the optical output itself, at its own rate: it reaches "
                "the jack bit for bit, without the DSP. Set the level on your receiver.")
        elif not self._mirroring():
            self.optical_quality.setText("Nothing playing")
            self.optical_quality_note.setText(C.for_card(
                f"Optical plays only what apps send to AE-9 Optical Out ({self._mirror_off()}): "
                f"44.1–{optical_top_khz()} kHz, 16 or 24-bit stereo, bit for bit, without the DSP. Set the "
                "level on your receiver."))
        else:
            if live:
                ch = {1: "mono", 2: "stereo", 6: "5.1"}.get(live[1], f"{live[1]} ch")
                self.optical_quality.setText(" · ".join(x for x in (f"{live[0] / 1000:g} kHz", bits, ch) if x))
            else:
                self.optical_quality.setText("Nothing playing")
            self.optical_quality_note.setText(
                "Optical plays the same audio as the main output, so its quality is set on the "
                f"Speakers/Headphones tab: stereo, 24-bit, 48–{optical_top_khz()} kHz reaches the card's Optical out "
                "bit for bit. It's taken before the DSP, so SBX and the EQ aren't on it, and the "
                "volume knob doesn't change it: set the level on your receiver.")
        on = bool(self.card.get(C.OPTICAL_OUT)) if switch else True
        self.optical.setCheckedSilently(on)
        held = self._direct_silence() if on else None
        if held:
            self.optical_lbl.setText("On — silent right now")
            self.optical_note.setText(C.for_card(
                f"Silent while Direct Mode plays {held / 1000:g} kHz: the AE-9's optical "
                "transmitter feeds its DAC then. Other rates, or Direct Mode off, bring it back."))
            self.optical_note.setStyleSheet(f"color:{T.DANGER};")
            return
        if on and sep:
            self.optical_lbl.setText("On — playing its own stream")
            self.optical_note.setText(
                C.for_card("An app plays to AE-9 Optical Out. When it stops, optical ")
                + ("goes back to mirroring the main output." if self._mirroring()
                   else f"goes quiet ({self._mirror_off()})."))
            self.optical_note.setStyleSheet("")
            return
        if on and not self._mirroring():
            self.optical_lbl.setText(C.for_card("On — waiting for AE-9 Optical Out"))
            self.optical_note.setText(C.for_card(
                "Plays only what apps send to AE-9 Optical Out. To hear the main output here too, "
                "switch mirroring on below." if self.card.has(C.OPTICAL_MIRROR) else
                "Plays only what apps send to AE-9 Optical Out: this driver has no mirror of the "
                "main output on the AE-9."))
            self.optical_note.setStyleSheet("")
            return
        why = self.optical_silent_because(layout) if on else []
        if why:
            self.optical_lbl.setText("On — silent right now")
            self.optical_note.setText(f"Silent with {', '.join(why)}: optical plays stereo, "
                                      f"24-bit, up to {optical_top_khz()} kHz.")
            self.optical_note.setStyleSheet(f"color:{T.DANGER};")
        else:
            self.optical_lbl.setText("On — same as the main output" if on else "Off")
            self.optical_note.setText(f"Plays stereo, 24-bit, up to {optical_top_khz()} kHz. No SBX or EQ; "
                                      "your receiver sets the volume.")
            self.optical_note.setStyleSheet("")


PASSTHROUGH_TIP = (
    "For AC-3 and Dolby Digital / DTS: optical sends the encoded stream untouched, flagged "
    "as non-audio, for your receiver to decode.\n\n"
    "The driver's ae9-optical-passthrough FILE plays a file this way and clears the flag "
    "when it ends. The flag only applies to the separate optical stream; the mirror always "
    "sends PCM.\n\n"
    "If it's ever left on, normal audio comes out of the receiver as noise or silence: "
    "\"Back to PCM\" clears it.")
DIRECT_TIP = ("Direct Mode sends audio straight to the ESS DAC at the stream's own sample rate "
              "(up to 384 kHz), bypassing the DSP. SBX effects and the EQ are not heard.\n\n"
              "With Direct Mode off, audio goes through the Sound Core3D DSP at 48 or 96 kHz "
              "(48 kHz only before driver 0.9.4), so SBX, the EQ and Scout Mode work.")
DIRECT_LEVEL_TIP = ("\n\nDSP mode plays at the same level as Direct Mode (driver 0.12.11+; "
                    "older drivers played it 6 dB lower).")
# drivers before 0.9.4 don't restart a playing stream when Direct Mode turns on
DIRECT_PAUSE_TIP = ("\n\nSwitching Direct Mode on during playback goes silent until the stream "
                    "restarts (pause and play), same as on Windows.")

OPTICAL_TIP = ("Optical (S/PDIF) out plays what the main output plays, so you can feed a "
               "receiver or another device alongside your speakers.\n\n"
               "It only plays a stereo stream at 24-bit, up to 192 kHz: with Bit Depth at "
               "32-bit, at 384 kHz or on a 5.1 stream it stays silent.\n\n"
               "It's taken before the DSP, so SBX and the EQ aren't on it, and the volume "
               "knob doesn't change it (app volume does): set the level on the receiver.\n\n"
               "With driver 0.12.0 it's also an output of its own, \"AE-9 Optical Out\": "
               "an app playing there gets the jack to itself, at its own rate; when it "
               "stops, the mirror comes back.\n\n"
               "From driver 0.12.1 mirroring is a switch, off by default: optical then "
               "plays only what apps send to AE-9 Optical Out.")



def optical_out_name():
    """The optical output's name: the DBpro's on the ZxR."""
    return "DBpro Optical Out" if C.is_zxr() else C.for_card("AE-9 Optical Out")


def optical_tip():
    """OPTICAL_TIP on the AE-9; the ZxR's DBpro and the AE-7's own."""
    if C.is_ae9():
        return OPTICAL_TIP
    if C.is_zxr():
        return ("Optical (S/PDIF) out is the DBpro's, an output of its own: apps that play "
                f"there get the jack, 44.1–{optical_top_khz()} kHz, 16 or 24-bit stereo, bit "
                "for bit, without the DSP. Set the level on your receiver.\n\n"
                "It doesn't copy the main output: optical is quiet unless an app plays to it "
                "(or \"Main output with effects\" is picked below).\n\n"
                "AC-3/DTS goes to PCM 5 from the Encoder page; the driver marks that stream "
                "non-audio.")
    return C.for_card(
        "Optical (S/PDIF) out is an output of its own, \"AE-9 Optical Out\": apps that play "
        f"there get the jack, 44.1–{optical_top_khz()} kHz, 16 or 24-bit stereo, bit for bit, "
        "without the DSP. Set the level on your receiver.\n\n"
        "With driver 0.14.0 it doesn't copy the main output: optical is quiet unless an app "
        "plays to it (or \"Main output with effects\" is picked below).\n\n"
        "It's silent while Direct Mode plays 44.1 or 88.2 kHz: the card's optical "
        "transmitter feeds its DAC then.")


SURROUND_CFGS = ("4.0", "4.1", "5.1")
MIC_NAME = "AE-9 Head Unit Mic / Aux"


def short_name(node, fallback):
    """A device's name to show: the desktop's if it's a short AE-9 one (the
    driver's optional 61-ae9-names.conf), else `fallback`, not PipeWire's long
    default ("CA0132 Sound Core3D [...] Analog Stereo"). Only for showing:
    nodes are told apart by node.name."""
    desc = (node or {}).get("description") or ""
    return desc if desc.startswith(C.card_short()) and len(desc) <= 40 else C.for_card(fallback)


class HpProfileDialog(QDialog):
    """"Make custom profile…": the driver's ae9-hp-profile fetches AutoEQ's
    correction for a headphone model and builds the filter (as you), then
    installs it into a free custom slot (as root, through pkexec)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Make a custom headphone profile")
        self.setMinimumWidth(520)
        self.installed = None
        self.tool = shutil.which("ae9-hp-profile")
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Makes a headphone profile from a published measurement of your headphones and "
            "adds it to the Headphone Profile list (one of 4 custom slots).<br><br>"
            "Corrections from the <a href='https://github.com/jaakkopasanen/AutoEq'>AutoEQ</a> "
            "project (MIT licence), measured by oratory1990, crinacle, Rtings and others. "
            "Type the model exactly as AutoEQ lists it.")
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        lay.addWidget(intro)
        g = QGridLayout()
        g.addWidget(QLabel("Headphones (AutoEQ name)"), 0, 0)
        self.model = QLineEdit()
        self.model.setPlaceholderText("Beyerdynamic DT 990 Pro")
        self.model.textChanged.connect(self._suggest_key)
        g.addWidget(self.model, 0, 1)
        g.addWidget(QLabel("File name (key)"), 1, 0)
        self.key = QLineEdit()
        self.key.setPlaceholderText("DT990")
        self.key.setMaxLength(24)
        g.addWidget(self.key, 1, 1)
        lay.addLayout(g)
        free = sum(1 for sl in C.hp_custom_slots() if not sl)
        self.slots = QLabel(f"Free custom slots: {free} of {C.HP_CUSTOM_SLOTS}. A key already "
                            "installed is replaced in its slot.")
        self.slots.setWordWrap(True)
        lay.addWidget(self.slots)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(120)
        lay.addWidget(self.log)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = self.buttons.addButton("Make and install", QDialogButtonBox.AcceptRole)
        self.go.clicked.connect(self._start)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._key_edited = False
        self.key.textEdited.connect(lambda _: setattr(self, "_key_edited", True))
        self._dir = None
        self._steps = []
        self._proc = None

    def _suggest_key(self, text):
        if not self._key_edited:
            words = re.findall(r"[A-Za-z0-9]+", text)
            # the model's last words, e.g. "DT 990 Pro" -> "DT990Pro"
            self.key.setText("".join(words[1:] if len(words) > 1 else words)[:24])

    def _say(self, text):
        self.log.appendPlainText(text.rstrip())

    def _start(self):
        model, key = self.model.text().strip(), self.key.text().strip()
        if not model or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,23}", key):
            self._say("Type the model, and a key of letters, digits, - or _ (up to 24).")
            return
        if key.lower() in {k.lower() for k in C.HP_KEYS.values()}:
            self._say(f"\"{key}\" is one of Creative's profiles: pick another key.")
            return
        if len(model) > 40 or any(c in model for c in ';="'):
            self._say("The model name: up to 40 characters, without ; = or \".")
            return
        if not shutil.which("pkexec"):
            self._say(f"Needs pkexec to install. In a terminal:\n  sudo ae9-hp-profile add \"{model}\" {key}")
            return
        self._dir = tempfile.mkdtemp(prefix="sbae9-hp-")
        csv_path, bin_path = os.path.join(self._dir, "curve.csv"), os.path.join(self._dir, "profile.bin")
        self._steps = [
            ("Fetching AutoEQ's correction…", [self.tool, "fetch", model, csv_path]),
            ("Making the filter…", [self.tool, "make", csv_path, bin_path]),
            ("Installing (asks for your password)…",
             ["pkexec", self.tool, "install", bin_path, key, model]),
        ]
        self._model = model
        self.go.setEnabled(False)
        self.model.setEnabled(False)
        self.key.setEnabled(False)
        self._next()

    def _next(self):
        if not self._steps:
            self.installed = self._model
            self._say("Done: it's in the Headphone Profile list.")
            self._cleanup()
            self.go.setVisible(False)
            self.buttons.button(QDialogButtonBox.Cancel).setText("Close")
            self.buttons.rejected.disconnect()
            self.buttons.rejected.connect(self.accept)
            return
        text, cmd = self._steps.pop(0)
        self._say(text)
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        self._proc.readyReadStandardOutput.connect(
            lambda: self._say(bytes(self._proc.readAllStandardOutput()).decode(errors="replace")))
        self._proc.finished.connect(self._done)
        self._proc.start(cmd[0], cmd[1:])

    def _done(self, code, _status):
        if code != 0:
            self._say("Stopped." if code in (126, 127) else f"Failed (exit {code}).")
            self._cleanup()
            self.go.setEnabled(True)
            self.model.setEnabled(True)
            self.key.setEnabled(True)
            return
        self._next()

    def _cleanup(self):
        if self._dir:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None

    def reject(self):
        if self._proc and self._proc.state() != QProcess.NotRunning:
            self._proc.kill()
            self._proc.waitForFinished(2000)
        self._cleanup()
        super().reject()


def key_file(key):
    return f"creative-ae9/hp/{key}.bin" if key else "file"


def mic_name(node):
    """The mic's name: "AE-9 Head Unit Mic / Aux" with the naming config."""
    return short_name(node, MIC_NAME if C.has_head_unit() else f"{C.card_short()} Mic In")


def output_name(node):
    """The main output's name: "AE-9 Analog Out" with the naming config
    (driver 0.12.1), next to "AE-9 Optical Out"."""
    return short_name(node, C.for_card("Sound Blaster AE-9"))


# driver options shown read-only on Settings → Device: the user settings that
# 0.12.14 keeps. Its removed feature options (surround_96k, surround_192k,
# dsp_96k, wuh_96k, pcm_176k4, dac_441, ...) are on for good from 0.12.11, so
# the rate lines above the options already say what they did.
DEVICE_PARAMS = ("pcm_rates", "pcm_bits", "surround")

INPUT_RATES = (48000, 96000)   # What U Hear: 48, or 96 kHz too (C.wuh_96k)


def input_rates():
    """What U Hear's rate choices: the AE-9's, or the card's own (the AE-7's 44.1 / 48)."""
    return C.board_rates("whu_rates") or INPUT_RATES


def confirm_dsp_louder(parent, ctx):
    """Before the first switch to DSP mode on driver 0.12.11+, which plays it
    6 dB louder than older drivers did: True to go ahead."""
    if not C.dsp_full_level() or ctx.settings["dsp_louder_seen"]:
        return True
    if QMessageBox.question(parent, "DSP mode is louder",
                            C.DSP_LOUDER + "\n\nSwitch to DSP mode now?") != QMessageBox.Yes:
        return False
    ctx.settings["dsp_louder_seen"] = True
    return True


def dsd_text(dsd):
    """ "DSD64 (native) · 2.8224 MHz · stereo · via mpd" for pipewire.card_dsd()."""
    ch = {1: "mono", 2: "stereo"}.get(dsd["channels"], f"{dsd['channels']} ch")
    parts = [f"{dsd['name']} (native)", f"{dsd['bit_clock'] / 1e6:g} MHz", ch]
    if dsd.get("app"):
        parts.append(f"via {dsd['app']}")
    return " · ".join(parts)


def confirm_stop_dsd(parent):
    """Before Direct Mode turns off while native DSD plays (the driver stops
    the DSD stream then): True to go ahead."""
    dsd = pipewire.card_dsd()
    if not dsd:
        return True
    who = f" ({dsd['app']})" if dsd.get("app") else ""
    return QMessageBox.question(
        parent, "Native DSD is playing",
        f"Native DSD is playing{who}: Direct Mode off stops it.\n\n"
        "Turn Direct Mode off anyway?") == QMessageBox.Yes


def set_direct_checked(parent, ctx, on):
    """Direct Mode from a switch: when it turns off, the native DSD and
    louder-DSP warnings first."""
    if on or (confirm_stop_dsd(parent) and confirm_dsp_louder(parent, ctx)):
        ctx.set_direct(on)
        return True
    return False


def confirm_wireplumber_restart(parent, what):
    return QMessageBox.question(
        parent, f"Change the {what} sample rate?",
        "This restarts WirePlumber, so audio on every device drops for a moment "
        "(music, calls, everything).\n\nChange it now?") == QMessageBox.Yes


def confirm_pipewire_restart(parent, what):
    return QMessageBox.question(
        parent, f"Change the {what} sample rate?",
        "This restarts PipeWire, so audio on every device drops for a moment "
        "(music, calls, everything).\n\nChange it now?") == QMessageBox.Yes


DSD_TIP = ("The card plays DSD64 (2.8224 MHz) natively, straight to the DAC.\n"
           "• DSD64 only: DSD128 and up play as PCM\n"
           "• Direct Mode only; Direct Mode off stops a DSD stream\n"
           "• On the RCA out and the head unit's headphones (not Rear, C/Sub or optical)\n"
           "• For players that open the card directly (MPD with dop \"no\", device hw:AE9,0)\n"
           "• PipeWire must let go of the card first: pactl suspend-sink <AE-9 sink> 1\n"
           "• On by default from driver 0.12.15 (off by default on 0.12.14)\n"
           "See the driver's docs/USING.md, \"Native DSD64\".")
PHANTOM_TIP = ("48 V phantom power for the head unit's XLR/TRS jack, for condenser mics "
               "that need it. The head unit's own button switches it too.")
JACK_TIP = ("The card's Line-in / Mic-in jack takes a microphone or a line-level source "
            "(a mixer, a phone, another device's line out): pick what's plugged in.\n\n"
            "It can't switch while something records from the card: stop the recording first.")
PHANTOM_ARM_MS = 3000      # two-click mode: how long the first click stays armed
PHANTOM_ERRORS = {
    errno.EBUSY: "Phantom power can't be switched on yet (card just started); "
                 "try again in a few seconds.",
    errno.EAGAIN: "The head unit hasn't reported in yet; try again in a moment.",
    errno.ENODEV: C.NOT_ANSWERING,
}


def confirm_phantom(parent):
    """The warning before phantom power goes on (the default)."""
    box = QMessageBox(QMessageBox.Warning, "Phantom power",
                      "Phantom power puts 48 V on the head unit's XLR/TRS jack. It can damage "
                      "some equipment (ribbon mics, some line-level sources). Only turn it on for "
                      "condenser mics that need it.\n\nTurn on?", QMessageBox.NoButton, parent)
    yes = box.addButton("Turn on", QMessageBox.AcceptRole)
    box.setDefaultButton(box.addButton(QMessageBox.Cancel))
    box.exec()
    return box.clickedButton() is yes


def hp_profile_tip():
    """The Headphone Profile tip, for how the loaded driver loads curves."""
    if C.hp_live_upload():
        when = ("The card loads a curve about a second after you stop on it, even while "
                "audio plays (driver 0.12.10+). ")
    else:
        when = ("The card loads a curve about a second after you stop on it (driver 0.10.1+); "
                "from driver 0.11.0 it waits until nothing is playing, so pick it, then "
                "start the music. ")
    return HP_PROFILE_TIP_HEAD + when + HP_PROFILE_TIP_TAIL


HP_PROFILE_TIP_HEAD = ("Creative's EQ correction for your headphone model, the same curves as "
                       "Sound Blaster Command on Windows.\n\n"
                       "It acts with Direct Mode off, on Headphones, while the card plays at 48 kHz. "
                       "On speakers it rests, and comes back when you switch to headphones.\n\n")
HP_PROFILE_TIP_TAIL = ("If loading fails, that profile's EQ stays off, so audio "
                  "stays clean, and the kernel log says why.\n\n"
                  "The curves are Creative's and aren't shipped with the driver: "
                  "ae9-get-firmware installs them from Creative's installer "
                  "(AECMDMasterInstaller_3.4.92.00.exe).")
OPTICAL_PLAYS_TIP = (
    "What the optical jack plays. One at a time:\n\n"
    "• Its own output: only what apps send to AE-9 Optical Out.\n"
    "• Mirror of the main output: the driver copies the stream sent to the main "
    "output, bit for bit, before SBX and EQ (driver 0.12.1's mirror switch).\n"
    "• Main output with effects: the card's mix after SBX and EQ (What U Hear) "
    "looped to the optical output on the PC, as Windows' \"Play Stereo Mix to "
    "Digital Output\" does. Runs only while the main output plays, so headphone "
    "profiles still load when it stops. A little behind the speakers.\n"
    "• Encoder: AC-3 (or DTS) surround for a receiver; see the Encoder page.\n\n"
    "With the mirror, an app playing to AE-9 Optical Out takes the jack while it "
    "plays; with effects, it's mixed in.")
VOICE_CLARITY_TIP = (
    "Creative's Voice Clarity for the head unit mic, done in the card's DSP:\n\n"
    "• Acoustic Echo Cancellation removes the speakers' sound from the mic.\n"
    "• Noise Reduction lowers steady background noise.\n"
    "• Smart Volume evens out your level.\n"
    "• Mic EQ: Creative's voice presets.\n"
    "• Voice Morph changes your voice; Test records 5 s and plays it back.\n\n"
    "The switch turns the set on; the voice processor comes in once one of them is on. "
    "It's a wideband voice processor (16 kHz inside, up to 8 kHz of audio), as on Windows: "
    "made for calls and chat. With one on, the mic records at 48 kHz. Changes apply when "
    "a recording starts, or at once on a 48 kHz recording already running. Works in "
    "Direct Mode too.\n\n"
    "With drivers before 0.12.7, while Voice Clarity is on the Microphone tab's Monitor uses "
    "Listen (through PipeWire, with a short delay): there the card's own mic monitor breaks "
    "Voice Clarity recordings until "
    "the PC is fully powered off, or after a 25 s suspend (sudo rtcwake -m mem -s 25), which "
    "also cuts the card's power.")
MIC_EQ_TIP = (
    "Creative's 8-band microphone EQ, done in the card's DSP. Each band is a "
    "peaking filter: Gain sets how much that band is raised or cut, Frequency "
    "moves its centre, and Width sets how far around the centre it reaches "
    "(in the driver's own width unit).\n\n"
    "Frequency and Width appear only when the driver exposes them; otherwise "
    "the eight gain sliders are the whole EQ. The bands are independent of the "
    "Voice Clarity effects: turning Mic EQ off leaves the bands set for later.\n\n"
    "Changes apply when a recording starts, or at once on a 48 kHz recording "
    "already running.")
HP_VIRT_TIP = (
    "Creative's headphone virtualization (Virtual 7.1): with Headphones and Direct Mode "
    "off, the DSP runs in headphone mode and SBX Surround places the sound around you; "
    "a 5.1 source gets its channels placed around your head.\n\n"
    "On by default. Off, headphones get the speaker-style mix.\n\n"
    "Creative's app has no separate switch for it on the AE-9: it says \"Select "
    "Headphones and set Direct Mode to OFF to experience Virtual 7.1\".")
LINE_VIRT_TIP = (
    "Creative's \"Apply Headphones Virtualization to Line Out\": with Headphones and "
    "Direct Mode off, the virtualized headphone mix plays from the card's line out "
    "(RCA, your speakers) instead of the headphone jack. For headphones on an external "
    "amp, say.\n\n"
    "It plays at the headphone volume: turn the knob down first. Any headphones plugged "
    "into the headphone jack are muted meanwhile. It switches within about a second.")
DAC_FILTER_TIP = (
    "The ES9038Q2M's digital interpolation filter. It runs in the DAC, so it "
    "applies in Direct Mode too; it is not an SBX effect. The names are the "
    "Creative app's.\n\n"
    "• Apodizing Fast Roll Off — removes the DAC's pre-ringing; the "
    "Windows/Creative startup filter and a good all-rounder.\n"
    "• Fast Roll Off — linear phase, flat to 20 kHz, steep cutoff. Accurate, "
    "but the most ringing.\n"
    "• Slow Roll Off — linear phase, gentler roll-off and less ringing; a "
    "slightly softer top end.\n"
    "• Fast Roll Off - Minimum Phase — no pre-ringing, steep cutoff; punchy "
    "transients, a little post-ringing.\n"
    "• Slow Roll Off - Minimum Phase — the gentlest roll-off and the least "
    "ringing; smooth and relaxed.\n"
    "• Hybrid Fast Roll Off — minimum phase with a corrected impulse; fast "
    "roll-off and reduced ringing.\n"
    "• Brick Wall — very steep cutoff and maximum alias rejection; more "
    "ringing, useful for testing.\n\n"
    "Fast/slow and phase differences are subtle: pick by ear."
)
# The AE-7 keeps Headphone Virtualization on (driver 0.13.0); Creative's
# software turns it off there with SBX Surround off or Direct Mode.
HP_VIRT_LOCKED = ("On the AE-9 this stays on. For headphones without virtualization, turn SBX "
                  "Surround off or use Direct Mode, as in Creative's software.")
DAC_FILTER_TIP_AE7 = (
    "The DAC's digital interpolation filter. It runs in the DAC, so it "
    "applies in Direct Mode too; it is not an SBX effect. The names are the "
    "Creative app's.\n\n"
    "• Fast Roll Off — linear phase, steep cutoff.\n"
    "• Slow Roll Off — linear phase, gentler roll-off and less ringing.\n"
    "• Minimum Phase — no pre-ringing.\n\n"
    "The differences are subtle: pick by ear."
)


def dac_filter_tip():
    """The AE-9's ES9038Q2M text, or the AE-7 DAC's three filters."""
    return DAC_FILTER_TIP if C.is_ae9() else DAC_FILTER_TIP_AE7


MIC_GAIN_LABELS = {"0": "0 dB", "1": "+10 dB", "2": "+20 dB", "3": "+30 dB"}


def mic_gain_steps(card):
    """Mic Gain's steps: 0/+10/+20 dB, and +30 dB when the driver offers it
    (0.12.7's mic_boost_30 option)."""
    c = card.control(C.MIC_GAIN) if card.has(C.MIC_GAIN) else None
    top = min(3, max(2, getattr(c, "max", 2) or 2))
    return [str(v) for v in range(top + 1)], MIC_GAIN_LABELS


HP_TOOL_MISSING = (
    "This needs the driver's ae9-hp-profile command, which isn't installed.\n\n"
    "The driver's packages (AUR, .deb, RPM) include it. For a driver built from source, "
    "run this in the driver's source folder:\n\n"
    "  sudo install -m755 scripts/ae9-hp-profile /usr/local/bin/\n\n"
    "(from driver 0.12.7 on, sudo scripts/dkms-install.sh installs it too). "
    "Then click the button again.")
HEADPHONES_TIP = ("The head unit's headphone jacks, 3.5 mm and 1/4\". "
                  "Only the 3.5 mm jack reports plugs; the 1/4\" doesn't. Nothing in the headphones? "
                  "Check that Output is on Headphones (or hold the head unit's knob).")


def mic_jacks_tip():
    """Which jacks the Microphone input is."""
    if C.has_head_unit():
        return "The head unit's XLR/TRS jack and 3.5 mm mic jack (they share this input)"
    return "The card's mic jack"


def mic_boost_where():
    return ("the head unit's XLR/TRS jack and 3.5 mm mic jack (they share one input)"
            if C.has_head_unit() else "the card's mic jack")


def optical_top_khz():
    """The optical output's top rate in kHz, for sentences: "192" on the AE-9."""
    top = C.optical_out_max() or 192000
    return f"{top / 1000:g}"


def hp_where():
    """Under "Headphones" on Playback: where they plug in."""
    return "Head unit" if C.has_head_unit() else "Headphone jack"


def headphones_tip():
    """The Headphones row's tooltip, for the managed card."""
    if C.has_head_unit():
        return HEADPHONES_TIP
    return ("The card's headphone jack. Nothing in the headphones? "
            "Check that Output is on Headphones.")
HP_JACK_TIP = (
    "Read-only: the driver reports whether headphones are plugged into the ACM jack. "
    "It does not switch the output or mute the speakers; choose Speakers or Headphones "
    "yourself with Output Select.")
STREAM_TIP = ("Channels PipeWire sends to the card (its card profile). Picking 4.0, 4.1 or 5.1 "
              "speakers switches to the 5.1 stream, 2.0 or 2.1 back to stereo. The sound "
              "pauses for a moment while the stream reopens.")

TONE_ORDER = ["left", "center", "right", "rear-right", "rear-left", "sub"]
SPEAKER_TEXT = {
    "2.0": "2.0 Stereo",
    "2.1": "2.1 Stereo + Sub",
    "4.0": "4.0 Quad",
    "4.1": "4.1 Quad + Sub",
    "5.1": "5.1 Surround",
}
# which of the card's outputs each layout uses (shown on hover)
SPEAKER_JACKS = {
    "2.0": "The card's RCA out",
    "2.1": "The card's RCA out",
    "4.0": "The card's RCA out and 3.5 mm Rear out",
    "4.1": "The card's RCA out, 3.5 mm C/Sub out and 3.5 mm Rear out",
    "5.1": "The card's RCA out, 3.5 mm C/Sub out and 3.5 mm Rear out",
}


BASS_REDIRECT_TIP = (
    "Bass Redirect sends the low end of every speaker to the subwoofer, below the "
    "crossover frequency. It's meant for x.1 setups: on speakers without a sub it just "
    "thins the sound.\n\n"
    "Speaker Type sets the crossover as Sound Blaster Command does on Windows: Tower "
    "speakers keep their bass down to 80 Hz, Desktop speakers hand it over below 120 Hz. "
    "Custom picks any frequency from 50 to 200 Hz.\n\n"
    "Subwoofer boost turns up the redirected bass (Creative's subwoofer boost, on or off).")
FULL_RANGE_TIP = (
    "Full-Range keeps a speaker pair's own bass: turn it off to send that pair's low end to "
    "the subwoofer (with Bass Redirect on).\n\n"
    "It only applies to layouts with a sub (2.1, 4.1 and 5.1); 2.0 and 4.0 have no LFE "
    "channel to redirect to. The DSP does it, so it works with Direct Mode off.")
POLARITY_TIP = (
    "Invert Speaker Polarity flips a speaker's + and − (its phase by 180°). Use it when a "
    "speaker is wired backwards, or when its sound cancels another speaker's; leave it off "
    "for normally wired speakers.\n\n"
    "Each switch is one speaker: Front Left, Front Right, Center, Subwoofer, Rear Left and "
    "Rear Right. The DSP does it, so it works with Direct Mode off (SBX on or off).")
SPEAKER_EQ_TIP = (
    "Enables the driver's Speaker EQ bypass bit only. This is not a preset or a "
    "\"Fine-tuned for\" speaker-type picker: Creative's Windows curves are not in the "
    "extracted data, so the driver exposes no Headphones/Built-in/External presets. "
    "Enabling it may be inaudible or may use the firmware default; the DSP does it, so "
    "it works with Direct Mode off.")
CALIBRATION_TIP = (
    "Level raises or lowers one speaker, from -12 to +12 dB, to even out a setup where "
    "some speakers are louder than others.\n\n"
    "Distance delays a speaker by the time sound takes to travel that far (10 cm is about "
    "0.29 ms). Set it on the speakers that are closer to you than the farthest one, by the "
    "difference, so everything reaches you at the same time.\n\n"
    "Only the speakers in your Speaker Config can be set. The DSP does this, so it works "
    "with Direct Mode off (SBX on or off).")
# the speakers each Speaker Config plays on
CONFIG_CHANNELS = {
    "2.0": ("Front L", "Front R"),
    "2.1": ("Front L", "Front R", "Sub"),
    "4.0": ("Front L", "Front R", "Rear L", "Rear R"),
    "4.1": ("Front L", "Front R", "Sub", "Rear L", "Rear R"),
    "5.1": tuple(C.SPEAKER_CHANNELS),
}
CHANNEL_LABELS = {"Front L": "Front Left", "Front R": "Front Right", "Center": "Center",
                  "Sub": "Subwoofer", "Rear L": "Rear Left", "Rear R": "Rear Right"}


def db_text(db):
    return f"{db:+d} dB" if db else "0 dB"


class SpeakerSetup(QWidget):
    """Playback → Speaker Setup: bass redirect and per-speaker level and
    distance (driver controls; the DSP does them, so not in Direct Mode)."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.card = ctx, ctx.card
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.direct_banner = Banner("Speaker setup is done by the DSP, so it works with "
                                    "Direct Mode off. Your settings are kept for then.",
                                    "Turn Direct Mode off")
        self.direct_banner.button.clicked.connect(lambda: set_direct_checked(self, self.ctx, False))
        lay.addWidget(self.direct_banner)

        self.box = QWidget()
        bl = QVBoxLayout(self.box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(10)

        # bass redirect
        h = QHBoxLayout()
        self.redirect = ToggleSwitch()
        self.redirect.toggled.connect(lambda on: self.card.set(C.BASS_REDIRECT, on))
        h.addWidget(self.redirect)
        h.addWidget(label("Bass Redirect", "sectionTitle"))
        h.addWidget(info_button(BASS_REDIRECT_TIP))
        h.addStretch()
        bl.addLayout(h)
        self.redirect_note = label("", "hint", wrap=True)
        bl.addWidget(self.redirect_note)
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(8)
        g.addWidget(label("Speaker Type", "muted"), 0, 0)
        self.spk_type = QComboBox()
        for name, hz in C.SPEAKER_TYPES.items():
            self.spk_type.addItem(f"{name} ({hz} Hz)", hz)
        self.spk_type.addItem("Custom", None)
        self.spk_type.setMinimumWidth(170)
        self.spk_type.activated.connect(self._pick_type)
        g.addWidget(self.spk_type, 0, 1)
        g.addWidget(label("Crossover", "muted"), 1, 0)
        self.xover = QSlider(Qt.Horizontal)
        self.xover.setRange(5, 20)          # in 10 Hz steps
        self.xover.setPageStep(1)
        self.xover.valueChanged.connect(self._xover_moved)
        self._xover_set = Throttle(lambda hz: self.card.set(C.BASS_XOVER, hz), 60)
        g.addWidget(self.xover, 1, 1)
        self.xover_val = label("", "muted")
        self.xover_val.setMinimumWidth(66)
        g.addWidget(self.xover_val, 1, 2)
        self.sub_boost = QCheckBox("Subwoofer boost")
        self.sub_boost.toggled.connect(self._set_sub_boost)
        g.addWidget(self.sub_boost, 2, 0, 1, 2)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        self.redirect_grid = QWidget()
        self.redirect_grid.setLayout(g)
        bl.addWidget(self.redirect_grid)

        # full-range front/rear (the ZxR's full-range pair switches)
        self.full_range_row = QWidget()
        fr = QHBoxLayout(self.full_range_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.setSpacing(16)
        self.full_front = QCheckBox("Full-Range Front")
        self.full_front.setToolTip(FULL_RANGE_TIP)
        self.full_front.toggled.connect(
            lambda on: self.card.set(C.FULL_RANGE_FRONT, on))
        fr.addWidget(self.full_front)
        self.full_rear = QCheckBox("Full-Range Rear")
        self.full_rear.setToolTip(FULL_RANGE_TIP)
        self.full_rear.toggled.connect(
            lambda on: self.card.set(C.FULL_RANGE_REAR, on))
        fr.addWidget(self.full_rear)
        fr.addWidget(info_button(FULL_RANGE_TIP))
        fr.addStretch()
        bl.addWidget(self.full_range_row)
        self.full_range_row.setVisible(False)

        # speaker EQ: the driver's enable/bypass bit, not a "Fine-tuned for"
        # preset picker (the Windows curves are not exposed)
        self.speaker_eq_row = QWidget()
        er = QHBoxLayout(self.speaker_eq_row)
        er.setContentsMargins(0, 0, 0, 0)
        er.setSpacing(12)
        self.speaker_eq = QCheckBox("Speaker EQ (enable)")
        self.speaker_eq.setToolTip(SPEAKER_EQ_TIP)
        self.speaker_eq.toggled.connect(lambda on: self.card.set(C.SPEAKER_EQ, on))
        er.addWidget(self.speaker_eq)
        er.addWidget(info_button(SPEAKER_EQ_TIP))
        er.addStretch()
        bl.addWidget(self.speaker_eq_row)
        self.speaker_eq_row.setVisible(False)

        # per-speaker polarity invert (wave 6): six switches, one per speaker
        self.polarity_row = QWidget()
        pv = QVBoxLayout(self.polarity_row)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(6)
        ph = QHBoxLayout()
        ph.addWidget(label("Invert Speaker Polarity", "sectionTitle"))
        ph.addWidget(info_button(POLARITY_TIP))
        ph.addStretch()
        pv.addLayout(ph)
        pg = QGridLayout()
        pg.setHorizontalSpacing(16)
        pg.setVerticalSpacing(6)
        self.polarity = {}
        for i, ch in enumerate(C.SPEAKER_CHANNELS):
            box = QCheckBox(CHANNEL_LABELS[ch])
            box.setToolTip(POLARITY_TIP)
            box.toggled.connect(
                lambda on, ch=ch: self.card.set(C.speaker_polarity(ch), on))
            pg.addWidget(box, i // 3, i % 3)
            self.polarity[ch] = box
        pv.addLayout(pg)
        bl.addWidget(self.polarity_row)
        self.polarity_row.setVisible(False)

        # calibration
        bl.addSpacing(8)
        h = QHBoxLayout()
        h.addWidget(label("Speaker Calibration", "sectionTitle"))
        h.addWidget(info_button(CALIBRATION_TIP))
        h.addStretch()
        self.reset = QPushButton("Reset")
        self.reset.setToolTip("Every speaker back to 0 dB and 0 cm")
        self.reset.clicked.connect(self._reset)
        h.addWidget(self.reset)
        bl.addLayout(h)
        cg = QGridLayout()
        cg.setHorizontalSpacing(14)
        cg.setVerticalSpacing(6)
        cg.addWidget(label("Level", "muted"), 0, 1, 1, 2)
        cg.addWidget(label("Distance", "muted"), 0, 3, 1, 2)
        self.rows = {}
        for r, ch in enumerate(C.SPEAKER_CHANNELS, 1):
            name = label(CHANNEL_LABELS[ch])
            lvl = QSlider(Qt.Horizontal)
            lvl.setRange(-12, 12)
            lvl.setPageStep(1)
            lvl.setMinimumWidth(160)
            lvl_val = label("", "muted")
            lvl_val.setMinimumWidth(56)
            lvl_set = Throttle(lambda db, ch=ch: self.card.set(C.speaker_level(ch), db), 60)
            lvl.valueChanged.connect(lambda v, t=lvl_val, f=lvl_set: (t.setText(db_text(v)), f(v)))
            dist = QSpinBox()
            dist.setRange(0, 500)
            dist.setSingleStep(10)
            dist.setSuffix(" cm")
            dist.setKeyboardTracking(False)
            dist.setMinimumWidth(100)
            delay = label("", "muted")
            delay.setMinimumWidth(70)

            def dist_changed(v, ch=ch, t=delay):
                t.setText(self._delay_text(v))
                self.card.set(C.speaker_distance(ch), v)
            dist.valueChanged.connect(dist_changed)
            for c, w in enumerate((name, lvl, lvl_val, dist, delay)):
                cg.addWidget(w, r, c)
            self.rows[ch] = (name, lvl, lvl_val, dist, delay)
        cg.setColumnStretch(1, 1)
        bl.addLayout(cg)
        self.layout_note = label("", "hint", wrap=True)
        bl.addWidget(self.layout_note)
        lay.addWidget(self.box)

        self.missing = label("Speaker setup (bass redirect, speaker levels and distances) "
                             "needs a newer SbAe9-Drv.", "muted", wrap=True)
        lay.addWidget(self.missing)
        lay.addStretch()
        self.refresh()

    @staticmethod
    def _delay_text(cm):
        return f"{cm * C.CM_DELAY_MS:.2f} ms" if cm else ""

    def available(self):
        return (self.card.present and C.feature("speaker_setup", True)
                and self.card.has(C.BASS_REDIRECT))

    def _pick_type(self, i):
        hz = self.spk_type.itemData(i)
        if hz is not None:
            self.card.set(C.BASS_XOVER, hz)
            self.refresh()

    def _xover_moved(self, v):
        hz = v * 10
        self.xover_val.setText(f"{hz} Hz")
        k = self.spk_type.findData(hz)
        self.spk_type.setCurrentIndex(k if k >= 0 else self.spk_type.count() - 1)
        self._xover_set(hz)

    def _set_sub_boost(self, on):
        if self.card.has(C.BASS_SUB_BOOST):
            self.card.set(C.BASS_SUB_BOOST, on)
        else:
            self.card.set(C.BASS_SUB_GAIN_OLD, C.SUB_BOOST_OLD_ON if on else 0)

    def _sub_boost_on(self):
        if self.card.has(C.BASS_SUB_BOOST):
            return bool(self.card.get(C.BASS_SUB_BOOST))
        return bool(self.card.get(C.BASS_SUB_GAIN_OLD, 0))

    def _reset(self):
        for ch in C.SPEAKER_CHANNELS:
            self.card.set(C.speaker_level(ch), 0)
            self.card.set(C.speaker_distance(ch), 0)
        self.refresh()

    @staticmethod
    def _show(widget, value):
        """Set a slider or spin box without writing it back to the card (and
        leave a slider alone while it's being dragged)."""
        if isinstance(widget, QSlider) and widget.isSliderDown():
            return
        widget.blockSignals(True)
        widget.setValue(value)
        widget.blockSignals(False)

    def refresh(self):
        has = self.available()
        self.box.setVisible(has)
        self.missing.setVisible(not has)
        if not C.feature("speaker_setup", True):
            self.missing.setText(C.for_card("The AE-9 has no speaker setup controls "
                                            "(bass redirect, speaker levels and distances)."))
        if not has:
            self.direct_banner.setVisible(False)
            return
        card = self.card
        # the driver greys these out in Direct Mode; go by that, and by
        # Direct Mode itself for a driver that doesn't
        live = not C.direct_on(card) and not card.inactive(C.BASS_REDIRECT)
        self.direct_banner.setVisible(not live)
        self.box.setEnabled(live)

        cfg = card.get_item(C.SPEAKER_CFG) or "2.1"
        lfe = cfg.endswith(".1")
        on = bool(card.get(C.BASS_REDIRECT))
        self.redirect.setCheckedSilently(on)
        self.redirect_grid.setEnabled(on)
        self.redirect_note.setText(
            "" if cfg.endswith(".1") else
            f"Your Speaker Config is {cfg} (no sub): Bass Redirect would just thin the sound.")
        self.redirect_note.setVisible(bool(self.redirect_note.text()))
        hz = card.get(C.BASS_XOVER, 80) or 80
        self._show(self.xover, round(hz / 10))
        self.xover_val.setText(f"{hz} Hz")
        k = self.spk_type.findData(hz)
        self.spk_type.setCurrentIndex(k if k >= 0 else self.spk_type.count() - 1)
        # subwoofer boost belongs with the sub: only an LFE layout has one
        has_boost = card.has(C.BASS_SUB_BOOST) or card.has(C.BASS_SUB_GAIN_OLD)
        self.sub_boost.setVisible(has_boost and lfe)
        self.sub_boost.setEnabled(lfe)
        self.sub_boost.setToolTip(
            "Creative's Bass Management \"Subwoofer Gain\": turns up the bass redirected "
            "to the subwoofer." if lfe else
            f"Not in your {cfg} Speaker Config: no subwoofer to boost.")
        self.sub_boost.blockSignals(True)
        self.sub_boost.setChecked(self._sub_boost_on())
        self.sub_boost.blockSignals(False)
        # full-range front/rear: only the ZxR has these, and only an LFE
        # layout (2.1/4.1/5.1) uses them
        has_full = card.has(C.FULL_RANGE_FRONT) or card.has(C.FULL_RANGE_REAR)
        self.full_range_row.setVisible(has_full)
        for w, name in ((self.full_front, C.FULL_RANGE_FRONT),
                        (self.full_rear, C.FULL_RANGE_REAR)):
            has_one = card.has(name)
            w.setVisible(has_one)
            w.setEnabled(lfe)
            w.blockSignals(True)
            w.setChecked(bool(card.get(name, True)) if has_one else False)
            w.blockSignals(False)
            w.setToolTip(FULL_RANGE_TIP if lfe else
                         FULL_RANGE_TIP + f"\n\nNot in your {cfg} Speaker Config: no sub.")

        has_eq = card.has(C.SPEAKER_EQ)
        self.speaker_eq_row.setVisible(has_eq)
        if has_eq:
            self.speaker_eq.setEnabled(live)
            self.speaker_eq.blockSignals(True)
            self.speaker_eq.setChecked(bool(card.get(C.SPEAKER_EQ, False)))
            self.speaker_eq.blockSignals(False)
            self.speaker_eq.setToolTip(SPEAKER_EQ_TIP if live else
                                       SPEAKER_EQ_TIP + "\n\nIt is used with Direct Mode off.")

        used = CONFIG_CHANNELS.get(cfg, C.SPEAKER_CHANNELS)
        # per-speaker polarity invert: only the speakers the driver exposes
        pol = {ch: C.speaker_polarity(ch) for ch in C.SPEAKER_CHANNELS
               if card.has(C.speaker_polarity(ch))}
        self.polarity_row.setVisible(C.has_polarity(card))
        for ch, box in self.polarity.items():
            present = ch in pol
            box.setVisible(present)
            box.setEnabled(ch in used)
            box.blockSignals(True)
            box.setChecked(bool(card.get(pol[ch], False)) if present else False)
            box.blockSignals(False)
            box.setToolTip(POLARITY_TIP if ch in used else
                           POLARITY_TIP + f"\n\nNot in your {cfg} Speaker Config.")
        for ch, (name, lvl, lvl_val, dist, delay) in self.rows.items():
            present = card.has(C.speaker_level(ch))
            for w in (name, lvl, lvl_val, dist, delay):
                w.setVisible(present)
                w.setEnabled(ch in used)
            tip = "" if ch in used else f"Not in your {cfg} Speaker Config"
            name.setToolTip(tip)
            c = card.control(C.speaker_level(ch))
            if c and (lvl.minimum(), lvl.maximum()) != (c.min, c.max):
                lvl.blockSignals(True)          # the card's own range: the AE-7 cuts only
                lvl.setRange(c.min, c.max)
                lvl.blockSignals(False)
            db = card.get(C.speaker_level(ch), 0) or 0
            self._show(lvl, db)
            lvl_val.setText(db_text(db))
            cm = card.get(C.speaker_distance(ch), 0) or 0
            self._show(dist, cm)
            delay.setText(self._delay_text(cm))
        notes = [f"Speakers outside your {cfg} Speaker Config are greyed out; "
                 "change it on the Speakers/Headphones tab."
                 if len(used) < len(C.SPEAKER_CHANNELS) else ""]
        top = max((r[1].maximum() for ch, r in self.rows.items() if card.has(C.speaker_level(ch))),
                  default=12)
        if top <= 0:
            notes.append(C.for_card("The AE-9's speaker levels only cut: 0 dB is the most."))
        if C.untested(C.BASS_REDIRECT):
            notes.append(C.for_card("Experimental: speaker setup hasn't been tested on the AE-9 yet."))
        self.layout_note.setText("\n".join(n for n in notes if n))
        self.layout_note.setVisible(bool(self.layout_note.text()))


class VoiceClarity(QWidget):
    """Recording > Voice Clarity (driver 0.12.2), in Creative's layout: the
    master switch, its effects, Mic EQ, and Voice Morph with a Test button."""
    EFFECTS = [(C.VC_AEC, "Acoustic Echo Cancellation",
                "Removes the speakers' sound from the mic, so the people you talk to "
                "don't hear themselves.", None),
               (C.VC_NR, "Noise Reduction",
                "Lowers steady background noise (fans, hum). Thins the lows a little, as on "
                "Windows.",
                (C.VC_NR_VOL, "", "How hard Noise Reduction works: higher takes more of "
                 "the steady background noise.")),
               (C.VC_SVM, "Smart Volume", "Evens out the mic level: quiet speech up, loud down.",
                (C.VC_SVM_VOL, "", "How strongly Smart Volume evens out the mic level.")),
               (C.VC_FOCUS, "Voice Focus",
                "Picks up the voice in front of the mic and turns down the sides.",
                (C.VC_FOCUS_VOL, "°", "The width of the pickup wedge, in degrees: a narrower "
                 "wedge picks up less around you."))]

    def __init__(self, ctx, card):
        super().__init__()
        self.ctx, self.card = ctx, card
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Voice Clarity", "subTitle"))
        self.master = ToggleSwitch()
        self.master.toggled.connect(lambda on: self._set(C.VC, on))
        top.addSpacing(10)
        top.addWidget(self.master)
        top.addWidget(info_button(VOICE_CLARITY_TIP))
        top.addStretch()
        lay.addLayout(top)
        self.used_note = Banner("The card's mic monitor was used since the PC started. Voice Clarity "
                                "recordings won't sound right until the card loses power: shut down "
                                "and switch off the power supply, or suspend the PC for 25 s with "
                                "sudo rtcwake -m mem -s 25", warn=True)
        self.used_note.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.used_note.hide()
        lay.addWidget(self.used_note)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(10)
        self.fx = {}
        self.levels = {}
        for r, (name, title, tip, level) in enumerate(self.EFFECTS):
            sw = ToggleSwitch()
            sw.toggled.connect(lambda on, n=name: self._set(n, on))
            g.addWidget(sw, r, 0)
            t = label(title)
            t.setToolTip(tip)
            g.addWidget(t, r, 1)
            self.fx[name] = (sw, t)
            if level:
                lname, suffix, ltip = level
                sl = QSlider(Qt.Horizontal)
                sl.setMinimumWidth(150)
                sl.setCursor(Qt.PointingHandCursor)
                sl.setToolTip(ltip)
                c = self.card.control(lname)
                if c:
                    sl.setRange(c.min, c.max)
                else:
                    sl.setRange(0, 100)
                val = label("", "muted")
                val.setMinimumWidth(44)
                val.setToolTip(ltip)
                sl.valueChanged.connect(Throttle(
                    lambda v, n=lname, s=suffix, w=val: self._level(n, v, s, w), 60))
                g.addWidget(sl, r, 2)
                g.addWidget(val, r, 3)
                self.levels[name] = (sl, val, lname, suffix)
        g.addWidget(label("Mic EQ"), len(self.EFFECTS), 1)
        self.miceq_lbl = g.itemAtPosition(len(self.EFFECTS), 1).widget()
        self.miceq = QComboBox()
        self.miceq.setMinimumWidth(360)
        self.miceq.activated.connect(lambda i: self._set(C.VC_MICEQ, i))
        g.addWidget(self.miceq, len(self.EFFECTS), 2)
        g.setColumnStretch(3, 1)
        lay.addLayout(g)

        # Wave 6: the driver's 8-band Mic EQ (enable, band gain, and the
        # frequency and width only when the driver exposes them). The old
        # "Mic EQ Capture Enum" above stays for the AE-9's preset picker.
        self.mic_eq_box = QWidget()
        me = QVBoxLayout(self.mic_eq_box)
        me.setContentsMargins(0, 0, 0, 0)
        me.setSpacing(6)
        mh = QHBoxLayout()
        mh.addWidget(label("Mic EQ", "subTitle"))
        self.mic_eq_sw = ToggleSwitch()
        self.mic_eq_sw.toggled.connect(lambda on: self._set(C.MIC_EQ_SW, on))
        mh.addSpacing(10)
        mh.addWidget(self.mic_eq_sw)
        mh.addWidget(info_button(MIC_EQ_TIP))
        mh.addStretch()
        me.addLayout(mh)
        self.mic_eq_grid = QGridLayout()
        self.mic_eq_grid.setHorizontalSpacing(12)
        self.mic_eq_grid.setVerticalSpacing(6)
        self.mic_eq_grid_box = QWidget()
        self.mic_eq_grid_box.setLayout(self.mic_eq_grid)
        me.addWidget(self.mic_eq_grid_box)
        self.mic_eq_rows = {}          # band -> (slider, value, freq spin, width spin,
                                       #          gain name, freq name, width name)
        self._mic_eq_key = None
        lay.addWidget(self.mic_eq_box)
        self.mic_eq_box.setVisible(False)

        self.note = label("", "hint", wrap=True)
        lay.addWidget(self.note)

        lay.addSpacing(8)
        mt = QHBoxLayout()
        self.morph_title = label("Voice Morph", "subTitle")
        mt.addWidget(self.morph_title)
        mt.addStretch()
        self.test = QPushButton("Test")
        self.test.setMinimumWidth(110)
        self.test.setToolTip("Records 5 s from the mic, then plays it back")
        self.test.clicked.connect(self._test)
        mt.addWidget(self.test)
        lay.addLayout(mt)
        self.morph_grid = QGridLayout()
        self.morph_grid.setSpacing(6)
        lay.addLayout(self.morph_grid)
        self.morphs = QButtonGroup(self)
        self.morphs.setExclusive(True)
        self.morphs.idClicked.connect(lambda i: self._set(C.VC_MORPH, i))
        self._morph_items = None
        self.test_note = label("", "hint", wrap=True)
        lay.addWidget(self.test_note)
        self.missing = label("Voice Clarity and Voice Morph need driver 0.12.2 or newer.",
                             "muted", wrap=True)
        lay.addWidget(self.missing)
        self._rec = None
        self._wav = os.path.join(tempfile.gettempdir(), f"sbae9-voice-test-{os.getuid()}.wav")
        self._rec_timer = QTimer(self, singleShot=True, interval=5000)
        self._rec_timer.timeout.connect(self._play_back)

    def _set(self, name, value):
        """Write a Voice Clarity control. Before driver 0.12.7 the card's mic
        monitor must not be on while Voice Clarity is in use (once it has been
        on, Voice Clarity recordings break until a power cycle), so turning
        Voice Clarity on with it on asks first, then moves to the software Listen."""
        if (bool(self.card.get(C.MIC_MONITOR, False)) and not C.vc_needs_listen(self.card)
                and C.vc_needs_listen(self.card, {name: value})):
            if QMessageBox.question(
                    self, "Voice Clarity",
                    "The card's mic monitor is on. Voice Clarity can't be used with it, so it "
                    "will switch to Listen (the mic through PipeWire, with a short delay).\n\n"
                    "Voice Clarity recordings may not sound right until the card loses power: shut "
                    "down and switch off the power supply, or suspend the PC for 25 s with "
                    "sudo rtcwake -m mem -s 25\n\nTurn Voice Clarity on?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                self.refresh()
                return
            src = self.ctx.pw.nodes.source
            if src:
                self.ctx.monitor.start(src["name"])
            self.card.set(C.MIC_MONITOR, False)
        self.card.set(name, value)

    def _level(self, name, value, suffix, text):
        """A Voice Clarity effect level: the card's own control (0..100, or the
        Focus wedge angle in degrees)."""
        text.setText(f"{value}{suffix}")
        self.card.set(name, int(value))

    def _build_morphs(self, items):
        if items == self._morph_items:
            return
        self._morph_items = items
        for b in self.morphs.buttons():
            self.morphs.removeButton(b)
            b.deleteLater()
        for i, name in enumerate(items):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setMinimumWidth(110)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(f"QPushButton{{background:{T.SEG};}}"
                            f"QPushButton:hover{{background:{T.SEG_HOVER};}}"
                            f"QPushButton:checked{{background:{T.ACCENT};color:{T.ACCENT_TEXT};}}"
                            f"QPushButton:disabled{{color:{T.DIM};}}")
            self.morphs.addButton(b, i)
            self.morph_grid.addWidget(b, i // 6, i % 6)

    def _band_gain_text(self, name, value):
        """A Mic EQ band's gain: the driver's tenths-of-a-dB control as dB
        (-12.0 .. +12.0), a plain dB range as integer dB, else raw."""
        c = self.card.control(name)
        if c and c.min <= -60 and c.max >= 60 and c.min % 10 == 0 and c.max % 10 == 0:
            db = value / 10
            return f"{db:+.1f} dB" if db else "0.0 dB"
        if c and -48 <= c.min < 0 and c.max <= 48:
            return db_text(value)
        return str(value)

    def _build_mic_eq(self, bands):
        """Build the rows for the bands the driver exposes (only when the set
        of controls changes). A band's frequency and width are optional."""
        key = [(n, g, f, w) for n, g, f, w in bands]
        if key == self._mic_eq_key:
            return
        self._mic_eq_key = key
        while self.mic_eq_grid.count():
            item = self.mic_eq_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.mic_eq_rows = {}
        if not bands:
            return
        has_freq = any(f for _n, _g, f, _w in bands)
        has_width = any(w for _n, _g, _f, w in bands)
        self.mic_eq_grid.addWidget(label("Band", "muted"), 0, 0)
        self.mic_eq_grid.addWidget(label("Gain", "muted"), 0, 1, 1, 2)
        if has_freq:
            self.mic_eq_grid.addWidget(label("Frequency", "muted"), 0, 3)
        if has_width:
            self.mic_eq_grid.addWidget(label("Width", "muted"), 0, 4)
        for r, (num, gain, freq, width) in enumerate(bands, 1):
            self.mic_eq_grid.addWidget(label(f"Band {r}", "muted"), r, 0)
            c = self.card.control(gain)
            sl = QSlider(Qt.Horizontal)
            sl.setMinimumWidth(150)
            sl.setToolTip(MIC_EQ_TIP)
            if c:
                sl.setRange(c.min, c.max)
            else:
                sl.setRange(-12, 12)
            val = label("", "muted")
            val.setMinimumWidth(48)
            val.setToolTip(MIC_EQ_TIP)
            sl.valueChanged.connect(Throttle(
                lambda v, n=gain, t=val: (t.setText(self._band_gain_text(n, v)),
                                          self.card.set(n, int(v))), 60))
            self.mic_eq_grid.addWidget(sl, r, 1)
            self.mic_eq_grid.addWidget(val, r, 2)
            fs = ws = None
            if freq:
                fc = self.card.control(freq)
                fs = QSpinBox()
                fs.setRange(fc.min, fc.max)
                fs.setSingleStep(10)
                fs.setSuffix(" Hz")
                fs.setKeyboardTracking(False)
                fs.setMinimumWidth(100)
                fs.setToolTip("The band's centre frequency, in Hz.")
                fs.valueChanged.connect(lambda v, n=freq: self.card.set(n, int(v)))
                self.mic_eq_grid.addWidget(fs, r, 3)
            if width:
                wc = self.card.control(width)
                ws = QSpinBox()
                ws.setRange(wc.min, wc.max)
                ws.setKeyboardTracking(False)
                ws.setMinimumWidth(70)
                ws.setToolTip("How far around the centre the band reaches, in the "
                              "driver's width unit.")
                ws.valueChanged.connect(lambda v, n=width: self.card.set(n, int(v)))
                self.mic_eq_grid.addWidget(ws, r, 4)
            self.mic_eq_rows[num] = (sl, val, fs, ws, gain, freq, width)
        self.mic_eq_grid.setColumnStretch(1, 1)

    @staticmethod
    def _show_spin(spin, value):
        """Set a spin box without writing it back (it may be being edited)."""
        if spin is None or spin.hasFocus():
            return
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def refresh(self):
        has = self.card.has(C.VC)
        self.missing.setVisible(not has)
        has_miceq = has and self.card.has(C.VC_MICEQ)
        has_morph = has and self.card.has(C.VC_MORPH)
        bands = C.mic_eq_bands(self.card) if has else []
        has_me_sw = has and self.card.has(C.MIC_EQ_SW)
        has_me = has and C.has_mic_eq(self.card)
        if has_me:
            self._build_mic_eq(bands)
        self.mic_eq_box.setVisible(has_me)
        self.mic_eq_sw.setVisible(has_me_sw)
        self.mic_eq_grid_box.setVisible(has_me and bool(bands))
        self.master.setVisible(has)
        self.miceq.setVisible(has_miceq)
        self.miceq_lbl.setVisible(has_miceq)
        self.test.setVisible(has_morph)
        self.morph_title.setVisible(has_morph)
        for name, (sw, t) in self.fx.items():
            present = has and self.card.has(name)
            sw.setVisible(present)
            t.setVisible(present)
        for name, (sl, val, lname, _suffix) in self.levels.items():
            present = has and self.card.has(lname)
            sl.setVisible(present)
            val.setVisible(present)
        for b in self.morphs.buttons():
            b.setVisible(has_morph)
        if not has:
            self.note.setText("")
            self.used_note.hide()
            return
        self.used_note.setVisible(bool(self.card.get(C.MIC_MONITOR_USED, False))
                                  and C.vc_in_use(self.card)
                                  and not self.card.get(C.MIC_MONITOR, False))
        on = bool(self.card.get(C.VC, False))
        self.master.setCheckedSilently(on)
        any_fx = False
        for name, (sw, t) in self.fx.items():
            v = bool(self.card.get(name, False))
            any_fx = any_fx or v
            sw.setCheckedSilently(v)
            sw.setEnabled(on and self.card.has(name))
            t.setEnabled(on)
        for name, (sl, val, lname, suffix) in self.levels.items():
            if not self.card.has(lname):
                continue
            c = self.card.control(lname)
            if c and (sl.minimum(), sl.maximum()) != (c.min, c.max):
                sl.blockSignals(True)
                sl.setRange(c.min, c.max)
                sl.blockSignals(False)
            v = int(self.card.get(lname, sl.value()) or 0)
            if not sl.isSliderDown():
                sl.blockSignals(True)
                sl.setValue(v)
                sl.blockSignals(False)
            val.setText(f"{v}{suffix}")
            sl.setEnabled(on and bool(self.card.get(name, False)))
        eq_on = bool(self.card.get(C.MIC_EQ_SW, False)) if has_me_sw else True
        if has_me_sw:
            self.mic_eq_sw.setCheckedSilently(eq_on)
            self.mic_eq_sw.setEnabled(on)
        any_fx = any_fx or (has_me and eq_on)
        for num, (sl, val, fs, ws, gain, freq, width) in self.mic_eq_rows.items():
            c = self.card.control(gain)
            if c and (sl.minimum(), sl.maximum()) != (c.min, c.max):
                sl.blockSignals(True)
                sl.setRange(c.min, c.max)
                sl.blockSignals(False)
            v = int(self.card.get(gain, sl.value()) or 0)
            if not sl.isSliderDown():
                sl.blockSignals(True)
                sl.setValue(v)
                sl.blockSignals(False)
            val.setText(self._band_gain_text(gain, v))
            if fs:
                self._show_spin(fs, int(self.card.get(freq, fs.value()) or 0))
            if ws:
                self._show_spin(ws, int(self.card.get(width, ws.value()) or 0))
            live = on and eq_on
            for w in (sl, val, fs, ws):
                if w:
                    w.setEnabled(live)
        items = self.card.items(C.VC_MICEQ)
        if [self.miceq.itemText(k) for k in range(self.miceq.count())] != items:
            self.miceq.clear()
            self.miceq.addItems(items)
        eq = self.card.get(C.VC_MICEQ, 0) or 0
        self.miceq.setCurrentIndex(eq)
        self.miceq.setEnabled(on)
        self._build_morphs(self.card.items(C.VC_MORPH))
        morph = self.card.get(C.VC_MORPH, 0) or 0
        b = self.morphs.button(morph)
        if b:
            b.setChecked(True)
        for b in self.morphs.buttons():
            b.setEnabled(on)
        any_fx = any_fx or bool(eq) or bool(morph)
        if not on:
            note = "Off: the mic records as is."
        elif not any_fx:
            note = ("On, but nothing picked yet: the voice processor comes in once an "
                    "effect, Mic EQ or a voice is on.")
        else:
            note = ("Changes apply when a recording starts (or at once on a 48 kHz recording "
                    "already running). With an effect on the mic records at 48 kHz, as a "
                    "wideband voice (up to 8 kHz): for calls and chat, not music.")
        self.note.setText(note)

    # --- Voice Morph's Test: 5 s from the mic, then played back
    def _test(self):
        n = self.ctx.pw.nodes
        if not n.source:
            self.test_note.setText(C.for_card("The AE-9's mic input isn't in PipeWire."))
            return
        if self._rec:
            return
        self._rec = QProcess(self)
        self._rec.start("pw-record", ["--target", n.source["name"], "--rate", "48000",
                                      "--channels", "2", "-P",
                                      C.for_card('{ node.description="AE-9 voice test" node.dont-reconnect=true }'),
                                      self._wav])
        self.test.setEnabled(False)
        self.test_note.setText("Recording 5 s: say something…")
        self._rec_timer.start()

    def _play_back(self):
        if self._rec:
            self._rec.terminate()
            self._rec.waitForFinished(2000)
            self._rec = None
        self.test_note.setText("Playing it back…")
        p = QProcess(self)
        p.finished.connect(lambda *_: (self.test_note.setText(""), self.test.setEnabled(True)))
        p.start("pw-play", [self._wav])


class InputSection(QWidget):
    """One of the AE-9's extra recording devices (Recording → Other Input):
    its PipeWire source with Set Default, or how to set it up."""

    def __init__(self, key, title, default_name, device, about, conf, rate_choice=False,
                 meter=False, profile=False):
        super().__init__()
        self.profile = profile      # driver 0.11.0+'s card profile makes this source
        self.key, self.default_name, self.device = key, default_name, device
        self.about, self.conf, self.title = about, conf, title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(6)
        lay.addWidget(label(title, "subTitle"))
        row = QHBoxLayout()
        self.name = label("", "sectionTitle")
        row.addWidget(self.name)
        row.addStretch()
        self.set_default = QPushButton("Set Default")
        self.set_default.setMinimumWidth(150)
        self.set_default.clicked.connect(self._make_default)
        self.ok = QLabel()
        row.addWidget(self.set_default)
        row.addWidget(self.ok)
        lay.addLayout(row)
        # sample rate: set in the driver's PipeWire config for this input
        self.rate_row = QWidget()
        rr = QHBoxLayout(self.rate_row)
        rr.setContentsMargins(0, 0, 0, 0)
        rr.setSpacing(10)
        rr.addWidget(label("Sample rate"))
        self.rate = QComboBox()
        self.rate.setMinimumWidth(130)
        self.rule_mode = None       # True: a WirePlumber rule sets the rate (0.11.0 source)
        self.rate.activated.connect(self._pick_rate)
        rr.addWidget(self.rate)
        rr.addStretch()
        lay.addWidget(self.rate_row)
        self.rate_row.setVisible(False)
        self.rate_choice = rate_choice
        # input meter, as the mic's: the page runs it while this tab is on screen
        self.meter_row = QWidget()
        mr = QHBoxLayout(self.meter_row)
        mr.setContentsMargins(0, 6, 0, 6)
        mr.setSpacing(18)
        mr.addWidget(label("Input"))
        meters = QVBoxLayout()
        meters.setSpacing(5)
        self.meter_l, self.meter_r = LevelBar(), LevelBar()
        meters.addWidget(self.meter_l)
        meters.addWidget(self.meter_r)
        mr.addLayout(meters, 1)
        self.peak = label("", "muted")
        self.peak.setMinimumWidth(66)
        mr.addWidget(self.peak)
        lay.addWidget(self.meter_row)
        self.meter_row.setVisible(False)
        self.has_meter = meter
        self.conf_path = None
        self.note = label("", "hint", wrap=True)
        lay.addWidget(self.note)
        self.node = None
        self.setVisible(False)

    def _pick_rate(self, i):
        rate = self.rate.itemData(i)
        if self.rule_mode:
            ctx = getattr(self.window(), "ctx", None)
            if rate == pipewire.input_rule_rate(self.key):
                return
            if ctx is None or not confirm_wireplumber_restart(self.window(), self.title):
                self._refresh_rate()
                return
            ctx.set_input_rule_rate(self.key, rate, self.title)
            return
        path = self.conf_path
        if not path or rate == pipewire.input_conf_rate(path):
            return
        ctx = getattr(self.window(), "ctx", None)
        if ctx is None or not confirm_pipewire_restart(self.window(), self.title):
            self._refresh_rate()
            return
        ctx.set_input_rate(self.key, path, rate, self.title)

    def _refresh_rate(self, rule=None):
        """rule: the source is the driver's own (0.11.0 card profile); a
        WirePlumber rule pins its rate, Automatic follows PipeWire. None
        keeps the mode it's in."""
        if rule is None:
            rule = bool(self.rule_mode)
        if rule != self.rule_mode:
            self.rule_mode = rule
            self.rate.clear()
            if rule:
                self.rate.addItem("Automatic", None)
            for r in input_rates():
                self.rate.addItem(f"{r / 1000:g} kHz", r)
        offered = (C.board_rates("whu_rates") or (INPUT_RATES if C.wuh_96k() else INPUT_RATES[:1]))
        model = self.rate.model()
        for k in range(self.rate.count()):
            r = self.rate.itemData(k)
            ok = r is None or r in offered
            model.item(k).setEnabled(ok)
            model.item(k).setToolTip("" if ok else "Needs driver 0.9.5 or newer")
        if rule:
            self.conf_path = None
            cur = pipewire.input_rule_rate(self.key)
            i = self.rate.findData(cur)
            self.rate.setCurrentIndex(i if i >= 0 else 0)
            self.rate.setEnabled(True)
            self.rate.setToolTip("Automatic follows PipeWire's rate (48 kHz unless something "
                                 "else runs it higher). Creative records What U Hear at 48 kHz. "
                                 "Changing it restarts WirePlumber: audio on every device drops "
                                 "for a moment.")
            return
        self.conf_path = pipewire.input_conf(self.device)
        cur = pipewire.input_conf_rate(self.conf_path) if self.conf_path else None
        i = self.rate.findData(cur)
        self.rate.setCurrentIndex(i if i >= 0 else 0)
        self.rate.setEnabled(cur is not None and len(offered) > 1)
        if cur is None:
            self.rate.setToolTip(f"Set by a PipeWire config outside {pipewire.PW_CONF_DIR}; "
                                 f"change audio.rate in {self.conf} there")
        else:
            self.rate.setToolTip("Restarts PipeWire to apply: audio on every device drops for a "
                                 "moment" if len(offered) > 1 else "96 kHz needs driver 0.9.5 or newer")

    def set_levels(self, l, r):
        self.meter_l.set_db(l)
        self.meter_r.set_db(r)
        top = max(l, r)
        self.peak.setText(f"{top:.0f} dBFS" if top > -89 else "—")

    def _make_default(self):
        if self.node:
            pipewire.set_default(self.node["id"])
            w = self.window()
            ctx = getattr(w, "ctx", None)
            if ctx:
                ctx.pw.refresh()

    def refresh(self, n, card):
        """Show this input if PipeWire lists it or the driver has it. Returns
        whether it's shown."""
        self.node = getattr(n, self.key)
        zxr_dbpro = C.is_zxr() and self.key in ("optical_in", "rear_rca")
        feature = {"optical_in": "optical_in",
                   "rear_rca": "line_in" if zxr_dbpro else "aux_in"}.get(self.key)
        if feature is not None and not C.feature(feature, True):
            self.setVisible(False)
            return False
        # The driver registers the DBpro's PCMs only when the daughterboard
        # was present: without it there is nothing to record from, even if a
        # stale PipeWire node is still listed.
        if zxr_dbpro and not C.has_dbpro():
            self.setVisible(False)
            return False
        has = bool(self.node) or C.has_capture_pcm(self.device) or (
            self.key == "optical_in" and not C.is_zxr() and card.has(C.OPTICAL_OUT))
        self.setVisible(has)
        if not has:
            return False
        found = bool(self.node)
        # the card profile (driver 0.11.0+) makes this source: by version, or
        # seen making one (dev builds still carry the old version)
        by_profile = self.profile and (C.driver_at_least(0, 11, 0) or n.profile_inputs)
        twice = n.extra_count.get(self.key, 0) > 1
        self.name.setText((self.node.get("description") or C.for_card(self.default_name)) if found
                          else "Not set up in PipeWire")
        self.set_default.setVisible(found)
        self.ok.setVisible(found)
        # the rate: the copied config's audio.rate, or for the driver's own
        # source (0.11.0) a WirePlumber rule
        rule = bool(found and by_profile and self.key in pipewire.INPUT_RULES
                    and self.node["name"] != pipewire.EXTRA_INPUTS[self.key][0])
        rate = found and self.rate_choice
        self.rate_row.setVisible(rate)
        self.meter_row.setVisible(found and self.has_meter)
        if rate:
            self._refresh_rate(rule)
        if found:
            default = n.is_default_source(self.node)
            self.set_default.setEnabled(not default)
            self.set_default.setText("Default device" if default else "Set Default")
            self.ok.setPixmap(icons.pixmap("check", T.ACCENT_HI if default else T.DIM, 22))
            self.note.setText(self.about)
            if twice and by_profile:
                conf = "creative-zxr.conf" if C.is_zxr() else self.conf
                self.note.setText(
                    f"{self.about}\n\nPipeWire lists this input twice: driver 0.11.0 adds it by "
                    f"itself now, so delete ~/.config/pipewire/pipewire.conf.d/{conf} and "
                    "restart PipeWire (systemctl --user restart pipewire).")
        elif by_profile:
            conf = "creative-zxr.conf" if C.is_zxr() else "creative-ae9.conf"
            self.note.setText(
                "The driver has it, but PipeWire doesn't list it yet. Driver 0.11.0 adds it "
                f"through its card profile (config/{conf}), which the driver's "
                "packages install: update or reinstall the driver package, then restart "
                "PipeWire (systemctl --user restart pipewire).")
        else:
            self.note.setText(
                f"The driver has it, but PipeWire doesn't list it yet. On driver 0.10.x, copy "
                f"config/{self.conf} from the driver to ~/.config/pipewire/pipewire.conf.d/ and "
                "restart PipeWire (systemctl --user restart pipewire). From 0.11.0 the driver "
                "adds it itself: update the driver instead.")
        return True


# =====================================================================================
class RecordingPage(Page):
    title = "Recording"
    OTHER_TAB = 2
    inputs = ()
    _meter_target = None      # (source the meter reads, its InputSection or None for the mic)

    def __init__(self, ctx):
        super().__init__(ctx)
        self.header("Recording")
        self.lay, vc, other = self.add_tabs(["Microphone", "Voice Clarity", "Other Input"])
        self.vc = VoiceClarity(ctx, self.card)
        vc.addWidget(self.vc)
        vc.addStretch()
        dev = QHBoxLayout()
        dcol = QVBoxLayout()
        dcol.setSpacing(0)
        dcol.addWidget(label("Recording device:", "sectionTitle"))
        self.dev_name = label("—", "sectionTitle")
        dcol.addWidget(self.dev_name)
        dev.addLayout(dcol)
        dev.addStretch()
        self.set_default = QPushButton("Set Default")
        self.set_default.setMinimumWidth(150)
        self.set_default.clicked.connect(self._make_default)
        self.default_ok = QLabel()
        dev.addWidget(self.set_default)
        dev.addWidget(self.default_ok)
        self.lay.addLayout(dev)

        g = QGridLayout()
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(14)
        mic_title = self.mic_title = label("Microphone", "subTitle")
        mic_title.setToolTip(mic_jacks_tip())
        g.addWidget(mic_title, 0, 0, 1, 3)
        g.addWidget(label("Level"), 1, 0)
        self.mic = VolumeRow("mic", "mic-off")
        self.mic.valueChanged.connect(Throttle(lambda v: self.card.set(C.MIC, round(v * 99)), 40))
        self.mic.muteToggled.connect(self._mute)
        g.addWidget(self.mic, 1, 1, 1, 2)
        g.addWidget(label("Input"), 2, 0)
        meters = QVBoxLayout()
        meters.setSpacing(5)
        self.meter_l, self.meter_r = LevelBar(), LevelBar()
        meters.addWidget(self.meter_l)
        meters.addWidget(self.meter_r)
        g.addLayout(meters, 2, 1)
        self.peak = label("", "muted")
        self.peak.setMinimumWidth(66)
        g.addWidget(self.peak, 2, 2)
        g.addWidget(label("Mic Gain"), 3, 0)
        steps, labels = mic_gain_steps(self.card)
        self.xlr = Segmented(steps, labels=labels)
        self.xlr.selected.connect(lambda v: self.card.set(C.MIC_GAIN, int(v)))
        xr = QHBoxLayout()
        xr.addWidget(self.xlr)
        xr.addWidget(info_button(lambda: f"Mic preamp boost for {mic_boost_where()}. Use +20 dB for quiet "
                                 "dynamic mics, 0 dB for loud sources or condensers.\n\n"
                                 "+30 dB shows only with the driver's mic_boost_30 option "
                                 "(0.12.7+): for very quiet mics; normal speech can clip."))
        xr.addStretch()
        g.addLayout(xr, 3, 1)
        self.listen_title = label("Listen")
        g.addWidget(self.listen_title, 4, 0)
        lr = QHBoxLayout()
        lr.setSpacing(12)
        self.listen = ToggleSwitch()
        self.listen.toggled.connect(self._listen)
        lr.addWidget(self.listen)
        self.listen_lbl = label("Hear the mic live (use headphones to avoid feedback)", "muted")
        self.listen_lbl.setToolTip("Plays the mic through the default output")
        lr.addWidget(self.listen_lbl)
        lr.addStretch()
        g.addLayout(lr, 4, 1, 1, 2)
        # Wave-4 ZxR: the monitor level follows the monitor switch.
        self.mon_level_lbl = label("Monitor level")
        g.addWidget(self.mon_level_lbl, 5, 0)
        mr = QHBoxLayout()
        mr.setSpacing(10)
        self.mon_level = QSlider(Qt.Horizontal)
        self.mon_level.setMinimumWidth(180)
        self.mon_level.valueChanged.connect(Throttle(
            lambda v: self.card.set(C.MIC_MONITOR_VOL, int(v)), 60))
        mr.addWidget(self.mon_level)
        self.mon_level_val = label("", "muted")
        self.mon_level_val.setMinimumWidth(40)
        mr.addWidget(self.mon_level_val)
        mr.addStretch()
        g.addLayout(mr, 5, 1, 1, 2)
        for w in (self.mon_level_lbl, self.mon_level, self.mon_level_val):
            w.setVisible(False)
        g.addWidget(label("Quality"), 6, 0)
        qr = QHBoxLayout()
        qr.setSpacing(10)
        self.mic_rate = QComboBox()
        self.mic_rate.setMinimumWidth(180)
        self.mic_rate.activated.connect(self._mic_rate)
        qr.addWidget(self.mic_rate)
        self.mic_depth = QComboBox()
        self.mic_depth.activated.connect(self._mic_depth)
        self.mic_depth.setMinimumWidth(110)
        qr.addWidget(self.mic_depth)
        qr.addWidget(info_button(
            "The sample rate the card records the mic input at.\n\n"
            "Automatic lets PipeWire pick (it follows the playback side, usually 48 kHz). "
            "A fixed rate makes the input open at that rate whatever else plays.\n\n"
            "96 kHz needs driver 0.9.1 or newer. Changing the rate restarts WirePlumber, so "
            "audio on every device drops for a moment, and a recording already running keeps "
            "its old rate until it starts again.\n\n"
            "Bit depth: 24-bit, or with driver 0.9.1 or newer also 32-bit, as Windows offers. "
            "32-bit gives full 32-bit samples from the card's DSP; it sounds the same as "
            "24-bit in practice. It applies from the next recording."))
        qr.addStretch()
        g.addLayout(qr, 6, 1, 1, 2)
        self.mic_now = label("", "muted")
        g.addWidget(self.mic_now, 7, 1, 1, 2)
        # Phantom power: a button on drivers that can switch it, else just its state.
        # Always the live state: the app never turns it on by itself.
        self.phantom_lbl = label("Phantom")
        g.addWidget(self.phantom_lbl, 9, 0)
        pr = QHBoxLayout()
        pr.setSpacing(12)
        self.phantom_btn = QPushButton("Phantom Power 48V")
        self.phantom_btn.setObjectName("phantomButton")
        self.phantom_btn.setMinimumWidth(190)
        self.phantom_btn.setToolTip(PHANTOM_TIP)
        self.phantom_btn.clicked.connect(self._phantom_click)
        pr.addWidget(self.phantom_btn)
        self.phantom = label("", "muted")
        self.phantom.setToolTip(PHANTOM_TIP)
        pr.addWidget(self.phantom)
        pr.addStretch()
        g.addLayout(pr, 9, 1, 1, 2)
        self.phantom_note = label("", "muted", wrap=True)
        self.phantom_note.setStyleSheet(f"color:{T.DANGER};")
        g.addWidget(self.phantom_note, 10, 1, 1, 2)
        for w in (self.phantom_lbl, self.phantom_btn, self.phantom, self.phantom_note):
            w.setVisible(False)
        self._phantom_armed = False
        self._arm_timer = QTimer(self, singleShot=True, interval=PHANTOM_ARM_MS)
        self._arm_timer.timeout.connect(self._phantom_disarm)
        self._blink = QTimer(self, interval=400)
        self._blink.timeout.connect(self._phantom_blink)
        self._blink_on = False
        self._note_timer = QTimer(self, singleShot=True, interval=8000)
        self._note_timer.timeout.connect(lambda: self._phantom_say(""))
        g.setColumnStretch(1, 1)
        self.lay.addLayout(g)
        self.lay.addSpacing(8)
        self.mic_hint = label("", "hint", wrap=True)
        self.lay.addWidget(self.mic_hint)
        self.mic_jack = label("", "muted")
        self.mic_jack.setVisible(False)
        self.lay.addWidget(self.mic_jack)
        # the AE-7's combo jack (driver 0.14): what it takes, mic or line level
        self.jack_row = QWidget()
        jr = QHBoxLayout(self.jack_row)
        jr.setContentsMargins(0, 0, 0, 0)
        jr.setSpacing(10)
        jr.addWidget(label("The jack takes"))
        self.jack_sel = QComboBox()
        self.jack_sel.setMinimumWidth(150)
        self.jack_sel.activated.connect(self._pick_jack)
        jr.addWidget(self.jack_sel)
        jr.addWidget(info_button(JACK_TIP))
        jr.addStretch()
        self.jack_row.setVisible(False)
        self.lay.addWidget(self.jack_row)
        self.jack_note = label("", "hint", wrap=True)
        self.jack_note.setVisible(False)
        self.lay.addWidget(self.jack_note)

        self.lay.addStretch()

        # extra inputs: each its own device, recording alongside the mic.
        # The ZxR's optical and RCA inputs are the DBpro's, on PCM 3 and 6.
        zxr = C.is_zxr()
        if zxr:
            optical_title = optical_default = "DBpro Optical In"
            optical_device = 3
            optical_about = ("The DBpro's TOSLINK input, as its own capture device: pick it in "
                             "your recording app. It records at 48 kHz; with no signal it records "
                             "silence.")
            rear_title = rear_default = "DBpro Rear RCA In"
            rear_device = 6
            rear_about = ("The RCA L/R jacks on the DBpro, as its own capture device at 48 kHz. "
                          "There's no level control yet: the driver's mute switch only gates the "
                          "input.")
            wuh_about = ("Records what the card plays: games, music, calls, all of it, at 48 kHz "
                         "stereo. Handy for streaming or capturing the card's own output. With SBX "
                         "on you get the effects too; with SBX and the EQ off it's the stream "
                         "exactly as sent.")
        else:
            optical_title, optical_default, optical_device = (
                "Optical In (S/PDIF)", "AE-9 Optical In", 1)
            optical_about = ("Records alongside the head unit mic, as its own device: pick it in "
                             "your recording app. S/PDIF can't be resampled, so the sender's rate "
                             "(44.1–192 kHz) must match the rate it records at. With no signal it "
                             "records silence (driver 0.11.0; older drivers don't open without "
                             "one); plugging or pulling the cable restarts the recording once.")
            rear_title, rear_default, rear_device = (
                "Head unit rear RCA", "AE-9 Rear RCA In", 3)
            rear_about = ("The RCA L/R jacks on the back of the head unit (Creative calls this "
                          "input Aux). Records alongside the mic, as its own device, at 44.1 to "
                          "192 kHz. There's no level control yet, and the level is low: about "
                          "-45 dBFS for a -20 dBFS source.")
            wuh_about = ("Records what the card plays: games, music, calls, all of it, at "
                         "48 or 96 kHz (96 kHz with driver 0.9.5+). Handy for streaming or "
                         "capturing the card's own output. With SBX on you get the effects too; "
                         "with SBX and the EQ off it's the stream exactly as sent.")
        self.inputs = [
            InputSection("optical_in", optical_title, optical_default, optical_device,
                         optical_about, "ae9-optical-in.conf", profile=True),
            InputSection("what_u_hear", "What U Hear", C.for_card("AE-9 What U Hear"), 2,
                         wuh_about, "ae9-what-u-hear.conf", rate_choice=True, profile=True),
            InputSection("rear_rca", rear_title, rear_default, rear_device,
                         rear_about, "ae9-rear-rca-in.conf", meter=True, profile=True),
        ]
        for sec in self.inputs:
            other.addWidget(sec)
        self.other_none = label(
            "No DBpro inputs found: the optical and RCA inputs appear only when the DBpro is "
            "connected (a DBpro first connected after the driver loaded needs a driver reload)."
            if zxr else
            "No other inputs on this driver yet: optical in needs v0.8.0 or newer, What U Hear "
            "v0.9.0 or newer, the head unit rear RCA v0.10.1 or newer.", "muted", wrap=True)
        other.addWidget(self.other_none)
        other.addStretch()
        ctx.meter.levels.connect(self._levels)
        ctx.monitor.state.connect(lambda *_: self._refresh_listen())
        self._warm = None
        ctx.pw.updated.connect(self._on_pw)

    def card_switched(self):
        """Another card picked in the title bar: re-word the jack texts."""
        self.mic_title.setToolTip(mic_jacks_tip())

    def _make_default(self):
        n = self.ctx.pw.nodes
        if n.source:
            pipewire.set_default(n.source["id"])
            self.ctx.pw.refresh()

    # --- phantom power ------------------------------------------------------
    def _refresh_phantom(self):
        has = self.card.has(C.HU_PHANTOM)
        writable = has and self.card.writable(C.HU_PHANTOM)
        on = bool(self.card.get(C.HU_PHANTOM)) if has else False
        self.phantom_lbl.setVisible(has)
        self.phantom.setVisible(has)
        self.phantom_btn.setVisible(writable)
        if not writable or on:
            self._phantom_disarm(restyle=False)
        if writable:
            self.phantom.setText("On — 48 V on the XLR/TRS jack" if on else "Off")
        else:
            self.phantom.setText(("On" if on else "Off") + " — switched by the head unit's button")
        self._phantom_style(on)
        jacks = ("The head unit's XLR/TRS and 3.5 mm mic jacks share this input." if C.has_head_unit()
                 else "The card's mic jack.")
        self.mic_hint.setText(jacks if writable else
                              "Phantom power (48V) is the button on the head unit. " + jacks)

    def _phantom_style(self, on):
        b = self.phantom_btn
        if self._phantom_armed:
            edge = T.DANGER if self._blink_on else "transparent"
            b.setText("Click again to turn on")
            b.setStyleSheet(f"QPushButton#phantomButton {{ background: {T.PANEL}; "
                            f"border: 2px solid {edge}; color: {T.DANGER}; font-weight: 700; }}")
        else:
            b.setText("Phantom Power 48V")
            b.setStyleSheet(f"QPushButton#phantomButton {{ background: {T.DANGER}; color: #ffffff; "
                            "font-weight: 700; }" if on else "")

    def _phantom_click(self):
        if bool(self.card.get(C.HU_PHANTOM)):
            self._phantom_disarm()
            self._phantom_write(False)           # off: always one click
        elif self.ctx.settings["phantom_confirm"] == "two_click":
            if self._phantom_armed:
                self._phantom_disarm()
                self._phantom_write(True)
            else:
                self._phantom_armed = True
                self._blink_on = True
                self._arm_timer.start()
                self._blink.start()
                self._phantom_style(False)
        elif confirm_phantom(self.window()):
            self._phantom_write(True)

    def _phantom_disarm(self, restyle=True):
        was = self._phantom_armed
        self._phantom_armed = False
        self._arm_timer.stop()
        self._blink.stop()
        if was and restyle:
            self._phantom_style(bool(self.card.get(C.HU_PHANTOM)))

    def _phantom_blink(self):
        self._blink_on = not self._blink_on
        self._phantom_style(False)

    def _pick_jack(self, i):
        err = self.card.write(C.INPUT_SELECT, i)
        if err == errno.EBUSY:
            self._jack_say("The jack can't switch while something records from the card: "
                           "stop the recording, then try again.")
        elif err:
            self._jack_say(f"Couldn't switch the jack ({os.strerror(err)}).")
        else:
            self._jack_say("")
        self.refresh()

    def _jack_say(self, text):
        self.jack_note.setText(text)
        self.jack_note.setVisible(bool(text))

    def _refresh_jack(self):
        has = self.card.has(C.INPUT_SELECT)
        self.jack_row.setVisible(has)
        if not has:
            self._jack_say("")
            return
        items = self.card.items(C.INPUT_SELECT)
        if [self.jack_sel.itemText(k) for k in range(self.jack_sel.count())] != items:
            self.jack_sel.clear()
            self.jack_sel.addItems(items)
        k = int(self.card.get(C.INPUT_SELECT, 0) or 0)
        self.jack_sel.setCurrentIndex(k)
        line = k < len(items) and items[k].lower().startswith("line")
        if line and C.untested(C.INPUT_SELECT) and not self.jack_note.text().startswith(("The jack", "Couldn't")):
            self._jack_say(C.for_card("Experimental: Line-In isn't confirmed on the AE-9 yet. In "
                                      "the one test with a real source it recorded near-silence."))
        elif not line and self.jack_note.text().startswith("Experimental"):
            self._jack_say("")

    def _phantom_write(self, on):
        # The state shown follows the head unit's report (the change event), not the write.
        err = self.card.write(C.HU_PHANTOM, on)
        if err:
            self._phantom_say(PHANTOM_ERRORS.get(err) or
                              f"Couldn't switch phantom power ({os.strerror(err)}).")
        else:
            self._phantom_say("")

    def _phantom_say(self, text):
        self.phantom_note.setText(text)
        self.phantom_note.setVisible(bool(text))
        if text:
            self._note_timer.start()

    def _mute(self, muted):
        n = self.ctx.pw.nodes
        if n.source:
            pipewire.set_mute(n.source["id"], muted)

    def _mic_rate(self, i):
        rate = self.mic_rate.itemData(i)
        if rate == pipewire.mic_rate_setting():
            return
        if not self.confirm_wireplumber_restart():
            self.refresh()
            return
        self.ctx.set_mic_rate(rate)

    def confirm_wireplumber_restart(self):
        return QMessageBox.question(
            self, "Change the mic sample rate?",
            "This restarts WirePlumber, so audio on every device drops for a moment "
            "(music, calls, everything).\n\nChange it now?") == QMessageBox.Yes

    def _mic_depth(self, i):
        k = self.mic_depth.itemData(i)
        if k is not None and self.card.has(C.CAP_BIT_DEPTH) and k != self.card.get(C.CAP_BIT_DEPTH):
            self.ctx.set_capture_depth(k)

    def _refresh_mic_quality(self, n):
        rates = pipewire.mic_rates(n)
        if self.mic_rate.count() == 0:
            self.mic_rate.addItem("Automatic", None)
            for r in C.board_rates("mic_rates") or pipewire.MIC_RATES:
                self.mic_rate.addItem(f"{r / 1000:g} kHz", r)
        model = self.mic_rate.model()
        for k in range(1, self.mic_rate.count()):
            model.item(k).setEnabled(self.mic_rate.itemData(k) in rates)
        self.mic_rate.setEnabled(bool(n.source))
        chosen = pipewire.mic_rate_setting()
        i = self.mic_rate.findData(chosen)
        self.mic_rate.setCurrentIndex(i if i >= 0 else 0)
        # bit depth: a card control on newer drivers, else the fixed 24-bit
        items = self.card.items(C.CAP_BIT_DEPTH) if self.card.has(C.CAP_BIT_DEPTH) else []
        if items:
            labels = [f"{it} (as Windows)" if it.startswith("32") else it for it in items]
            if [self.mic_depth.itemText(k) for k in range(self.mic_depth.count())] != labels:
                self.mic_depth.clear()
                for k, text in enumerate(labels):
                    self.mic_depth.addItem(text, k)
                    if text.startswith("32"):
                        self.mic_depth.setItemData(
                            k, "Full 32-bit samples from the card's DSP; sounds the same as "
                               "24-bit in practice.", Qt.ToolTipRole)
            self.mic_depth.setCurrentIndex(self.card.get(C.CAP_BIT_DEPTH, 0) or 0)
            self.mic_depth.setEnabled(True)
            self.mic_depth.setToolTip("Bit depth the card records at; applies from the next recording")
            bits = items[self.card.get(C.CAP_BIT_DEPTH, 0) or 0]
        else:
            if self.mic_depth.count() != 1 or self.mic_depth.itemData(0) is not None:
                self.mic_depth.clear()
                self.mic_depth.addItem("24-bit", None)
            self.mic_depth.setEnabled(False)
            self.mic_depth.setToolTip("The card records 24 bits (sent in 32-bit words). Apps asking "
                                      "for 16-bit or float get PipeWire's conversion of that.")
            bits = "24-bit"
        live = pipewire.capture_stream()
        if live:
            ch = {1: "mono", 2: "stereo"}.get(live[1], f"{live[1]} ch")
            self.mic_now.setText(f"Recording now: {live[0] / 1000:g} kHz · {bits} · {ch}")
        elif max(rates) < 96000:
            self.mic_now.setText("This driver records at 48 kHz (96 kHz needs driver 0.9.1 or newer).")
        else:
            self.mic_now.setText("Not recording right now.")

    def _refresh_inputs(self, n):
        shown = [sec.refresh(n, self.card) for sec in self.inputs]
        self.other_none.setVisible(not any(shown))

    def _card_monitor(self):
        """The driver's mic monitor (0.12.2), mixed in the DSP: Direct Mode off only.
        Not while Voice Clarity is in use (it breaks its recordings), nor while
        the software Listen runs; if it's on anyway, the switch turns it off."""
        if not self.card.has(C.MIC_MONITOR) or C.direct_on(self.card):
            return False
        if self.card.get(C.MIC_MONITOR, False):
            return True
        return not C.vc_needs_listen(self.card) and not self.ctx.monitor.running

    def _listen(self, on):
        if self._card_monitor() and not (on and C.vc_needs_listen(self.card)):
            self.ctx.monitor.stop()
            self.card.set(C.MIC_MONITOR, on)
            if on and not C.dsp_path_ready():
                self._warm_dsp_path()
            self._refresh_listen()
            self._refresh_monitor_level()
            return
        n = self.ctx.pw.nodes
        if on and n.source:
            self.ctx.monitor.start(n.source["name"])
        else:
            self.ctx.monitor.stop()
        self._refresh_monitor_level()

    def _warm_dsp_path(self):
        """The card's monitor is silent until a playback has run in DSP mode
        since boot: play 4 s of silence to the AE-9 to set that path up."""
        n = self.ctx.pw.nodes
        if not n.sink or (self._warm and self._warm.state() != QProcess.NotRunning):
            return
        path = os.path.join(tempfile.gettempdir(), f"sbae9-silence-{os.getuid()}.wav")
        if not os.path.exists(path):
            import wave
            with wave.open(path, "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(48000)
                w.writeframes(b"\0" * 48000 * 4 * 4)
        self._warm = QProcess(self)
        self._warm.start("pw-play", ["--target", n.sink["name"], "-P",
                                     C.for_card('{ node.description="AE-9 monitor setup (silence)" }'), path])

    def _refresh_monitor_level(self):
        """The ZxR's monitor level: visible only with its control, and usable
        only while the card's monitor switch is on (and the DSP is in path)."""
        has = self.card.present and self.card.has(C.MIC_MONITOR_VOL)
        for w in (self.mon_level_lbl, self.mon_level, self.mon_level_val):
            w.setVisible(has)
        if not has:
            return
        c = self.card.control(C.MIC_MONITOR_VOL)
        if c and (self.mon_level.minimum(), self.mon_level.maximum()) != (c.min, c.max):
            self.mon_level.blockSignals(True)
            self.mon_level.setRange(c.min, c.max)
            self.mon_level.blockSignals(False)
        level = int(self.card.get(C.MIC_MONITOR_VOL, self.mon_level.maximum()) or 0)
        if not self.mon_level.isSliderDown():
            self.mon_level.blockSignals(True)
            self.mon_level.setValue(level)
            self.mon_level.blockSignals(False)
        self.mon_level_val.setText(str(level))
        on = bool(self.card.get(C.MIC_MONITOR, False)) and not C.direct_on(self.card)
        self.mon_level.setEnabled(on)
        self.mon_level.setToolTip(
            "How loud the card mixes the mic into the output (0..100). "
            "The monitor switch above turns it on and off.")

    def _refresh_listen(self):
        card_mon = self._card_monitor()
        if card_mon:
            self.listen_title.setText("Monitor")
            self.listen_lbl.setText("Hear the mic live, mixed in the card with no delay "
                                    "(use headphones to avoid feedback)")
            self.listen_lbl.setToolTip("The card's own mic monitor (Direct Mode off)")
            self.listen.setCheckedSilently(bool(self.card.get(C.MIC_MONITOR, False)))
        else:
            self.listen_title.setText("Listen")
            why = ""
            if self.card.has(C.MIC_MONITOR):
                why = (": through PipeWire in Direct Mode, with a short delay"
                       if C.direct_on(self.card) else
                       ": through PipeWire while Voice Clarity is on, with a short delay"
                       if C.vc_needs_listen(self.card) else ": through PipeWire, with a short delay")
            self.listen_lbl.setText("Hear the mic live (use headphones to avoid feedback)" + why)
            self.listen_lbl.setToolTip("Plays the mic through the default output")
            self.listen.setCheckedSilently(self.ctx.monitor.running)

    def _levels(self, l, r):
        sec = self._meter_target[1] if self._meter_target else None
        if sec is None:
            self.meter_l.set_db(l)
            self.meter_r.set_db(r)
            top = max(l, r)
            self.peak.setText(f"{top:.0f} dBFS" if top > -89 else "—")
        else:
            sec.set_levels(l, r)

    def _meter_wanted(self):
        """(source name, section or None for the mic) for the input on screen:
        the mic on the Microphone tab, a metered input on Other Input."""
        if not self.isVisible():
            return None
        n = self.ctx.pw.nodes
        if self.tab_stack.currentIndex() != self.OTHER_TAB:
            return (n.source["name"], None) if n.source else None
        for sec in self.inputs:
            if sec.has_meter and sec.node and not sec.isHidden():
                return sec.node["name"], sec
        return None

    def _update_meter(self):
        want = self._meter_wanted()
        if want != self._meter_target or (want and not self.ctx.meter._proc):
            self.ctx.meter.stop()            # shows silence on the old one
            self._meter_target = want
            if want:
                self.ctx.meter.start(want[0])

    def show_tab(self, i, save=True):
        super().show_tab(i, save)
        self._update_meter()

    def showEvent(self, e):
        super().showEvent(e)
        self._update_meter()

    def hideEvent(self, e):
        super().hideEvent(e)
        try:
            self.ctx.meter.stop()
            self._meter_target = None
        except RuntimeError:     # the app is shutting down and the meter is gone
            pass

    def refresh(self):
        n = self.ctx.pw.nodes
        self.dev_name.setText(mic_name(n.source) if n.source else C.for_card("AE-9 input not found in PipeWire"))
        self.set_default.setEnabled(bool(n.source) and not n.source_is_default)
        self.set_default.setText("Default device" if n.source_is_default else "Set Default")
        self.default_ok.setPixmap(icons.pixmap("check", T.ACCENT_HI if n.source_is_default else T.DIM, 22))
        self._refresh_inputs(n)
        self._update_meter()
        self._refresh_mic_quality(n)
        muted = False
        if n.source:
            _, muted = pipewire.get_volume(n.source["id"])
        if not self.card.present:
            return
        self._refresh_phantom()
        self._refresh_listen()
        self._refresh_monitor_level()
        self._refresh_jack()
        self.vc.refresh()
        self.mic_jack.setVisible(self.card.has(C.HU_MIC) or self.card.has(C.CARD_MIC))
        if self.card.has(C.HU_MIC):
            self.mic_jack.setText("3.5 mm mic: " + (
                "plugged in" if self.card.get(C.HU_MIC) else "nothing plugged in"))
        elif self.card.has(C.CARD_MIC):
            # the AE-7: Creative's name for its jack
            self.mic_jack.setText("Line-in / Mic-in jack: " + (
                "plugged in" if self.card.get(C.CARD_MIC) else "nothing plugged in"))
        raw = self.card.get(C.MIC, 0)
        self.mic.set_state(raw / 99, muted, "muted" if raw == 0 else f"{C.mic_raw_to_db(raw):+d} dB")
        self.xlr.set_options(*mic_gain_steps(self.card))
        self.xlr.set_value(str(self.card.get(C.MIC_GAIN, 1)))


# =====================================================================================
class ScoutPage(Page):
    title = "Scout Mode"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.header("Scout Mode")
        box = QFrame()
        box.setObjectName("card")
        bl = QHBoxLayout(box)
        bl.setContentsMargins(24, 24, 24, 24)
        bl.setSpacing(28)
        art = QLabel()
        art.setPixmap(icons.pixmap("scout", T.ACCENT_HI, 120))
        bl.addWidget(art, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(12)
        top = QHBoxLayout()
        self.sw = ToggleSwitch(size=(52, 26))
        self.sw.toggled.connect(lambda on: self.card.set(C.SCOUT, on))
        top.addWidget(self.sw)
        self.state = label("", "pageTitle")
        top.addWidget(self.state)
        top.addStretch()
        col.addLayout(top)
        col.addWidget(label(
            "Hear your enemies before they hear you. Scout Mode brings out footsteps, reloads and "
            "distant movement in games.", wrap=True))
        if C.is_zxr():
            smart = ("While it's on, the card switches Smart Volume on at your current level and "
                     "uses Creative's Scout EQ curve.")
        else:
            smart = ("While it's on, the card switches Smart Volume on at 90 and uses Creative's "
                     "Scout EQ curve.")
        col.addWidget(label(
            smart + " Your own Smart Volume and EQ settings come back when you switch it off.",
            "muted", wrap=True))
        col.addStretch()
        bl.addLayout(col, 1)
        self.lay.addWidget(box)

        hk = QFrame()
        hk.setObjectName("card")
        hl = QVBoxLayout(hk)
        hl.setContentsMargins(24, 18, 24, 18)
        hl.setSpacing(8)
        hl.addWidget(label("Global hotkey", "sectionTitle"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.hk_on = QCheckBox("Toggle Scout Mode anywhere")
        self.hk_on.setChecked(bool(ctx.settings["scout_hotkey_enabled"]))
        row.addWidget(self.hk_on)
        self.hk_edit = QKeySequenceEdit(QKeySequence(ctx.settings["scout_hotkey"] or ""))
        self.hk_edit.setMaximumWidth(220)
        self.hk_edit.setToolTip("Click and press the shortcut you want (for example Ctrl+Alt+S)")
        row.addWidget(self.hk_edit)
        row.addStretch()
        hl.addLayout(row)
        self.hk_note = label("", "hint", wrap=True)
        hl.addWidget(self.hk_note)
        self.lay.addWidget(hk)

        self.hk_on.toggled.connect(self._hotkey_enabled)
        self.hk_edit.editingFinished.connect(self._hotkey_changed)
        self.shortcut = QShortcut(self)
        self.shortcut.setContext(Qt.ApplicationShortcut)
        self.shortcut.activated.connect(self._toggle_scout)
        self._apply_hotkey()

        self.banner = Banner("", "Enable DSP effects", warn=True)
        self.banner.button.clicked.connect(self._enable)
        self.lay.addWidget(self.banner)
        self.lay.addStretch()

    def _enable(self):
        if confirm_dsp_louder(self, self.ctx):
            self.card.set(C.SBX, True)
            self.ctx.set_direct(False)

    def _toggle_scout(self):
        if self.card.present:
            self.card.set(C.SCOUT, not bool(self.card.get(C.SCOUT)))

    def _hotkey_enabled(self, on):
        self.ctx.settings["scout_hotkey_enabled"] = bool(on)
        self._apply_hotkey()

    def _hotkey_changed(self):
        text = self.hk_edit.keySequence().toString(QKeySequence.PortableText)
        if text != self.ctx.settings["scout_hotkey"]:
            self.ctx.settings["scout_hotkey"] = text
        self._apply_hotkey()

    def _apply_hotkey(self):
        """Register the desktop shortcut, or take it back when turned off."""
        seq = self.ctx.settings["scout_hotkey"] or ""
        on = bool(self.ctx.settings["scout_hotkey_enabled"])
        if on:
            global_on = bool(seq and hotkey.register(seq))
        else:
            hotkey.unregister()
            global_on = False
        # The window shortcut is the fallback for desktops without media-keys;
        # on GNOME the desktop grabs the key first, so it doesn't fire twice.
        self.shortcut.setKey(QKeySequence(seq) if on and seq else QKeySequence())
        self.hk_edit.setEnabled(on)
        pretty = QKeySequence(seq).toString(QKeySequence.NativeText) if seq else ""
        if not on:
            note = "Off. The shortcut isn't registered with the desktop."
        elif not seq:
            note = "Press a shortcut above first."
        elif global_on:
            note = ("%s toggles Scout Mode from anywhere (added to the desktop's keyboard "
                    "shortcuts)." % pretty)
        else:
            note = ("This desktop doesn't take global shortcuts from the app; %s works while "
                    "this window has the focus." % pretty)
        self.hk_note.setText(note)

    def refresh(self):
        if not self.card.present:
            return
        on = bool(self.card.get(C.SCOUT))
        self.sw.setCheckedSilently(on)
        self.state.setText("On" if on else "Off")
        self.banner.text.setText("Scout Mode works through the DSP: it needs Direct Mode off and SBX on.")
        self.banner.setVisible(not self.card.dsp_active)


DDL_TIP = (
    "The user-space DDL bridge (zxr-ddl-bridge): the open equivalent of the Windows "
    "Dolby Digital Live / DTS Connect signal path, not Creative's licensed encoder. "
    "It captures 6-channel What U Hear, encodes AC-3 with ffmpeg and sends IEC 61937 "
    "to the optical passthrough PCM.\n\n"
    "It is never started automatically: this switch starts and stops it. The script "
    "must be installed in PATH as zxr-ddl-bridge.")


# =====================================================================================
class EncoderPage(Page):
    """Surround over one optical cable: the card's mix encoded to AC-3 or DTS
    on the PC, as Creative's Windows app does (encoder.py)."""
    title = "Encoder"

    MODES = [
        ("off", "No Encoder",
         "Optical plays PCM: the main output's mirror, or what apps play to the optical out."),
        ("ac3", "AC-3 encoder",
         "Encodes everything the card plays into AC-3 (Dolby Digital compatible), 640 kbps, "
         "so a receiver decodes it over one optical cable."),
        ("dts", "DTS Connect (experimental)",
         "The same in DTS, through ffmpeg's experimental DTS encoder: it sounds a little "
         "worse than AC-3. For receivers that decode DTS but not AC-3."),
    ]

    def __init__(self, ctx):
        super().__init__(ctx)
        self.header("Encoder")
        self.group = QButtonGroup(self)
        self.radios, self.subs = {}, {}
        for i, (mode, title, about) in enumerate(self.MODES):
            w = QWidget()
            g = QGridLayout(w)
            g.setContentsMargins(0, 6, 0, 6)
            g.setHorizontalSpacing(12)
            r = QRadioButton(title)
            self.group.addButton(r, i)
            g.addWidget(r, 0, 0, 1, 2)
            sub = label(about, "muted", wrap=True)
            g.addWidget(sub, 1, 1)
            g.setColumnMinimumWidth(0, 18)
            g.setColumnStretch(1, 1)
            self.radios[mode], self.subs[mode] = r, sub
            self.lay.addWidget(w)
        # DTS Connect sub-options (Windows: under the DTS entry only)
        self.dts_box = QWidget()
        db = QVBoxLayout(self.dts_box)
        db.setContentsMargins(28, 0, 0, 6)
        self.dts_neopc = QCheckBox("DTS Neo:PC (stereo → 5.1)")
        self.dts_neopc.setToolTip("Upmix a stereo source to 5.1 before the DTS encoder, "
                                  "as the Windows DTS Connect page does.")
        self.dts_neopc.toggled.connect(lambda on: self._dts_option("dts_neopc", bool(on)))
        db.addWidget(self.dts_neopc)
        mr = QHBoxLayout()
        self.dts_cinema = QRadioButton("Cinema")
        self.dts_music = QRadioButton("Music")
        self.dts_group = QButtonGroup(self)
        self.dts_group.addButton(self.dts_cinema, 0)
        self.dts_group.addButton(self.dts_music, 1)
        self.dts_cinema.toggled.connect(
            lambda on: on and self._dts_option("dts_mode", "cinema"))
        self.dts_music.toggled.connect(
            lambda on: on and self._dts_option("dts_mode", "music"))
        mr.addWidget(self.dts_cinema)
        mr.addWidget(self.dts_music)
        mr.addStretch()
        db.addLayout(mr)
        wr = QHBoxLayout()
        wr.addWidget(QLabel("Wide"))
        self.dts_width = QSlider(Qt.Horizontal)
        self.dts_width.setRange(0, 100)
        self.dts_width.setFixedWidth(240)
        self.dts_width.valueChanged.connect(
            lambda v: self._dts_option("dts_width", int(v)))
        wr.addWidget(self.dts_width)
        wr.addWidget(QLabel("Narrow"))
        wr.addStretch()
        db.addLayout(wr)
        self.dts_box.setVisible(False)
        self.lay.addWidget(self.dts_box)
        self.group.idClicked.connect(self._pick)
        self.status = label("", "bigValue")
        self.lay.addSpacing(6)
        self.lay.addWidget(self.status)
        self.why = label("", "hint", wrap=True)
        self.why.setStyleSheet(f"color:{T.DANGER};")
        self.lay.addWidget(self.why)
        # wave-4 ZxR: the standalone DDL bridge (start/stop only, never automatic)
        self.ddl_box = QWidget()
        db = QVBoxLayout(self.ddl_box)
        db.setContentsMargins(0, 8, 0, 0)
        db.setSpacing(6)
        dh = QHBoxLayout()
        dh.addWidget(label("Cinematic (DDL bridge)", "sectionTitle"))
        dh.addWidget(info_button(DDL_TIP))
        dh.addStretch()
        db.addLayout(dh)
        dr = QHBoxLayout()
        dr.setSpacing(12)
        self.ddl_switch = ToggleSwitch()
        self.ddl_switch.toggled.connect(self._ddl_toggled)
        dr.addWidget(self.ddl_switch)
        self.ddl_lbl = label("", "bigValue")
        dr.addWidget(self.ddl_lbl)
        dr.addStretch()
        db.addLayout(dr)
        self.ddl_note = label("", "hint", wrap=True)
        db.addWidget(self.ddl_note)
        self.ddl_box.setVisible(False)
        self.lay.addWidget(self.ddl_box)
        # the bridge's commands run in the background; the page never waits
        self._ddl_status = ddl.Status(self)
        self._ddl_status.done.connect(self._ddl_status_done)
        self._ddl_action = ddl.Action(self)
        self._ddl_action.done.connect(self._ddl_action_done)
        self._ddl_note_keep = False
        self._ddl_action_generation = 0
        # stereo card profile: 2.0 only, until the card plays a 5.1 stream
        self.surround_row = QWidget()
        sr = QHBoxLayout(self.surround_row)
        sr.setContentsMargins(0, 4, 0, 0)
        self.surround_btn = QPushButton("Switch the card to 5.1")
        self.surround_btn.setToolTip(
            "Switches the card profile to the 5.1 stream with the inputs on (as the 5.1 "
            "Stream choice on Speakers does): What U Hear then has all six channels.")
        self.surround_btn.clicked.connect(self._to_surround)
        sr.addWidget(self.surround_btn)
        sr.addStretch()
        self.lay.addWidget(self.surround_row)
        self.lay.addSpacing(8)
        self.lay.addWidget(label(
            "To use an encoder:\n"
            f"• Connect your receiver to the {C.card_short()}'s optical out, and play to the "
            "card as usual (speakers or headphones): the encoder takes the card's own mix "
            "(What U Hear).\n"
            "• While it runs, the optical jack carries only the encoded stream: apps can't "
            "play to the optical output, and the mirror of the main output (if on) stops.\n"
            "• It adds a delay of about 0.1–0.2 s: fine for films and music, noticeable in "
            "games.\n"
            + ("" if C.hp_live_upload() else
               "• While it runs, a new headphone profile loads only after you switch the encoder "
               "off (profiles load when every stream is stopped).\n") +
            "• It keeps running with this app closed and starts again at login, until you "
            "pick No Encoder.\n"
            + ("• 5.1 needs the card on its 5.1 stream with the inputs on; the ZxR's "
               "What U Hear is 6-channel there, so the encoder sends 5.1.\n"
               if C.feature("encoder_51", True) else "")
            + "• It uses your own ffmpeg (Fedora: ffmpeg-free) and needs driver 0.12.0 or newer.",
            "hint", wrap=True))
        self.lay.addStretch()
        self._timer = QTimer(self, interval=2000)
        self._timer.timeout.connect(self.refresh)
        ctx.pw.updated.connect(self._on_pw)

    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def _ddl_toggled(self, on):
        if not self.ddl_box.isVisible() or not ddl.script():
            return
        self.ddl_lbl.setText("Starting…" if on else "Stopping…")
        self.ddl_switch.setEnabled(False)
        self._ddl_action.start_bridge(on)
        self._ddl_action_generation = getattr(self._ddl_action, "generation", 0)

    def _ddl_action_done(self, ok, msg):
        self.ddl_switch.setEnabled(True)
        if ok:
            self._refresh_ddl()
            return
        self._refresh_ddl(keep_note=True)
        self.ddl_note.setText(msg)

    def _ddl_status_done(self, available, running, text):
        if not C.feature("ddl_bridge", False):
            return
        # A status asked before the user toggled must not overwrite the action.
        if self._ddl_action.busy:
            return
        if getattr(self._ddl_status, "generation", 0) < self._ddl_action_generation:
            return
        self.ddl_switch.setEnabled(available and not self._ddl_action.busy)
        self.ddl_switch.setCheckedSilently(running if available else False)
        self.ddl_lbl.setText(text)
        if self._ddl_note_keep:
            self._ddl_note_keep = False
            return
        if not available:
            self.ddl_note.setText("Not installed: keep zxr-ddl-bridge in PATH.")
        elif running:
            self.ddl_note.setText("")
        else:
            self.ddl_note.setText("Stopped. This switch starts it; nothing starts it by itself.")

    def _refresh_ddl(self, keep_note=False):
        """Ask for the bridge's state; never start it."""
        if not C.feature("ddl_bridge", False):
            self.ddl_box.setVisible(False)
            return
        self.ddl_box.setVisible(True)
        if self._ddl_action.busy or self._ddl_status.busy:
            return
        self._ddl_note_keep = self._ddl_note_keep or keep_note
        self._ddl_status.request()

    def _pick(self, i):
        mode = self.MODES[i][0]
        cur = self.ctx.settings["encoder"]
        if mode == "off" and cur == encoder.FX:
            return              # Digital's effects loop is its own choice
        if (mode == "off" and cur not in encoder.ENCODERS
                and not self.ctx.encoder_stop_pending()):
            return              # no encoder already
        if mode == cur and (mode != "off" or not self.ctx.encoder_stop_pending()):
            return
        n = self.ctx.pw.nodes
        if mode != "off":
            # Before anything moves: no ffmpeg means no profile switch and no
            # mirror write.
            why = encoder.missing(mode, n)
            if why:
                self.why.setText(why)
                self.refresh(keep_why=True)
                return
        if mode != "off" and self.card.has(C.OPTICAL_MIRROR):
            self.card.set(C.OPTICAL_MIRROR, False)
        # Windows DDL/DTS is fed by the 5.1 mix; the ZxR switches to it
        # automatically (the AE-9 does not). Direct Stereo stays 2 ch: the
        # driver refuses 6 ch there, so just encode 2.0. Context serializes
        # the switch with the start and centralizes the stop/restore.
        if mode != "off" and C.is_zxr() and not C.direct_on(self.card):
            self.status.setText("Switching the card to 5.1…" if self.ctx._encoder_target()
                                else "Starting…")
        else:
            self.status.setText("Starting…" if mode != "off" else "Stopping…")
        QApplication.processEvents()
        if mode == "off":
            self.ctx.stop_encoder(mode, self._encoder_done)
        else:
            self.ctx.start_encoder(mode, self._encoder_done)

    def _encoder_done(self, ok, msg):
        self.why.setText("" if ok else msg)
        self.refresh(keep_why=not ok)

    def _dts_option(self, key, value):
        self.ctx.settings[key] = value
        if self.ctx.settings["encoder"] == "dts" and encoder.active():
            encoder.set_mode("dts")

    def _to_surround(self):
        n = self.ctx.pw.nodes
        target = encoder.surround_profile(n, direct=C.is_zxr() and C.direct_on(self.card))
        if target and self.ctx.set_stream_layout(True):
            self.status.setText("Switching the card to 5.1…")

    def refresh(self, keep_why=False):
        n = self.ctx.pw.nodes
        mode = self.ctx.settings["encoder"]
        if mode not in self.radios:
            mode = "off"
        self.radios[mode].setChecked(True)
        self.dts_box.setVisible(mode == "dts")
        self.dts_neopc.blockSignals(True)
        self.dts_neopc.setChecked(bool(self.ctx.settings["dts_neopc"]))
        self.dts_neopc.blockSignals(False)
        on = bool(self.ctx.settings["dts_neopc"])
        self.dts_cinema.blockSignals(True)
        self.dts_music.blockSignals(True)
        self.dts_cinema.setChecked(self.ctx.settings["dts_mode"] == "cinema")
        self.dts_music.setChecked(self.ctx.settings["dts_mode"] == "music")
        self.dts_cinema.blockSignals(False)
        self.dts_music.blockSignals(False)
        self.dts_width.blockSignals(True)
        self.dts_width.setValue(int(self.ctx.settings["dts_width"]))
        self.dts_width.blockSignals(False)
        self.dts_cinema.setEnabled(on)
        self.dts_music.setEnabled(on)
        self.dts_width.setEnabled(on)
        reasons = {m: encoder.missing(m, n) for m in encoder.ENCODERS}
        for m, why in reasons.items():
            self.radios[m].setEnabled(not why or m == mode)
            self.radios[m].setToolTip(why)
        running = mode != "off" and encoder.active()
        src, ch = encoder.source(n)
        direct = C.is_zxr() and C.direct_on(self.card)
        to_51 = encoder.surround_profile(n, direct=direct)
        if mode == "off" and self.ctx.settings["encoder"] == encoder.FX:
            self.status.setText("Off — optical plays the main output with effects "
                                "(Playback > Digital)")
        elif mode == "off":
            self.status.setText("Off — optical plays PCM")
        elif running:
            layout = {2: "stereo", 6: "5.1"}.get(ch, f"{ch} ch")
            self.status.setText(f"On — {encoder.ENCODERS[mode][0]} from What U Hear ({layout}) "
                                "to the optical out")
        else:
            self.status.setText(f"{encoder.ENCODERS[mode][0]} picked, but not running")
        if not keep_why:
            shown = reasons.get(mode) if mode != "off" else ""
            if not shown:
                shown = next((w for w in reasons.values() if w), "")
            if mode != "off" and not running and not shown:
                shown = f"See journalctl --user -u {encoder.UNIT} for why it stopped."
            if not shown and running and ch == 2:
                if direct and C.is_zxr():
                    shown = ("Direct Mode is stereo, so the encoder sends 2.0; turn Direct "
                             "Mode off to send 5.1.")
                elif not C.feature("encoder_51", True):
                    shown = ("The ZxR's What U Hear is stereo, so the encoder sends 2.0. "
                             "For 5.1, use ae9-optical-passthrough with an AC-3/DTS file.")
                else:
                    shown = ("What U Hear is stereo in this card profile, so the encoder sends 2.0."
                             if to_51 else
                             "What U Hear is stereo here, so the encoder sends 2.0; 5.1 needs "
                             "driver 0.12.1 and the card's 5.1 stream with the inputs on.")
                self.why.setStyleSheet("")
            else:
                self.why.setStyleSheet(f"color:{T.DANGER};")
            self.why.setText(shown)
        self.surround_row.setVisible(bool(mode != "off" and ch == 2 and to_51))
        self._refresh_ddl()


class MixerPage(Page):
    title = "Mixer"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.header("Mixer")
        g = QGridLayout()
        g.setHorizontalSpacing(22)
        g.setVerticalSpacing(14)
        r = 0
        g.addWidget(label("Playback", "sectionTitle"), r, 0)
        r += 1
        self.out_name = label("Speakers")
        g.addWidget(self.out_name, r, 0)
        self.master = VolumeRow()
        self.master.valueChanged.connect(Throttle(
            lambda v: self.card.set(C.MASTER, C.master_pct_to_raw(v, self.card.master_max())), 30))
        self.master.muteToggled.connect(lambda m: self.card.set(C.MASTER_SW, not m))
        self.master.btn.setVisible(False)   # refresh() shows it with the card's switch
        g.addWidget(self.master, r, 1)
        r += 1
        # The Windows Mixer's other output: the separate optical/S-PDIF PCM.
        g.addWidget(label("Digital Audio (S/PDIF)"), r, 0)
        self.digital_out = VolumeRow()
        self.digital_out.valueChanged.connect(Throttle(
            lambda v: self._endpoint_volume("optical_out", v), 60))
        self.digital_out.muteToggled.connect(
            lambda m: self._endpoint_mute("optical_out", m))
        g.addWidget(self.digital_out, r, 1)
        r += 1
        # one slider per PipeWire channel, like the desktop's own mixer; rows are
        # built once the sink's channel map is known
        g.addWidget(label("Channels"), r, 0, Qt.AlignTop)
        chan_box = QVBoxLayout()
        chan_box.setSpacing(8)
        self.chan_rows = QGridLayout()
        self.chan_rows.setHorizontalSpacing(12)
        self.chan_rows.setVerticalSpacing(8)
        self.chan_rows.setColumnStretch(1, 1)
        chan_box.addLayout(self.chan_rows)
        self.no_chan = label(C.for_card("No AE-9 output in PipeWire."), "muted")
        chan_box.addWidget(self.no_chan)
        tools = QHBoxLayout()
        self.link = QPushButton(" Link channels")
        self.link.setIcon(icons.icon("link"))
        self.link.setCheckable(True)
        self.link.setToolTip("Move all channels together")
        tools.addWidget(self.link)
        even = QPushButton("Equalise")
        even.setToolTip("Set every channel to the loudest one")
        even.clicked.connect(self._equalise)
        tools.addWidget(even)
        tools.addStretch()
        chan_box.addLayout(tools)
        g.addLayout(chan_box, r, 1)
        self.chan_map = None
        self.chan_sliders = []
        self.chan_vals = []
        self._pw_edit = 0.0
        self._chan_set = Throttle(self._apply_channels, 60)
        r += 1
        g.addWidget(label("", "muted"), r, 0)
        r += 1
        g.addWidget(label("Recording", "sectionTitle"), r, 0)
        r += 1
        g.addWidget(label("Microphone"), r, 0)
        self.mic = VolumeRow("mic", "mic-off")
        self.mic.valueChanged.connect(Throttle(lambda v: self.card.set(C.MIC, round(v * 99)), 40))
        self.mic.muteToggled.connect(self._mic_mute)
        g.addWidget(self.mic, r, 1)
        r += 1
        g.addWidget(label("Mic Gain"), r, 0)
        steps, labels = mic_gain_steps(self.card)
        self.xlr = Segmented(steps, labels=labels)
        self.xlr.selected.connect(lambda v: self.card.set(C.MIC_GAIN, int(v)))
        xr = QHBoxLayout()
        xr.addWidget(self.xlr)
        xr.addStretch()
        g.addLayout(xr, r, 1)
        r += 1
        # The Windows Mixer's recording rows besides the microphone.
        g.addWidget(label("Digital Audio (S/PDIF)"), r, 0)
        self.digital_in = VolumeRow("mic", "mic-off")
        self.digital_in.valueChanged.connect(Throttle(
            lambda v: self._endpoint_volume("optical_in", v), 60))
        self.digital_in.muteToggled.connect(
            lambda m: self._endpoint_mute("optical_in", m))
        g.addWidget(self.digital_in, r, 1)
        r += 1
        g.addWidget(label("What U Hear"), r, 0)
        self.what_u_hear = VolumeRow("mic", "mic-off")
        self.what_u_hear.valueChanged.connect(Throttle(
            lambda v: self._endpoint_volume("what_u_hear", v), 60))
        self.what_u_hear.muteToggled.connect(
            lambda m: self._endpoint_mute("what_u_hear", m))
        g.addWidget(self.what_u_hear, r, 1)
        g.setColumnStretch(1, 1)
        g.setColumnMinimumWidth(0, 130)
        box = QWidget()
        box.setMaximumWidth(760)
        box.setLayout(g)
        self.lay.addWidget(box)
        self.lay.addWidget(label(
            "Speakers and headphones each keep their own volume on the card. "
            "Channel levels are applied by PipeWire, the same ones the desktop's volume "
            "control shows.", "hint", wrap=True))
        self.lay.addStretch()
        ctx.pw.updated.connect(self._on_pw)

    def _build_channels(self, chmap):
        while self.chan_rows.count():
            w = self.chan_rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.chan_sliders, self.chan_vals = [], []
        for i, pos in enumerate(chmap):
            self.chan_rows.addWidget(label(f"{pipewire.channel_name(pos)}:"), i, 0)
            sl = QSlider(Qt.Horizontal)
            sl.setRange(0, 100)
            sl.setCursor(Qt.PointingHandCursor)
            sl.valueChanged.connect(lambda v, i=i: self._channel_moved(i, v))
            self.chan_rows.addWidget(sl, i, 1)
            val = label("", "muted")
            val.setMinimumWidth(48)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.chan_rows.addWidget(val, i, 2)
            self.chan_sliders.append(sl)
            self.chan_vals.append(val)
        self.chan_map = list(chmap)
        self.no_chan.setVisible(not chmap)

    def _channel_moved(self, i, v):
        if self.link.isChecked():
            for j, sl in enumerate(self.chan_sliders):
                if j != i:
                    sl.blockSignals(True)
                    sl.setValue(v)
                    sl.blockSignals(False)
        for sl, val in zip(self.chan_sliders, self.chan_vals):
            val.setText(f"{sl.value()}%")
        self._pw_edit = time.monotonic()
        self._chan_set()

    def _apply_channels(self):
        n = self.ctx.pw.nodes
        if n.sink and self.chan_sliders:
            # desktop % is cubic: linear volume = (pct / 100) ** 3
            pipewire.set_channel_volumes(n, [(sl.value() / 100) ** 3 for sl in self.chan_sliders])

    def _equalise(self):
        if self.chan_sliders:
            top = max(sl.value() for sl in self.chan_sliders)
            for sl in self.chan_sliders:
                sl.blockSignals(True)
                sl.setValue(top)
                sl.blockSignals(False)
            self._channel_moved(0, top)

    def _refresh_channels(self):
        n = self.ctx.pw.nodes
        chmap = n.sink_channel_map()
        if chmap != self.chan_map:
            self._build_channels(chmap)
        # PipeWire state is polled; skip a few seconds after an edit so a stale
        # dump doesn't snap the sliders back
        if time.monotonic() - self._pw_edit < 3.5:
            return
        cv = n.sink_channel_volumes() or []
        for sl, val, v in zip(self.chan_sliders, self.chan_vals, cv):
            pct = int(round(max(0.0, v) ** (1 / 3) * 100))
            if not sl.isSliderDown():
                sl.blockSignals(True)
                sl.setValue(min(100, pct))
                sl.blockSignals(False)
            val.setText(f"{pct}%")

    def _mic_mute(self, muted):
        n = self.ctx.pw.nodes
        if n.source:
            pipewire.set_mute(n.source["id"], muted)

    def _endpoint_node(self, key):
        """The PipeWire node of one of the Windows Mixer's other rows."""
        return getattr(self.ctx.pw.nodes, key, None)

    def _endpoint_volume(self, key, value):
        node = self._endpoint_node(key)
        if node:
            self._pw_edit = time.monotonic()
            # the desktop slider is cubic; VolumeRow gives 0..1
            pipewire.set_volume(node["id"], max(0.0, min(1.0, value)) ** 3)

    def _endpoint_mute(self, key, muted):
        node = self._endpoint_node(key)
        if node:
            pipewire.set_mute(node["id"], muted)

    def _refresh_endpoints(self):
        if time.monotonic() - self._pw_edit < 3.5:
            return
        for key, row in (("optical_out", self.digital_out),
                         ("optical_in", self.digital_in),
                         ("what_u_hear", self.what_u_hear)):
            node = self._endpoint_node(key)
            row.setEnabled(bool(node))
            if not node:
                row.set_state(0, False, "not found")
                continue
            vol, muted = pipewire.get_volume(node["id"])
            pct = max(0.0, vol) ** (1 / 3) if vol is not None else 0.0
            row.set_state(pct, muted, f"{int(round(pct * 100))}%")

    def refresh(self):
        n = self.ctx.pw.nodes
        self._refresh_channels()
        self._refresh_endpoints()
        if not self.card.present:
            return
        state = C.shown_output(self.card)
        self.out_name.setText("Headphones" if state == "headphones" else "Speakers")
        shown = bool(C.feature("master_switch", True)) and self.card.has(C.MASTER_SW)
        self.master.btn.setVisible(shown)
        raw = self.card.get(C.MASTER, 0)
        muted = shown and not self.card.get(C.MASTER_SW, True)
        top = self.card.master_max()
        self.master.set_state(C.master_raw_to_pct(raw, top), muted,
                              f"{C.master_raw_to_db(raw, top):.1f} dB" if raw else "−∞ dB")
        mraw = self.card.get(C.MIC, 0)
        mm = pipewire.get_volume(n.source["id"])[1] if n.source else False
        self.mic.set_state(mraw / 99, mm, "muted" if mraw == 0 else f"{C.mic_raw_to_db(mraw):+d} dB")
        self.xlr.set_options(*mic_gain_steps(self.card))
        self.xlr.set_value(str(self.card.get(C.MIC_GAIN, 1)))


# =====================================================================================
# Terminals to open alsamixer in, first one installed wins: KDE, GNOME
# (Ptyxis on Fedora 41+, Console, the older GNOME Terminal), Debian's
# alternative, then the usual others.
TERMINALS = (["konsole", "-e"], ["ptyxis", "--"], ["kgx", "--"], ["gnome-terminal", "--"],
             ["x-terminal-emulator", "-e"], ["xfce4-terminal", "-x"], ["alacritty", "-e"],
             ["kitty"], ["foot"], ["xterm", "-e"])


def alsamixer_command(card_index):
    import shutil
    for term in TERMINALS:
        if shutil.which(term[0]):
            return term + ["alsamixer", "-c", str(card_index)]
    return None


class SettingsPage(Page):
    title = "Settings"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.header("Settings")
        app, device = self.add_tabs(["Application", "Device"])
        self.lay = app
        self.lay.addWidget(label("Appearance", "sectionTitle"))
        pal = QHBoxLayout()
        pal.setSpacing(12)
        self.palettes = {}
        for key in T.PALETTES:
            pc = PaletteCard(key)
            pc.set_selected(key == T.CURRENT)
            pc.clicked.connect(self._pick_palette)
            self.palettes[key] = pc
            pal.addWidget(pc)
        pal.addStretch()
        self.lay.addLayout(pal)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(QLabel("UI scale"))
        self.scale = QSlider(Qt.Horizontal)
        self.scale.setRange(*T.SCALES)
        self.scale.setSingleStep(5)
        self.scale.setPageStep(10)
        self.scale.setFixedWidth(240)
        self.scale.setValue(T.SCALE)
        self.scale.valueChanged.connect(self._scale_moved)
        row.addWidget(self.scale)
        self.scale_lbl = label("", "bigValue")
        self.scale_lbl.setMinimumWidth(50)
        row.addWidget(self.scale_lbl)
        self.scale_apply = QPushButton("Apply")
        self.scale_apply.setToolTip("Saves the scale and reopens the window at the new size")
        self.scale_apply.clicked.connect(self._apply_scale)
        row.addWidget(self.scale_apply)
        reset = QPushButton("100%")
        reset.setToolTip("Back to the normal size")
        reset.clicked.connect(lambda: self.scale.setValue(100))
        row.addWidget(reset)
        row.addStretch()
        self.lay.addLayout(row)
        self.lay.addWidget(label("Shrinks or enlarges everything, so the app fits a smaller window. "
                                 "The window reopens to apply it (about a second). On a Wayland "
                                 "desktop, sizes other than 100% run through XWayland, where Qt "
                                 "puts dropdown lists in the right place.", "hint", wrap=True))
        self._scale_moved(T.SCALE)

        self.frameless = QCheckBox("Use the app's own title bar (drag the AE-9 header to move the window)")
        self.frameless.setToolTip("Off: the desktop's usual window frame and title bar")
        self.frameless.setChecked(bool(ctx.settings["frameless"]))
        self.frameless.toggled.connect(self._frameless)
        self.lay.addWidget(self.frameless)

        # Glass: see-through backgrounds on whichever palette is active
        grow = QHBoxLayout()
        grow.setSpacing(12)
        self.glass = QCheckBox("Glass")
        self.glass.setToolTip("See-through backgrounds on any palette (the window reopens)")
        self.glass.setChecked(T.GLASS)
        self.glass.toggled.connect(self._glass)
        grow.addWidget(self.glass)
        grow.addSpacing(18)
        grow.addWidget(QLabel("Opacity"))
        self.glass_opacity = QSlider(Qt.Horizontal)
        self.glass_opacity.setRange(*T.GLASS_RANGE)
        self.glass_opacity.setSingleStep(5)
        self.glass_opacity.setPageStep(10)
        self.glass_opacity.setFixedWidth(200)
        self.glass_opacity.setValue(round(T.GLASS_OPACITY * 100))
        self.glass_opacity.setEnabled(T.GLASS)
        self.glass_opacity.valueChanged.connect(self._glass_moved)
        self.glass_opacity.sliderReleased.connect(self._glass_save)
        grow.addWidget(self.glass_opacity)
        self.glass_lbl = label("", "bigValue")
        self.glass_lbl.setMinimumWidth(50)
        grow.addWidget(self.glass_lbl)
        grow.addStretch()
        self.lay.addLayout(grow)
        self.lay.addWidget(label(
            "Makes the window's backgrounds see-through, whatever the palette; text and "
            "controls stay solid. On KDE, what's behind is frosted (the app runs through "
            "XWayland for that). Switching Glass on or off reopens the window.", "hint", wrap=True))
        self._glass_label(self.glass_opacity.value())

        self.lay.addWidget(label("Notices", "sectionTitle"))
        self.hp_notice = QCheckBox("Say when headphones are plugged in while the card plays on Speakers")
        self.hp_notice.setToolTip("The notice at the top of Playback > Output, with a Use Headphones "
                                  "button. Off: it never shows; the plug indicator under "
                                  "Headphones still does.")
        self.hp_notice.setChecked(bool(ctx.settings["hp_plug_notice"]))
        self.hp_notice.toggled.connect(lambda on: ctx.settings.__setitem__("hp_plug_notice", on))
        self.lay.addWidget(self.hp_notice)

        self.lay.addWidget(label("Start-up", "sectionTitle"))
        self.autostart = QCheckBox("Start Sound Blaster Command when you log in")
        self.autostart.setToolTip("Adds the app to your desktop's autostart "
                                  "(~/.config/autostart/sbae9-sbc.desktop)")
        self.autostart.setChecked(config.autostart_enabled())
        self.autostart.toggled.connect(config.set_autostart)
        self.lay.addWidget(self.autostart)
        self.restore = QCheckBox("Re-apply the active SBX profile when the app starts")
        self.restore.setToolTip("Usually not needed: the driver and alsa-state keep the card's "
                                "settings across reboots.")
        self.restore.setChecked(bool(ctx.settings["restore_on_start"]))
        self.restore.toggled.connect(lambda on: ctx.settings.__setitem__("restore_on_start", on))
        self.lay.addWidget(self.restore)
        self.restore_rate = QCheckBox("Reload the last sample rate when the app starts")
        self.restore_rate.setToolTip("Off: the app opens showing whatever rate PipeWire is running "
                                     "and changes nothing until you pick one.")
        self.restore_rate.setChecked(bool(ctx.settings["restore_rate_on_start"]))
        self.restore_rate.toggled.connect(lambda on: ctx.settings.__setitem__("restore_rate_on_start", on))
        self.lay.addWidget(self.restore_rate)
        self.lay.addStretch()

        # --- Device tab ---
        self.lay = device
        self.lay.addWidget(label("Device", "sectionTitle"))
        self.info = label("", "muted", wrap=True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lay.addWidget(self.info)

        self.rates_banner = Banner("Sample rates other than 48 kHz are off in the driver "
                                   "(pcm_rates=0). Turn them on until the next reboot?",
                                   "Enable (asks for password)")
        self.rates_banner.button.clicked.connect(self._enable_rates)
        self.lay.addWidget(self.rates_banner)

        # how the Recording page's phantom power button turns on (drivers that can switch it)
        self.phantom_box = QWidget()
        pl = QVBoxLayout(self.phantom_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(label("Phantom power", "sectionTitle"))
        row = QHBoxLayout()
        self.phantom_mode = QComboBox()
        for text, key in (("Ask first (warning)", "popup"),
                          ("Two clicks turn on, one turns off", "two_click")):
            self.phantom_mode.addItem(text, key)
        self.phantom_mode.setCurrentIndex(max(0, self.phantom_mode.findData(ctx.settings["phantom_confirm"])))
        self.phantom_mode.activated.connect(
            lambda i: ctx.settings.__setitem__("phantom_confirm", self.phantom_mode.itemData(i)))
        row.addWidget(self.phantom_mode)
        row.addStretch()
        pl.addLayout(row)
        pl.addWidget(label("How Recording → Phantom Power 48V turns on. Turning it off is always "
                           "one click. The app never turns it on by itself.", "hint", wrap=True))
        self.phantom_box.setVisible(False)
        self.lay.addWidget(self.phantom_box)

        # native DSD64 (driver 0.12.14+'s pcm_dsd option)
        self.dsd_box = QWidget()
        dl = QVBoxLayout(self.dsd_box)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(label("Native DSD", "sectionTitle"))
        self.dsd = QCheckBox("Native DSD64")
        self.dsd.setToolTip(DSD_TIP)
        self.dsd.toggled.connect(self._dsd_toggled)
        dl.addWidget(self.dsd)
        dl.addWidget(label("For players that open the card directly (MPD with dop \"no\"); "
                           "PipeWire plays DSD files as PCM. On by default from driver 0.12.15 (off on "
                           "0.12.14). Asks for your password, and stays set after a reboot.",
                           "hint", wrap=True))
        self.dsd_box.setVisible(False)
        self.lay.addWidget(self.dsd_box)

        self.lay.addWidget(label("Reset to defaults", "sectionTitle"))
        self.lay.addWidget(label("Puts SBX and the EQ back to the driver's defaults. Your saved "
                                 "profiles and EQ presets stay.", "hint", wrap=True))
        row = QHBoxLayout()
        reset = QPushButton("Reset SBX and EQ to defaults")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        mixer = QPushButton("Open alsamixer")
        mixer.clicked.connect(self._alsamixer)
        row.addWidget(mixer)
        row.addStretch()
        self.lay.addLayout(row)

        self.lay.addWidget(label("All hardware controls", "sectionTitle"))
        self.lay.addWidget(label("Every ALSA control the driver exposes, including ones that are greyed out "
                                 "(inactive) in the current mode. Changes apply right away.", "hint", wrap=True))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Control", "Value", "State"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(420)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setColumnWidth(1, 200)
        self.lay.addWidget(self.table, 1)
        self._editors = {}

    def _scale_moved(self, v):
        snapped = T.clamp_scale(v)
        if snapped != v:
            self.scale.setValue(snapped)
            return
        self.scale_lbl.setText(f"{v}%")
        self.scale_apply.setEnabled(v != T.SCALE)

    def _glass(self, on):
        self.ctx.settings["glass"] = on
        self.ctx.restart_requested.emit()

    def _glass_moved(self, v):
        snapped = T.clamp_glass(v)
        if snapped != v:
            self.glass_opacity.setValue(snapped)
            return
        self._glass_label(v)
        if not self.glass_opacity.isSliderDown():   # keyboard / wheel: apply now
            self._glass_save()

    def _glass_label(self, v):
        self.glass_lbl.setText(f"{v}%")

    def _glass_save(self):
        v = self.glass_opacity.value()
        T.GLASS_OPACITY = v / 100
        self.ctx.settings["glass_opacity"] = v
        self.ctx.restyle_requested.emit()

    def _frameless(self, on):
        self.ctx.settings["frameless"] = on
        win = self.window()
        if hasattr(win, "set_frameless"):
            win.set_frameless(on)

    def _apply_scale(self):
        self.ctx.settings["ui_scale"] = self.scale.value()
        self.ctx.restart_requested.emit()

    def _pick_palette(self, key):
        if key != T.CURRENT:
            self.ctx.palette_requested.emit(key)

    def _dsd_toggled(self, on):
        C.set_native_dsd(on)
        self.refresh()          # shows what the driver has now (unchanged if cancelled)

    def _enable_rates(self):
        path = f"{C.MODULE_PARAMS}/pcm_rates"
        try:
            on = "2" if C.plays_cd_rates() else "1"
            subprocess.run(["pkexec", "sh", "-c", f"echo {on} > {path}"], timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.refresh()

    def _alsamixer(self):
        cmd = alsamixer_command(self.card.card_index)
        if cmd:
            try:
                subprocess.Popen(cmd)
                return
            except OSError:
                pass
        QMessageBox.information(self, "Open alsamixer",
                                "No terminal app found. Run this in a terminal:\n\n"
                                f"alsamixer -c {self.card.card_index}")

    def _reset(self):
        if QMessageBox.question(self, "Reset", "Reset all SBX effects, the EQ, the "
                                "microphone chain and the speaker setup to the "
                                "factory defaults? Your saved profiles and EQ presets "
                                "stay.") != QMessageBox.Yes:
            return
        self.card.set(C.SCOUT, False)
        self.card.apply(profiles.FACTORY)
        self.card.set(C.EQ_ON, False)
        if self.card.has(C.SPEAKER_CFG):
            self.card.set(C.SPEAKER_CFG, "5.1")
        self.ctx.settings["active_profile"] = "Default"
        self.ctx.profile_changed.emit()

    def _editor(self, c):
        if c.type == 1:
            w = QCheckBox()
            w.toggled.connect(lambda on, n=c.name: self.card.set(n, on))
        elif c.type == 3:
            w = QComboBox()
            w.addItems(c.items)
            w.activated.connect(lambda i, n=c.name: self.card.set(n, i))
        else:
            w = QSpinBox()
            w.setRange(c.min, c.max)
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda v, n=c.name: self.card.set(n, v))
        if c.name == C.HU_PHANTOM:
            w.setEnabled(False)          # 48 V: only through the Recording page's button
            w.setToolTip("Switch it on the Recording page" if c.writable else
                         "Switched by the head unit's button")
        elif not c.writable:
            w.setEnabled(False)          # the driver reports it; it can't be set
        return w

    def refresh(self):
        mod = C.module_version() or "not loaded"
        rates = C.module_param("pcm_rates")
        bits = C.module_param("pcm_bits")
        n = self.ctx.pw.nodes
        lines = [
            f"<b>{self.card.longname or C.for_card('Sound Blaster AE-9 not found')}</b>",
            f"ALSA card {self.card.card_index} · driver snd-hda-codec-creative {mod}",
            ("Playback rates: " + "/".join(f"{r / 1000:g}" for r in pipewire.offered_rates()) + " kHz"
             f" · sample bits: {C.fixed_bits()[:-4]}" if not C.is_ae9() else
             "Playback rates: " + ("/".join(f"{r / 1000:g}" for r in pipewire.card_rates(
                 rates, C.plays_176k4())) + " kHz" if rates in ("0", "1", "2") else "?") +
             f" · sample bits: {bits or '?'}"),
            f"PipeWire sink: {n.sink['name'] if n.sink else '—'}",
            f"PipeWire source: {n.source['name'] if n.source else '—'}",
            f"Sound Blaster Command for Linux {__version__}",
        ]
        # pcm_rates / pcm_bits / surround are the AE-9's module options: the
        # other cards have their own rates and bit depth (the ZxR always uses
        # 24 msbits in 32-bit words), so listing them would contradict the line
        # above.
        if C.is_ae9():
            lines.insert(3, "Driver options: " + (" · ".join(
                f"{p}={C.module_param(p)}" for p in DEVICE_PARAMS if C.module_param(p) is not None)
                or "none"))
        if C.feature("speaker_setup", True):
            lines.insert(3, "5.1 rates: " + "/".join(
                f"{r / 1000:g}" for r in pipewire.playable_now(True, True)) + " kHz"
                " · DSP mode: " + "/".join(
                    f"{r / 1000:g}" for r in pipewire.playable_now(False, False)) + " kHz")
        self.info.setText("<br>".join(lines))
        self.rates_banner.setVisible(C.is_ae9() and rates == "0")
        self.phantom_box.setVisible(self.card.has(C.HU_PHANTOM) and self.card.writable(C.HU_PHANTOM))
        self.dsd_box.setVisible(C.has_native_dsd())
        self.dsd.blockSignals(True)
        self.dsd.setChecked(C.native_dsd_on())
        self.dsd.blockSignals(False)
        ctrls = self.card.all_controls()
        if self.table.rowCount() != len(ctrls):
            self.table.setRowCount(len(ctrls))
            self._editors = {}
            for i, c in enumerate(ctrls):
                self.table.setItem(i, 0, QTableWidgetItem(c.name))
                ed = self._editor(c)
                self._editors[c.name] = ed
                self.table.setCellWidget(i, 1, ed)
                self.table.setItem(i, 2, QTableWidgetItem())
        for i, c in enumerate(ctrls):
            ed = self._editors.get(c.name)
            v = self.card.get(c.name)
            if ed is None or v is None:
                continue
            ed.blockSignals(True)
            if isinstance(ed, QCheckBox):
                ed.setChecked(bool(v))
            elif isinstance(ed, QComboBox):
                ed.setCurrentIndex(v)
            else:
                ed.setValue(v)
            ed.blockSignals(False)
            st = self.table.item(i, 2)
            st.setText("inactive" if c.inactive else "active")
            st.setForeground(QColor(T.DIM if c.inactive else T.TEXT))
