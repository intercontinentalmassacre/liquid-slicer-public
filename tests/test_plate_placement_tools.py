"""Selection placement in plate coordinates, including history and marks without a GUI."""
import sys
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from build_plate import Part, placement_tool, combined, check_layout
try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def box(size=(4, 6, 8), **kwargs):
    mesh = trimesh.creation.box(extents=size)
    # Imported coordinates deliberately have a remote, non-centred origin.
    mesh.apply_translation([500, -400, 300])
    return replace(Part.load('offset.stl', mesh.vertices, np.asarray(mesh.faces, dtype='<u4')), **kwargs)


def bounds(parts):
    vertices = np.concatenate([p.xyz + [*p.xy, p.bottom+p.size[2]/2] for p in parts])
    return vertices.min(axis=0), vertices.max(axis=0)


class PlacementTools(unittest.TestCase):
    def test_center_expands_group_and_preserves_nonselected_parts_and_heights(self):
        a = box(xy=(25, 16), bottom=3, group=4)
        b = box((3, 2, 5), xy=(37, 21), bottom=9, group=4)
        other = box(xy=(-30, 10), bottom=7)
        moved = placement_tool([a, other, b], [b.id], 'center_selection', (80, 80, 80))
        low, high = bounds([moved[0], moved[2]])
        np.testing.assert_allclose((low+high)[:2], 0)
        self.assertIs(moved[1], other)
        self.assertEqual([p.bottom for p in moved], [3, 7, 9])
        np.testing.assert_allclose(np.subtract(moved[2].xy, moved[0].xy), np.subtract(b.xy, a.xy))

    def test_drop_uses_lowest_selected_point_and_keeps_relative_z(self):
        a, b, other = box(bottom=12), box(bottom=20), box(bottom=3)
        moved = placement_tool([a, b, other], [a.id, b.id], 'drop_selection', (80, 80, 80))
        self.assertEqual([p.bottom for p in moved], [0, 8, 3])
        self.assertIs(moved[2], other)
        raised = placement_tool([replace(a, bottom=-7), replace(b, bottom=-2)], [a.id, b.id], 'drop_selection', (80, 80, 80))
        self.assertEqual([p.bottom for p in raised], [0, 5])

    def test_fit_scales_full_xyz_selection_uniformly_and_seats_once(self):
        a = box((8, 4, 6), xy=(20, 12), bottom=8, group=2)
        b = box((4, 2, 3), xy=(34, 19), bottom=18, group=2)
        before_low, before_high = bounds([a, b])
        moved = placement_tool([a, b], [a.id], 'fit_selection', (70, 60, 22))
        low, high = bounds(moved)
        factor = min(np.array([68, 58, 21])/(before_high-before_low))
        np.testing.assert_allclose(high-low, (before_high-before_low)*factor, atol=2e-6)
        np.testing.assert_allclose(low[:2]+high[:2], 0, atol=1e-6)
        self.assertAlmostEqual(low[2], 0, places=6)
        self.assertAlmostEqual(high[2], 21, places=6)
        check_layout(moved, (70, 60, 22))
        for old, new in zip([a, b], moved):
            self.assertEqual(new.id, old.id)
            self.assertEqual(new.group, old.group)
            np.testing.assert_array_equal(new.faces, old.faces)
            np.testing.assert_allclose(new.scale, np.array(old.scale)*factor)
            np.testing.assert_array_equal(new.original, old.original)

    def test_conversion_roundtrip_keeps_pivot_and_low_z(self):
        a, b = box(xy=(10, 20), bottom=5), box(xy=(20, 20), bottom=11)
        parts = [a, b]
        low, high = bounds(parts)
        converted = placement_tool(parts, [a.id, b.id], 'convert_units', (1000, 1000, 1000), 'inch_to_mm')
        clow, chigh = bounds(converted)
        np.testing.assert_allclose(chigh-clow, (high-low)*25.4, atol=3e-5)
        np.testing.assert_allclose((clow+chigh)[:2], (low+high)[:2])
        self.assertAlmostEqual(clow[2], low[2], places=5)
        restored = placement_tool(converted, [a.id, b.id], 'convert_units', (1000, 1000, 1000), 'mm_to_inch')
        for old, new in zip(parts, restored):
            np.testing.assert_allclose(new.xyz, old.xyz, atol=1e-6)
            np.testing.assert_allclose(new.xy, old.xy)
            self.assertAlmostEqual(new.bottom, old.bottom, places=5)
            np.testing.assert_allclose(new.scale, old.scale)

    def test_internal_limits_and_invalid_commands_are_atomic(self):
        p = box().transform((0, 0, 0), 10000, (0, 0))
        fit = placement_tool([p], [p.id], 'fit_selection', (10000, 10000, 10000))[0]
        np.testing.assert_allclose(fit.scale, 10000)
        q = box().transform((0, 0, 0), .01, (0, 0))
        for parts, command, bed, direction in [
            ([p], 'convert_units', (80, 80, 80), 'inch_to_mm'),
            ([q], 'convert_units', (80, 80, 80), 'mm_to_inch'),
            ([box((1e8, 1, 1))], 'fit_selection', (10, 10, 10), None),
            ([p], 'convert_units', (80, 80, 80), 'bogus'),
            ([p], 'fit_selection', (2, 10, 10), None),
            ([p], 'fit_selection', (float('nan'), 10, 10), None),
            ([p], 'unknown', (80, 80, 80), None),
        ]:
            with self.subTest(command=command, direction=direction), self.assertRaises(ValueError):
                placement_tool(parts, [parts[0].id], command, bed, direction)
        np.testing.assert_allclose(p.scale, 10000)
        with self.assertRaises(ValueError):
            placement_tool([p], [], 'center_selection', (80, 80, 80))


