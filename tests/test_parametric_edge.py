"""Rebuild a feature chain with both a circular rim and a downstream cut."""
from pathlib import Path
import sys
from base64 import b64decode
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import unittest

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import world_vertices
from edge_finish import edge_finish_plate
from feature_editor import edge_feature_input, edit_edge_feature, edit_extrusion, set_feature_tip
from tests.test_edge_reference import edge_where, feature, round_rim


class ParametricEdgeTests(unittest.TestCase):
    def test_edit_hole_and_fillet_before_downstream_pocket(self):
        block = edit_extrusion([], [], {"feature": feature()})[0][0]
        hole = feature(shape="circle", operation="difference", u=-4, width=4, offset=-1, depth=10)
        drilled = edit_extrusion([block], [block], dict(part=block.id, feature=hole))[0][0]
        face, edge = edge_where(drilled.original, drilled.faces, round_rim(-4, 8, 2))
        rounded = edge_finish_plate([drilled], drilled, face, edge, "fillet", .5, [], [])[0][0]
        pocket = feature(operation="difference", u=6, width=3, height=2, offset=6, depth=3)
        body = edit_extrusion([rounded], [rounded], dict(part=rounded.id, feature=pocket))[0][0]

        bigger = edit_edge_feature([body], [body], dict(part=body.id, index=2, size=1))[0][0]
        wide = edit_extrusion([bigger], [bigger], dict(part=bigger.id, index=1,
                                                       feature=dict(hole, width=6)))[0][0]
        self.assertEqual([s["operation"] for s in wide.history.steps], ["new", "difference", "fillet", "difference"])
        self.assertEqual(wide.history.steps[2]["size"], 1.)
        self.assertEqual(wide.history.steps[3], body.history.steps[3])
        self.assertEqual(wide.id, block.id)
        def volume(part):
            solid = trimesh.Trimesh(world_vertices(part), part.faces, process=False)
            self.assertTrue(solid.is_volume)
            return solid.volume
        self.assertLess(volume(bigger), volume(body))
        self.assertLess(volume(wide), volume(bigger))
        # The bottom rim retains the new hole radius and the opposite pocket survives.
        low = wide.original[np.isclose(wide.original[:, 2], 0.)]
        self.assertAlmostEqual(np.linalg.norm(low[:, :2] - [-4, 0], axis=1).min(), 3.)
        self.assertTrue(np.any(np.all(np.isclose(wide.original, [4.5, 1, 6]), axis=1)))
        with self.assertRaises(ValueError):
            edit_edge_feature([wide], [wide], dict(part=wide.id, index=2, size=200))
        self.assertEqual(wide.history.steps[2]["size"], 1.)

    def test_exterior_boss_fillet_rebuilds_after_resize_and_file_round_trip(self):
        import model_file
        import project_file

        base = edit_extrusion([], [], {"feature": feature()})[0][0]
        boss = feature(operation="union", shape="circle", offset=7., depth=5., width=10.)
        body = edit_extrusion([base], [base], dict(part=base.id, feature=boss))[0][0]
        face, edge = edge_where(body.original, body.faces, round_rim(0, 12, 5))
        rounded = edge_finish_plate([body], body, face, edge, "fillet", 1., [], [])[0][0]
        self.assertIs(rounded.history.steps[2]["edge"]["exterior"], True)
        config = dict(printer=dict(name="Принтер", model="mars5-ultra", rest=1, bottom_rest=2),
                      prints=dict(name="Слой"), resins=dict(name="Смола"))
        with TemporaryDirectory() as directory:
            model_path = Path(directory) / "boss.liquidmodel"
            model_file.save(model_path, rounded)
            model = model_file.load(model_path)
            self.assertEqual(model.history.steps, rounded.history.steps)

            project_path = Path(directory) / "boss.liquid"
            project_file.save(project_path, [rounded], dict(settings=config, points=[], drains=[]))
            project = project_file.load(project_path)[0][0]
            self.assertEqual(project.history.steps, rounded.history.steps)
            with ZipFile(project_path) as archive:
                files = {name: archive.read(name) for name in archive.namelist()}
            manifest = json.loads(files["project.json"])
            self.assertEqual(manifest["version"], 25)
            files["project.json"] = json.dumps(dict(manifest, version=24))
            with ZipFile(project_path, "w") as archive:
                for name, value in files.items():
                    archive.writestr(name, value)
            with self.assertRaisesRegex(ValueError, "не поддерживает наружные круговые кромки"):
                project_file.load(project_path)

        wide = edit_extrusion([project], [project], dict(part=project.id, index=1,
                                                       feature=dict(boss, width=12., depth=6.)))[0][0]
        self.assertEqual(wide.history.steps[2], rounded.history.steps[2])
        result = trimesh.Trimesh(wide.original, wide.faces, process=False)
        self.assertTrue(result.is_volume)
        cap = wide.original[np.isclose(wide.original[:, 2], 13.)]
        self.assertAlmostEqual(np.linalg.norm(cap[:, :2], axis=1).max(), 6 - 1/np.cos(np.pi / 96))
        side = wide.original[np.isclose(wide.original[:, 2], 12.)]
        self.assertAlmostEqual(np.linalg.norm(side[:, :2], axis=1).max(), 6.)

    def test_change_set_on_original_form_then_reopen_and_rebuild(self):
        import project_file

        base = edit_extrusion([], [], {"feature": feature()})[0][0]
        def pick(mesh, y, z):
            f, e = edge_where(*mesh, lambda pair: np.allclose(pair[:, 1:], [y, z]))
            return dict(face=f, edge=e)

        first = pick((base.original, base.faces), -8, 8)
        second = pick((base.original, base.faces), 8, 8)
        finished = edge_finish_plate([base], base, None, None, "chamfer", 1., [], [],
                                     picks=[first, second])[0][0]
        self.assertEqual(len(finished.history.steps[1]["edges"]), 2)
        pocket = feature(operation="difference", u=0, width=3, height=2, offset=6, depth=3)
        body = edit_extrusion([finished], [finished], dict(part=finished.id, feature=pocket))[0][0]
        body = body.mirror(1).transform((0, 0, 30), (125, 100, 100), (16, -35))
        mesh, preview = edge_feature_input(body, 1)
        self.assertEqual(preview["missing"], 0)
        self.assertEqual(len(preview["picks"]), 2)
        self.assertTrue(preview["mirrored"])
        self.assertEqual(len(b64decode(preview["vertices"])), mesh[0].size*4)
        np.testing.assert_array_equal(np.frombuffer(b64decode(preview["faces"]), "<u4").reshape(-1, 3), mesh[1])
        new_picks = [first, pick(mesh, -8, 0)]
        message = dict(part=body.id, size=1.5, index=1, picks=new_picks)
        with self.assertRaises(ValueError):
            edit_edge_feature([body], [body], message)
        updated = edit_edge_feature([body], [body], message, input_mesh=mesh)[0][0]
        self.assertEqual(len(updated.history.steps), 3)
        self.assertEqual(updated.history.steps[-1], body.history.steps[-1])
        self.assertNotEqual(updated.history.steps[1]["edges"], body.history.steps[1]["edges"])
        self.assertEqual(updated.history.steps[1]["size"], 1.5)
        for malformed in ([], [{"face": 0, "edge": 3}], [{"face": True, "edge": 1}]):
            with self.subTest(picks=malformed), self.assertRaises(ValueError):
                edit_edge_feature([body], [body], dict(message, picks=malformed), input_mesh=mesh)

        config = dict(printer=dict(name="Принтер", model="mars5-ultra", rest=1, bottom_rest=2), prints=dict(name="Слой"),
                      resins=dict(name="Смола"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "edges.liquid"
            project_file.save(path, [updated], dict(settings=config, points=[], drains=[]))
            with ZipFile(path) as archive:
                self.assertEqual(json.loads(archive.read("project.json"))["version"], 16)
            loaded = project_file.load(path)[0][0]
        self.assertEqual(loaded.history.steps, updated.history.steps)
        restored = set_feature_tip([loaded], [loaded], dict(part=loaded.id, tip=2))[0][0]
        np.testing.assert_allclose(np.sort(world_vertices(restored), axis=0), np.sort(world_vertices(updated), axis=0))
