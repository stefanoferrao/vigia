"""Qt shell smoke tests. Skipped when PySide6 is not installed."""

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REQUIRE_QT = os.environ.get("VIGIA_REQUIRE_QT") == "1"

try:
    from PySide6.QtWidgets import QApplication
    import vigia_qt
    HAVE_QT = True
except Exception as error:  # pragma: no cover - environment without PySide6
    if REQUIRE_QT:
        raise
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 indisponível")
class RhythmTests(unittest.TestCase):
    def test_gaps_grow_with_the_level(self):
        for size, css in vigia_qt.SIZES.items():
            with self.subTest(size=size):
                self.assertGreater(css["gap_block"], css["gap"])
                self.assertGreater(css["gap_group"], css["gap_block"])


@unittest.skipUnless(HAVE_QT, "PySide6 indisponível")
class AcceleratorTests(unittest.TestCase):
    def test_pretty_accelerator(self):
        self.assertEqual(vigia_qt.pretty_accelerator("<Control><Alt>u"), "Ctrl+Alt+U")
        self.assertEqual(vigia_qt.pretty_accelerator("Control+Alt+u"), "Ctrl+Alt+U")
        self.assertEqual(vigia_qt.pretty_accelerator("<Super><Shift>a"), "Super+Shift+A")
        self.assertEqual(vigia_qt.pretty_accelerator(""), "—")

    def test_angle_and_plus_syntax(self):
        self.assertEqual(vigia_qt.parse_accelerator("<Control><Alt>u"), ({"control", "alt"}, "u"))
        self.assertEqual(vigia_qt.parse_accelerator("Control+Alt+u"), ({"control", "alt"}, "u"))
        self.assertEqual(vigia_qt.parse_accelerator("<Super><Shift>a"), ({"super", "shift"}, "a"))


@unittest.skipUnless(HAVE_QT, "PySide6 indisponível")
class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_provider_icon_renders(self):
        pixmap = vigia_qt.provider_pixmap("anthropic", "#d97757", 12, 1.0)
        self.assertIsNotNone(pixmap)
        self.assertFalse(pixmap.isNull())
        self.assertGreater(pixmap.width(), 0)

    def test_gear_renders(self):
        pixmap = vigia_qt.gear_pixmap(12, 1.0)
        self.assertIsNotNone(pixmap)
        self.assertFalse(pixmap.isNull())


@unittest.skipUnless(HAVE_QT, "PySide6 indisponível")
class RingReadingTests(unittest.TestCase):
    class FakeConfig:
        def __init__(self, **overrides):
            self.values = {"icon_style": "brand", "ring_percentages": True}
            self.values.update(overrides)

        def t(self, key, **kwargs):
            return vigia_qt.core.translate("pt", key, **kwargs)

        def get(self, key, default=None):
            return self.values.get(key, default)

    class FakePill:
        def __init__(self, **overrides):
            self.app = SimpleNamespace(config=RingReadingTests.FakeConfig(**overrides))
            self.css = vigia_qt.SIZES["medium"]
            self.shown_memory = {}
            self.crit_memory = {}
            self.tint_memory = {}
            self.pulse_value = 0.0

        def reading_colors(self, percent):
            return ("#e6e6ec", "#8b93ff", False)

        def pulse_running(self):
            return False

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def metrics(self):
        return [
            {"window": "5h", "label": "Codex 5h", "percent": 2, "value": "2%"},
            {"window": "weekly", "label": "Codex weekly", "percent": 83, "value": "83%"},
        ]

    def test_all_ring_styles_render_and_layer_5h_over_weekly(self):
        from PySide6.QtGui import QPixmap
        for style in ("double", "split", "twin", "ring_5h", "ring_weekly"):
            with self.subTest(style=style):
                widget = vigia_qt.RingReading(
                    self.FakePill(), "provider:openai", style, self.metrics(),
                    brand="openai", name="Codex")
                self.assertGreater(widget.width(), widget.ring_d)
                self.assertEqual([item["window"] for item in widget.items],
                                 ["5h", "weekly"])
                self.assertIsNotNone(widget.icon_pixmap)
                self.assertLessEqual(widget.icon_px, widget.ring_d - 2 * widget.stroke())
                # Same parity as the ring diameter => integer, pixel-exact centre.
                self.assertEqual(widget.icon_px % 2, int(round(widget.ring_d)) % 2)
                left = round(widget.ring_d / 2 - widget.icon_px / 2)
                self.assertEqual(left + widget.icon_px / 2, widget.ring_d / 2)
                pixmap = QPixmap(widget.size())
                pixmap.fill(vigia_qt.Qt.transparent)
                widget.render(pixmap)
                self.assertFalse(pixmap.isNull())
                self.assertEqual(widget.items[0]["short"], "5h")
                self.assertEqual(widget.items[1]["short"], "7d")

    def test_hiding_percentages_leaves_only_the_rings(self):
        from PySide6.QtGui import QPixmap
        for style in ("double", "split", "twin", "ring_5h", "ring_weekly"):
            with self.subTest(style=style):
                widget = vigia_qt.RingReading(
                    self.FakePill(ring_percentages=False), "provider:openai", style,
                    self.metrics(), brand="openai", name="Codex")
                self.assertFalse(widget.show_text)
                self.assertEqual(widget.text_w, 0)
                self.assertEqual(widget.width(), int(round(widget.rings_w)))
                pixmap = QPixmap(widget.size())
                pixmap.fill(vigia_qt.Qt.transparent)
                widget.render(pixmap)
                self.assertFalse(pixmap.isNull())


