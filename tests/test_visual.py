"""Local contact geometry and profile persistence."""
import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import resin_editor as editor


def cube():
    xyz = np.array([[x,y,z] for z in (-.5,.5) for y in (-2.5,2.5) for x in (-2.5,2.5)], dtype="<f4")
    faces = np.array([[0,2,1],[1,2,3],[4,5,6],[5,7,6],[0,1,4],[1,5,4],
                      [2,6,3],[3,6,7],[0,4,2],[2,4,6],[1,3,5],[3,7,5]],dtype="<u4")
    return xyz,faces


class Visual(unittest.TestCase):
    def test_auto_report_preserves_face_orientation_and_per_contact_diameter(self):
        xyz, faces = cube()
        report = [(0, xyz[faces[0]][0].tolist()), (1, xyz[faces[1]].mean(axis=0).tolist())]
        for triangles in (faces, faces[:, ::-1]):
            marks = editor.surface_marks(xyz, triangles, report)
            marks[0].append(.8)
            positions = editor.contact_positions(xyz, triangles, marks)
            np.testing.assert_allclose(positions[0], [*report[0][1], .8])
            np.testing.assert_allclose(positions[1], report[1][1])

    def test_keeps_contact_on_clicked_face(self):
        xyz, faces = cube()
        contacts = editor.contact_positions(xyz, faces, [[0, .25, .40]])
        np.testing.assert_allclose(contacts[0], [-.5,-1.25,-.5])
        with self.assertRaises(ValueError):
            editor.contact_positions(xyz,faces,[[1,.9,.9]])

    def test_drain_points_are_on_the_surface_with_a_unit_normal(self):
        xyz, faces = cube()
        drain = editor.drain_data(xyz, faces, [[0, .25, .40]])[0]
        self.assertEqual(set(drain), {"point", "normal"})
        self.assertEqual(editor.drain_data(xyz, faces, [[0, .25, .40]], (len(faces),)), [drain])
        np.testing.assert_allclose(drain["point"], [-.5, -1.25, -.5])
        self.assertAlmostEqual(float(np.linalg.norm(drain["normal"])), 1.)
        with self.assertRaises(ValueError):
            editor.drain_data(xyz, faces, [[len(faces), 0, 0]])

    def test_drain_normals_use_clicked_part_winding_without_mutation(self):
        xyz, faces = cube()
        vertices = np.concatenate([xyz, xyz + [20, 0, 0]])
        triangles = np.concatenate([faces, faces[:, ::-1] + len(xyz)])
        original = triangles.copy()
        before = editor.contact_file("plate", vertices, triangles)
        drains = editor.drain_data(vertices, triangles,
                                   [[0, .25, .4], [12, .25, .4]], (12, 12))
        np.testing.assert_allclose(drains[0]["normal"], [0, 0, 1])
        np.testing.assert_allclose(drains[1]["normal"], [0, 0, 1])
        self.assertEqual([drain["part"] for drain in drains], [0, 1])
        np.testing.assert_array_equal(triangles, original)
        self.assertEqual(before, editor.contact_file("plate", vertices, triangles))

    def test_drain_owner_follows_part_order_without_changing_geometry(self):
        from build_plate import Part, combined, remap_contacts

        xyz, faces = cube()
        first = Part.load("first", xyz, faces).transform((0, 0, 0), 100, (-10, 0))
        # Different face counts also exercise the exact cumulative boundary.
        second = Part.load("second", xyz, np.repeat(faces[:, ::-1], 2, axis=0))
        second = second.transform((0, 0, 0), 100, (10, 0))
        original, reordered = [first, second], [second, first]
        holes = [[0, .25, .4], [len(first.faces), .25, .4]]

        def drains(parts, points):
            vertices, triangles, _ = combined(parts)
            return editor.drain_data(vertices, triangles, points, tuple(len(p.faces) for p in parts))

        before = drains(original, holes)
        after = drains(reordered, remap_contacts(original, reordered, holes))
        self.assertEqual([drain["part"] for drain in before], [0, 1])
        self.assertEqual([drain["part"] for drain in after], [1, 0])
        for old, new in zip(before, after):
            self.assertEqual(old["point"], new["point"])
            self.assertEqual(old["normal"], new["normal"])

    def test_view_drain_axis_follows_part_rotation_and_mirror(self):
        from build_plate import Part, combined, direction_basis, remap_contacts

        xyz, faces = cube()
        part = Part.load("cube", xyz, faces)
        direction = np.array([.6, 0, .8])
        weights = np.linalg.solve(direction_basis(xyz[faces[0]]).T, direction)
        mark = [[0, .25, .4, *weights.tolist()]]
        np.testing.assert_allclose(editor.drain_data(xyz, faces, mark)[0]["normal"], direction)
        turned = part.mirror(0).transform((0, 0, 90), 150, (10, 3))
        vertices, indices, _ = combined([turned])
        moved = remap_contacts([part], [turned], mark)
        hole = editor.drain_data(vertices, indices, moved)[0]
        np.testing.assert_allclose(hole["normal"], [0, -.6, .8], atol=1e-8)
        self.assertAlmostEqual(hole["slope"], .75)

    def test_drain_plug_contains_only_material_removed_from_the_hollow_wall(self):
        import trimesh
        outer = trimesh.creation.box(extents=[10]*3)
        inner = trimesh.creation.box(extents=[8]*3)
        hole = trimesh.creation.cylinder(radius=1, height=4)
        hole.apply_translation([0, 0, 4])
        area = hole.volume / 4
        inner.invert()
        hole.invert()
        extra = trimesh.util.concatenate([inner, hole])
        v, f = editor.drilled_preview(
            outer.vertices, outer.faces, [len(outer.faces)], extra.vertices, extra.faces,
            {"shells": [len(inner.faces)], "cutters": [(0, len(hole.faces))]}, plug=True)
        plug = trimesh.Trimesh(v, f, process=False)
        self.assertTrue(plug.is_volume)
        self.assertAlmostEqual(plug.volume, area)
        np.testing.assert_allclose(plug.bounds[:, 2], [4, 5])
        v, f = editor.drilled_preview(
            outer.vertices, outer.faces, [len(outer.faces)], extra.vertices, extra.faces,
            {"shells": [len(inner.faces)], "cutters": [(0, len(hole.faces))]}, plug=True,
            diameter=2, clearance=.15, axis=[0, 0, -1])
        np.testing.assert_allclose(np.ptp(v, axis=0), [1.7, 1.7, 1.])
        self.assertAlmostEqual(trimesh.Trimesh(v, f, process=False).volume, area * .85**2)

    def test_preview_preserves_undrilled_part_and_opens_overlapping_channels(self):
        import manifold3d as mf
        import trimesh
        outer = trimesh.creation.box(extents=[10, 10, 10])
        inner = trimesh.creation.box(extents=[8, 8, 8])
        inner.invert()
        cutters = []
        for x in (-0.5, 0.5):
            hole = trimesh.creation.cylinder(radius=1, height=3, sections=20)
            hole.apply_translation([x, 0, 4])
            hole.invert()
            cutters.append(hole)
        # Use identical part coordinates so scope is the only difference.
        plate = trimesh.util.concatenate([outer, outer])
        extra = trimesh.util.concatenate([inner, inner, *cutters])
        transform = trimesh.transformations.rotation_matrix(.63, [1, 2, 3])
        plate.apply_transform(transform)
        extra.apply_transform(transform)
        n = len(outer.faces)
        v, f, replaced, failed = editor.drilled_preview(
            plate.vertices, plate.faces, [n, n], extra.vertices, extra.faces,
            {"shells": [len(inner.faces)] * 2, "cutters": [(1, len(h.faces)) for h in cutters]})
        self.assertEqual(failed, [])
        self.assertEqual(replaced, [[n, 2*n, len(inner.faces), len(f)]])
        preview = trimesh.Trimesh(v, f[len(inner.faces):], process=True)
        preview.apply_transform(np.linalg.inv(transform))
        solid = mf.Manifold(mf.Mesh64(preview.vertices, preview.faces.astype(np.uint64)))
        loops = sorted(solid.slice(4.5).to_polygons(), key=lambda loop: np.ptp(loop[:, 0]))
        self.assertEqual(len(loops), 2)
        np.testing.assert_allclose([loops[0][:,0].min(), loops[0][:,0].max()], [-1.5, 1.5], atol=.001)

    def test_drain_volume_is_only_computed_for_parts_with_holes(self):
        xyz, faces = cube()
        vertices = np.concatenate([xyz, xyz + [20, 0, 0]])
        triangles = np.concatenate([faces, faces + len(xyz)])
        with patch.object(editor.np, "einsum", wraps=np.einsum) as volume:
            editor.drain_data(vertices, triangles, [[12, 0, 0], [13, 0, 0]], (12, 12))
        self.assertEqual(volume.call_count, 1)
        self.assertEqual(volume.call_args.args[1].shape, (12, 3))

    def test_slice_and_preview_capture_part_boundaries_before_worker(self):
        xyz, faces = cube()
        vertices = np.concatenate([xyz, xyz + [20, 0, 0]])
        triangles = np.concatenate([faces, faces + len(xyz)])
        for command in ("slice", "preview"):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "points.json"
                host = editor.ResinEditor()
                host.scene = ("token", "Plate", vertices, triangles, path)
                host.parts = [SimpleNamespace(faces=faces, settings={}), SimpleNamespace(faces=faces, settings={"brightness": 75, "hollow": 1})]
                host.read_instance = lambda _: ("Plate", vertices, triangles, path)
                replies = []
                host.post_message = replies.append
                host.read_support_mesh = lambda _: (xyz, faces)
                db = editor.DEFAULTS
                message = dict(cmd=command, token="token", device=db["printers"][0],
                               resin=db["resins"][0], mode="auto")
                def run(args, report):
                    self.assertEqual(args[args.index("--part-faces") + 1], "12,12")
                    self.assertEqual(json.loads(args[args.index("--part-settings")+1].read_text()), [{}, {"brightness": 75, "hollow": 1}])
                    if command == "slice":
                        args[args.index("--island-report") + 1].write_text('{"count":0,"weak_count":0}')
                        self.assertEqual(args[args.index("--support-mesh")+1].name, "supports.stl")
                        self.assertEqual(args[args.index("--cavity-mesh")+1].name, "cavities.stl")
                    args[args.index("--contact-report") + 1].write_text("[]")
                    return "done"
                with patch.object(editor, "STATE", Path(tmp)), patch.object(editor, "run_job", side_effect=run) as job, \
                        patch.object(editor.threading, "Thread") as thread:
                    host.on_message(message)
                    worker = thread.call_args.kwargs["target"]
                    host.parts.clear()
                    worker()
                    self.assertEqual(job.call_count, 1)
                    self.assertTrue(replies[-1].get("supportMesh"), replies[-1])
                    result = replies[-1]
                    self.assertEqual(result["ready"], command == "slice")
                    if command == "slice":
                        self.assertEqual((result["cavityVertices"], result["cavityFaces"]), (len(xyz), len(faces)))
                        self.assertEqual(result["vertices"], xyz.nbytes * 2)
                        self.assertEqual(result["faces"], faces.nbytes * 2)
                    else:
                        self.assertNotIn("cavityFaces", result)

    def test_profiles_survive_reopen(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(editor,"STATE",Path(tmp)):
            db=editor.read_profiles()
            blue=dict(db["resins"][0], name="Синяя", normal=2.83)
            editor.save_profile("resins",blue)
            device=dict(db["printers"][0], name="Мастерская",ip="192.0.2.13")
            editor.save_profile("printers",device)
            editor.save_profile("resins",dict(blue,bottom=48))
            current=editor.read_profiles()
            self.assertEqual(len(current["resins"]),2)
            self.assertEqual(current["resins"][-1]["bottom"],48)
            self.assertEqual(current["printers"][-1]["ip"],"192.0.2.13")


if __name__ == "__main__":
    unittest.main()
