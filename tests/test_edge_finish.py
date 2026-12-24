"""CAD edge finishes operate on the posed part and preserve unaffected surfaces."""
from concurrent.futures import CancelledError
from dataclasses import replace
from math import pi
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part, world_vertices
from edge_finish import _finish_mesh, _finish_mesh_edges, edge_finish_plate
from mesh_boolean import origin


def mesh_part(mesh, name="Корпус"):
    return Part.load(name, mesh.vertices.copy(), mesh.faces.copy())


def box():
    return trimesh.creation.box(extents=[10., 12., 14.])


def lower_edge(mesh):
    for index, face in enumerate(mesh.faces):
        for edge in range(3):
            endpoints = mesh.vertices[face[[edge, (edge + 1) % 3]]]
            if np.allclose(endpoints[:, 1:], [-6., -7.]):
                return index, edge
    raise AssertionError("Missing test edge")


def picked_edges(mesh, predicate):
    return [(i, edge) for i, face in enumerate(mesh.faces) for edge in range(3)
            if predicate(mesh.vertices[face[[edge, (edge+1) % 3]]])]


class EdgeFinishTests(unittest.TestCase):
    def test_selected_segment_finishes_full_collinear_mesh_edge(self):
        mesh = box().subdivide()
        face, edge = lower_edge(mesh)
        vertices, faces = _finish_mesh(mesh.vertices, mesh.faces, face, edge, "chamfer", 1.)
        finished = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(finished.is_volume)
        self.assertAlmostEqual(finished.volume, 1680. - 10. / 2)

    def test_chamfer_and_fillet_on_a_rotated_scaled_part(self):
        mesh = box()
        part = replace(mesh_part(mesh).transform((0, 0, 37), (150, 100, 125), (13, -9)),
                       bottom=3., settings={"brightness": 80})
        face, edge = lower_edge(mesh)
        posed = world_vertices(part)
        length = 15.
        original_volume = length * 12 * 17.5
        for operation, area, volume_tolerance in [
            ("chamfer", .5, 1e-4),
            ("fillet", 1 - pi/4, .02),
        ]:
            with self.subTest(operation=operation):
                (finished,), selection, _ = edge_finish_plate(
                    [part], part, face, edge, operation, 1., [], [])
                coords = world_vertices(finished)
                result = trimesh.Trimesh(coords, finished.faces, process=False)
                self.assertTrue(result.is_volume)
                self.assertEqual(selection, [part.id])
                self.assertEqual((finished.angles, finished.scale, finished.settings),
                                 (part.angles, part.scale, part.settings))
                np.testing.assert_allclose(coords.min(axis=0), posed.min(axis=0), atol=2e-6)
                np.testing.assert_allclose(coords.max(axis=0), posed.max(axis=0), atol=2e-6)
                self.assertAlmostEqual(result.volume, original_volume - length * area, delta=volume_tolerance)
                rotation = trimesh.transformations.euler_matrix(*np.radians(part.angles))[:3, :3]
                aligned = (coords - origin(part)) @ rotation
                for target in [[-6., -7.75], [-5., -8.75]]:
                    self.assertLess(np.min(np.linalg.norm(aligned[:, 1:] - target, axis=1)), 2e-6)

    def test_unrelated_shell_and_existing_marks_are_preserved(self):
        mesh = box()
        separate = trimesh.creation.box(extents=[3, 5, 2])
        separate.apply_translation([25, 4, 2])
        combined = trimesh.util.concatenate((mesh, separate))
        part = mesh_part(combined)
        neighbor = mesh_part(box(), "Сосед")
        face, edge = lower_edge(mesh)
        source_face = len(mesh.faces)
        points = [[source_face, .25, .4, .45], [len(part.faces), .3, .2]]
        expected_point = np.array([.35, .25, .4]) @ world_vertices(part)[part.faces[source_face]]
        vertices, faces = _finish_mesh(combined.vertices, combined.faces, face, edge, "chamfer", 1.)
        np.testing.assert_array_equal(vertices[:len(separate.vertices)], separate.vertices)
        np.testing.assert_array_equal(faces[:len(separate.faces)], separate.faces)
        result, _, (contacts, _, _) = edge_finish_plate(
            [part, neighbor], part, face, edge, "chamfer", 1., points, [])
        self.assertIs(result[1], neighbor)
        self.assertEqual(len(contacts), 2)
        finished = result[0]
        self.assertEqual(contacts[1], [len(finished.faces), .3, .2])
        index, u, v, strength = contacts[0]
        self.assertEqual(strength, .45)
        actual = np.array([1-u-v, u, v]) @ world_vertices(finished)[finished.faces[index]]
        np.testing.assert_allclose(actual, expected_point, atol=2e-6)

    def test_rejects_diagonal_open_mesh_and_excessive_radius_without_mutation(self):
        mesh = box()
        part = mesh_part(mesh)
        vertices, faces = part.xyz.copy(), part.faces.copy()
        diagonal = next((i, j) for i, face in enumerate(mesh.faces) for j in range(3)
                        if np.count_nonzero(mesh.vertices[face[j]] - mesh.vertices[face[(j+1) % 3]]) == 2)
        with self.assertRaisesRegex(ValueError, "геометрическое ребро"):
            edge_finish_plate([part], part, *diagonal, "chamfer", 1., [], [])
        face, edge = lower_edge(mesh)
        with self.assertRaisesRegex(ValueError, "меньший размер"):
            edge_finish_plate([part], part, face, edge, "fillet", 100., [], [])
        opened = replace(part, faces=part.faces[:-1])
        with self.assertRaisesRegex(ValueError, "замкнутая"):
            edge_finish_plate([opened], opened, face, edge, "chamfer", 1., [], [])
        np.testing.assert_array_equal(part.xyz, vertices)
        np.testing.assert_array_equal(part.faces, faces)

    def test_inner_cavity_is_kept_and_cannot_be_cut_open_accidentally(self):
        exterior = box()
        hole = trimesh.creation.box(extents=[5, 1, 1])
        hole.apply_translation([0, -4.8, -5.8])
        hole.invert()
        mesh = trimesh.util.concatenate((exterior, hole))
        face, edge = lower_edge(exterior)
        vertices, faces = _finish_mesh(mesh.vertices, mesh.faces, face, edge, "chamfer", 1.)
        np.testing.assert_array_equal(vertices[:len(hole.vertices)], hole.vertices)
        np.testing.assert_array_equal(faces[:len(hole.faces)], hole.faces)
        with self.assertRaisesRegex(ValueError, "пересекает соседнюю оболочку"):
            _finish_mesh(mesh.vertices, mesh.faces, face, edge, "chamfer", 2.)

    def test_exterior_rim_finishes_the_whole_cylinder_cap(self):
        sections, radius = 48, 5.
        mesh = trimesh.creation.cylinder(radius=radius, height=8., sections=sections)
        face, edge = picked_edges(mesh, lambda p: np.allclose(p[:, 2], 4)
                                  and np.allclose(np.linalg.norm(p[:, :2], axis=1), radius))[0]
        area = sections * radius**2 * np.sin(2 * pi / sections) / 2
        apothem = radius * np.cos(pi / sections)
        for operation, first, second, delta in [
            ("chamfer", .5, 1/3, 1e-4),
            ("fillet", 1-pi/4, 5/3-pi/2, .02),
        ]:
            with self.subTest(operation=operation):
                vertices, faces = _finish_mesh(mesh.vertices, mesh.faces, face, edge, operation, 1.)
                result = trimesh.Trimesh(vertices, faces, process=False)
                self.assertTrue(result.is_volume)
                expected_loss = area * (2 * first / apothem - second / apothem**2)
                self.assertAlmostEqual(mesh.volume - result.volume, expected_loss, delta=delta)
                for z, expected in [(4, radius * (1 - 1/apothem)), (-4, radius)]:
                    section = vertices[np.isclose(vertices[:, 2], z), :2]
                    radii = np.linalg.norm(section, axis=1)
                    self.assertEqual(np.count_nonzero(np.isclose(radii, expected)), sections)
                    self.assertAlmostEqual(radii.max(), expected, places=6)
        with self.assertRaisesRegex(ValueError, "не помещается на круглой кромке"):
            _finish_mesh(mesh.vertices, mesh.faces, face, edge, "chamfer", radius)

    def test_round_hole_finishes_the_whole_picked_rim_only(self):
        sections = 48
        mesh = trimesh.creation.annulus(r_min=3., r_max=7., height=8., sections=sections)
        part = mesh_part(mesh).transform((19, 33, 17), (100, 100, 100), (7, -5))
        face, edge = next((i, j) for i, face in enumerate(mesh.faces) for j in range(3)
                          if np.allclose(mesh.vertices[face[[j, (j+1) % 3]], 2], 4)
                          and np.allclose(np.linalg.norm(mesh.vertices[face[[j, (j+1) % 3]], :2], axis=1), 3))
        apothem = 3. * np.cos(pi / sections)
        area = sections * 9. * np.sin(2 * pi / sections) / 2
        rotation = trimesh.transformations.euler_matrix(*np.radians(part.angles))[:3, :3]
        for operation, first, second, delta in [
            ("chamfer", .5, 1/3, 1e-4),
            ("fillet", 1-pi/4, 5/3-pi/2, .02),
        ]:
            with self.subTest(operation=operation):
                (finished,), _, _ = edge_finish_plate([part], part, face, edge, operation, 1., [], [])
                local = (world_vertices(finished) - origin(part)) @ rotation
                result = trimesh.Trimesh(local, finished.faces, process=False)
                self.assertTrue(result.is_volume)
                expected = area * (2 * first / apothem + second / apothem**2)
                self.assertAlmostEqual(mesh.volume - result.volume, expected, delta=delta)
                for z, radius in [(4, 3 * (1 + 1/apothem)), (-4, 3)]:
                    section = local[np.isclose(local[:, 2], z, atol=1e-6)]
                    radii = np.linalg.norm(section[:, :2], axis=1)
                    self.assertEqual(np.count_nonzero(np.isclose(radii, radius)), sections)
                    self.assertAlmostEqual(radii.min(), radius, delta=2e-6)
        with self.assertRaisesRegex(ValueError, "не помещается на ободе"):
            edge_finish_plate([part], part, face, edge, "chamfer", 5., [], [])

    def test_saved_round_rim_rejects_nonuniform_scale_in_its_plane(self):
        mesh = trimesh.creation.annulus(r_min=3., r_max=7., height=8., sections=48)
        face, edge = picked_edges(mesh, lambda p: np.allclose(p[:, 2], 4)
                                  and np.allclose(np.linalg.norm(p[:, :2], axis=1), 3))[0]
        part = mesh_part(mesh).transform((0, 0, 0), (150, 100, 120), (0, 0))
        with self.assertRaisesRegex(ValueError, "обод не образует круглого цилиндрического отверстия"):
            edge_finish_plate([part], part, face, edge, "chamfer", 1., [], [])
        self.assertIsNone(part.history)
        np.testing.assert_array_equal(part.faces, mesh.faces)

        # A scale along the hole axis leaves the circular profile in plane valid.
        axial = part.transform((0, 0, 0), (150, 150, 120), (0, 0))
        (finished,), _, _ = edge_finish_plate([axial], axial, face, edge, "chamfer", 1., [], [])
        cap = finished.xyz[np.isclose(finished.xyz[:, 2], finished.xyz[:, 2].max())]
        self.assertAlmostEqual(np.linalg.norm(cap[:, :2], axis=1).min(), 4.5 + 1/np.cos(pi / 48), places=5)

    def test_invalid_saved_rim_rejects_group_before_any_occt_build(self):
        straight = box()
        hole = trimesh.creation.annulus(r_min=3., r_max=7., height=8., sections=48)
        rim_face, rim_edge = picked_edges(hole, lambda p: np.allclose(p[:, 2], 4)
                                         and np.allclose(np.linalg.norm(p[:, :2], axis=1), 3))[0]
        hole.apply_scale([1.5, 1., 1.])
        hole.apply_translation([25, 0, 0])
        mesh = trimesh.util.concatenate([straight, hole])
        picks = [lower_edge(straight), (rim_face + len(straight.faces), rim_edge)]
        with patch("edge_finish._finish_cad_edges") as occt:
            with self.assertRaisesRegex(ValueError, "обод не образует круглого цилиндрического отверстия"):
                _finish_mesh_edges(mesh.vertices, mesh.faces, picks, "chamfer", 1., ["line", "circle"])
            occt.assert_not_called()

    def test_round_hole_leaves_neighboring_hole_in_the_same_face(self):
        import manifold3d as mf

        drill = mf.Manifold.cylinder(10, 3, circular_segments=48, center=True)
        original = (mf.Manifold.cube((22, 14, 8), True)
                    - drill.translate((-5, 0, 0)) - drill.translate((5, 0, 0))).to_mesh64()
        vertices, faces = original.vert_properties[:, :3], original.tri_verts
        left, right = np.array([-5., 0.]), np.array([5., 0.])
        face, edge = next((i, j) for i, face in enumerate(faces) for j in range(3)
                          if np.allclose(vertices[face[[j, (j+1) % 3]], 2], 4)
                          and np.allclose(np.linalg.norm(vertices[face[[j, (j+1) % 3]], :2] - left, axis=1), 3))
        finished, _ = _finish_mesh(vertices, faces, face, edge, "fillet", 1.)
        cap = finished[np.isclose(finished[:, 2], 4.)][:, :2]
        self.assertAlmostEqual(np.linalg.norm(cap - right, axis=1).min(), 3.)
        self.assertAlmostEqual(np.linalg.norm(cap - left, axis=1).min(), 3 + 1/np.cos(pi / 48))

    def test_adjacent_edges_build_one_corner_and_one_history_step(self):
        mesh = box()
        part = mesh_part(mesh)
        picks = [picked_edges(mesh, lambda p: np.allclose(p[:, [axis, 2]], [side, 7.]))[0]
                 for axis, side in [(0, -5.), (1, -6.)]]
        gui = [dict(face=face, edge=edge) for face, edge in picks]
        for operation, expected, tolerance in [
                ("chamfer", 1680. - (10. + 12.) / 2 + 1 / 3, 1e-5),
                ("fillet", 1675.3684458544249, .02)]:
            with self.subTest(operation=operation):
                (finished,), _, _ = edge_finish_plate(
                    [part], part, None, None, operation, 1., [], [], picks=gui)
                self.assertEqual(finished.history.tip, 1)
                self.assertEqual(len(finished.history.steps), 2)
                self.assertEqual(len(finished.history.steps[1]["edges"]), 2)
                result = trimesh.Trimesh(finished.xyz, finished.faces, process=False)
                self.assertTrue(result.is_volume)
                np.testing.assert_allclose(result.extents, [10., 12., 14.])
                self.assertAlmostEqual(result.volume, expected, delta=tolerance)

    def test_distinct_shells_are_finished_together_and_unselected_shell_is_unchanged(self):
        first = box()
        second, third = first.copy(), first.copy()
        second.apply_translation([20, 0, 0])
        third.apply_translation([40, 0, 0])
        mesh = trimesh.util.concatenate([first, second, third])
        face, edge = lower_edge(first)
        picks = [(face, edge), (face+len(first.faces), edge)]
        vertices, faces = _finish_mesh_edges(mesh.vertices, mesh.faces, picks, "chamfer", 1.)
        np.testing.assert_array_equal(vertices[:len(third.vertices)], third.vertices)
        np.testing.assert_array_equal(faces[:len(third.faces)], third.faces)
        result = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(result.is_volume)
        self.assertAlmostEqual(result.volume, 1680. * 3 - 10.)

    def test_two_rims_and_a_straight_edge_work_in_one_group(self):
        import manifold3d as mf

        drill = mf.Manifold.cylinder(10, 3, circular_segments=48, center=True)
        body = (mf.Manifold.cube((22, 14, 8), True)
                - drill.translate((-5, 0, 0)) - drill.translate((5, 0, 0)))
        data = body.to_mesh64()
        mesh = trimesh.Trimesh(data.vert_properties[:, :3], data.tri_verts, process=False)
        picks = [picked_edges(mesh, lambda p: np.allclose(p[:, 2], 4)
                              and np.allclose(np.linalg.norm(p[:, :2] - [x, 0], axis=1), 3))[0]
                 for x in (-5, 5)]
        picks.append(picked_edges(mesh, lambda p: np.allclose(p[:, [1, 2]], [-7, 4]))[0])
        xyz, faces = _finish_mesh_edges(mesh.vertices, mesh.faces, picks, "chamfer", 1.)
        result = trimesh.Trimesh(xyz, faces, process=False)
        self.assertTrue(result.is_volume)
        cap = xyz[np.isclose(xyz[:, 2], 4)][:, :2]
        for x in (-5, 5):
            self.assertAlmostEqual(np.linalg.norm(cap - [x, 0], axis=1).min(), 3 + 1/np.cos(pi / 48))
        low_side = xyz[np.isclose(xyz[:, 1], -7)]
        self.assertAlmostEqual(low_side[:, 2].max(), 3.)

    def test_group_rejects_diagonal_and_overlapping_rims_without_updating_part(self):
        mesh = trimesh.creation.annulus(r_min=3., r_max=12., height=4., sections=48)
        part = mesh_part(mesh)
        circles = [picked_edges(mesh, lambda p: np.allclose(p[:, 2], z)
                                 and np.allclose(np.linalg.norm(p[:, :2], axis=1), 3.))[0] for z in (-2, 2)]
        diagonal = picked_edges(mesh, lambda p: np.allclose(p[:, 2], 2)
                                and np.isclose(np.linalg.norm(p[0, :2]), 3)
                                and np.isclose(np.linalg.norm(p[1, :2]), 12))[0]
        with self.assertRaisesRegex(ValueError, "геометрическое ребро"):
            edge_finish_plate([part], part, None, None, "chamfer", 1., [], [],
                              picks=[dict(face=face, edge=edge) for face, edge in [circles[0], diagonal]])
        with self.assertRaisesRegex(ValueError, "обод"):
            edge_finish_plate([part], part, None, None, "chamfer", 3., [], [],
                              picks=[dict(face=face, edge=edge) for face, edge in circles])
        self.assertIsNone(part.history)
        np.testing.assert_array_equal(part.faces, mesh.faces)

    def test_guardrails_for_cancel_and_large_mesh(self):
        mesh = box()
        part = mesh_part(mesh)
        face, edge = lower_edge(mesh)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(CancelledError):
            edge_finish_plate([part], part, face, edge, "fillet", 1., [], [], cancel=cancelled)
        with patch("edge_finish.MAX_MODEL_FACES", 1):
            with self.assertRaisesRegex(ValueError, "слишком много граней"):
                edge_finish_plate([part], part, face, edge, "fillet", 1., [], [])
        with patch("edge_finish.TIME_LIMIT", 0):
            with self.assertRaisesRegex(ValueError, "слишком много времени"):
                edge_finish_plate([part], part, face, edge, "fillet", 1., [], [])


if __name__ == "__main__":
    unittest.main()
