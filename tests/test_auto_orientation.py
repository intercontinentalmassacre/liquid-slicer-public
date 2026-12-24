"""Auto orientation uses the current scaled mesh and the plate's normal history."""
from collections import deque
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from auto_orientation import orient_part, orient_selection
from build_plate import Part, check_layout

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def box(size):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation([230, -140, 170])
    return Part.load("offset.stl", mesh.vertices, np.asarray(mesh.faces, dtype="<u4"))


class Orientation(unittest.TestCase):
    def test_wide_plate_reduces_horizontal_surface_after_prior_rotation_and_scale(self):
        part = replace(box((48, 38, 6)).mirror(0).transform((31, 51, 25), (100, 120, 100), (5, 4)), bottom=5)
        result = orient_part(part, [], (120, 90, 100))
        self.assertGreater(result.size[2], 45)
        footprints = []
        for pose in (part, result):
            a, b, c = pose.xyz[pose.faces].transpose(1, 0, 2)
            footprints.append(np.abs(np.cross(b-a, c-a)[:, 2]).sum())
        self.assertLess(footprints[1], footprints[0])
        self.assertEqual((result.xy, result.bottom, result.scale, result.mirrored),
                         (part.xy, part.bottom, part.scale, part.mirrored))
        self.assertIs(result.faces, part.faces)
        self.assertIs(result.original, part.original)
        self.assertIs(orient_part(result, [], (120, 90, 100)), result)
        repeated = result.transform(result.angles, result.scale, result.xy)
        np.testing.assert_array_equal(repeated.xyz, result.xyz)

    def test_rejects_oversize_and_checks_other_parts_without_rearranging(self):
        part = box((48, 38, 6)).transform((0, 0, 0), 100, (8, 2))
        neighbor = box((8, 35, 50)).transform((0, 0, 0), 100, (30, 2))
        result = orient_selection([part, neighbor], [part.id], (75, 65, 54))
        check_layout(result, (75, 65, 54))
        self.assertEqual(result[0].xy, part.xy)
        self.assertIs(result[1], neighbor)
        with self.assertRaisesRegex(ValueError, "текущем месте"):
            orient_part(part, [], (20, 20, 20))

    def test_group_is_not_rotated_member_by_member(self):
        grouped = replace(box((6, 8, 12)), group=2)
        with self.assertRaisesRegex(ValueError, "разгруппируйте"):
            orient_selection([grouped], [grouped.id], (100, 80, 100))


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class OrientationHistory(unittest.TestCase):
    def test_thread_commit_and_undo_redo_share_marks_selection_and_one_entry(self):
        first = box((28, 23, 4)).transform((0, 10, 0), (115, 105, 100), (-26, 0))
        second = box((18, 34, 3)).transform((8, 5, 10), (100, 100, 100), (26, 0))
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        before = [first, second]
        editor.parts, editor.selected, editor.printer = before, None, "mars5-ultra"
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.closed, editor.layer_preview = False, None
        editor.mask_view = MagicMock()
        editor.post_message = MagicMock()
        marks = [[0, .2, .3, .55], [14, .1, .6, .7]]
        command = {"selection":[p.id for p in before], "points":marks, "drains":marks}
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda func, *args: func(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("unused"))):
            editor.auto_orient_models(command)
            self.assertFalse(editor.busy)
            self.assertEqual(len(editor.undo_stack), 1)
            after = editor.parts
            self.assertTrue(all(a is not b for a, b in zip(before, after)))
            for action, expected in [(None, after), ("undo_plate", before), ("redo_plate", after)]:
                if action:
                    editor.edit_plate(dict(command, cmd=action))
                self.assertIs(editor.parts, expected)
                response = editor.post_message.call_args.args[0]
                self.assertEqual(response["carryPoints"], marks)
                self.assertEqual(response["carryDrains"], marks)
                self.assertEqual(response["selection"], command["selection"])
            editor.auto_orient_models(command)
            self.assertEqual(len(editor.undo_stack), 1)
            self.assertTrue(editor.post_message.call_args.args[0]["plateIdle"])