@unittest.skipIf(desktop is None, 'GTK/WebKit desktop bindings unavailable')
class PlacementHistory(unittest.TestCase):
    def test_commands_undo_redo_preserve_origin_marks_selection_and_other_parts(self):
        for command, direction in [('center_selection', None), ('drop_selection', None), ('fit_selection', None), ('convert_units', 'inch_to_mm')]:
            with self.subTest(command=command), patch.object(desktop.resin, 'contact_file', return_value=Path('neutral')):
                a, b = box(xy=(18, 16), bottom=7, group=9), box(xy=(28, 16), bottom=15, group=9)
                other = box(xy=(-40, -40), bottom=5)
                original = [a, other, b]
                editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
                editor.parts, editor.selected, editor.printer = original, a.id, 'mars5-ultra'
                editor.undo_stack, editor.redo_stack = deque(maxlen=20), deque(maxlen=20)
                editor.layer_preview = None
                editor.post_message = MagicMock()
                editor.model = editor.scene = editor.result = editor.support_mesh = None
                marks = [[0, .2, .3], [14, .1, .5], [25, .3, .1]]
                editor.edit_plate(dict(cmd=command, direction=direction, selection=[b.id], points=marks, drains=marks))
                changed = editor.parts
                response = editor.post_message.call_args.args[0]
                self.assertEqual(len(editor.undo_stack), 1)
                self.assertEqual(response['selection'], [a.id, b.id])
                self.assertEqual(response['carryPoints'], marks)
                self.assertEqual(response['carryDrains'], marks)
                self.assertIs(changed[1], other)
                _, _, center = combined(changed)
                np.testing.assert_allclose(response['plateOffset'], center)
                for cmd in ['undo_plate', 'redo_plate']:
                    editor.edit_plate(dict(cmd=cmd, selection=[a.id, b.id], points=marks, drains=marks))
                    expected = original if cmd == 'undo_plate' else changed
                    for old, new in zip(expected, editor.parts):
                        np.testing.assert_array_equal(new.xyz, old.xyz)
                        self.assertEqual(new.bottom, old.bottom)
                        self.assertEqual(new.xy, old.xy)
                    history_response = editor.post_message.call_args.args[0]
                    self.assertEqual(history_response['carryPoints'], marks)
                    self.assertEqual(history_response['carryDrains'], marks)
