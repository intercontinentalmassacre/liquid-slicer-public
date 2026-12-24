"""Exercise the GTK mask and its mapping between the screen and codec pixels."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, GLib, Gtk
    from mask_view import MaskFrame, MaskView
except (ImportError, ValueError):
    Gtk = None


@unittest.skipUnless(Gtk and Gdk.Display.get_default(), "GTK 4 display required")
class NativeMaskTest(unittest.TestCase):
    def setUp(self):
        buttons = {key: Gtk.ToggleButton() for key in MaskView.actions}
        self.mask = MaskView(buttons, Mock())
        self.mask.allocate(600, 400, -1, None)
        def png(levels):
            return Gdk.MemoryTexture.new(3, 2, Gdk.MemoryFormat.G8, GLib.Bytes.new(bytes(levels)), 3).save_to_png_bytes().get_data()
        self.original = png([0, 42, 127, 1, 254, 255])
        binary = png([0, 0, 0, 0, 255, 255])
        self.frame = MaskFrame.decode(binary, self.original)
        self.mask.present_frame(("job", 2, 1), self.frame, [1, 0, 3, 2], [.1, .2], False)

    def test_source_pixels_and_zoom_anchor(self):
        mask = self.mask
        s, left, top = mask.transform()
        anchor = left + 1.25*s, top + .5*s
        mask.action("pickMaskPixel")
        mask.motion(None, *anchor)
        self.assertIn("X 1 · Y 0 · 42/255", mask.reading())
        mask.magnify(1, anchor)
        self.assertEqual(mask.point(anchor), (1.25, .5))
        self.assertIn("42/255", mask.reading())
        mask.action("fitSection")
        self.assertEqual(mask.point((300, 200)), (2., 1.))
        self.assertEqual(self.frame.pixel(0, 1), 1)

    def test_measurement_and_overlays_belong_to_presented_frame(self):
        mask = self.mask
        mask.action("measureMask")
        mask.start, mask.end = (0., 0.), (2., 1.)
        self.assertIn("0,283 мм", mask.reading())
        mask.present_frame(("job", 2, 2), self.frame, mask.bounds, mask.pitch, True)
        self.assertEqual(mask.end, (2., 1.))
        self.assertTrue(mask.legend.get_visible())
        self.assertFalse(mask.matches("job", 1))
        self.assertFalse(mask.matches("old", 2))
        mask.regions = [[0, 0, 2, 1, "cup", True]]
        mask.present_frame(("job", 3, 3), self.frame, None, None, False)
        self.assertIsNone(mask.start)
        self.assertFalse(mask.regions)
        mask.action("measureMask")
        self.assertIn("пуст", mask.reading())
        mask.clear()
        self.assertIsNone(mask.frame)
