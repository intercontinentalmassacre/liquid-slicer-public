import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk
    from plate_bar import PlateBar
except (ImportError, ValueError):
    PlateBar = None


@unittest.skipUnless(PlateBar and Gdk.Display.get_default(), "GTK display required")
class PlateBarTests(unittest.TestCase):
    def test_switch_uses_current_plate_and_keeps_locked_tabs_available(self):
        view = Mock()
        bar = PlateBar(view)
        rows = [dict(name="Один", locked=False, parts=0), dict(name="Два", locked=True, parts=1)]
        state = dict(active=1, rows=rows, busy=False, copy=True, remove=False, slice=True)
        bar.sync(state, False)
        self.assertTrue(bar.buttons[1].get_active())
        self.assertTrue(bar.buttons[1].get_child().get_first_child().get_visible())
        self.assertFalse(bar.actions["plateRemove"].get_sensitive())
        bar.buttons[0].emit("clicked")
        script = view.evaluate_javascript.call_args.args[0]
        self.assertIn('["plateSelect", 0, 1]', script)
        bar.sync(dict(state, active=0, rows=rows[:1], busy=True), False)
        self.assertEqual(len(bar.buttons), 1)
        self.assertFalse(bar.get_sensitive())
        bar.sync(state, True)
        self.assertFalse(bar.get_visible())
