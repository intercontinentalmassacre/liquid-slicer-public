"""Boolean solids and surface letters stay in plate space and use the edit history."""
from collections import deque
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import direction_basis, primitive, world_vertices
from mesh_boolean import origin, solid
from surface_text import text_outline, text_plate
from support_links import checked_links

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def cube(size, xy=(0, 0), **changes):
    return replace(primitive("cube", size), xy=xy, **changes)


def surface_mark(part, at, normal, offset=0):
    triangles = world_vertices(part)[part.faces]
    area = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
    for i in np.flatnonzero(area @ normal > 0):
        triangle = triangles[i]
        weights = trimesh.triangles.points_to_barycentric(triangle[None], [at])[0]
        if (weights >= -1e-9).all() and np.linalg.norm(weights @ triangle - at) < 1e-6:
            return [int(i)+offset, float(weights[1]), float(weights[2])]
    raise AssertionError(at)


def marked_position(parts, mark):
    f, u, v, *_ = mark
    for p in parts:
        if f < len(p.faces):
            return np.array([1-u-v, u, v]) @ world_vertices(p)[p.faces[f]]
        f -= len(p.faces)
    raise AssertionError(mark)


class SurfaceText(unittest.TestCase):
    def test_styles_cut_distinct_cyrillic_outlines_and_keep_ink_edge_at_pin(self):
        areas = []
        for style in ("regular", "bold", "italic", "bold_italic"):
            with self.subTest(style=style):
                centered = text_outline("ОБ", 4, style)
                left = text_outline("ОБ", 4, style, "left")
                right = text_outline("ОБ", 4, style, "right")
                self.assertGreaterEqual(len(centered.to_polygons()), 4)
                self.assertAlmostEqual(left.bounds()[0], 0)
                self.assertAlmostEqual(right.bounds()[2], 0)
                self.assertAlmostEqual(left.area(), centered.area())
                self.assertAlmostEqual(right.area(), centered.area())
                areas.append(round(centered.area(), 4))
        self.assertEqual(len(set(areas)), 4)
        self.assertEqual(text_outline("ОБ", 4).bounds(), text_outline("ОБ", 4, "bold", "center").bounds())

    def test_rotated_alignment_moves_printable_relief_and_engraving(self):
        part = cube([30,30,8], (4,7))
        anchor = surface_mark(part, [4,7,8], [0,0,1])
        spec = dict(text="ОБ", height=4, depth=.7, angle=90, style="bold_italic")
        for follow in (False, True):
            for mode, z, sign in (("emboss", 8.7, 1), ("engrave", 7.3, -1)):
                for align, edge in (("left", min), ("right", max)):
                    with self.subTest(follow=follow, mode=mode, align=align):
                        result, _, _ = text_plate([part], part, anchor,
                            dict(spec, mode=mode, align=align, follow=follow), [], [])
                        edited, = result
                        xyz = world_vertices(edited)
                        ink = xyz[np.isclose(xyz[:, 2], z), 1]
                        self.assertAlmostEqual(edge(ink), 7, places=5)
                        self.assertGreater(np.ptp(ink), 4.)
                        volume = solid(edited, origin(edited)).volume()
                        self.assertAlmostEqual(volume, 30*30*8+sign*text_outline("ОБ", 4, spec["style"]).area()*.7,
                                               places=4)

    def test_relief_and_engraving_use_font_outlines_and_hold_plate_position(self):
        part = cube([36,30,8], (4,7), bottom=3)
        anchor = surface_mark(part, [4,7,11], [0,0,1])
        keep = surface_mark(part, [17,16,11], [0,0,1])
        shape = text_outline("ОБ A0", 4)
        self.assertGreater(len(shape.to_polygons()), 4)  # Counters are retained.
        for mode, sign in [("emboss",1),("engrave",-1)]:
            with self.subTest(mode=mode):
                result, _, (marks, _, _) = text_plate([part],part,anchor,
                    dict(text="ОБ A0",height=4,depth=.7,angle=35,mode=mode),[keep],[])
                edited = result[0]
                self.assertEqual(edited.xy, part.xy)
                self.assertEqual(edited.bottom, part.bottom)
                self.assertAlmostEqual(solid(edited, origin(edited)).volume(), 36*30*8+sign*shape.area()*.7, places=4)
                self.assertAlmostEqual(edited.size[2], 8.7 if mode=="emboss" else 8., places=5)
                np.testing.assert_allclose(marked_position(result, marks[0]), [17,16,11], atol=1e-6)

    def test_lettering_follows_the_cylinder_wall(self):
        part = primitive("cylinder", [20, 20, 18]).transform((0, 0, 21), (100, 100, 100), (5, 7))
        triangles = world_vertices(part)[part.faces]
        normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
        face = int(normals[:, 0].argmax())
        anchor = [face, 1/3, 1/3]
        original = solid(part, origin(part))
        layer = triangles[face, :, 2].mean() - origin(part)[2]
        spec = dict(text="HH", height=6, depth=.7, angle=15, mode="emboss")
        with self.assertRaisesRegex(ValueError, "не помещается"):
            text_plate([part], part, anchor, spec, [], [])
        for mode, sign in [("emboss", 1), ("engrave", -1)]:
            with self.subTest(mode=mode):
                result, _, _ = text_plate([part], part, anchor, dict(spec, mode=mode, follow=True), [], [])
                body = solid(result[0], origin(result[0]))
                self.assertAlmostEqual(body.volume(), original.volume()+sign*text_outline("HH", 6).area()*.7, places=4)
                self.assertGreater(sign*(body.slice(layer).area()-original.slice(layer).area()), 0)
        with self.assertRaisesRegex(ValueError, "не помещается"):
            text_plate([part], part, anchor, dict(spec, height=20, follow=True), [], [])

    def test_aligned_cyrillic_italic_fits_curvature_and_rejects_overhang(self):
        part = primitive("cylinder", [20, 20, 18])
        triangles = world_vertices(part)[part.faces]
        normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
        anchor = [int(normals[:, 0].argmax()), 1/3, 1/3]
        spec = dict(text="ОБ", height=4, depth=.7, angle=0, follow=True, style="italic")
        original = solid(part, origin(part))
        for mode, align, sign in (("emboss", "left", 1), ("engrave", "right", -1)):
            result, _, _ = text_plate([part], part, anchor, dict(spec, mode=mode, align=align), [], [])
            volume = solid(result[0], origin(result[0])).volume()
            self.assertAlmostEqual(volume, original.volume()+sign*text_outline("ОБ", 4, "italic").area()*.7,
                                   places=4)
        with self.assertRaisesRegex(ValueError, "не помещается"):
            text_plate([part], part, anchor, dict(spec, text="ОБ проба", mode="engrave", align="right"), [], [])

    def test_rejects_unsupported_lettering_or_floor_penetration(self):
        part = cube([10,10,4])
        top = surface_mark(part, [4.7,3,4], [0,0,1])
        bottom = surface_mark(part, [0,0,0], [0,0,-1])
        with self.assertRaisesRegex(ValueError, "не помещается"):
            text_plate([part],part,top,dict(text="ПРОБА",height=4,depth=.7,angle=0,mode="engrave"),[],[])
        for follow in (False, True):
            with self.assertRaisesRegex(ValueError, "ниже стола"):
                text_plate([part],part,bottom,dict(text="А",height=3,depth=.7,angle=0,mode="emboss",follow=follow),[],[])
        with self.assertRaisesRegex(ValueError, "не помещается"):
            text_plate([part],part,top,dict(text="А",height=3,depth=4,angle=0,mode="engrave",follow=True),[],[])


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class SolidHistory(unittest.TestCase):
    def test_styled_inscription_rejects_outside_edge_and_commits_one_undo_step(self):
        part = cube([20,20,8])
        pin = surface_mark(part, [9,0,8], [0,0,1])
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        original = editor.parts = [part]
        editor.selected, editor.printer = part.id, "mars5-ultra"
        editor.scene = ("test-scene",)
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.closed, editor.layer_preview = False, None
        editor.mask_view = MagicMock()
        editor.post_message = MagicMock()
        selection = dict(selection=[part.id], points=[], drains=[])
        message = dict(selection, cmd="surface_text", token="test-scene", mark=pin)
        spec = dict(text="ОБ", height=4, depth=.7, angle=0, mode="engrave", style="italic")
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda func, *args: func(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("unused"))):
            editor.edit_solid(dict(message, spec=dict(spec, align="left")))
            self.assertIs(editor.parts, original)
            self.assertFalse(editor.undo_stack)
            self.assertIn("не помещается", editor.post_message.call_args.args[0]["text"])
            editor.edit_solid(dict(message, spec=dict(spec, align="right")))
            edited = editor.parts
            self.assertIsNot(edited, original)
            self.assertEqual(len(editor.undo_stack), 1)
            editor.edit_plate(dict(selection, cmd="undo_plate"))
            self.assertIs(editor.parts, original)
            editor.edit_plate(dict(selection, cmd="redo_plate"))
            self.assertIs(editor.parts, edited)
