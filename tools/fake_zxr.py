# SPDX-License-Identifier: GPL-2.0-only
"""Open the app on a fake Sound Blaster ZxR, to look at its pages.

    python3 tools/fake_zxr.py [palette] [--direct]

Uses the test fakes from tests/support.py and the ZxR's control list
(tests/fixtures/zxr_controls.json). No real card, PipeWire or settings are
touched: clicks change only the fake card, and settings go to a temp folder.

The ZxR is a run-time model (sbcommand/zxr.py): the vendored sbae9kit/ is
unchanged. Its PipeWire nodes carry alsa.driver_name "SB-ZxR" and
alsa.id "ZxR", as the card does.
"""
import os
import sys

# a real window, not the tests' offscreen one
if not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "wayland" if os.environ.get("WAYLAND_DISPLAY") else "xcb"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import support as S  # noqa: E402
from sbcommand import card as C, theme  # noqa: E402
from sbcommand.window import Context, MainWindow  # noqa: E402


def zxrify(props):
    """A fake node's card props as the ZxR driver reports them."""
    if not props:
        return
    for key, value in list(props.items()):
        if isinstance(value, str):
            props[key] = value.replace("AE9", "ZxR").replace("AE-9", "ZxR")
    if "alsa.driver_name" in props:
        props["alsa.driver_name"] = "SB-ZxR"
    if "api.alsa.path" in props:
        props["api.alsa.path"] = props["api.alsa.path"].replace("AE9", "ZxR")


args = [a for a in sys.argv[1:] if not a.startswith("--")]
palette = args[0] if args else "command"
S.reset()
S.sound_cards(S.ZXR_CARD)
S.use_controls("zxr_controls.json")
S.PARAMS.update({"version": "0.14.0"})
for o in S.PW.objects:
    zxrify((o.get("info") or {}).get("props"))
# the ZxR's own optical output (PCM 4) and What U Hear (PCM 2)
S.PW.add_optical_out(first=False)
S.PW.add_what_u_hear(first=False)
for o in S.PW.objects:
    zxrify((o.get("info") or {}).get("props"))
theme.apply(palette)
S.app.setStyle("Fusion")
S.app.setStyleSheet(theme.stylesheet())

ctx = Context()
if "--direct" in sys.argv:
    S.FakeMixer.last.external("Output Select", 2)
    ctx.card.changed.emit("Output Select")
w = MainWindow(ctx)
w.setWindowTitle("Sound Blaster Command (fake ZxR)")
w.resize(1180, 760)
w.show()
sys.exit(S.app.exec())
