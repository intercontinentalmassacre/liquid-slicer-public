"""Neutral meshes verify import, placed export, shell splitting and instance counts."""
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part, check_layout, export_stl, read_model, set_instances, split_objects, world_vertices, shell_faces


def box(size=(4, 6, 8)):
    mesh = trimesh.creation.box(extents=size)
    return Part.load("neutral.stl", mesh.vertices.copy(), np.asarray(mesh.faces, dtype="<u4"))


class PlateObjects(unittest.TestCase):
    def test_obj_import_triangulates_and_keeps_multiple_objects(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "two.OBJ"
            path.write_text("mtllib missing.mtl\no first\nv 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\nf 1 2 3 4\no second\nv 10 0 3\nv 11 0 3\nv 10 1 3\nf 5 6 7\n")
            vertices, faces = read_model(path)
            self.assertEqual(faces.shape, (3, 3))
            np.testing.assert_allclose(np.ptp(vertices, axis=0), [11, 2, 3])
            path.write_text("# empty\n")
            with self.assertRaises(ValueError):
                read_model(path)

    def test_export_keeps_absolute_placement_rotations_and_height(self):
        first = replace(box().transform((20, 30, 40), (120, 80, 150), (17, -11)), bottom=5)
        second = replace(box().mirror(0).transform((0, 0, 45), 100, (-20, 12)), bottom=2)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "selected.stl"
            export_stl([first, second], path)
            saved = trimesh.load_mesh(path, process=False)
            expected = np.concatenate([world_vertices(p)[p.faces].reshape(-1, 3) for p in [first, second]])
            np.testing.assert_allclose(saved.vertices, expected, atol=2e-6)
            self.assertEqual(len(saved.faces), len(first.faces)+len(second.faces))
            with self.assertRaises(ValueError):
                export_stl([], path)
            with self.assertRaises(OSError):
                export_stl([first], Path(folder)/"missing"/"selected.stl")

    def test_split_preserves_placed_geometry_and_remaps_marks(self):
        left, right = box(), box((3, 5, 7))
        vertices = np.concatenate([left.original + [-10, 0, 0], right.original + [9, 3, 8]])
        # Interleave faces to ensure remapping does not assume contiguous shells.
        faces = np.stack([left.faces, right.faces+len(left.original)], axis=1).reshape(-1, 3)
        parent = Part.load("shells.stl", vertices, faces).mirror(0).transform((15, 30, 20), (120, 90, 150), (5, -3))
        parent = replace(parent, bottom=4)
        unrelated = replace(box(), xy=(-30, 0))
        marks = [[0, .2, .3], [1, .1, .4], [len(faces)+2, .3, .2]]
        result, selected, (points, drains), changed = split_objects([parent, unrelated], {parent.id}, marks, marks)
        self.assertTrue(changed)
        self.assertEqual(len(result), 3)
        self.assertEqual(len(selected), 2)
        self.assertEqual(result[-1].id, unrelated.id)
        before = np.concatenate([world_vertices(p)[p.faces] for p in [parent, unrelated]])
        after = np.concatenate([world_vertices(p)[p.faces] for p in result])
        for source, target in zip(marks, points):
            a, u, v = source
            b = target[0]
            np.testing.assert_allclose(after[b], before[a], atol=3e-6)
            self.assertEqual(target[1:], [u, v])
        self.assertEqual(points, drains)
        for p in result[:2]:
            np.testing.assert_allclose(p.transform(p.angles, p.scale, p.xy).xyz, p.xyz, atol=2e-6)
        self.assertEqual(len(set(p.instance for p in result)), 3)
        self.assertFalse(split_objects([unrelated], {unrelated.id})[-1])

    def test_split_nonmanifold_edges_are_connected_but_vertex_touches_are_separate(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0, -1, 0], [-1, 0, 0], [-1, 1, 0]])
        # Three triangles share edge 0--1. The fourth only touches vertex 0.
        faces = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4], [0, 5, 6]], dtype="<u4")
        part = Part.load("nonmanifold", vertices, faces)
        self.assertEqual(shell_faces(part), [[0, 1, 2], [3]])
        other_a = replace(box(), group=12, xy=(30, 0))
        other_b = replace(box(), group=12, xy=(40, 0))
        selected_unsplit = replace(box(), xy=(-30, 0))
        result, selected, _, changed = split_objects([part, other_a, other_b, selected_unsplit], {part.id, selected_unsplit.id})
        self.assertTrue(changed)
        self.assertEqual(selected, [result[0].id, result[1].id, selected_unsplit.id])
        self.assertIs(result[2], other_a)
        self.assertIs(result[3], other_b)
        self.assertEqual([p.group for p in result[2:4]], [12, 12])

    def test_instances_preserve_other_groups_and_remove_loose_copies_first(self):
        original = box()
        grouped = replace(original, id="grouped", group=7, xy=(25, 0))
        mate = replace(box(), id="mate", group=7, xy=(35, 0))
        loose = replace(original, id="loose", xy=(-20, 0))
        parts = [original, grouped, mate, loose]
        marks = [[0, .1, .2], [12, .2, .3], [24, .3, .4], [36, .2, .2]]
        increased, _, (points, _) = set_instances(parts, original, 4, (150, 150, 100), marks)
        self.assertEqual(len(increased), 5)
        self.assertIsNone(increased[-1].group)
        self.assertIs(increased[1], grouped)
        self.assertIs(increased[2], mate)
        self.assertEqual(len(points), 5)
        reduced, _, (points, _) = set_instances(parts, original, 2, (150, 150, 100), marks)
        self.assertEqual([p.id for p in reduced], [original.id, grouped.id, mate.id])
        self.assertEqual([p.group for p in reduced], [None, 7, 7])
        self.assertEqual(len(points), 3)
        reduced, selected, (points, _) = set_instances(parts, original, 1, (150, 150, 100), marks)
        self.assertEqual([p.id for p in reduced], [original.id, mate.id])
        self.assertEqual([p.group for p in reduced], [None, None])
        self.assertEqual(selected, original.id)
        self.assertEqual(points, [[0, .1, .2], [12, .3, .4]])

    def test_instance_increase_decrease_marks_and_atomic_capacity_failure(self):
        original, other = box(), replace(box(), xy=(20, 20))
        marks = [[2, .2, .3], [14, .1, .2]]
        increased, selected, (points, drains) = set_instances([original, other], original, 4, (100, 100, 100), marks, marks)
        self.assertEqual(len(increased), 5)
        self.assertEqual(selected, original.id)
        self.assertEqual(len(points), 5)
        self.assertEqual(points, drains)
        check_layout(increased, (100, 100, 100))
        self.assertEqual(sum(p.instance == original.instance for p in increased), 4)
        template = increased[-1]
        reduced, selected, (points, _) = set_instances(increased, template, 1, (100, 100, 100), points, drains)
        self.assertEqual({p.id for p in reduced}, {template.id, other.id})
        self.assertEqual(selected, template.id)
        self.assertEqual(len(points), 2)
        with self.assertRaises(ValueError):
            set_instances([original], original, 3, (4, 6, 8))
        self.assertEqual(original.xy, (0, 0))
        for invalid in [0, -1, 1001, True, 1.5, "2", None]:
            with self.subTest(number=invalid), self.assertRaises(ValueError):
                set_instances([original], original, invalid, (100, 100, 100))
        with self.assertRaises(ValueError):
            set_instances([replace(original, group=1)], replace(original, group=1), 2, (100, 100, 100))


if __name__ == "__main__":
    unittest.main()
