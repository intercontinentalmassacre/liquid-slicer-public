import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import GAP, Part, arrange, check_layout, combined, place_pasted, remap_contacts, resize_selection, selected_members, transform_group, world_vertices


def box(size):
    mesh = trimesh.creation.box(extents=size)
    return Part.load("box.stl", mesh.vertices, np.asarray(mesh.faces, dtype="<u4"))


class BuildPlate(unittest.TestCase):
    def test_exact_sizes_use_rotated_group_bounds_and_preserve_plate_anchor(self):
        first = replace(box((2, 4, 8)).transform((20, 35, 40), 100, (-5, -4)), group=7, bottom=3)
        second = replace(box((10, 3, 5)).transform((0, -20, 75), 100, (13, 6)), group=7, bottom=7)
        other = replace(box((6, 4, 2)), xy=(30, -20))
        parts = [first, other, second]
        before = np.concatenate([world_vertices(first), world_vertices(second)])
        low, high = before.min(axis=0), before.max(axis=0)
        anchor = np.array([*((low+high)/2)[:2], low[2]])
        target = [40., 25., 10.]
        moved = resize_selection(parts, [first.id], target)
        self.assertIs(moved[1], other)
        for actual, old in zip((moved[0], moved[2]), (first, second)):
            expected = (world_vertices(old) - anchor) * (target / (high-low)) + anchor
            np.testing.assert_allclose(world_vertices(actual), expected, atol=6e-6)
            self.assertEqual((actual.id, actual.instance, actual.group), (old.id, old.instance, old.group))
            self.assertIs(actual.faces, old.faces)
        after = np.concatenate([world_vertices(moved[0]), world_vertices(moved[2])])
        np.testing.assert_allclose(np.ptp(after, axis=0), target, atol=6e-6)

    def test_exact_sizes_keep_flat_axes_flat_and_reject_invalid_requests(self):
        flat = Part.load("flat", np.array([(0., 0., 0.), (3., 0., 0.), (0., 4., 0.)]), np.array([[0, 1, 2]]))
        parts = [flat]
        self.assertIs(resize_selection(parts, [flat.id], list(flat.size)), parts)
        resized, = resize_selection(parts, [flat.id], [6., 2., 0.])
        np.testing.assert_allclose(resized.size, [6., 2., 0.])
        vertical = flat.transform((90, 0, 0), 100, (0, 0))
        taller, = resize_selection([vertical], [vertical.id], [3., 0., 8.])
        np.testing.assert_allclose(taller.size, [3., 0., 8.], atol=1e-10)
        for ids, dimensions in [
                ([flat.id, "stale"], [3., 4., 0.]), ([flat.id], [3., float("nan"), 0.]),
                ([flat.id], [3., 4., 1.]), ([flat.id], [3., 0., 0.]), ([flat.id], [1e9, 4., 0.])]:
            with self.subTest(ids=ids, dimensions=dimensions), self.assertRaises(ValueError):
                resize_selection(parts, ids, dimensions)
        np.testing.assert_allclose(flat.size, [3., 4., 0.])

    def test_select_and_pack_group_as_a_unit_without_reordering_faces(self):
        left = replace(box((7, 5, 3)), group=7, xy=(-9, 3), bottom=4)
        right = replace(box((4, 6, 8)), group=7, xy=(8, -5))
        loose = box((6, 8, 2))
        original = [left, loose, right]
        self.assertEqual([p.id for p in selected_members(original, [right.id])], [left.id, right.id])
        self.assertEqual([p.id for p in selected_members(original, [loose.id])], [loose.id])
        self.assertEqual(selected_members(original, []), [])
        placed = arrange(original, (60, 60, 30))
        check_layout(placed, (60, 60, 30))
        self.assertEqual([p.id for p in placed], [p.id for p in original])
        self.assertEqual([p.group for p in placed], [7, None, 7])
        np.testing.assert_allclose(np.subtract(placed[2].xy, placed[0].xy), np.subtract(right.xy, left.xy))
        self.assertEqual(placed[0].bottom, left.bottom)
        with self.assertRaises(ValueError):
            arrange(original, (10, 60, 30))

    def test_paste_preserves_group_offsets_and_can_restore_a_cut_in_place(self):
        bed = (60, 40, 30)
        first, second = arrange([box((4, 3, 1)), box((7, 4, 2))], bed)
        copies = place_pasted([first, second], [first, second], bed)
        check_layout([first, second, *copies], bed)
        np.testing.assert_allclose(np.subtract(copies[1].xy, copies[0].xy),
                                   np.subtract(second.xy, first.xy))
        self.assertEqual(place_pasted([first], [second], bed)[0].xy, second.xy)
        full = box(bed)
        with self.assertRaises(ValueError):
            place_pasted([full], [first], bed)

    def test_spaced_models_remain_sliceable_after_group_rotation(self):
        parts = [box((5, 40, 3)).transform((0, 0, 0), 100, (x, 0)) for x in (-8, 8)]
        rotated = transform_group(parts, [0, 0], [0, 0, 45], 100)
        check_layout(rotated, (100, 100, 30))
        tilted = transform_group(parts, [0, 0], [0, 90, 0], 100)
        self.assertGreater(max(p.bottom for p in tilted), 10)
        check_layout(tilted, (100, 100, 30))
        with self.assertRaises(ValueError):
            check_layout(tilted, (100, 100, 10))

    def test_each_transform_uses_original_and_is_transferred_to_plate(self):
        original = box((2, 4, 8))
        a = original.transform((0, 90, 0), 150, (20, -8))
        b = box((2, 2, 2)).transform((0, 0, 0), 100, (8, 4))
        np.testing.assert_allclose(a.size, (12, 6, 3))
        np.testing.assert_allclose(a.transform((0, 0, 0), 100, (0, 0)).xyz, original.xyz)
        xyz, faces, offset = combined([a, b])
        xyz += np.array([*offset, -xyz[:, 2].min()])
        for part, vertices in [(a, xyz[:len(a.xyz)]), (b, xyz[len(a.xyz):])]:
            np.testing.assert_allclose(((vertices.max(0)+vertices.min(0))/2)[:2], part.xy)
            self.assertEqual(vertices[:, 2].min(), 0)
        np.testing.assert_array_equal(faces[len(a.faces):], b.faces + len(a.xyz))

    def test_local_axis_scales_follow_the_part_through_rotation(self):
        original = box((2, 4, 8))
        scaled = original.transform((0, 90, 0), (200, 50, 75), (3, -4))
        np.testing.assert_allclose(scaled.size, (6, 2, 4))
        np.testing.assert_allclose(scaled.base_size, (2, 4, 8))
        np.testing.assert_allclose(np.multiply(scaled.base_size, scaled.scale)/100, (4, 2, 6))
        vertices, _, _ = combined([scaled])
        np.testing.assert_allclose(np.ptp(vertices, axis=0), scaled.size)
        for invalid in [(20, 30), (1, np.nan, 1), (1, 0, 1), (1, 1, 10001)]:
            with self.subTest(scale=invalid), self.assertRaises(ValueError):
                original.transform((0, 0, 0), invalid, (0, 0))

    def test_place_on_top_and_bottom_face_preserves_scale_and_offset(self):
        part = box((10, 12, 17)).transform((0, 0, 37), (95, 80, 103), (4, -3))
        self.assertIs(part.place_on_face([0, 0, -1]), part)
        top = np.isclose(part.xyz[:, 2], part.xyz[:, 2].max())
        placed = part.place_on_face([0, 0, 1])
        np.testing.assert_allclose(placed.xyz[top, 2], placed.xyz[:, 2].min(), atol=1e-5)
        self.assertEqual(placed.scale, part.scale)
        self.assertEqual(placed.xy, part.xy)

    def test_mirror_asymmetric_part_preserves_winding_pose_and_surface_contacts(self):
        mesh = trimesh.Trimesh(vertices=[[0, 0, 0], [7, 0, 0], [1, 4, 0], [2, 1, 9]],
                               faces=[[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]],
                               process=False)
        part = Part.load("asymmetric", np.asarray(mesh.vertices), np.asarray(mesh.faces))
        part = part.transform((21, 36, 17), (120, 80, 150), (11, -8))
        points = [[1, .17, .31], [3, .23, .11]]
        for axis in range(3):
            with self.subTest(axis=axis):
                reflected = part.mirror(axis)
                np.testing.assert_allclose(reflected.original[:, axis], -part.original[:, axis])
                self.assertEqual(reflected.xy, part.xy)
                self.assertEqual(reflected.scale, part.scale)
                self.assertEqual(reflected.base_size, part.base_size)
                np.testing.assert_allclose((reflected.xyz.max(0)+reflected.xyz.min(0))/2, 0, atol=1e-6)
                self.assertGreater(trimesh.Trimesh(reflected.xyz, reflected.faces, process=False).volume, 0)
                xyz, _, _ = combined([reflected])
                self.assertAlmostEqual(float((xyz[:, 2]+reflected.size[2]/2).min()), 0)
                contacts = remap_contacts([part], [reflected], points)
                for old, new in zip(points, contacts):
                    face, u, v = old
                    triangle = reflected.xyz[part.faces[face]]
                    expected = triangle[0]*(1-u-v)+triangle[1]*u+triangle[2]*v
                    face, u, v = new
                    triangle = reflected.xyz[reflected.faces[face]]
                    np.testing.assert_allclose(triangle[0]*(1-u-v)+triangle[1]*u+triangle[2]*v, expected, atol=1e-6)
                restored = reflected.mirror(axis)
                np.testing.assert_array_equal(restored.original, part.original)
                np.testing.assert_array_equal(restored.faces, part.faces)
                np.testing.assert_array_equal(restored.xyz, part.xyz)
                self.assertEqual(remap_contacts([reflected], [restored], contacts), points)
                moved = reflected.transform(reflected.angles, reflected.scale, (19, 5))
                self.assertEqual(remap_contacts([reflected], [moved], contacts), contacts)
        with self.assertRaises(ValueError):
            part.mirror(3)

    def test_packing_preserves_selection_order_and_spacing(self):
        parts = [box((6, 8, 2)), box((12, 7, 1)), box((11, 4, 1))]
        placed = arrange(parts, (27, 24, 10))
        check_layout(placed, (27, 24, 10))
        self.assertEqual([p.id for p in placed], [p.id for p in parts])
        for i, a in enumerate(placed):
            for b in placed[:i]:
                gaps = [abs(a.xy[k] - b.xy[k]) - (a.size[k] + b.size[k])/2 for k in (0, 1)]
                self.assertGreaterEqual(max(gaps), GAP)
        with self.assertRaises(ValueError):
            arrange(parts, (4, 4, 10))

    def test_overlaps_outside_and_contact_ownership(self):
        a, b = box((5, 5, 5)), box((5, 5, 5))
        with self.assertRaises(ValueError):
            check_layout([a, b], (20, 20, 10))
        with self.assertRaises(ValueError):
            check_layout([a.transform((0, 0, 0), 100, (8, 0))], (20, 20, 10))
        with self.assertRaises(ValueError):
            check_layout([a], (20, 20, 4))
        points = [[1, .25, .25], [len(a.faces) + 3, .2, .3]]
        self.assertEqual(remap_contacts([a, b], [b], points), [[3, .2, .3]])


if __name__ == "__main__":
    unittest.main()
