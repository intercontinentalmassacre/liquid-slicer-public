"""Measure cutter offsets in plate coordinates and persist placement through undo."""
from collections import deque
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part, position_hole, world_vertices
from plate_editor import LOCKED_EDITS

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def box(name, dimensions):
    mesh = trimesh.creation.box(extents=dimensions)
    return Part.load(name, mesh.vertices, np.asarray(mesh.faces, dtype="<u4"))


class HolePosition(unittest.TestCase):
    def setUp(self):
        posed = box("Основа", [22, 12, 8]).transform((17, 35, 44), (90, 75, 120), (12, -9))
        self.base = replace(posed, bottom=2.)
        self.cutter = replace(box("Вырез", [3, 5, 10]).mirror(0), xy=(9, -13), bottom=5.,
                              cutter=True, print_enabled=False)
        self.other = replace(box("Сосед", [2, 3, 2]), xy=(35, 25), bottom=3.)
        self.parts = [self.base, self.other, self.cutter]
        self.ids = [self.base.id, self.cutter.id]
        self.command = dict(cutter=self.cutter.id, base=self.base.id, offsets=[0., 4.5], sides=["min", "max"])

    def test_offsets_follow_world_bounds_of_rotated_base(self):
        low, high = world_vertices(self.base).min(axis=0), world_vertices(self.base).max(axis=0)
        for sides, expected in ((["min", "max"], [low[0], high[1]-4.5]),
                                (["max", "min"], [high[0], low[1]+4.5])):
            for ids in (self.ids, [self.cutter.id]):
                moved = position_hole(self.parts, ids, dict(self.command, sides=sides))
                np.testing.assert_allclose(moved[2].xy, expected, atol=1e-6)
                self.assertIs(moved[0], self.base)
                self.assertIs(moved[1], self.other)
                self.assertEqual(moved[2].bottom, self.cutter.bottom)
                self.assertEqual(moved[2].instance, self.cutter.instance)
                self.assertIs(moved[2].xyz, self.cutter.xyz)
                self.assertIs(moved[2].faces, self.cutter.faces)
                self.assertIs(position_hole(moved, ids, dict(self.command, sides=sides)), moved)

    def test_real_edge_references_use_the_same_xy_only_placement(self):
        base = replace(box("Основа", [22, 12, 8]), xy=(12, -9), bottom=2.)
        cutter = replace(self.cutter, xy=base.xy)
        refs = []
        for axis in (0, 1):
            bound = base.xyz[:, axis].min()
            for face, vertices in enumerate(base.xyz[base.faces]):
                for edge in range(3):
                    a, b = vertices[edge], vertices[(edge+1) % 3]
                    if a[axis] == b[axis] == bound and a[1-axis] != b[1-axis]:
                        refs.append([face, edge])
                        break
                else:
                    continue
                break
        command = dict(cutter=cutter.id, base=base.id, refs=refs, offsets=[2., 3.])
        unchanged, moved = position_hole([base, cutter], [cutter.id], command)
        self.assertIs(unchanged, base)
        np.testing.assert_allclose(moved.xy, [3., -12.])
        self.assertEqual(moved.bottom, cutter.bottom)
        self.assertIs(moved.faces, cutter.faces)

    def test_invalid_selection_or_reference_does_not_move_a_part(self):
        self.assertIn("position_hole", LOCKED_EDITS)
        for ids, command in (
                ([self.cutter.id, self.other.id], self.command),
                ([self.cutter.id, "absent"], self.command),
                (self.ids, dict(self.command, base="absent")),
                (self.ids, dict(self.command, offsets=[0, float("inf")])),
                (self.ids, dict(self.command, offsets=[0, -.5])),
                (self.ids, dict(self.command, offsets=[False, 1])),
                (self.ids, dict(self.command, sides=["min", "left"])),
                (self.ids, dict(self.command, refs=[[1, 0], [3, 1]]))):
            with self.subTest(ids=ids, command=command), self.assertRaises(ValueError):
                position_hole(self.parts, ids, command)
        self.assertEqual(self.parts[2].xy, (9, -13))

    @unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
    def test_move_commits_once_and_preserves_anchors_through_undo_redo(self):
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts, editor.selected, editor.printer = self.parts, self.cutter.id, "mars5-ultra"
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.closed, editor.layer_preview = False, None
        editor.mask_view = MagicMock()
        editor.post_message = MagicMock()
        first_cutter_face = len(self.base.faces)+len(self.other.faces)
        contacts = [[0, .2, .4], [first_cutter_face + 1, .2, .3]]
        drains = [[2, .2, .3, -.2, .4, .5]]
        links = [dict(kind="brace", source=contacts[0], target=contacts[1], sourceAt=.5, targetAt=.55)]
        marks = dict(points=contacts, drains=drains, supportLinks=links, selection=self.ids)
        message = dict(marks, cmd="position_hole", **self.command)
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("neutral"))):
            editor.scene = ("current",)
            stale = dict(message, refs=[[1, 0], [3, 1]], token="stale")
            del stale["sides"]
            editor.edit_plate(stale)
            self.assertIs(editor.parts, self.parts)
            self.assertEqual(len(editor.undo_stack), 0)
            self.assertIn("Рёбра изменились", editor.post_message.call_args.args[0]["text"])
            editor.edit_plate(message)
            moved = editor.parts
            self.assertIsNot(moved, self.parts)
            self.assertEqual([p.bottom for p in moved], [p.bottom for p in self.parts])
            self.assertEqual(len(editor.undo_stack), 1)
            reply = editor.post_message.call_args.args[0]
            self.assertEqual(reply["carryPoints"], contacts)
            self.assertEqual(reply["carryDrains"], drains)
            self.assertEqual(reply["carrySupportLinks"], links)
            editor.edit_plate(message)
            self.assertEqual(len(editor.undo_stack), 1)
            editor.edit_plate(dict(marks, cmd="undo_plate"))
            self.assertIs(editor.parts, self.parts)
            editor.edit_plate(dict(marks, cmd="redo_plate"))
            self.assertIs(editor.parts, moved)
