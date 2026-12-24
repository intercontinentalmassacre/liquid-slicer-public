import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))

from build_plate import LayoutCollision, Part, check_layout, combined, world_vertices
from geometry_diagnostics import edit_faces, enclosed_regions, repair_candidates, solid, thin_walls
import resin_editor


def part(name, mesh):
    return Part.load(name, mesh.vertices.copy(), mesh.faces.astype('<u4'))


def read_stl(path):
    mesh = trimesh.load_mesh(path, file_type='stl', process=False)
    mesh.merge_vertices()
    return mesh.vertices, mesh.faces


class Diagnostics(unittest.TestCase):
    def test_thin_walls_respect_mm_threshold_source_faces_and_open_meshes(self):
        thin = part("Тонкая", trimesh.creation.box(extents=[10, 10, .6]))
        thick = part("Толстая", trimesh.creation.box(extents=[10, 10, 3]))
        open_mesh = trimesh.creation.box(extents=[3, 3, .4])
        open_mesh.update_faces(np.arange(len(open_mesh.faces)) != 0)
        opened = part("Открытая", open_mesh)
        parts = [thick, thin, opened]
        xyz, faces = combined(parts)[:2]
        issues, unchecked = thin_walls(parts, xyz, faces, 1., {p.id for p in parts})
        self.assertEqual(unchecked, [opened.name])
        self.assertEqual(len(issues), 4)
        for face, thickness in issues:
            self.assertGreaterEqual(face, len(thick.faces))
            self.assertLess(face, len(thick.faces) + len(thin.faces))
            self.assertAlmostEqual(thickness, .6, places=5)
        self.assertEqual(thin_walls(parts, xyz, faces, .5, {thin.id}), ([], []))

    def test_ring_and_cylinder_collide_only_at_the_ring_wall(self):
        ring = part("Кольцо", trimesh.creation.annulus(3, 5, height=4, sections=36))
        pin = part("Цилиндр", trimesh.creation.cylinder(2, height=4, sections=36))
        check_layout([ring, pin], (30, 30, 15))
        pin = pin.transform((0, 0, 37), 100, (3, 0))
        with self.assertRaises(LayoutCollision) as ctx:
            check_layout([ring, pin], (30, 30, 15))
        hit, = ctx.exception.regions
        self.assertEqual(hit['parts'], [ring.id, pin.id])
        self.assertTrue(hit['edges'])
        np.testing.assert_allclose([hit['min'][0], hit['max'][0]], [2.31, 5], atol=.1)

    def test_contains_entire_part_and_allows_contact_at_edges(self):
        a = part('a', trimesh.creation.box(extents=[8, 8, 8]))
        b = part('b', trimesh.creation.box(extents=[2, 2, 2]))
        with self.assertRaises(LayoutCollision):
            check_layout([a, b], (30, 30, 15))
        check_layout([a, b.transform((0, 0, 0), 100, (5, 0))], (30, 30, 15))

    def test_flags_a_transverse_intersection_and_a_separate_shell(self):
        vertices = np.array([[-2, -2, 0], [2, -2, 0], [0, 2, 0],
                             [-1, 0, -1], [1, 0, -1], [0, 0, 1]], dtype=float)
        p = Part.load('a', vertices, np.array([[0, 1, 2], [3, 4, 5]], dtype='<u4'))
        issues = repair_candidates(p, 12)
        self.assertEqual(issues[0]['faces'], [12, 13])
        self.assertEqual(issues[1]['faces'], [13])

    def test_flip_keeps_positions_and_delete_reindexes_marks(self):
        a = part('a', trimesh.creation.box(extents=[8, 8, 8]))
        b = part('b', trimesh.creation.box(extents=[2, 2, 2]))
        marks = [[0, .2, .1], [1, .3, .4], [12, .2, .1]]
        drains = [[0, .2, .1, 1., 2., 3.]]
        flipped, (points, changed_drains, _) = edit_faces([a, b], a, [0], "flip", marks, drains, [])
        np.testing.assert_allclose(world_vertices(flipped[0]), world_vertices(a))
        self.assertEqual(points[0], [0, .1, .2])
        self.assertEqual(changed_drains[0], [0, .1, .2, 2., 1., -3.])
        deleted, (points, changed_drains, _) = edit_faces([a, b], a, [0], "delete", marks, drains, [])
        self.assertEqual(len(deleted[0].faces), len(a.faces)-1)
        self.assertEqual(points, [[0, .3, .4], [11, .2, .1]])
        self.assertEqual(changed_drains, [])

    def test_face_edit_metadata_can_be_sent_to_webkit(self):
        mesh = trimesh.creation.box(extents=[8, 8, 8])
        a = Part.load("a", mesh.vertices.astype("<f4"), mesh.faces.astype("<u4"))
        for operation in ("delete", "flip"):
            with self.subTest(operation=operation):
                (edited,), _ = edit_faces([a], a, [0], operation, [], [], [])
                payload = json.dumps(dict(size=edited.size, baseSize=edited.base_size, xy=edited.xy, bottom=edited.bottom))
                self.assertEqual(json.loads(payload), dict(size=[8., 8., 8.], baseSize=[8., 8., 8.], xy=[0., 0.], bottom=0.))

    def test_detects_imported_negative_shell_but_not_a_open_tube(self):
        outer = trimesh.creation.box(extents=[10]*3)
        inner = trimesh.creation.box(extents=[4]*3)
        inner.invert()
        stray = trimesh.creation.box(extents=[2]*3)
        stray.invert()
        stray.apply_translation([-8, 0, 0])
        p = part('closed', trimesh.util.concatenate([outer, inner, stray]))
        ring = part('open', trimesh.creation.annulus(3, 5, height=5))
        ring = ring.transform((0, 0, 0), 100, (12, 0))
        parts = [p, ring]
        xyz, faces, _ = combined(parts)
        regions, unknown = enclosed_regions(parts, xyz, faces, [0, 0], [], .5, 2., 6., False, None, None)
        self.assertEqual(unknown, [])
        cavity, = regions
        self.assertEqual(cavity['part'], p.id)
        self.assertAlmostEqual(cavity['volume'], 64)

    @unittest.skipUnless((ROOT/'target/debug/liquid-slicer-engine').exists(), 'requires the local engine')
    def test_native_cutters_distinguish_shallow_deep_and_auto_drain(self):
        p = part('box', trimesh.creation.box(extents=[14]*3))
        xyz, faces, _ = combined([p])
        marks = [dict(point=[0., 0., -7.], normal=[0., 0., 1.])]
        native = SimpleNamespace(job_directory=resin_editor.job_directory, write_stl=resin_editor.write_stl,
                                 run_job=resin_editor.run_job)
        with patch.object(resin_editor, 'APP', ROOT/'target/debug'):
            for depth, auto, expected in [(1.2, False, 1), (5., False, 0), (5., True, 0)]:
                with self.subTest(depth=depth, auto=auto):
                    result, unknown = enclosed_regions([p], xyz, faces, [2.], [] if auto else marks,
                                                       .5, 2., depth, auto, native, read_stl)
                    self.assertEqual(unknown, [])
                    self.assertEqual(len(result), expected)

    @unittest.skipUnless((ROOT/'target/debug/liquid-slicer-engine').exists(), 'requires the local engine')
    def test_pentagonal_drain_preview_and_matching_plug(self):
        p = part('box', trimesh.creation.box(extents=[10]*3))
        xyz, faces, _ = combined([p])
        face = next(i for i, ids in enumerate(faces) if (xyz[ids, 2] == 5).all())
        marks = resin_editor.drain_data(xyz, faces, [[face, .3, .3]], geometry=dict(sides=5, rotation=17))
        editor = resin_editor.ResinEditor()
        depth, diameter, clearance = 3., 3., .15
        args = (xyz, faces, marks, 0, {}, 0., .5, diameter, depth, None, False)
        with patch.object(resin_editor, 'APP', ROOT/'target/debug'):
            preview, _ = editor.prepare_drain_part(*args)
            plug = editor.prepare_drain_part(*args, plug=True, clearance=clearance)

        polygon_area_factor = 5 * np.sin(2*np.pi/5) / 2
        radius = diameter / 2
        removed = solid(xyz, faces).volume() - solid(*preview).volume()
        self.assertAlmostEqual(removed, polygon_area_factor * radius**2 * depth, places=4)
        fitted_radius = radius - clearance / np.cos(np.pi/5)
        self.assertAlmostEqual(solid(*plug).volume(), polygon_area_factor * fitted_radius**2 * depth, places=4)

    @unittest.skipUnless((ROOT/'target/debug/liquid-slicer-engine').exists(), 'requires the local engine')
    def test_drills_through_existing_closed_shell_and_fits_polygon_plug(self):
        from unittest.mock import MagicMock

        outer = trimesh.creation.box(extents=[10]*3)
        inner = trimesh.creation.box(extents=[4]*3)
        inner.invert()
        p = part('closed', trimesh.util.concatenate([outer, inner]))
        xyz, faces, _ = combined([p])
        marker = dict(point=[0., 0., 5.], normal=[0., 0., -1.],
                      sides=4, rotation=30, tip_diameter=3., through=True)
        native = SimpleNamespace(job_directory=resin_editor.job_directory, write_stl=resin_editor.write_stl,
                                 run_job=resin_editor.run_job)
        with patch.object(resin_editor, 'APP', ROOT/'target/debug'):
            result, unknown = enclosed_regions([p], xyz, faces, [0.], [marker],
                                               .5, 2., .1, False, native, read_stl)
            self.assertEqual((result, unknown), ([], []))
            editor = MagicMock()
            editor.read_support_mesh.side_effect = read_stl
            nominal = resin_editor.ResinEditor.prepare_drain_part(
                editor, xyz, faces, [marker], 0, {}, 0., .5, 2., .1, None, False, plug=True)
            fitted = resin_editor.ResinEditor.prepare_drain_part(
                editor, xyz, faces, [marker], 0, {}, 0., .5, 2., .1, None, False, plug=True, clearance=.1)
            fitted_mesh = trimesh.Trimesh(*fitted, process=False)
            self.assertLess(fitted_mesh.volume, trimesh.Trimesh(*nominal, process=False).volume)
            self.assertEqual(len(solid(*fitted).decompose()), 2)


if __name__ == '__main__':
    unittest.main()