@unittest.skipUnless(HAVE_QT, "PySide6 indisponível")
class ProviderToggleTests(unittest.TestCase):
    class FakeAction:
        def __init__(self, checked):
            self.checked = checked
            self.blocked = False
            self.emitted = 0

        def isChecked(self):
            return self.checked

        def setChecked(self, checked):
            if self.checked == checked:
                return
            self.checked = checked
            if not self.blocked:
                self.emitted += 1

        def blockSignals(self, flag):
            old = self.blocked
            self.blocked = bool(flag)
            return old

    class FakeConfig:
        def __init__(self):
            self.values = {"hide_providers": ""}

        def get(self, key):
            return self.values[key]

        def set(self, key, value):
            self.values[key] = value

    def test_toggle_provider_hides_and_restores_every_checkbox(self):
        first, second, other = self.FakeAction(True), self.FakeAction(True), self.FakeAction(True)
        applied = []
        holder = SimpleNamespace(
            config=self.FakeConfig(),
            provider_actions=[("antigravity", first), ("antigravity", second),
                              ("openai", other)],
        )
        for name in ("hidden_items", "set_hidden", "sync_provider_actions", "toggle_provider"):
            setattr(holder, name, getattr(vigia_qt.VigIA, name).__get__(holder))
        holder.apply_rows = lambda: applied.append(True)

        holder.toggle_provider("antigravity", False)
        self.assertEqual(holder.config.get("hide_providers"), "antigravity")
        self.assertEqual([first.checked, second.checked, other.checked], [False, False, True])
        self.assertEqual([first.emitted, second.emitted], [0, 0])
        self.assertEqual(len(applied), 1)

        holder.toggle_provider("antigravity", True)
        self.assertEqual(holder.config.get("hide_providers"), "")
        self.assertEqual([first.checked, second.checked, other.checked], [True, True, True])
        self.assertEqual(len(applied), 2)


@unittest.skipUnless(HAVE_QT, "PySide6 indisponível")
class StickyMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        root = vigia_qt.StickyMenu()
        root.setTitle("VigIA")
        sub = vigia_qt.StickyMenu(parent=root)
        sub.setTitle("Tamanho")
        root.addMenu(sub)
        return root, sub

    def test_submenu_stays_open_after_a_choice(self):
        root, sub = self.build()
        hits = []
        action = sub.addAction("Grande")
        action.triggered.connect(lambda: hits.append(True))
        root.show()
        sub.show()
        try:
            self.assertTrue(sub._activate(action))
            self.assertEqual(hits, [True])
            self.assertTrue(sub.isVisible(), "submenu fechou sozinho")
            self.assertTrue(root.isVisible(), "menu raiz fechou junto")
        finally:
            sub.hide()
            root.hide()

    def test_closes_menu_action_hides_the_whole_chain(self):
        root, sub = self.build()
        action = sub.addAction("Sair")
        action.setProperty("closes_menu", True)
        root.show()
        sub.show()
        try:
            self.assertTrue(sub._activate(action))
            self.assertFalse(sub.isVisible())
            self.assertFalse(root.isVisible())
        finally:
            sub.hide()
            root.hide()


if __name__ == "__main__":
    unittest.main()
