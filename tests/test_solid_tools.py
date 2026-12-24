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
from mesh_boolean import boolean_plate, origin, primitive_boolean, solid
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


class BooleanTools(unittest.TestCase):
    def test_operations_preserve_world_coordinates_and_base_settings(self):
        base = cube([10,10,10], (7, -3), bottom=4, settings={"brightness": 80})
        base = base.transform((0, 0, 90), (100, 100, 100), base.xy)
        other = cube([10,10,10], (12, -3), bottom=4)
        unchanged = cube([2,2,2], (-20, -20))
        original = [unchanged, other, base]
        for operation, volume, min_x, max_x in [("union",1500,2,17),("difference",500,2,7),("intersection",500,7,12)]:
            with self.subTest(operation=operation):
                result, selected, _ = boolean_plate(original, [other, base], operation, base.id, [], [])
                self.assertIs(result[0], unchanged)
                edited = result[1]
                self.assertEqual(selected, [base.id])
                self.assertEqual(edited.settings, base.settings)
                self.assertEqual(edited.angles, base.angles)
                self.assertNotEqual(edited.instance, base.instance)
                xyz = world_vertices(edited)
                np.testing.assert_allclose(xyz.min(axis=0), [min_x, -8, 4], atol=1e-7)
                np.testing.assert_allclose(xyz.max(axis=0), [max_x, 2, 14], atol=1e-7)
                self.assertAlmostEqual(solid(edited, origin(edited)).volume(), volume)

    def test_marks_stay_at_world_points_only_on_surviving_surfaces(self):
        a, b = cube([10,10,10]), cube([6,6,6], (4,0), bottom=2)
        vanished = surface_mark(a, [5, .3, 5.5], [1,0,0])
        alive = surface_mark(a, [-5, .3, 5.5], [-1,0,0])
        consumed = surface_mark(b, [7, .3, 5.5], [1,0,0], len(a.faces))
        face = world_vertices(a)[a.faces[alive[0]]]
        direction = np.array([1., .2, 0])
        coords = np.linalg.solve(direction_basis(face).T, direction).tolist()
        branch_source = surface_mark(a, [-5, 1.8, 5.5], [-1,0,0])
        links = [dict(kind="branch", source=mark, target=alive, targetAt=.5) for mark in (vanished, branch_source)]
        result, _, (contacts, drains, carried) = boolean_plate([a,b],[a,b],"difference",a.id,
                                                     [vanished,[*alive,.5],consumed], [[*alive,*coords]], links)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0][-1], .5)
        np.testing.assert_allclose(marked_position(result, contacts[0]), [-5,.3,5.5], atol=1e-6)
        relocated = world_vertices(result[0])[result[0].faces[drains[0][0]]]
        np.testing.assert_allclose(np.array(drains[0][3:]) @ direction_basis(relocated), direction, atol=1e-6)
        self.assertEqual(len(carried), 1)
        self.assertEqual(checked_links(carried, len(result[0].faces), contacts), carried)
        np.testing.assert_allclose(marked_position(result, carried[0]["source"]), [-5,1.8,5.5], atol=1e-6)

    def test_primitive_boolean_centres_world_bounds_and_transfers_surviving_marks(self):
        base = cube([10, 10, 10], (8, -4), bottom=5)
        tool = primitive("cylinder", [4, 4, 12])
        unchanged = cube([4, 4, 4], (-20, 0))
        left = surface_mark(base, [3, -4, 9], [-1, 0, 0])
        right = surface_mark(base, [13, -4, 9], [1, 0, 0])
        links = [dict(kind="branch", source=left, target=right, targetAt=.5)]
        result, selection, (points, _, carried_links) = primitive_boolean(
            [base, unchanged], base, tool, "difference", [left, right], [], links)
        self.assertEqual(selection, [base.id])
        self.assertIs(result[1], unchanged)
        np.testing.assert_allclose(marked_position(result, points[0]), [3, -4, 9], atol=1e-6)
        np.testing.assert_allclose(marked_position(result, carried_links[0]["target"]), [13, -4, 9], atol=1e-6)
        edited = result[0]
        self.assertEqual(edited.bottom, base.bottom)
        self.assertGreater(solid(edited, origin(edited)).volume(), 870)
        self.assertLess(solid(edited, origin(edited)).volume(), 880)
        result, _, _ = primitive_boolean([base], base, tool, "intersection", [], [])
        np.testing.assert_allclose(world_vertices(result[0]).min(axis=0), [6, -6, 5], atol=1e-6)
        np.testing.assert_allclose(world_vertices(result[0]).max(axis=0), [10, -2, 15], atol=1e-6)

    def test_tall_primitive_union_stays_above_plate(self):
        base = cube([10, 10, 4], (3, -2))
        tool = primitive("cube", [4, 4, 12])
        result, _, _ = primitive_boolean([base], base, tool, "union", [], [])
        edited, = result
        self.assertEqual(edited.bottom, 0.)
        np.testing.assert_allclose(world_vertices(edited).min(axis=0), [-2, -7, 0], atol=1e-6)
        np.testing.assert_allclose(world_vertices(edited).max(axis=0), [8, 3, 12], atol=1e-6)

    def test_empty_result_does_not_return_edited_geometry(self):
        a, b = cube([5,5,5]), cube([5,5,5], (10,0))
        with self.assertRaisesRegex(ValueError, "не даёт объёмной детали"):
            boolean_plate([a,b],[a,b],"intersection",a.id,[],[])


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

    def test_solid_worker_commits_single_undo_redo_step(self):
        a, b = cube([15,15,10]), cube([8,8,8], (5,0), bottom=2)
        initial = [a,b]
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts, editor.selected, editor.printer = initial, None, "mars5-ultra"
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.closed, editor.layer_preview = False, None
        editor.mask_view = MagicMock()
        editor.post_message = MagicMock()
        both = dict(selection=[a.id,b.id],points=[],drains=[])
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda func, *args: func(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("unused"))):
            editor.edit_solid(dict(both,cmd="boolean",operation="difference",base=a.id))
            after = editor.parts
            self.assertIsNot(after, initial)
            self.assertEqual(len(editor.undo_stack), 1)
            editor.edit_plate(dict(cmd="undo_plate",selection=[a.id],points=[],drains=[]))
            self.assertIs(editor.parts, initial)
            editor.edit_plate(dict(both,cmd="redo_plate"))
            self.assertIs(editor.parts, after)


    def test_cutter_is_a_separate_nonprinting_part_and_undo_restores_original(self):
        base = cube([15, 15, 10], (6, -7), bottom=4)
        other = cube([4, 4, 4], (-14, 0))
        initial = [base, other]
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts, editor.selected, editor.printer = initial, base.id, "mars5-ultra"
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.closed, editor.layer_preview = False, None
        editor.mask_view = MagicMock()
        editor.post_message = MagicMock()
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda func, *args: func(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("unused"))):
            editor.edit_plate(dict(cmd="add_primitive", operation="cutter", selection=[base.id],
                                   kind="cone", dimensions=[4, 4, 20]))
            edited = editor.parts
            cutter = edited[-1]
            self.assertIs(edited[0], base)
            self.assertIs(edited[1], other)
            self.assertEqual(cutter.xy, base.xy)
            self.assertEqual(cutter.bottom, 0.)
            self.assertFalse(cutter.print_enabled)
            self.assertTrue(cutter.cutter)
            self.assertTrue(editor.post_message.call_args.args[0]["parts"][-1]["cutter"])
            self.assertEqual(cutter.name, "Вырез · Конус")
            self.assertEqual(editor.selected, cutter.id)
            self.assertEqual(len(editor.undo_stack), 1)
            editor.edit_plate(dict(cmd="undo_plate", selection=[cutter.id]))
            self.assertIs(editor.parts, initial)
            self.assertEqual(editor.selected, base.id)
            editor.edit_plate(dict(cmd="redo_plate", selection=[base.id]))
            self.assertIs(editor.parts, edited)

    def test_rejected_primitive_operation_does_not_edit_plate(self):
        base = cube([10, 10, 10])
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        initial = editor.parts = [base]
        editor.selected = base.id
        editor.closed = False
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.post_message = MagicMock()
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda func, *args: func(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target))):
            for selection in ([], [base.id]):
                editor.edit_plate(dict(cmd="add_primitive", operation="difference", selection=selection,
                                       kind="cube", dimensions=[20, 20, 20]))
                self.assertIs(editor.parts, initial)
                self.assertEqual(len(editor.undo_stack), 0)
                self.assertTrue(editor.post_message.call_args.args[0]["plateIdle"])
