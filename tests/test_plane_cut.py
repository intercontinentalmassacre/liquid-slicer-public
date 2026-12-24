import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import primitive, world_vertices
from plane_cut import cut_mesh, cut_plate


class PlaneCutTests(unittest.TestCase):
    def setUp(self):
        self.cube = primitive("cube", [20, 20, 20])
        self.plane = dict(tilt=0, azimuth=0, offset=0, centers=[[0, 0]],
                          diameter=4, depth=3, clearance=.2)

    def test_connector_solids_and_clearance(self):
        areas = [32*r*r*np.sin(np.pi/32) for r in (2, 2.2)]
        pin, socket = areas[0]*3, areas[1]*3.2
        for kind, expected in [('none', [4000, 4000]), ('plug', [4000+pin, 4000-socket]),
                               ('pockets', [4000-socket]*2), ('dowel', [4000-socket]*2+[2*pin])]:
            with self.subTest(kind=kind):
                pieces = cut_mesh(self.cube, dict(self.plane, connector=kind))
                solids = [trimesh.Trimesh(p.xyz, p.faces, process=False) for p in pieces]
                self.assertTrue(all(s.is_volume for s in solids))
                np.testing.assert_allclose([s.volume for s in solids], expected, atol=.001)

    def test_individual_sizes_in_pins_and_matching_pockets(self):
        markers = [dict(center=[-4, 0], diameter=5, depth=2),
                   dict(center=[4, 0], diameter=2, depth=4)]
        for kind in ('plug', 'pockets', 'dowel'):
            with self.subTest(kind=kind):
                lower, upper, *pins = cut_mesh(self.cube, dict(self.plane, connector=kind, pins=markers))
                for i, m in enumerate(markers):
                    r, d = m['diameter']/2, m['depth']
                    for part, radius, levels in [(upper, r+.2, [0, d+.2]),
                                                 (lower, r if kind=='plug' else r+.2,
                                                  [0, d] if kind=='plug' else [-d-.2, 0])]:
                        verts = part.original
                        ring = np.isclose(np.linalg.norm(verts[:, :2]-m['center'], axis=1), radius)
                        np.testing.assert_allclose([verts[ring, 2].min(), verts[ring, 2].max()], levels)
                    if kind == 'dowel':
                        np.testing.assert_allclose(pins[i].size, [2*r, 2*r, 2*d])

    def test_polygon_connectors_have_clearance_at_each_flat(self):
        for profile, sides in [('square', 4), ('hex', 6)]:
            angles = (2*np.arange(sides)+1)*np.pi/sides
            normals = np.column_stack((np.cos(angles), np.sin(angles)))
            for kind in ('plug', 'pockets', 'dowel'):
                with self.subTest(profile=profile, kind=kind):
                    pieces = cut_mesh(self.cube, dict(self.plane, connector=kind, profile=profile))
                    solids = [trimesh.Trimesh(p.xyz, p.faces, process=False) for p in pieces]
                    self.assertTrue(all(s.is_volume for s in solids))
                    area = sides*np.tan(np.pi/sides)
                    pin_volume, socket_volume = area*2**2*3, area*2.2**2*3.2
                    expected = [4000+(pin_volume if kind == 'plug' else -socket_volume), 4000-socket_volume]
                    if kind == 'dowel':
                        expected.append(2*pin_volume)
                    np.testing.assert_allclose([s.volume for s in solids], expected, atol=.001)
                    for part, z, width in [(pieces[0], 3 if kind == 'plug' else -3.2, 4 if kind == 'plug' else 4.4),
                                           (pieces[1], 3.2, 4.4)]:
                        section = part.original[np.isclose(part.original[:, 2], z), :2]
                        np.testing.assert_allclose((section @ normals.T).max(axis=0), width/2, atol=1e-6)
                    if kind == 'dowel':
                        np.testing.assert_allclose((pieces[2].original[:, :2] @ normals.T).max(axis=0), 2, atol=1e-6)

    def test_square_socket_corners_and_separation(self):
        # Square flats are at 45 degrees from the cut basis, with vertices on its axes.
        markers = [dict(center=[0, 0], diameter=4, depth=2),
                   dict(center=[3.2, 3.2], diameter=4, depth=2)]
        spec = dict(self.plane, connector='pockets', profile='square', pins=markers)
        self.assertEqual(len(cut_mesh(self.cube, spec)), 2)
        markers[1]['center'] = [5.9, 0]
        with self.assertRaisesRegex(ValueError, 'пересекаются'):
            cut_mesh(self.cube, spec)
        markers[1]['center'] = [7, 0]
        with self.assertRaisesRegex(ValueError, 'выходит за стенку'):
            cut_mesh(self.cube, spec)

    def test_overlap_uses_both_diameters_and_clearance(self):
        markers = [dict(center=[0, 0], diameter=6, depth=2),
                   dict(center=[4.2, 0], diameter=2, depth=2)]
        for order in [markers, markers[::-1]]:
            with self.assertRaisesRegex(ValueError, 'пересекаются'):
                cut_mesh(self.cube, dict(self.plane, connector='pockets', pins=order))
        markers[1]['center'] = [4.5, 0]
        self.assertEqual(len(cut_mesh(self.cube, dict(self.plane, connector='pockets', pins=markers[::-1]))), 2)

    def test_oblique_cut_retains_marks_and_untouched_neighbors(self):
        target = replace(self.cube.transform([12, 32, 42], [110, 130, 74], [4, 7]), bottom=1.5)
        other = replace(primitive('cube', [8]*3), xy=(-30, 0))
        marks = [[3, .3, .2], [len(other.faces)+4, .1, .2]]
        opts = dict(self.plane, connector='dowel', tilt=30, azimuth=42, offset=.75, arrange=False)
        new, ids, (copied, drains) = cut_plate([other,target], target, opts, [150]*3, marks, marks)
        self.assertIs(new[0], other)
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(copied), 2)
        self.assertEqual(copied, drains)
        def positions(parts, marks):
            tris = np.concatenate([world_vertices(p)[p.faces] for p in parts])
            return [(1-u-v)*tris[f,0]+u*tris[f,1]+v*tris[f,2] for f,u,v in marks]
        np.testing.assert_allclose(positions(new,copied), positions([other,target],marks), atol=2e-5)

    def test_invalid_cut_leaves_original_intact(self):
        for params in [dict(offset=100), dict(centers=[[10,0]]), dict(centers=[[0,0],[1,0]]),
                       dict(centers=[]), dict(depth=21)]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                cut_mesh(self.cube, dict(self.plane, connector='plug') | params)
        self.assertEqual(len(self.cube.faces), 12)
