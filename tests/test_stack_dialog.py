"""Native export settings retain the selected range and expose only relevant options."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from layer_preview import LayerPreview
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk
    from stack_dialog import MODES, StackDialog
except (ImportError, ValueError):
    Gtk = None


@unittest.skipUnless(Gtk and Gdk.Display.get_default(), "GTK 4 display required")
class StackDialogTests(unittest.TestCase):
    def setUp(self):
        self.window = Gtk.Window()
        self.addCleanup(self.window.destroy)
        self.preview = LayerPreview(Path("codec"), Path("part.ctb"), "job", lambda _: None)
        self.preview.layers = [{}] * 5
        self.dialog = StackDialog(self.window, self.preview, {})
        self.addCleanup(self.dialog.destroy)

    def test_range_and_format_controls(self):
        d = self.dialog
        self.assertEqual((d.start.get_value_as_int(), d.end.get_value_as_int()), (1, 5))
        for mode, options in (("zip", []), ("maximum", []), ("heatmap", []),
                              ("gif", ["max_size", "delay_ms"]), ("html", ["max_size"]),
                              ("stl", ["threshold", "xy_step"])):
            d.mode.set_selected(list(MODES).index(mode))
            self.assertEqual([k for k, (_, row) in d.options.items() if row.get_visible()], options)
            self.assertEqual(d.scale.get_visible(), mode == "heatmap")
        d.mode.set_selected(list(MODES).index("heatmap"))
        d.start.set_value(4)
        d.end.set_value(2)
        self.assertFalse(d.save.get_sensitive())
        d.start.set_value(2)
        d.end.set_value(4)
        self.assertTrue(d.save.get_sensitive())
        self.assertIn("до 3 (жёлтый)", d.explanation.get_text())

    def test_save_and_cancel(self):
        d = self.dialog
        d.mode.set_selected(list(MODES).index("gif"))
        d.options["delay_ms"][0].set_value(150)
        with patch("stack_dialog.save_file") as choose, patch.object(self.preview, "export_stack") as export:
            d.response(Gtk.ResponseType.APPLY)
            d.response(Gtk.ResponseType.APPLY)
            choose.assert_called_once()
            self.assertFalse(d.save.get_sensitive())
            choose.call_args.args[4]("layers.gif")
            export.assert_called_once_with(1, 5, "gif", "layers.gif", {"max_size": 1024, "delay_ms": 150})
            self.assertTrue(d.cancel.get_visible())
            d.cancel.emit("clicked")
            self.assertTrue(self.preview.export_cancelled.is_set())
            d.set_busy(False, "Экспорт диапазона отменён.")
            self.assertTrue(d.save.get_sensitive())
            self.assertFalse(d.cancel.get_visible())
