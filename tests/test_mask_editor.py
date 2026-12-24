"""Source-pixel brush, native-editor lifecycle, and print-copy dispatch."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from mask_edits import MaskEdits, island_runs

try:
    import liquid_slicer
    from mask_editor import MaskEditor
    from gi.repository import Gdk, GLib, Gtk
except (ImportError, ValueError):
    MaskEditor = None


class MaskGeometry(unittest.TestCase):
    def test_gray_threshold_diagonal_weak_overlap_and_first_layer(self):
        values = np.zeros((8, 9), dtype=np.uint8)
        previous = values.copy()
        values[1, 1] = values[2, 2] = values[3, 3] = 128
        previous[3, 3] = 128  # One support pixel preserves the whole diagonal.
        values[5, 2:5] = 200
        previous[5, 2:5] = 127  # Dim anti-aliasing is not support.
        values[5, 5] = 127      # Dim current pixels aren't assigned to an island.
        values[5, 6] = 128
        previous[4, 6] = 200    # Support requires the same previous-layer pixel.
        self.assertEqual(island_runs(values, None), ())
        runs = island_runs(values, previous)
        np.testing.assert_array_equal(runs, [(5, 2, 5), (5, 6, 7)])
        edits = MaskEdits(values)
        self.assertTrue(edits.erase(runs))
        self.assertEqual(edits.pixels[5].tolist(), [0,0,0,0,0,127,0,0,0])
        self.assertEqual(edits.pixels[1,1], 128)
        edits.undo()
        np.testing.assert_array_equal(edits.pixels, values)

    def test_paints_continuously_across_tiles_and_undo_restores_gray(self):
        pixels = np.full((20, 620), 127, dtype=np.uint8)
        edits = MaskEdits(pixels)
        self.assertEqual(len(edits.paint((2.9,6.9), (600.9,6.2), .5, 255)), 3)
        edits.finish()
        self.assertEqual(edits.pixels[6,2:601].tolist(), [255]*599)
        edits.paint((10,6), (10,6), .5, 0)
        edits.finish()
        self.assertEqual(edits.pixels[6,10], 0)
        edits.undo()
        self.assertEqual(edits.pixels[6,10], 255)
        edits.undo()
        np.testing.assert_array_equal(edits.pixels, pixels)
        self.assertFalse(edits.changed)

    def test_edits_outside_the_undo_limit_still_require_saving(self):
        edits = MaskEdits(np.zeros((1, 21), dtype=np.uint8))
        for x in range(21):
            edits.paint((x, 0), (x, 0), .5, 255)
            edits.finish()
        for _ in range(20):
            self.assertTrue(edits.undo())
        self.assertFalse(edits.undo())
        np.testing.assert_array_equal(edits.pixels[0], [255] + [0] * 20)
        self.assertTrue(edits.changed)

    def test_noise_limit_leaves_mask_unchanged(self):
        pixels = (np.indices((20,20)).sum(axis=0)%2*255).astype(np.uint8)
        with patch("mask_edits.MAX_ISLAND_RUNS", 100), self.assertRaisesRegex(ValueError, "неоднородна"):
            island_runs(pixels, np.zeros_like(pixels))
        self.assertEqual(np.count_nonzero(pixels), 200)


@unittest.skipUnless(MaskEditor and Gtk.init_check(), "GTK display unavailable")
class NativeMaskEditor(unittest.TestCase):
    def test_edits_original_grayscale_sends_raw_and_rejects_original_path(self):
        source = np.array([[0,0,55], [0,255,0], [50,0,0]], dtype=np.uint8)
        tex = Gdk.MemoryTexture.new(3, 3, Gdk.MemoryFormat.G8, GLib.Bytes.new(source.tobytes()), 3)
        png = tex.save_to_png_bytes().get_data()
        mask_calls, saved = [], []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"original.ctb"
            path.write_bytes(b"unchanged")

            def command(action, index, *args):
                mask_calls.append((action, index))
                if action == "ctb-layer":
                    return png
                raw, dest = map(Path, args)
                self.assertEqual(raw.read_bytes(), bytes([0,0,55,0,0,0,50,0,0]))
                dest.write_bytes(b"standin")
            preview = SimpleNamespace(path=path, format="ctb", command=command)
            with (patch.object(GLib, "idle_add", side_effect=lambda callback,*args: callback(*args)),
                  patch("mask_editor.threading.Thread", side_effect=lambda target, **_: SimpleNamespace(start=target))):
                editor = MaskEditor(Gtk.Window(), preview, 1, lambda *args: saved.append(args), lambda: None)
                self.addCleanup(editor.dispose_editor)
                np.testing.assert_array_equal(editor.canvas.edits.pixels, source)
                editor.canvas.edits.paint((1.5,1.5), (1.5,1.5), .5, 0)
                editor.canvas.edits.finish()
                for value in (255, 0) * 10:
                    editor.canvas.edits.paint((0, 0), (0, 0), .5, value)
                    editor.canvas.edits.finish()
                editor.sync()
                for _ in range(20):
                    editor.undo()
                self.assertFalse(editor.undo_button.get_sensitive())
                self.assertTrue(editor.save.get_sensitive())
                with patch("mask_editor.Adw.AlertDialog") as dialog:
                    self.assertTrue(editor.close_request())
                    dialog.return_value.present.assert_called_once_with(editor)
                editor.save_copy(str(path))
                self.assertEqual(path.read_bytes(), b"unchanged")
                self.assertEqual(mask_calls, [("ctb-layer", "1")])
                editor.save_copy(str(root/"copy.ctb"))
                self.assertEqual(mask_calls[-1], ("edit-layer", "1"))
                self.assertEqual(saved, [(root/"copy.ctb", 1)])
