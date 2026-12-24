"""Ordered auto-support pass persistence and the desktop engine contract."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import primitive
import project_file
import resin_editor as editor
import sla_profiles

PASSES = [
    {"target": "islands", "density": 100, "diameter": .6},
    {"target": "overhangs", "density": 180, "diameter": .3},
]


class SupportPasses(unittest.TestCase):
    def test_preset_and_project_round_trip_retains_order_and_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(editor, "STATE", Path(tmp)):
            printer = editor.DEFAULTS["printers"][0]
            routing = {"supportClearance": .2, "maxTipOffset": 2.5}
            active = sla_profiles.profile("prints", printer["model"], "Series", dict(routing, supportPasses=PASSES))
            self.assertEqual(active["supportPasses"], PASSES)
            sla_profiles.update("prints", printer["model"], active["name"], active)
            prints = sla_profiles.load()["prints"]
            saved = next(p for p in prints if p["name"] == "Series")
            self.assertEqual(saved["supportPasses"], PASSES)
            self.assertEqual({key: saved[key] for key in routing}, routing)
            self.assertEqual(next(p for p in prints if p["name"] != "Series")["supportPasses"], [])
            path = Path(tmp) / "series.liquid"
            message = dict(settings=dict(prints=active, printer=printer, resins={"name": "Resin"}), points=[], drains=[])
            project_file.save(path, [], message)
            saved = project_file.load(path)[1]["prints"]
            self.assertEqual(saved["supportPasses"], PASSES)
            self.assertEqual({key: saved[key] for key in routing}, routing)
            with ZipFile(path) as archive:
                self.assertEqual(json.loads(archive.read("project.json"))["version"], 7)

    def test_independent_geometry_round_trip(self):
        strong = dict(PASSES[0], profile="Strong", supportStyle="tree", buildPlateOnly=True, angle=55,
                      pillarDiameter=2, diameter=1.6, baseDiameter=4, baseHeight=.7,
                      headWidth=None, penetration=.3, bracing=True)
        fine = dict(PASSES[1], profile="Fine", target="both", supportStyle="pillar",
                    buildPlateOnly=False, angle=25, pillarDiameter=.5, diameter=.3, headWidth=.65,
                    supportClearance=.2, maxTipOffset=2.5)
        printer = editor.DEFAULTS["printers"][0]["model"]
        active = sla_profiles.profile("prints", printer, "Mixed", {"supportPasses": [strong, fine]})
        self.assertEqual(active["supportPasses"], [strong, fine])

    def test_rejects_invalid_profiles_and_pass_diameter_above_pillar(self):
        for override in ({"target": "base"}, {"density": True}, {"density": 0}, {"density": 3.5},
                         {"diameter": float("nan")}, {"diameter": .05}, {"diameter": 1.1},
                         {"supportClearance": -.1}, {"maxTipOffset": 31}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                editor.checked_support_passes([{**PASSES[0], **override}], 1)
        with self.assertRaises(ValueError):
            editor.checked_support_passes("[]", 1)

    def test_engine_gets_temporary_ordered_file_only_for_active_auto_passes(self):
        part = primitive("cube", [5, 5, 5])
        for command, mode, passes in (("preview", "auto", PASSES), ("slice", "auto", PASSES),
                                      ("preview", "auto", []), ("preview", "manual", PASSES)):
            with self.subTest(command=command, mode=mode, passes=passes), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / "points.json"
                host = editor.ResinEditor()
                host.scene = ("token", "Model", part.xyz, part.faces, path)
                host.read_instance = lambda _: host.scene[1:]
                host.read_support_mesh = lambda _: (part.xyz, part.faces)
                replies = []
                host.post_message = replies.append
                message = dict(cmd=command, token="token", mode=mode, supportPasses=passes,
                               supportClearance=.2, maxTipOffset=2.5, points=[[0, .2, .3]] if mode == "manual" else [],
                               device=editor.DEFAULTS["printers"][0], resin=editor.DEFAULTS["resins"][0])

                def run(args, report):
                    self.assertEqual(args[args.index("--support-clearance")+1], .2)
                    self.assertEqual(args[args.index("--max-tip-offset")+1], 2.5)
                    if mode == "auto" and passes:
                        series = args[args.index("--support-passes")+1]
                        self.assertEqual(json.loads(series.read_text()), PASSES)
                        self.assertEqual(series.parent.parent, root)
                    else:
                        self.assertNotIn("--support-passes", args)
                    if mode == "auto":
                        args[args.index("--contact-report")+1].write_text("[]")
                    else:
                        args[args.index("--support-stem-report")+1].write_text("[null]")
                    if command == "slice":
                        args[args.index("--island-report")+1].write_text('{"count":0,"weak_count":0}')
                    args[args.index("--support-view-report")+1].write_text(
                        '{"supportExteriorFaces":12,"supportTopRanges":[[1,3,4,3]]}')
                    return "done"

                with (patch.object(editor, "STATE", root),
                      patch.object(editor, "run_job", side_effect=run) as job,
                      patch.object(editor.threading, "Thread") as thread):
                    host.on_message(message)
                    thread.call_args.kwargs["target"]()
                    self.assertEqual(job.call_count, 1)
                    self.assertTrue(replies[-1].get("supportMesh"), replies[-1])
                    self.assertEqual(replies[-1]["supportExteriorFaces"], 12)
                    self.assertEqual(replies[-1]["supportTopRanges"], [[1, 3, 4, 3]])
                    self.assertEqual(list(root.iterdir()), [])

    def test_support_stl_welding_preserves_triangle_rows_for_the_view_report(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 1], [1, 0, 1]], dtype="<f4")
        # Deliberately nonconsecutive edges and a repeated triangle.
        original = np.array([[1, 3, 0], [2, 0, 0], [1, 3, 0], [0, 3, 2]], dtype="<u4")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "supports.stl"
            editor.write_stl(path, vertices, original)
            welded, triangles = editor.ResinEditor.read_support_mesh(path)
        self.assertEqual(len(welded), len(vertices))
        np.testing.assert_array_equal(welded[triangles], vertices[original])
