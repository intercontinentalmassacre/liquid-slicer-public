import sys
import unittest
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from build_plate import Part, world_vertices
from repair_triangle import append_triangle, triangle_for_edges


def opened_box():
    box = trimesh.creation.box(extents=[8, 8, 8])
    index = np.flatnonzero(box.face_normals[:, 2] > 0)[0]
    removed = box.faces[index].tolist()
    vertices, faces = box.vertices.copy(), np.delete(box.faces, index, axis=0).astype("<u4")
    return vertices, faces, removed


class RepairTriangle(unittest.TestCase):
    def test_can_fill_a_four_edge_opening_in_two_steps(self):
        box = trimesh.creation.box(extents=[8, 8, 8])
        top = box.faces[box.face_normals[:, 2] > 0]
        part = Part.load("Открытая", box.vertices, box.faces[box.face_normals[:, 2] < .1].astype("<u4"))
        first = top[0].tolist()
        second = top[1].tolist()
        diagonal = set(first) & set(second)
        outside = next(v for v in first if v not in diagonal)
        draft = triangle_for_edges(part, [[v, outside] for v in sorted(diagonal)])
        (half,), _ = append_triangle([part], part, draft, [], [], [])
        self.assertFalse(trimesh.Trimesh(half.xyz, half.faces, process=False).is_watertight)
        outside = next(v for v in second if v not in diagonal)
        draft = triangle_for_edges(half, [[outside, v] for v in sorted(diagonal)])
        (closed,), _ = append_triangle([half], half, draft, [], [], [])
        body = trimesh.Trimesh(closed.xyz, closed.faces, process=False)
        self.assertTrue(body.is_watertight)
        self.assertTrue(body.is_winding_consistent)

    def test_fill_preserves_placement_and_anchors_on_both_parts(self):
        vertices, faces, (a, b, c) = opened_box()
        part = Part.load("Открытая", vertices, faces).mirror(0).transform((17, 7, 45), (111, 89, 105), (12, 4))
        following = Part.load("Остальная", vertices, faces)
        patch = triangle_for_edges(part, [[a, b], [c, a]])
        self.assertIn(patch, ([a, c, b], [c, b, a], [b, a, c]))
        end = len(faces)
        points = [[0, .3, .5], [end+1, .2, .4, .67]]
        drains = [[end+2, .4, .2, 1, 2, 3]]
        links = [dict(kind="branch", source=[1, .4, .4], target=points[1][:3], targetAt=.8)]
        result, marks = append_triangle([part, following], part, patch, points, drains, links)
        updated, later = result
        self.assertIs(later, following)
        self.assertNotEqual(updated.instance, part.instance)
        np.testing.assert_array_equal(updated.faces[:-1], part.faces)
        np.testing.assert_array_equal(world_vertices(updated), world_vertices(part))
        new_points, new_drains, new_links = marks
        self.assertEqual(new_points, [[0, .3, .5], [end+2, .2, .4, .67]])
        self.assertEqual(new_drains, [[end+3, .4, .2, 1, 2, 3]])
        self.assertEqual(new_links, [{**links[0], "target":new_points[1][:3]}])
        body = trimesh.Trimesh(updated.xyz, updated.faces, process=False)
        self.assertTrue(body.is_watertight)
        self.assertTrue(body.is_winding_consistent)

    def test_rejects_duplicate_non_boundary_and_opposite_winding(self):
        vertices, faces, (a, b, c) = opened_box()
        part = Part.load("Закрытая", vertices, np.vstack((faces, [a, b, c])).astype("<u4"))
        with self.assertRaisesRegex(ValueError, "уже есть"):
            triangle_for_edges(part, [[a, b], [b, c]])
        d = next(vertex for vertex in range(len(vertices)) if vertex not in (a, b, c)
                 and sum(a in face and vertex in face for face in faces) == 2)
        part = Part.load("Открытая", vertices, faces)
        with self.assertRaisesRegex(ValueError, "должны быть открытыми"):
            triangle_for_edges(part, [[a, b], [a, d]])
        bad = faces.copy()
        owner = next(i for i, face in enumerate(bad) if a in face and b in face)
        bad[owner] = bad[owner, ::-1]
        part = Part.load("Несогласованная", vertices, bad)
        with self.assertRaisesRegex(ValueError, "не согласованы"):
            triangle_for_edges(part, [[a, b], [b, c]])

    def test_rejects_pinched_vertices_and_contacts_with_other_faces(self):
        vertices, faces, (a, b, c) = opened_box()
        midpoint = vertices[[a, b, c]].mean(axis=0)
        cases = [
            ([[0, 0, 5], [1, 0, 5]], [a, 8, 9], "неоднозначное"),
            ([midpoint+[-1, 0, 0], midpoint+[1, 0, 0], midpoint+[0, 1, 0]],
             [8, 9, 10], "пересекает"),
            ([midpoint+[-1, 0, -1], midpoint+[1, 0, -1], midpoint+[0, 0, 1]],
             [8, 9, 10], "пересекает"),
            ([midpoint, midpoint+[1, 0, 1], midpoint+[0, 1, 1]],
             [8, 9, 10], "пересекает"),
        ]
        for extra, face, error in cases:
            with self.subTest(extra=extra):
                part = Part.load("Открытая", np.vstack((vertices, extra)), np.vstack((faces, face)).astype("<u4"))
                with self.assertRaisesRegex(ValueError, error):
                    triangle_for_edges(part, [[a, b], [b, c]])


if __name__ == "__main__":
    unittest.main()
