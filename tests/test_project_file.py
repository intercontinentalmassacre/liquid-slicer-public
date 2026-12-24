import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import project_file
from build_plate import primitive


class ProjectFileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "Сборка.liquid"
        first = replace(primitive("cube", [3, 4, 6]), group=4)
        second = replace(first.mirror(1).transform((0, 30, 72), (120, 90, 80), (17, 2)),
                         bottom=1.4, name="Деталь 2")
        self.parts = [first, second]
        self.message = dict(points=[[2, .35, .4, .75]], drains=[[len(first.faces)+5, .2, .6]],
                            settings=dict(printer=dict(name="Принтер", model="mars5-ultra", ip="192.168.1.2",
                                                       rest=1, bottom_rest=2),
                                          prints=dict(name="Пробы", mode="manual", hollow=1.5),
                                          resins=dict(name="Моя смола", normal=3.4, resinColor="#907162")))

    def test_feature_tip_and_future_steps_survive_project_round_trip(self):
        from cad_features import build_features
        from feature_editor import set_feature_tip
        from tests.test_cad_features import feature
        from build_plate import Part
        steps = [feature(), feature(operation="union", u=8, width=10),
                 feature(operation="difference", u=2, width=2, height=2, offset=-1, depth=8)]
        v, f = build_features(steps[:1])
        part = Part.load("Деталь", v, f).with_features(steps, 0)
        project_file.save(self.path, [part], {**self.message, "points": [], "drains": []})
        with ZipFile(self.path) as archive:
            data = json.loads(archive.read("project.json"))
        self.assertEqual(data["version"], 14)
        self.assertEqual(data["parts"][0]["featureTip"], 0)
        loaded, _, _ = project_file.load(self.path)
        self.assertEqual(loaded[0].history.tip, 0)
        self.assertEqual(len(loaded[0].history.steps), 3)
        full = set_feature_tip(loaded, loaded, dict(part=loaded[0].id, tip=2))[0][0]
        self.assertEqual(full.history.tip, 2)

    def test_polygon_profile_preserves_contours_and_minimum_version(self):
        from build_plate import Part
        from cad_features import build_features
        from tests.test_cad_features import polygon

        points = [[0, 0], [5, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]]
        inner = [[1, 1], [3, 1], [3, 3], [1, 3]]
        single = polygon(points)
        multi = {**single, "contours": [points, inner]}
        del multi["points"]
        vertices, faces = build_features([single])
        other = Part.load("Ломаная", vertices, faces).with_features([single], 0)
        curved = {**multi, "curves": [
            {"kind": "path", "points": [[0, 0], [8, 0], [8, 8], [0, 8]], "bulges": [0, 1, 0, 0]},
            {"kind": "circle", "center": [4, 4], "radius": 1.5}]}
        del curved["contours"]
        constrained = {**curved, "constraints": [{"kind": "horizontal", "contour": 0, "vertex": 0}]}
        from tests.test_cad_features import angle_constraint

        angled = {**single, "constraints": [angle_constraint(vertex=1, otherVertex=2)]}
        dimensioned = {**curved, "constraints": [
            dict(kind="pointDistance", contour=0, vertex=0, otherContour=1, otherVertex=0, value=float(np.hypot(4, 4)))]}
        for version, step in [(17, single), (18, multi), (19, curved), (20, constrained), (23, angled), (24, dimensioned)]:
            with self.subTest(version=version):
                vertices, faces = build_features([step])
                outline = Part.load("Контур", vertices, faces).with_features([step], 0)
                project_file.save(self.path, [outline, other], {**self.message, "points": [], "drains": []})
                loaded, _, _ = project_file.load(self.path)
                self.assertEqual(loaded[0].history.steps[0], step)
                with ZipFile(self.path) as archive:
                    entries = {name: archive.read(name) for name in archive.namelist()}
                manifest = json.loads(entries["project.json"])
                self.assertEqual(manifest["version"], version)
                entries["project.json"] = json.dumps({**manifest, "version": version - 1})
                with ZipFile(self.path, "w") as archive:
                    for name, value in entries.items():
                        archive.writestr(name, value)
                with self.assertRaisesRegex(ValueError, "Версия проекта не поддерживает"):
                    project_file.load(self.path)

    def test_project_preserves_inactive_through_all_and_requires_version_26(self):
        from build_plate import Part
        from cad_features import build_features
        from tests.test_cad_features import feature

        base = feature(extent="symmetric", depth=10)
        cut = feature(operation="difference", extent="throughAll", width=2, height=2)
        del cut["depth"]
        part = Part.load("Деталь", *build_features([base])).with_features([base, cut], 0)
        project_file.save(self.path, [part], {**self.message, "points": [], "drains": []})
        loaded = project_file.load(self.path)[0][0]
        self.assertEqual(loaded.history.steps, (base, cut))
        self.assertEqual(loaded.history.tip, 0)

        with ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(entries["project.json"])
        self.assertEqual(manifest["version"], 26)
        entries["project.json"] = json.dumps({**manifest, "version": 25})
        with ZipFile(self.path, "w") as archive:
            for name, value in entries.items():
                archive.writestr(name, value)
        with self.assertRaisesRegex(ValueError, "Версия проекта не поддерживает новые режимы"):
            project_file.load(self.path)

    def test_project_preserves_face_frame_and_requires_version_27(self):
        from build_plate import Part
        from cad_features import build_features
        from tests.test_cad_features import feature

        base = feature()
        frame = dict(origin=[5, 0, 2], x=[0, 1, 0], normal=[1, 0, 0])
        datum = dict(operation="tangentPlane", frame=frame)
        part = Part.load("Деталь", *build_features([base])).with_features([base, datum])
        message = {**self.message, "points": [], "drains": []}
        project_file.save(self.path, [part], message)
        with ZipFile(self.path) as archive:
            self.assertEqual(json.loads(archive.read("project.json"))["version"], 27)
        self.assertEqual(project_file.load(self.path)[0][0].history.steps[-1], datum)

        cut = feature(operation="difference", plane="face", frame=frame, planeFeature=1,
                      extent="throughAll", width=2, height=2)
        del cut["depth"]
        steps = [base, datum, cut]
        part = Part.load("Деталь", *build_features(steps)).with_features(steps)
        project_file.save(self.path, [part], message)
        loaded = project_file.load(self.path)[0][0]
        self.assertEqual(loaded.history.steps[-1], cut)
        np.testing.assert_array_equal(loaded.original, part.original)

        with ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(entries["project.json"])
        self.assertEqual(manifest["version"], 27)
        for version, features, error in (
                (26, steps, "Версия проекта не поддерживает плоскости граней"),
                (27, [base, datum, dict(cut, frame=dict(frame, normal=[0, 0, 0]))], "Оси системы грани")):
            with self.subTest(version=version, cut=features[-1]):
                row = dict(manifest["parts"][0], features=features)
                entries["project.json"] = json.dumps(dict(manifest, version=version, parts=[row]))
                with ZipFile(self.path, "w") as archive:
                    for name, value in entries.items():
                        archive.writestr(name, value)
                with self.assertRaisesRegex(ValueError, error):
                    project_file.load(self.path)

    def test_project_preserves_dormant_plane_attachment_and_requires_version_28(self):
        from build_plate import Part
        from cad_features import build_features, checked_features
        from tests.test_model_file import attached_plane_steps

        steps = checked_features(attached_plane_steps())
        part = Part.load("Цилиндр", *build_features(steps[:1])).with_features(steps, 0)
        project_file.save(self.path, [part], {**self.message, "points": [], "drains": []})
        loaded = project_file.load(self.path)[0][0]
        self.assertEqual(loaded.history.steps, part.history.steps)
        self.assertEqual(loaded.history.tip, 0)
        np.testing.assert_array_equal(loaded.original, part.original)
        np.testing.assert_array_equal(loaded.faces, part.faces)
        with ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(entries["project.json"])
        self.assertEqual(manifest["version"], 28)
        row = manifest["parts"][0]
        invalid = dict(steps[1], attachment=dict(steps[1]["attachment"], axisSign=0))
        for document, error in (
                (dict(manifest, version=27), "Версия проекта не поддерживает привязанные"),
                (dict(manifest, parts=[dict(row, features=[steps[0], invalid, steps[2]])]), "привязк")):
            with self.subTest(version=document["version"]):
                entries["project.json"] = json.dumps(document)
                with ZipFile(self.path, "w") as archive:
                    for name, value in entries.items():
                        archive.writestr(name, value)
                with self.assertRaisesRegex(ValueError, error):
                    project_file.load(self.path)

    def test_project_preserves_dormant_wraps_and_requires_version_29(self):
        from build_plate import Part
        from cad_features import build_features, checked_features
        from tests.test_model_file import wrap_steps

        steps = checked_features(wrap_steps())
        part = Part.load("Цилиндр с обёрткой", *build_features(steps[:2])).with_features(steps, 1)
        project_file.save(self.path, [part], {**self.message, "points": [], "drains": []})
        loaded = project_file.load(self.path)[0][0]
        self.assertEqual(loaded.history.steps, part.history.steps)
        self.assertEqual(loaded.history.tip, 1)
        np.testing.assert_array_equal(loaded.original, part.original)
        with ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(entries["project.json"])
        self.assertEqual(manifest["version"], 29)
        row = manifest["parts"][0]
        invalid = dict(steps[2], extent="blind")
        for document, error in (
                (dict(manifest, version=28), "Версия проекта не поддерживает обёртку"),
                (dict(manifest, parts=[dict(row, features=[*steps[:2], invalid, steps[3]])]), "Для обёртки")):
            with self.subTest(version=document["version"]):
                entries["project.json"] = json.dumps(document)
                with ZipFile(self.path, "w") as archive:
                    for name, value in entries.items():
                        archive.writestr(name, value)
                with self.assertRaisesRegex(ValueError, error):
                    project_file.load(self.path)

    def test_pattern_keeps_its_source_in_model_and_project(self):
        import model_file
        from cad_features import build_features

        examples = Path(__file__).resolve().parents[1] / "docs/examples"
        for name, version in (("hole-row", 21), ("bolt-circle", 22)):
            with self.subTest(name=name):
                model = examples / (name + ".liquidmodel")
                part = model_file.load(model)
                project_file.save(self.path, [part], {**self.message, "points": [], "drains": []})
                with ZipFile(self.path) as archive:
                    data = json.loads(archive.read("project.json"))
                self.assertEqual(data["version"], version)
                loaded = project_file.load(self.path)[0][0]
                self.assertEqual(loaded.history.steps, part.history.steps)
                saved = self.path.with_suffix(".liquidmodel")
                model_file.save(saved, loaded)
                doc = json.loads(saved.read_text())
                self.assertEqual(doc["features"][2], json.loads(model.read_text())["features"][2])
                doc["features"][2]["count"] = 3
                saved.write_text(json.dumps(doc))
                revised = model_file.load(saved)
                expected = build_features([*part.history.steps[:2], {**part.history.steps[2], "count": 3}])
                np.testing.assert_array_equal(revised.faces, expected[1])

    def test_portable_editable_round_trip(self):
        project_file.save(self.path, self.parts, self.message)
        parts, config, marks = project_file.load(self.path)
        self.assertEqual(config["printer"]["model"], "mars5-ultra")
        self.assertEqual(config["printer"]["ip"], "")
        self.assertEqual(config["prints"]["mode"], "manual")
        self.assertEqual(config["prints"]["hollow"], 1.5)
        self.assertEqual(config["prints"]["drainSides"], 20)
        self.assertEqual(config["prints"]["drainCustomSides"], 5)
        self.assertEqual(config["resins"]["name"], "Моя смола")
        self.assertEqual(config["resins"]["normal"], 3.4)
        self.assertEqual(marks, (self.message["points"], self.message["drains"]))
        for old, new in zip(self.parts, parts):
            for key in ("name", "group", "instance", "xy", "angles", "mirrored", "bottom", "scale", "cutter"):
                self.assertEqual(getattr(new, key), getattr(old, key))
            for key in ("original", "xyz", "faces"):
                np.testing.assert_array_equal(getattr(new, key), getattr(old, key))
            np.testing.assert_array_equal(new.mirror(1).xyz, old.mirror(1).xyz)

    def test_renamed_cutter_retains_its_role_after_reopening(self):
        self.parts[1] = replace(self.parts[1], name="Новое имя", cutter=True, print_enabled=False)
        project_file.save(self.path, self.parts, self.message)
        parts, _, _ = project_file.load(self.path)
        self.assertFalse(parts[0].cutter)
        self.assertTrue(parts[1].cutter)
        self.assertFalse(parts[1].print_enabled)
        self.assertEqual(parts[1].name, "Новое имя")

    def test_directional_drain_round_trip(self):
        self.message["drains"].append([0, .2, .3, .2, 0, -.4])
        project_file.save(self.path, self.parts, self.message)
        with ZipFile(self.path) as archive:
            self.assertEqual(json.loads(archive.read("project.json"))["version"], 6)
        self.assertEqual(project_file.load(self.path)[2][1], self.message["drains"])

    def test_custom_drain_sides_round_trip_and_validation(self):
        printing = self.message["settings"]["prints"]
        printing.update(drainSides=0, drainCustomSides=64)
        project_file.save(self.path, self.parts, self.message)
        _, config, marks = project_file.load(self.path)
        self.assertEqual(config["prints"]["drainSides"], 0)
        self.assertEqual(config["prints"]["drainCustomSides"], 64)
        self.assertEqual(marks[1], self.message["drains"])

        for invalid in (2, 5.5, 65):
            with self.subTest(invalid=invalid):
                printing["drainCustomSides"] = invalid
                with self.assertRaisesRegex(ValueError, "drainCustomSides"):
                    project_file.save(self.path, self.parts, self.message)

    def test_through_drain_depth_limit_round_trip(self):
        self.message["settings"]["prints"].update(drainThrough=1, drainLimitDepth=1, drainDepth=3.5)
        project_file.save(self.path, self.parts, self.message)
        _, config, marks = project_file.load(self.path)
        self.assertEqual(config["prints"]["drainLimitDepth"], 1)
        self.assertEqual(config["prints"]["drainDepth"], 3.5)
        self.assertEqual(marks[1], self.message["drains"])

        with ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(entries["project.json"])
        del manifest["settings"]["prints"]["drainLimitDepth"]
        entries["project.json"] = json.dumps(manifest)
        with ZipFile(self.path, "w") as archive:
            for name, value in entries.items():
                archive.writestr(name, value)
        _, config, _ = project_file.load(self.path)
        self.assertEqual(config["prints"]["drainThrough"], 1)
        self.assertEqual(config["prints"]["drainLimitDepth"], 0)

    def test_hand_built_connection_round_trip_uses_project_v9(self):
        target = self.message["points"][0][:3]
        self.message["supportLinks"] = [dict(kind="branch", source=[0, .2, .3], target=target, targetAt=.55)]
        project_file.save(self.path, self.parts, self.message)
        with ZipFile(self.path) as archive:
            self.assertEqual(json.loads(archive.read("project.json"))["version"], 9)
        self.assertEqual(project_file.load(self.path)[2][2], self.message["supportLinks"])
        self.message["supportLinks"][0]["target"] = [1, .2, .3]
        with self.assertRaises(ValueError):
            project_file.save(self.path, self.parts, self.message)

    def test_lower_contact_and_plate_raft_round_trip(self):
        self.message["points"] = [[2, .35, .4, 0, 3, .6, .2, 4]]
        values = dict(raftStyle="plate", raftArea=124.5, profileLowerContactShape=2,
                      profileLowerContactDiameter=.9, profileLowerContactDepth=.43, profileLowerContactCount=2)
        self.message["settings"]["prints"].update(values)
        project_file.save(self.path, self.parts, self.message)
        _, config, marks = project_file.load(self.path)
        self.assertEqual(config["prints"] | values, config["prints"])
        self.assertEqual(marks[0], self.message["points"])
        self.assertFalse(project_file.resin_editor.valid_contact_override([0, 3, .6, .2, 2.5]))

    def test_local_stem_round_trip_and_contact_validation(self):
        marks = [[2, .35, .4, 0, 0, 0, 0, 0, 2.4], [3, .2, .4, .45, 3, .6, .2, 4, .9]]
        self.message["points"] = marks
        project_file.save(self.path, self.parts, self.message)
        with ZipFile(self.path) as archive:
            self.assertEqual(json.loads(archive.read("project.json"))["version"], 13)
        parts, _, loaded = project_file.load(self.path)
        self.assertEqual(loaded[0], marks)
        positions = project_file.resin_editor.contact_positions(parts[0].xyz, parts[0].faces, loaded[0])
        self.assertEqual([p[3:].tolist() for p in positions], [m[3:] for m in marks])
        valid = project_file.resin_editor.valid_contact_override
        for extra in ([.6, 0, 0, 0, 0, .4], [0, 0, 0, 0, 0, 15.1], [0, 0, 0, 0, 0, True],
                      [0, 0, .5, 0, 0, 2], [0, 0, 0, 0, 0]):
            with self.subTest(extra=extra):
                self.assertFalse(valid(extra))

    def test_material_offsets_keep_explicit_zero_and_inheritance(self):
        self.message["settings"]["resins"].update(outer_compensation=-.1, hole_compensation=.15,
                                                 bottom_outer_compensation=0.)
        project_file.save(self.path, self.parts, self.message)
        _, config, _ = project_file.load(self.path)
        self.assertEqual([config["resins"][key] for key in project_file.resin_editor.XY_COMPENSATION],
                         [-.1, .15, 0., None])

    def test_per_model_settings_survive_project_and_inherit_independently(self):
        values = {"hollow": 0, "density": 125, "diameter": .75, "brightness": 80}
        self.parts[0] = replace(self.parts[0], settings=values)
        project_file.save(self.path, self.parts, self.message)
        with ZipFile(self.path) as archive:
            self.assertEqual(json.loads(archive.read("project.json"))["version"], 4)
        parts, _, _ = project_file.load(self.path)
        self.assertEqual([p.settings for p in parts], [values, {}])
        for key, value in (("hollow", .01), ("density", True), ("diameter", 3), ("brightness", 0)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                project_file.checked_part_settings({key: value})

    def test_model_lattice_preserves_explicit_off_and_spacing(self):
        self.parts = [replace(p, settings={"cavitySpacing": v}) for p, v in zip(self.parts, (0, 2.5))]
        project_file.save(self.path, self.parts, self.message)
        parts, _, _ = project_file.load(self.path)
        self.assertEqual([p.settings["cavitySpacing"] for p in parts], [0, 2.5])
        for value in (.5, 31, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                project_file.checked_part_settings({"cavitySpacing": value})

    def test_print_calibration_and_model_dose_round_trip(self):
        dose = dict(name="Проба", bottom=60, normal=90, normalExposure=7.1, gamma=0.4)
        self.parts[0] = replace(self.parts[0], settings={"doseProfile": dose})
        values = dict(modelDoseProfiles=[dose],
                      aaMin=10, aaMax=230, aaBlur=8, timeCalibration=-.25, shrinkage=1.2)
        self.message["settings"]["prints"].update(values)
        project_file.save(self.path, self.parts, self.message)
        parts, config, _ = project_file.load(self.path)
        self.assertEqual(parts[0].settings, {"doseProfile": dose})
        self.assertEqual({k: config["prints"][k] for k in values}, values)
        with ZipFile(self.path) as archive:
            self.assertEqual(json.loads(archive.read("project.json"))["version"], 12)
        self.assertEqual(project_file.sla_profiles.profile("prints", "mars5-ultra", "Старый", {"smoothEdges": 1})["aaBlur"], 1)

    def test_selection_project_remaps_marks_and_merge_keeps_groups_independent(self):
        from itertools import count
        from virtual_plates import Plate
        first, second = self.parts
        second = replace(second, id="separate-object")
        target = [len(first.faces)+3, .2, .3]
        links = [dict(kind="branch", source=[0, .2, .3], target=target, targetAt=.5)]
        plate = Plate("Сборка", [first, second], marks=([target], [[target[0], .4, .1]], links), raft_overlap=False)
        partial = project_file.selected_plate(plate, [second.id])
        project_file.save_plates(self.path, [partial], 0, self.message["settings"])
        loaded, _, _ = project_file.load(self.path, with_plates=True)
        joined = project_file.append_plates([plate], loaded, count(5))
        result = joined[1]
        self.assertEqual(result.name, "Сборка (2)")
        self.assertIs(result.raft_overlap, False)
        self.assertEqual(result.marks, ([[3, .2, .3]], [[3, .4, .1]], []))
        self.assertEqual(result.parts[0].group, 5)
        self.assertNotEqual(result.parts[0].instance, second.instance)
        self.assertEqual(result.parts[0].xy, second.xy)
        self.assertIs(joined[0], plate)
        self.assertEqual(plate.marks[2], links)

    def test_failed_write_keeps_previous_project(self):
        project_file.save(self.path, self.parts, self.message)
        original = self.path.read_bytes()
        with patch.object(ZipFile, "writestr", side_effect=OSError("disk full")), self.assertRaises(OSError):
            project_file.save(self.path, [], self.message)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_damaged_project_with_missing_geometry_or_invalid_marks(self):
        project_file.save(self.path, self.parts, self.message)
        with ZipFile(self.path) as zip_file:
            entries = {name: zip_file.read(name) for name in zip_file.namelist()}
        for change in ("missing", "mark"):
            with self.subTest(change=change), ZipFile(self.path, "w") as zip_file:
                for name, content in entries.items():
                    if change == "missing" and name == "1.faces":
                        continue
                    if change == "mark" and name == "project.json":
                        content = json.dumps({**json.loads(content), "drains": [[999, 0, 0]]})
                    zip_file.writestr(name, content)
            with self.assertRaises(ValueError):
                project_file.load(self.path)
