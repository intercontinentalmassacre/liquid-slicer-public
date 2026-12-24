"""Regression checks for repeatable printable height maps and draining cavities."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"desktop"))
from cavity_bake import bake_cavity, cellular_infill, solid
from build_plate import Part, placed_cavity_blocks, transform_group
import resin_editor
from surface_texture import bake_texture


class SurfaceBake(unittest.TestCase):
    def setUp(self):
        self.cube = trimesh.creation.box(extents=[12]*3)
        self.pattern = dict(pattern="knurl", depth=.3, pitch=4., radius=4.)
        self.cavity = dict(mode="open", wall=1.2, quality=.2, pitch=5, diameter=2, depth=6)

    def test_local_relief_is_deterministic_watertight_and_preserves_contact(self):
        spec = {**self.pattern, "spot": [4, .25, .3]}
        face = self.cube.vertices[self.cube.faces[4]]
        center = np.array([.45, .25, .3]) @ face
        for pattern in ("knurl", "hex", "waves", "png"):
            if pattern == "png":
                image = np.array([[0., 1.], [.25, .75]])
            else:
                image = None
            args = (self.cube.vertices, self.cube.faces, dict(spec, pattern=pattern), ([[4,.2,.3]], []), image)
            v, f, (marks, _) = bake_texture(*args)
            v2, f2, _ = bake_texture(*args)
            np.testing.assert_array_equal(v, v2)
            np.testing.assert_array_equal(f, f2)
            self.assertTrue(trimesh.Trimesh(v, f, process=False).is_volume)
            np.testing.assert_array_equal(v[:len(self.cube.vertices)], self.cube.vertices)
            self.assertGreater(np.max(np.abs(v[np.linalg.norm(v-center, axis=1)<2])), 6)
            i, u, w = marks[0]
            self.assertLess(np.linalg.norm(np.array([1-u-w, u, w]) @ v[f[i]] - np.array([.5,.2,.3]) @ face), .31)

    def test_texture_checks_tessellation_budget_before_allocating(self):
        with self.assertRaisesRegex(ValueError, "Слишком много треугольников"):
            bake_texture(self.cube.vertices, self.cube.faces, dict(self.pattern, depth=.05, pitch=.3), ([], []))

    def test_surface_patch_leaves_nearby_back_wall_smooth(self):
        plate = trimesh.creation.box(extents=[10,10,.6])
        upper = next(i for i, face in enumerate(plate.faces) if (plate.vertices[face,2] > 0).all())
        spec = dict(self.pattern, pattern="waves", radius=5, spot=[upper, .3,.3])
        v, _, _ = bake_texture(plate.vertices, plate.faces, spec, ([], []))
        self.assertGreater(v[:, 2].max(), .5)
        self.assertAlmostEqual(v[:, 2].min(), -.3)

    def test_round_passes_repeat_at_each_z_interval(self):
        for hexagonal in (True, False):
            net = cellular_infill((0, 0, 0, 25, 25, 11), 5, 1.2, hexagonal,
                                  gate_start=1, gate_diameter=1.5, gate_spacing=4)
            wall = net.slice(.9).area()
            rim = net.slice(1.15).area()
            middle = net.slice(1.75).area()
            self.assertGreater(wall, rim)
            self.assertGreater(rim, middle)
            self.assertAlmostEqual(net.slice(2.35).area(), rim, places=5)
            self.assertAlmostEqual(net.slice(5.75).area(), middle, places=5)
            self.assertAlmostEqual(net.slice(9.75).area(), middle, places=5)
            self.assertAlmostEqual(net.slice(7).area(), wall, places=5)

    def test_cell_web_and_height_of_flow_windows(self):
        for hexagonal in (False, True):
            args = ((0,0,0,18,18,8), 5, 1.2, hexagonal)
            thin = cellular_infill(*args, web=.35, gate_start=2.)
            thick = cellular_infill(*args, web=.8, gate_start=2.)
            self.assertLess(thin.slice(1).area(), thick.slice(1).area())
            self.assertLess(thick.slice(2.4).area(), thick.slice(1).area())
            self.assertAlmostEqual(thick.slice(5).area(), thick.slice(1).area(), places=5)
            with self.assertRaises(ValueError):
                cellular_infill(*args, web=5, gate_start=0.)

    def test_bake_remaps_manual_support_connections_with_contacts(self):
        try:
            import surface_bake
        except ImportError as exc:
            self.skipTest(str(exc))
        from unittest.mock import Mock
        part = Part.load("test", self.cube.vertices, self.cube.faces)
        points = [[3, .2, .25], [6, .3, .1]]
        links = [{"kind": "brace", "source": points[0], "target": points[1], "sourceAt": .4, "targetAt": .5}]
        editor = SimpleNamespace(parts=[part], scene=("tok",), selection=lambda _: [part],
                                 closed=False, commit_layout=Mock(), post_message=Mock())
        thread = Mock()
        def inline(target, **kwargs):
            thread.start.side_effect = target
            return thread
        with patch.object(surface_bake.threading, "Thread", inline), \
                patch.object(surface_bake.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)):
            surface_bake.start(editor, dict(cmd="bake_texture", token="tok", points=points,
                                           supportLinks=links, spec=self.pattern))
        kept, _, kept_links = editor.commit_layout.call_args.kwargs["marks"]
        self.assertEqual(editor.commit_layout.call_args.args[0][0].bottom, 0.)
        self.assertNotEqual(points, kept)
        self.assertEqual(kept_links, [{**links[0], "source": kept[0], "target": kept[1]}])

    def test_cavity_block_keeps_its_frame_under_group_stretch(self):
        from dataclasses import replace

        block = [[2, 7, 0, 3, 3, 7]]
        part = Part.load("test", self.cube.vertices, self.cube.faces).transform((0, 0, 35), 100, (0, 0))
        part = replace(part, settings={"cavityBlocks": block})
        other = Part.load("neighbour", self.cube.vertices, self.cube.faces).transform((0, 0, 0), 100, (30, 0))
        stretched, _ = transform_group([part, other], (0, 0), (0, 0, 0), (150, 100, 100))
        before = np.asarray(placed_cavity_blocks(part, block))[0, 1:]
        after = np.asarray(placed_cavity_blocks(stretched, block))[0, 1:]
        np.testing.assert_allclose(after, before * [1.5, 1, 1], atol=1e-9)

    @unittest.skipUnless((ROOT/"target/debug/liquid-slicer-engine").is_file(), "build native debug engine first")
    def test_baked_solid_block_tracks_mirror_rotation_and_scale(self):
        import manifold3d as mf

        part = Part.load("test", self.cube.vertices, self.cube.faces).mirror(0)
        part = part.transform((0, 0, 90), (150, 100, 100), (20, 30))
        spec = dict(self.cavity, mode="closed", blocks=placed_cavity_blocks(part, [[2, 7, 0, 3, 3, 7]]))
        with tempfile.TemporaryDirectory() as tmp, patch.object(resin_editor, "STATE", Path(tmp)), \
                patch.object(resin_editor, "APP", ROOT/"target/debug"):
            v, f, _ = bake_cavity(part.xyz, part.faces, spec, [], resin_editor.ResinEditor.read_support_mesh)
        baked = solid(v, f)
        probe = mf.Manifold.cube((.5, .5, .5), True)
        fitted = probe.translate((-2.5, 3.75, -2.5))
        opposite = probe.translate((-2.5, -3.75, -2.5))
        self.assertAlmostEqual((baked ^ fitted).volume(), fitted.volume())
        self.assertAlmostEqual((baked ^ opposite).volume(), 0)

    @unittest.skipUnless((ROOT/"target/debug/liquid-slicer-engine").is_file(), "build native debug engine first")
    def test_open_base_and_manual_hole_uses_native_shell_and_cutter(self):
        def read(path):
            mesh = trimesh.load_mesh(path, file_type="stl", process=True)
            return np.asarray(mesh.vertices), np.asarray(mesh.faces)
        with tempfile.TemporaryDirectory() as tmp, patch.object(resin_editor, "STATE", Path(tmp)), \
                patch.object(resin_editor, "APP", ROOT/"target/debug"):
            open_v, open_f, _ = bake_cavity(self.cube.vertices, self.cube.faces, self.cavity, [], read)
            closed = dict(self.cavity, mode="closed")
            closed_v, closed_f, _ = bake_cavity(self.cube.vertices, self.cube.faces, closed, [], read)
            outer_v, outer_f, _ = bake_cavity(self.cube.vertices, self.cube.faces, dict(closed, mode="outer"), [], read)
            mark = {"point": [0, 0, 6], "normal": [0, 0, -1]}
            pentagonal = dict(mark, sides=5, rotation=17)
            cut_v, cut_f, _ = bake_cavity(self.cube.vertices, self.cube.faces, closed, [pentagonal], read)
            for mode, marks, auto, labels in [
                ("open", [mark], False, ["крышка дна", "пробка 1"]),
                ("closed", [mark, mark], False, ["пробка 1"]),
                ("closed", [], True, ["пробка 1"]),
                ("closed", [], False, []),
            ]:
                with self.subTest(mode=mode, auto=auto, holes=len(marks)):
                    plugs = {}
                    v, f, _ = bake_cavity(self.cube.vertices, self.cube.faces, dict(closed, mode=mode, auto=auto),
                                          marks, read, save_plug=lambda label, v, f: plugs.update({label: solid(v, f)}))
                    self.assertEqual(list(plugs), labels)
                    body = solid(v, f)
                    for plug in plugs.values():
                        self.assertGreater(plug.volume(), 0)
                        self.assertAlmostEqual((body ^ plug).volume(), 0, places=5)
                        body = body + plug
                    self.assertAlmostEqual(body.volume(), solid(closed_v, closed_f).volume(), places=5)
            tilted = {"point": [0, 0, 6], "normal": [.6, 0, -.8], "slope": .75}
            for auto in (False, True):
                jobs = []
                for gap in (0., .15):
                    pieces = {}
                    v, f, _ = bake_cavity(self.cube.vertices, self.cube.faces,
                                          dict(self.cavity, mode="closed" if auto else "open", auto=auto, plugClearance=gap),
                                          [] if auto else [tilted], read,
                                          save_plug=lambda name, v, f: pieces.update({name: (v, f)}))
                    jobs.append((solid(v, f), pieces))
                nominal, fitted = jobs
                self.assertAlmostEqual(nominal[0].volume(), fitted[0].volume(), places=5)
                for name, (v, f) in fitted[1].items():
                    mesh = trimesh.Trimesh(v, f, process=False)
                    self.assertTrue(mesh.is_volume)
                    previous = nominal[1][name][0]
                    if name == "крышка дна":
                        np.testing.assert_allclose(np.ptp(previous, axis=0)[:2]-np.ptp(v, axis=0)[:2], .30, atol=1e-5)
                    else:
                        # X is perpendicular to the auto drain; (.8, 0, .6) is perpendicular to the oblique one.
                        lateral = [1, 0, 0] if auto else [.8, 0, .6]
                        self.assertAlmostEqual(np.ptp(v @ lateral)/np.ptp(previous @ lateral), .85, places=5)
                        np.testing.assert_allclose(mesh.bounds[:, 2], [previous[:, 2].min(), previous[:, 2].max()], atol=1e-5)
            with self.assertRaisesRegex(ValueError, "радиуса"):
                bake_cavity(self.cube.vertices, self.cube.faces, dict(closed, plugClearance=1), [mark], read,
                            save_plug=lambda *args: None)
        opening, sealed, drained = solid(open_v, open_f), solid(closed_v, closed_f), solid(cut_v, cut_f)
        self.assertLess(opening.slice(-5.5).area(), .65*sealed.slice(-5.5).area())
        pentagon_area = 5 * np.sin(2*np.pi/5) / 2
        self.assertAlmostEqual(sealed.slice(5.5).area() - drained.slice(5.5).area(), pentagon_area, places=5)
        np.testing.assert_allclose(np.ptp(outer_v, axis=0), [9.6]*3, atol=.08)
        self.assertTrue(trimesh.Trimesh(outer_v, outer_f, process=False).is_volume)
