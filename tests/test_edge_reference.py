"""A selected CAD edge is resolved from geometry after rebuilding the triangles."""
import json
from pathlib import Path
import sys
import unittest

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from cad_features import build_features
from edge_finish import _finish_mesh
from edge_reference import (MAX_EDGE_PICKS, capture_edge, capture_edge_set, checked_edge_reference, checked_edge_set,
                            resolve_edge, resolve_edge_set)


def feature(**changes):
    return dict(dict(plane="XY", shape="rectangle", operation="new", u=0., v=0., offset=0.,
                     width=24., height=16., depth=8.), **changes)


def edge_where(vertices, faces, predicate):
    for i, face in enumerate(faces):
        for j in range(3):
            if predicate(vertices[face[[j, (j+1) % 3]]]):
                return i, j
    raise AssertionError("Missing intended edge")


def endpoints(vertices, faces, face, edge):
    return vertices[faces[face, [edge, (edge+1) % 3]]]


def round_rim(x, z, radius):
    return lambda pair: (np.allclose(pair[:, 2], z)
                         and np.allclose(np.linalg.norm(pair[:, :2] - [x, 0.], axis=1), radius))


class EdgeReferenceTests(unittest.TestCase):
    def test_box_reference_tracks_changed_bounds_and_reindexed_mesh(self):
        vertices, faces = build_features([feature()])
        face, edge = edge_where(vertices, faces, lambda p: np.allclose(p[:, [0, 2]], [-12, 8]))
        reference = capture_edge(vertices, faces, face, edge)
        self.assertEqual(reference["kind"], "line")
        self.assertEqual(reference, checked_edge_reference(json.loads(json.dumps(reference))))

        resized = trimesh.Trimesh(*build_features([feature(width=30, height=28, depth=10)]), process=False).subdivide()
        permutation = np.arange(len(resized.vertices))[::-1]
        updated = resized.vertices[permutation], np.argsort(permutation)[resized.faces[::-1]]
        picked = endpoints(*updated, *resolve_edge(*updated, reference))
        np.testing.assert_allclose(picked[:, [0, 2]], [[-15, 10], [-15, 10]])
        self.assertNotEqual(picked[0, 1], picked[1, 1])

    def test_removed_corner_does_not_move_to_a_different_box_edge(self):
        original = build_features([feature()])
        reference = capture_edge(*original, *edge_where(*original, lambda p: np.allclose(p[:, [0, 2]], [-12, 8])))
        cut = feature(operation="difference", u=-12, width=4, height=20, offset=6, depth=5)
        rebuilt = build_features([feature(), cut])
        with self.assertRaisesRegex(ValueError, "исчезло или.*неоднозначно"):
            resolve_edge(*rebuilt, reference)

    def test_adjacent_chamfer_width_changes_one_end_of_the_referenced_edge(self):
        original = build_features([feature()])
        first = edge_where(*original, lambda p: np.allclose(p[:, [1, 2]], [-8, 8]))
        narrow = _finish_mesh(*original, *first, "chamfer", 1.)
        second = edge_where(*narrow, lambda p: np.allclose(p[:, [0, 2]], [-12, 8]))
        reference = capture_edge(*narrow, *second)
        wide = _finish_mesh(*original, *first, "chamfer", 3.)
        picked = endpoints(*wide, *resolve_edge(*wide, reference))
        np.testing.assert_allclose(picked[:, [0, 2]], [[-12, 8], [-12, 8]])
        np.testing.assert_allclose(sorted(picked[:, 1]), [-5, 8])

    def test_split_straight_edge_is_ambiguous(self):
        original = build_features([feature()])
        reference = capture_edge(*original, *edge_where(*original, lambda p: np.allclose(p[:, [0, 2]], [-12, 8])))
        notch = feature(operation="difference", u=-12, width=4, height=2, offset=6, depth=5)
        with self.assertRaisesRegex(ValueError, "исчезло или.*неоднозначно"):
            resolve_edge(*build_features([feature(), notch]), reference)

    def test_exterior_reference_resolves_separately_from_concentric_hole(self):
        def tube(inner, outer, height):
            mesh = trimesh.creation.annulus(r_min=inner, r_max=outer, height=height, sections=48)
            return mesh.vertices, mesh.faces

        original = tube(3., 7., 8.)
        inner = edge_where(*original, round_rim(0, 4, 3))
        outer = edge_where(*original, round_rim(0, 4, 7))
        references = capture_edge_set(*original, [inner, outer])
        self.assertNotIn("exterior", references[0])
        self.assertIs(references[1]["exterior"], True)
        rebuilt = tube(2., 8., 10.)
        for reference, radius in zip(references, [2., 8.]):
            with self.subTest(reference=reference):
                checked = checked_edge_reference(json.loads(json.dumps(reference)))
                self.assertTrue(round_rim(0, 5, radius)(endpoints(*rebuilt, *resolve_edge(*rebuilt, checked))))

    def test_round_rim_tracks_growing_diameter_and_top_face(self):
        first_hole = feature(shape="circle", operation="difference", u=-5, width=4, offset=-1, depth=15)
        second_hole = feature(shape="circle", operation="difference", u=5, width=3, offset=-1, depth=15)
        original = build_features([feature(), first_hole, second_hole])
        reference = capture_edge(*original, *edge_where(*original, round_rim(-5, 8, 2)))
        self.assertEqual(reference["kind"], "circle")
        self.assertEqual(reference, checked_edge_reference(json.loads(json.dumps(reference))))

        rebuilt = build_features([feature(width=28, depth=10), dict(first_hole, width=6), second_hole])
        new_edge = endpoints(*rebuilt, *resolve_edge(*rebuilt, reference))
        self.assertTrue(round_rim(-5, 10, 3)(new_edge))
        no_first_hole = build_features([feature(), second_hole])
        with self.assertRaisesRegex(ValueError, "исчезло или.*неоднозначно"):
            resolve_edge(*no_first_hole, reference)

    def test_group_deduplicates_triangles_on_one_line_and_segments_of_the_same_rim(self):
        box = trimesh.creation.box(extents=[10., 12., 14.]).subdivide()
        line = [(i, j) for i in range(len(box.faces)) for j in range(3)
                if np.allclose(endpoints(box.vertices, box.faces, i, j)[:, [0, 2]], [-5, 7])]
        self.assertGreater(len(line), 2)
        line_refs = capture_edge_set(box.vertices, box.faces, line)
        self.assertEqual(len(line_refs), 1)

        ring = trimesh.creation.annulus(r_min=3., r_max=7., height=8., sections=48)
        edge_a = edge_where(ring.vertices, ring.faces, lambda p: round_rim(0, 4, 3)(p) and np.all(p[:, 0] > 1))
        edge_b = edge_where(ring.vertices, ring.faces, lambda p: round_rim(0, 4, 3)(p) and np.all(p[:, 0] < -1))
        triangle_mesh = ring.vertices, ring.faces
        refs = [capture_edge(*triangle_mesh, *edge) for edge in (edge_a, edge_b)]
        self.assertEqual(len(capture_edge_set(*triangle_mesh, [edge_a, edge_b])), 1)
        self.assertNotEqual(refs[0]["radial"], refs[1]["radial"])
        self.assertEqual(checked_edge_set({"edge": refs[0]}), refs[:1])
        for invalid in [{"edges": refs}, {"edges": []}, {"edges": [refs[0]] * (MAX_EDGE_PICKS + 1)},
                        {"edge": refs[0], "edges": refs[:1]}]:
            with self.assertRaisesRegex(ValueError, "ссылка на ребро повреждена"):
                checked_edge_set(invalid)

    def test_repair_preview_returns_surviving_group_members_without_guessing(self):
        hole = feature(shape="circle", operation="difference", u=-5, width=4, offset=-1, depth=15)
        original = build_features([feature(), hole])
        line = edge_where(*original, lambda p: np.allclose(p[:, [0, 2]], [-12, 8]))
        rim = edge_where(*original, round_rim(-5, 8, 2))
        references = capture_edge_set(*original, [rim, line])
        rebuilt = build_features([feature(width=30)])
        with self.assertRaisesRegex(ValueError, "исчезло или.*неоднозначно"):
            resolve_edge_set(*rebuilt, references)
        [surviving] = resolve_edge_set(*rebuilt, references, allow_missing=True)
        np.testing.assert_allclose(endpoints(*rebuilt, *surviving)[:, [0, 2]], [[-15, 8], [-15, 8]])

    def test_rejects_bad_json_diagonal_open_mesh_and_removed_shell(self):
        mesh = trimesh.creation.box(extents=[10., 12., 14.])
        vertices, faces = mesh.vertices, mesh.faces
        diagonal = edge_where(vertices, faces, lambda points: np.count_nonzero(points[0] != points[1]) == 2)
        with self.assertRaisesRegex(ValueError, "геометрическое ребро"):
            capture_edge(vertices, faces, *diagonal)

        with self.assertRaisesRegex(ValueError, "замкнутая"):
            capture_edge(vertices, faces[:-1], 0, 0)
        distant = mesh.copy()
        distant.apply_translation([30, 0, 0])
        multiple = trimesh.util.concatenate((mesh, distant))
        reference = capture_edge(multiple.vertices, multiple.faces, 0, 0)
        with self.assertRaisesRegex(ValueError, "исчезло или.*неоднозначно"):
            resolve_edge(distant.vertices, distant.faces, reference)
        for payload in [
            None, dict(reference, version=True), dict(reference, normals=[[0., 0., 1.]] * 2),
            dict(reference, ends=[{"point": [0., 0., np.nan], "sides": [0, 0, 0]}] * 2),
        ]:
            with self.assertRaisesRegex(ValueError, "ссылка на ребро повреждена"):
                checked_edge_reference(payload)


if __name__ == "__main__":
    unittest.main()
