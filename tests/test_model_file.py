"""Standalone model files retain active, editable CAD history without plate state."""

from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part
from cad_features import build_features
from edge_finish import edge_finish_plate
from mesh_boolean import solid
from model_file import FORMAT, VERSION, load, save


def extrusion(**overrides):
    return dict(dict(operation="new", shape="rectangle", plane="XY", offset=0., depth=6.,
                     u=0., v=0., width=8., height=8.), **overrides)


def attached_plane_steps():
    base = dict(operation="new", shape="circle", plane="XY", offset=0, depth=6, u=0, v=0, width=8)
    frame = dict(origin=[4, 0, 3], x=[0, 0, 1], normal=[1, 0, 0])
    attachment = dict(cylinderFeature=0, angleDegrees=0, axialFraction=.5, normalSign=1, axisSign=1)
    datum = dict(operation="tangentPlane", frame=frame, attachment=attachment)
    cut = dict(operation="difference", shape="circle", plane="face", frame=frame,
               planeFeature=1, offset=0, u=0, v=0, width=2, extent="throughAll")
    return [base, datum, cut]


def wrap_steps():
    base, datum, _ = attached_plane_steps()
    face = dict(plane="face", frame=datum["frame"], planeFeature=1, offset=0, depth=.5)
    emboss = dict(face, operation="wrapEmboss", shape="rectangle", u=0, v=-1.5, width=1, height=1)
    cut = dict(face, operation="wrapCut", shape="polygon",
               curves=[dict(kind="circle", center=[0, 1.5], radius=.5)])
    return [base, datum, emboss, cut]


def curved_model():
    return dict(operation="new", shape="polygon", plane="XY", offset=0., depth=5.,
                curves=[
                    dict(kind="path", points=[[-12., 0.], [12., 0.]], bulges=[0., 1.]),
                    dict(kind="circle", center=[-4., 3.], radius=1.5),
                    dict(kind="circle", center=[4., 3.], radius=1.5),
                ],
                constraints=[
                    dict(kind="horizontal", contour=0, vertex=0),
                    dict(kind="fixed", contour=1, vertex=0, value=[-4., 3.]),
                ])


class ModelFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "Деталь.liquidmodel"

    def write(self, payload):
        self.path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def document(self, **overrides):
        return dict(dict(format=FORMAT, version=VERSION, units="mm", name="Корпус", features=[extrusion()]), **overrides)

    def assert_same_body(self, first, second):
        # Equivalent planar faces can use different triangulations after rebuilding.
        original, rebuilt = (solid(part, np.zeros(3)) for part in (first, second))
        self.assertAlmostEqual((original - rebuilt).volume(), 0., places=6)
        self.assertAlmostEqual((rebuilt - original).volume(), 0., places=6)

    def test_extrusion_extents_round_trip(self):
        for plane in ("XY", "XZ", "YZ"):
            base = extrusion(plane=plane, offset=3, extent="symmetric", depth=12)
            reverse = extrusion(operation="difference", plane=plane, offset=3, extent="twoSided", depth=2,
                                reverseDepth=3, u=-2, width=2, height=2)
            through = extrusion(operation="difference", plane=plane, extent="throughAll", u=2, width=2, height=2)
            del through["depth"]
            steps = [base, reverse, through]
            with self.subTest(plane=plane):
                self.write(self.document(features=steps))
                part = load(self.path)
                self.assertEqual(list(part.history.steps), steps)
                save(self.path, part)
                self.assertEqual(self.read()["features"], steps)
                rebuilt = load(self.path)
                self.assert_same_body(part, rebuilt)

    def test_invalid_extrusion_extent_fields(self):
        missing_depth = extrusion(extent="blind")
        del missing_depth["depth"]
        wrong_operation = dict(missing_depth, extent="throughAll")
        for step in (extrusion(extent="unknown"), extrusion(extent="symmetric", depth=-1),
                     extrusion(extent="twoSided"), extrusion(extent="twoSided", reverseDepth=0),
                     extrusion(reverseDepth=2), extrusion(extent="throughAll", operation="difference"),
                     missing_depth, wrong_operation):
            with self.subTest(step=step):
                steps = [extrusion(), step] if step["operation"] == "difference" else [step]
                self.write(self.document(features=steps))
                with self.assertRaises(ValueError):
                    load(self.path)

    def test_face_frame_round_trip_preserves_extent_and_profile(self):
        frame = dict(origin=[4, 0, 3], x=[0, 1, 0], normal=[1, 0, 0])
        datum = dict(operation="tangentPlane", frame=frame)
        through = dict(operation="difference", plane="face", frame=frame, offset=0,
                       shape="circle", u=0, v=0, width=2, height=2, extent="throughAll")
        reverse = dict(operation="difference", plane="face", frame=frame, offset=0,
                       shape="polygon", points=[[-3, -1], [-2, -1], [-2, 1], [-3, 1]],
                       extent="twoSided", depth=1, reverseDepth=2, planeFeature=1)
        steps = [extrusion(), datum, through, reverse]
        self.write(self.document(features=steps))
        part = load(self.path)
        save(self.path, part)
        self.assertEqual(self.read()["features"], steps)
        rebuilt = load(self.path)
        self.assert_same_body(part, rebuilt)

    def test_invalid_face_frame_fields(self):
        frame = dict(origin=[4, 0, 3], x=[0, 1, 0], normal=[1, 0, 0])
        for step in (extrusion(plane="face"), extrusion(frame=frame),
                     extrusion(plane="face", frame=None),
                     extrusion(plane="face", frame=dict(frame, triangle=7)),
                     extrusion(plane="face", frame=dict(frame, x=[0, 2, 0])),
                     extrusion(plane="face", frame=dict(frame, x=frame["normal"])),
                     extrusion(plane="face", frame=dict(frame, origin=[4, 0])),
                     extrusion(plane="face", frame=frame, planeFeature=0),
                     extrusion(plane="face", frame=frame, planeFeature=1),
                     extrusion(planeFeature=1)):
            with self.subTest(step=step):
                self.write(self.document(features=[extrusion(), dict(step, operation="difference")]))
                with self.assertRaises(ValueError):
                    load(self.path)

    def test_attached_plane_round_trip(self):
        steps = attached_plane_steps()
        self.write(self.document(features=steps))
        part = load(self.path)
        save(self.path, part)
        document = self.read()
        self.assertEqual(document["version"], 1)
        self.assertEqual(document["features"][1]["attachment"], steps[1]["attachment"])
        self.assertEqual(document["features"][2]["planeFeature"], 1)
        rebuilt = load(self.path)
        self.assertEqual(rebuilt.history.steps, part.history.steps)
        self.assert_same_body(part, rebuilt)

    def test_invalid_plane_attachments(self):
        base, datum, cut = attached_plane_steps()
        attachment = datum["attachment"]
        missing = dict(attachment)
        del missing["axialFraction"]
        invalid = (
            None, missing, dict(attachment, extra=0), dict(attachment, cylinderFeature=-1),
            dict(attachment, cylinderFeature=1), dict(attachment, cylinderFeature=True),
            dict(attachment, angleDegrees=181), dict(attachment, axialFraction=-.001),
            dict(attachment, normalSign=True), dict(attachment, axisSign=0),
        )
        for value in invalid:
            with self.subTest(attachment=value):
                self.write(self.document(features=[base, dict(datum, attachment=value), cut], activeFeatureCount=1))
                with self.assertRaises(ValueError):
                    load(self.path)
        self.write(self.document(features=[extrusion(), datum, cut]))
        with self.assertRaises(ValueError):
            load(self.path)

    def test_wrap_round_trip_keeps_editable_profiles(self):
        steps = wrap_steps()
        self.write(self.document(features=steps))
        part = load(self.path)
        save(self.path, part)
        document = self.read()
        self.assertEqual(document["version"], 1)
        for saved, original in zip(document["features"][2:], steps[2:]):
            self.assertEqual(saved, original)
        rebuilt = load(self.path)
        self.assertEqual(rebuilt.history.steps, part.history.steps)
        self.assert_same_body(part, rebuilt)

    def test_invalid_wrap_fields(self):
        base, datum, emboss, _ = wrap_steps()
        invalid = (
            dict(emboss, plane="XY"), dict(emboss, planeFeature=0), dict(emboss, planeFeature=2),
            dict(emboss, offset=1), dict(emboss, depth=0), dict(emboss, depth=-1),
            dict(emboss, extent="blind"), dict(emboss, reverseDepth=.5),
            *(dict((key, value) for key, value in emboss.items() if key != field)
              for field in ("depth", "frame", "planeFeature")),
        )
        for step in invalid:
            with self.subTest(step=step):
                self.write(self.document(features=[base, datum, step], activeFeatureCount=2))
                with self.assertRaises(ValueError):
                    load(self.path)
        fixed_datum = dict(operation="tangentPlane", frame=datum["frame"])
        self.write(self.document(features=[base, fixed_datum, emboss], activeFeatureCount=2))
        with self.assertRaisesRegex(ValueError, "не привязана"):
            load(self.path)

    def test_curves_and_constraints_round_trip_with_dormant_step_and_pose(self):
        steps = [curved_model(), extrusion(operation="difference", v=2., width=3., height=2.)]
        shape = build_features(steps[:1])
        part = Part.load("Кронштейн", *shape).with_features(steps, 0).mirror(1)
        part = part.transform(np.array([14., -11., 23.]), (125, 150, 100), (25, -14))
        part = replace(part, bottom=8., settings={"brightness": 85}, cutter=True)

        save(self.path, part)
        payload = self.read()
        self.assertEqual(payload["activeFeatureCount"], 1)
        self.assertEqual(payload["features"][0]["curves"][0], dict(
            kind="path", start=[-12., 0.], segments=[dict(lineTo=[12., 0.]),
                                                   dict(arcTo=[-12., 0.], sweepDegrees=180.)]))
        self.assertEqual(payload["features"][0]["constraints"], steps[0]["constraints"])
        self.assertNotIn("mesh", payload)
        self.assertNotIn("settings", payload)

        actual = load(self.path)
        self.assertEqual(actual.name, part.name)
        self.assertEqual(actual.angles, part.angles)
        self.assertEqual(actual.scale, part.scale)
        self.assertEqual(actual.mirrored, part.mirrored)
        self.assertEqual(actual.xy, (0., 0.))
        self.assertEqual(actual.bottom, 0.)
        self.assertFalse(actual.cutter)
        self.assertEqual(actual.settings, {})
        self.assertEqual(actual.history.tip, 0)
        self.assertEqual(len(actual.history.steps), 2)
        np.testing.assert_allclose(actual.xyz, part.xyz, atol=1e-6)
        self.assertEqual(actual.history.steps[0]["curves"][0]["bulges"], [0., 1.])
        body, faces = build_features(actual.history.steps)
        self.assertTrue(trimesh.Trimesh(body, faces, process=False).is_volume)

    def test_mesh_without_history_keeps_winding_and_open_surfaces(self):
        vertices = np.array([[0., 0., 0.], [4., 0., 0.], [0., 3., 1.]])
        triangles = np.array([[0, 1, 2]], dtype=np.uint32)
        part = Part.load("Открытая сетка", vertices, triangles).mirror(0).mirror(2)
        part = part.transform((27., 12., -18.), (50., 70., 125.), (5., 8.))
        self.assertIsNone(part.history)
        save(self.path, part)
        payload = self.read()
        self.assertEqual(payload["features"], [{"operation": "mesh"}])
        self.assertEqual(payload["mesh"]["vertices"], vertices.tolist())
        self.assertEqual(payload["mesh"]["triangles"], triangles.tolist())
        actual = load(self.path)
        np.testing.assert_array_equal(actual.original, part.original)
        np.testing.assert_array_equal(actual.faces, part.faces)
        np.testing.assert_array_equal(actual.xyz, part.xyz)
        self.assertEqual(actual.mirrored, (True, False, True))

    def test_mesh_history_stores_source_and_rebuilds_boolean(self):
        mesh = trimesh.creation.box(extents=[10., 10., 10.])
        source = mesh.vertices, mesh.faces.astype(np.uint32)
        steps = [{"operation": "mesh"}, extrusion(operation="difference", shape="circle", width=4.,
                                                  height=4., offset=-8., depth=16.)]
        vertices, faces = build_features(steps, source=source)
        part = Part.load("Отверстие", vertices, faces).with_features(steps, source=source).mirror(1)
        save(self.path, part)
        payload = self.read()
        self.assertEqual(payload["mesh"]["vertices"], source[0].tolist())
        self.assertNotEqual(len(payload["mesh"]["triangles"]), len(part.faces))
        actual = load(self.path)
        self.assertEqual(actual.history.tip, 1)
        np.testing.assert_array_equal(actual.history.source[0], source[0])
        np.testing.assert_array_equal(actual.history.source[1], source[1])
        np.testing.assert_allclose(actual.original, part.original)
        np.testing.assert_array_equal(actual.faces, part.faces)

    def test_grouped_model_edges_round_trip_without_caching_a_final_mesh(self):
        steps = [extrusion()]
        part = Part.load("Фаски", *build_features(steps)).with_features(steps)
        picks = []
        for axis in (0, 1):
            face, edge = next((face, edge) for face, triangle in enumerate(part.faces) for edge in range(3)
                              if np.allclose(part.original[triangle[[edge, (edge + 1) % 3]]][:, [axis, 2]], [-4, 6]))
            picks.append(dict(face=face, edge=edge))
        (finished,), _, _ = edge_finish_plate([part], part, None, None, "chamfer", .5, [], [], picks=picks)
        save(self.path, finished)
        document = self.read()
        self.assertNotIn("mesh", document)
        self.assertEqual(len(document["features"][1]["edges"]), 2)
        rebuilt = load(self.path)
        np.testing.assert_allclose(rebuilt.xyz, finished.xyz)
        np.testing.assert_array_equal(rebuilt.faces, finished.faces)
        document["features"][1]["edges"][0]["unrecognized"] = True
        self.write(document)
        with self.assertRaisesRegex(ValueError, "Неизвестное поле"):
            load(self.path)

    def test_invalid_fields_and_mesh_indices_fail_clearly(self):
        triangle = {"vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]]}
        for payload, error in [
            (self.document(version=2), "версия"),
            (self.document(version=True), "версия"),
            (self.document(units="in"), "миллиметрах"),
            (self.document(plate={"id": 3}), "Неизвестное поле"),
            (self.document(features=[extrusion(unused="x")]), "Неизвестное поле"),
            (self.document(features=[extrusion(depth="6")]), "Глубина"),
            (self.document(activeFeatureCount=0), "активных операций"),
            (self.document(transform={"mirrored": [0, False, True]}), "логических"),
            (self.document(transform={"scalePercent": [0., 1., 1.]}), "Масштаб"),
            (self.document(mesh=triangle), "Исходная сетка"),
            (self.document(features=[{"operation": "mesh"}]), "Исходная сетка"),
            (self.document(features=[{"operation": "mesh"}], mesh=dict(triangle, triangles=[[0, 1, 3]])),
             "отсутствующую вершину"),
            (self.document(features=[{"operation": "mesh"}], mesh=dict(triangle, triangles=[[0, 1, 2.]])),
             "отсутствующую вершину"),
        ]:
            with self.subTest(error=error, payload=payload):
                self.write(payload)
                with self.assertRaisesRegex(ValueError, error):
                    load(self.path)

    def test_path_needs_an_explicit_closure_and_signed_arc_angle(self):
        feature = curved_model()
        for segments, error in [
            ([{"lineTo": [12, 0]}, {"arcTo": [-12, 1], "sweepDegrees": 180}], "замкнуть"),
            ([{"lineTo": [12, 0]}, {"arcTo": [-12, 0], "sweepDegrees": 360}], "меньше 360"),
            ([{"lineTo": [12, 0]}, {"arcTo": [-12, 0], "sweepDegrees": "180"}], "конечное число"),
        ]:
            feature["curves"] = [dict(kind="path", start=[-12, 0], segments=segments)]
            self.write(self.document(features=[feature]))
            with self.assertRaisesRegex(ValueError, error):
                load(self.path)

    def test_save_is_atomic_and_checks_the_file_size(self):
        part = Part.load("Корпус", *build_features([extrusion()]))
        save(self.path, part)
        original = self.path.read_bytes()
        with patch("model_file.os.replace", side_effect=OSError("test interruption")):
            with self.assertRaisesRegex(OSError, "test interruption"):
                save(self.path, replace(part, name="Новый корпус"))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with patch("model_file.MAX_FILE_BYTES", 100):
            with self.assertRaisesRegex(ValueError, "превышает"):
                save(self.path, part)
            with self.assertRaisesRegex(ValueError, "превышает"):
                load(self.path)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_check_rebuilds_after_changing_only_a_constraint_value(self):
        step = extrusion(shape="polygon")
        for key in ("u", "v", "width", "height"):
            del step[key]
        step["points"] = [[-4., -4.], [4., -4.], [4., 4.], [-4., 4.]]
        step["constraints"] = [
            dict(kind="distanceU", contour=0, vertex=0, value=8.),
            dict(kind="vertical", contour=0, vertex=1),
            dict(kind="fixed", contour=0, vertex=0, value=[-4., -4.]),
        ]
        part = Part.load("Корпус", *build_features([step])).with_features([step], 0)
        save(self.path, part)
        payload = self.read()
        self.assertNotIn("activeFeatureCount", payload)
        self.assertNotIn("transform", payload)

        constraints = payload["features"][0]["constraints"]
        command = [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop" / "model_file.py"),
                   "check", str(self.path)]
        for index, value, points in (
            (0, 10., [[-4., -4.], [6., -4.], [6., 4.], [-4., 4.]]),
            (2, [-5., -4.], [[-5., -4.], [3., -4.], [3., 4.], [-4., 4.]]),
        ):
            with self.subTest(constraint=index):
                original = constraints[index]["value"]
                constraints[index]["value"] = value
                self.write(payload)
                checked = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(checked.returncode, 0, checked.stderr)
                model = load(self.path)
                self.assertEqual(model.history.steps[0]["points"], points)
                self.assertAlmostEqual(np.ptp(model.original[:, 0]), points[1][0] - points[0][0])
                constraints[index]["value"] = original

        constraints.append(dict(kind="fixed", contour=0, vertex=1, value=[4., -4.]))
        constraints[0]["value"] = 10.
        self.write(payload)
        checked = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(checked.returncode, 1)
        self.assertIn("противоречит", checked.stderr)

    def test_model_file_point_distance_edit_rebuilds_between_disconnected_contours(self):
        step = curved_model()
        distance = dict(kind="pointDistance", contour=1, vertex=0, otherContour=2, otherVertex=0, value=8.)
        step["constraints"].append(distance)
        part = Part.load("Расстояние", *build_features([step])).with_features([step], 0)
        save(self.path, part)
        payload = self.read()
        item = payload["features"][0]["constraints"][-1]
        self.assertEqual(item, distance)
        item["value"] = 9.
        self.write(payload)
        changed = load(self.path)
        self.assertEqual(changed.history.steps[0]["curves"][1]["center"], [-4., 3.])
        self.assertEqual(changed.history.steps[0]["curves"][2]["center"], [5., 3.])
        self.assertFalse(np.array_equal(changed.original, part.original))

    def test_model_file_angle_value_change_rebuilds_geometry(self):
        from tests.test_cad_features import angle_constraint, polygon

        step = polygon([[0., 0.], [4., 0.], [4., 4.], [0., 4.]], constraints=[angle_constraint()])
        part = Part.load("Угол", *build_features([step])).with_features([step], 0)
        save(self.path, part)
        payload = self.read()
        item = payload["features"][0]["constraints"][0]
        self.assertEqual(item, angle_constraint())
        item["value"] = 60.
        self.write(payload)
        changed = load(self.path)
        points = changed.history.steps[0]["points"]
        np.testing.assert_allclose(points[2], [2., np.sqrt(12.)])
        self.assertLess(trimesh.Trimesh(changed.original, changed.faces, process=False).volume,
                        trimesh.Trimesh(part.original, part.faces, process=False).volume)
        item["otherVertex"] = 0
        self.write(payload)
        with self.assertRaisesRegex(ValueError, "разные прямые стороны"):
            load(self.path)

    def test_check_command_returns_status_and_human_readable_output(self):
        self.write(self.document())
        command = [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop" / "model_file.py"),
                   "check", str(self.path)]
        valid = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertIn("Корпус", valid.stdout)
        self.assertIn("12 треугольников", valid.stdout)
        self.path.write_text('{"format":"liquidmodel","format":"other"}', encoding="utf-8")
        invalid = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(invalid.returncode, 1)
        self.assertIn("указано несколько раз", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
