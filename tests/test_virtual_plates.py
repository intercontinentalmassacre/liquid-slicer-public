"""Project and batch slicing regressions for independent build plates."""
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from batch_prepare import prepare_parts
from build_plate import ArrangementError, GAP, combined, primitive
from plate_editor import PlateEditor
import project_file
import resin_editor
from virtual_plates import Plate, arrange_plates, arrange_selection, remap_marks


class PlateTests(unittest.TestCase):
    def setUp(self):
        self.settings = {
            "printer": dict(name="Mars", model="mars5-ultra", ip="", rest=1, bottom_rest=2),
            "prints": dict(name="Настройка", mode="manual"),
            "resins": dict(name="Смола", layer=.1, normal=3.4, bottom=30, bottom_layers=2, transition_layers=0),
        }

    def test_distribution_keeps_groups_linked_parts_and_marks(self):
        parts = [replace(primitive("cube", [8, 8, 8]), xy=(i*10, 0)) for i in range(6)]
        parts[0] = replace(parts[0], group=1)
        parts[1] = replace(parts[1], group=1)
        points = [[0, .2, .3], [24, .2, .3]]
        drains = [[12, .1, .3, 0., 0., 1.], [48, .1, .3]]
        links = [dict(kind="brace", source=points[0], target=points[1], sourceAt=.5, targetAt=.5)]
        layouts = arrange_plates(parts, [35, 20, 10], links)
        self.assertGreater(len(layouts), 1)
        self.assertEqual({p.id for row in layouts for p in row}, {p.id for p in parts})
        results = [remap_marks(parts, row, (points, drains, links)) for row in layouts]
        self.assertEqual([sum(len(mark_set[i]) for mark_set in results) for i in range(3)], [2, 2, 1])
        self.assertTrue(any({p.id for p in parts[:3]} <= {p.id for p in row} for row in layouts))

    def test_aligns_units_to_requested_edges_and_preserves_model_spacing(self):
        models = [primitive("cube", [9, 10, 4]), primitive("cube", [9, 10, 4])]
        bed = [44, 18, 20]
        packed, = arrange_plates(models, bed, options={"layoutX": "max", "layoutY": "min"})
        self.assertAlmostEqual(max(p.xy[0]+p.size[0]/2 for p in packed), bed[0]/2)
        self.assertAlmostEqual(min(p.xy[1]-p.size[1]/2 for p in packed), -bed[1]/2)
        self.assertAlmostEqual(abs(packed[0].xy[0]-packed[1].xy[0]), models[0].size[0]+GAP)

    def test_selected_layout_keeps_fixed_models_and_applies_gap_alignment_and_rotation(self):
        fixed = replace(primitive("cube", [8, 20, 2]), hidden=True)
        moving = primitive("cube", [10, 5, 2])
        excluded = replace(primitive("cube", [80, 80, 2]), print_enabled=False)
        parts = [fixed, moving, excluded]
        bed = (22, 20, 20)
        options = {"layoutGap": 1, "layoutX": "max", "layoutY": "min"}
        with self.assertRaisesRegex(ArrangementError, "не хватает места"):
            arrange_selection(parts, bed, [moving.id], options=options)
        unchanged, packed, skipped = arrange_selection(
            parts, bed, [moving.id], options={**options, "layoutRotate": 1})
        self.assertIs(unchanged, fixed)
        self.assertIs(skipped, excluded)
        self.assertAlmostEqual(packed.angles[2] % 180, 90)
        self.assertAlmostEqual(packed.xy[0]+packed.size[0]/2, bed[0]/2)
        self.assertAlmostEqual(packed.xy[1]-packed.size[1]/2, -bed[1]/2)
        self.assertGreaterEqual(packed.xy[0]-packed.size[0]/2-fixed.size[0]/2, 1)

    def test_selected_layout_respects_fixed_raft_with_optional_overlap(self):
        fixed = primitive("cube", [8, 26, 2])
        moving = primitive("cube", [5, 8, 2])
        bed = (28, 26, 20)

        def measure(models):
            part, = models
            x, y = part.xy
            half_width = part.size[0]/2 + 4
            half_depth = part.size[1]/2
            return (x-half_width, y-half_depth), (x+half_width, y+half_depth)

        with self.assertRaises(ArrangementError):
            arrange_selection([fixed, moving], bed, [moving.id], options={"layoutGap": 1}, raft_bounds=measure)
        unchanged, packed = arrange_selection(
            [fixed, moving], bed, [moving.id],
            options={"layoutGap": 1, "layoutRaftOverlap": 1}, raft_bounds=measure)
        self.assertIs(unchanged, fixed)
        self.assertGreaterEqual(abs(packed.xy[0]), 7.5)
        self.assertLessEqual(abs(packed.xy[0])+6.5, 14)

    def test_selected_layout_requires_complete_linked_units_and_preserves_anchors(self):
        parts = [replace(primitive("cube", [3, 3, 2]), xy=(i*8, 0)) for i in range(3)]
        parts[0] = replace(parts[0], group=1)
        parts[1] = replace(parts[1], group=1)
        points = [[0, .2, .3], [24, .2, .3]]
        links = [dict(kind="brace", source=points[0], target=points[1], sourceAt=.5, targetAt=.5)]
        with self.assertRaisesRegex(ValueError, "соединённые ручными опорами"):
            arrange_selection(parts, (55, 20, 20), [p.id for p in parts[:2]], links)
        layout = arrange_selection(parts, (55, 20, 20), [p.id for p in parts], links)
        self.assertAlmostEqual(layout[2].xy[0]-layout[0].xy[0], 16)
        self.assertEqual(remap_marks(parts, layout, (points, [], links)), (points, [], links))

    def test_selected_scope_is_explicit_and_never_creates_overflow_plates(self):
        fixed, moving = [primitive("cube", [14, 14, 2]) for _ in range(2)]
        editor = PlateEditor()
        parts, bed, marks = [fixed, moving], (20, 20, 20), ([], [], [])
        options = {"layoutScope": "selected"}
        self.assertEqual(len(editor.pack_plates(parts, bed, marks, options, None)), 2)
        with self.assertRaisesRegex(ArrangementError, "не хватает места"):
            editor.pack_plates(parts, bed, marks, options, None, selection=[moving.id])
        with self.assertRaisesRegex(ValueError, "Выберите"):
            editor.pack_plates(parts, bed, marks, options, None, selection=[])
        self.assertIs(parts[0], fixed)
        self.assertIs(parts[1], moving)

    def test_print_flag_changes_only_ordinary_parts_and_preserves_selection(self):
        class Editor(PlateEditor):
            def selection(self, message):
                return [p for p in self.parts if p.id in message["selection"]]

            def commit_layout(self, parts, selected, message, **kwargs):
                self.parts, self.selected = parts, selected

            def post_message(self, message):
                self.reply = message

        editor = Editor()
        editor.init_plates()
        model = primitive("cube", [3, 3, 3])
        cutter = replace(primitive("cone", [2, 2, 2]), print_enabled=False, cutter=True)
        editor.parts = [model, cutter]
        selected = [model.id, cutter.id]
        message = dict(cmd="part_flags", field="print_enabled", selection=selected)
        for enabled in (False, True):
            editor.edit_virtual_plate(dict(message, value=enabled))
            self.assertEqual(editor.parts[0].print_enabled, enabled)
            self.assertIs(editor.parts[1], cutter)
            self.assertEqual(editor.selected, selected)
        parts = editor.parts
        editor.edit_virtual_plate(dict(message, value=True, selection=[cutter.id]))
        self.assertIs(editor.parts, parts)
        self.assertEqual(editor.reply, {"plateIdle": True})

    def test_actual_raft_bounds_allow_raft_overlap_without_moving_models_together(self):
        engine = Path(__file__).resolve().parents[1]/"target/debug/liquid-slicer-engine"
        if not engine.exists():
            self.skipTest("debug slicer executable is unavailable")

        class Editor(PlateEditor, resin_editor.ResinEditor):
            pass

        models = [primitive("cube", [10, 10, 2]), primitive("cube", [10, 10, 2])]
        job = dict(device=self.settings["printer"], resin=self.settings["resins"], mode="auto",
                   raftStyle="plate", raftMargin=12.)
        editor = Editor()
        with patch.object(resin_editor, "APP", engine.parent):
            measure = editor.raft_measure(job, models, ([], [], []))
            low, high = measure(models[:1])
            width, height = [b-a for a, b in zip(low, high)]
            self.assertGreater(width, 24)
            bed = [width+10+GAP+.1, height+.1, 60]
            marks = ([], [], [])
            self.assertEqual(len(editor.pack_plates(models, bed, marks, {}, job)), 2)
            packed, = editor.pack_plates(models, bed, marks, {"layoutRaftOverlap": 1}, job)
            self.assertAlmostEqual(abs(packed[0].xy[0]-packed[1].xy[0]), 10+GAP)
            for model in packed:
                lo, hi = measure([model])
                self.assertTrue(all(-size/2-.001 <= a < b <= size/2+.001
                                    for size, a, b in zip(bed, lo, hi)))
            xyz, faces, offset = combined(packed)
            for overlap in (False, True):
                spec = {**job, "_raftUnits": ([0, 1], []), "_raftOverlap": overlap}
                run, _, _ = editor.slice_work("preview", spec, "Pads", xyz, faces,
                                               tuple(len(p.faces) for p in packed), [{}, {}], offset, packed, False)
                if overlap:
                    run(lambda _: None)
                else:
                    with self.assertRaisesRegex(RuntimeError, "Пересекаются габариты подложек"):
                        run(lambda _: None)


    def test_excluded_model_uses_no_packing_area_or_extra_plate(self):
        active = primitive("cube", [10, 10, 10])
        excluded = replace(primitive("cube", [800, 800, 800]), print_enabled=False, cutter=True)
        layouts = arrange_plates([active, excluded], [20, 20, 20])
        self.assertEqual([[p.id for p in row] for row in layouts], [[active.id, excluded.id]])
        self.assertIs(layouts[0][1], excluded)

    def test_project_v10_preserves_names_lock_independent_flags_and_legacy_import(self):
        part = replace(primitive("cube", [2, 2, 2]), hidden=True)
        second = replace(primitive("cube", [3, 2, 2]), print_enabled=False)
        marks = ([[1, .2, .3]], [[2, .4, .3]], [])
        plates = [Plate("Стол с именем", [part], marks=marks, locked=True, raft_overlap=True),
                  Plate("Пустой стол"), Plate("Другой", [second])]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"project.liquid"
            self.settings["prints"]["layoutScope"] = "selected"
            project_file.save_plates(path, plates, 2, self.settings)
            loaded, active, config = project_file.load(path, with_plates=True)
            self.assertEqual(config["prints"]["layoutScope"], "selected")
            self.assertEqual(active, 2)
            self.assertEqual([p.name for p in loaded], [p.name for p in plates])
            self.assertEqual([p.locked for p in loaded], [True, False, False])
            self.assertEqual([p.raft_overlap for p in loaded], [True, None, None])
            self.assertTrue(loaded[0].parts[0].hidden)
            self.assertTrue(loaded[0].parts[0].print_enabled)
            self.assertFalse(loaded[2].parts[0].hidden)
            self.assertFalse(loaded[2].parts[0].print_enabled)
            self.assertEqual(loaded[0].marks, marks)
            self.assertEqual(loaded[2].marks, ([], [], []))
            del config["prints"]["layoutScope"]
            project_file.save(path, [replace(part, hidden=False)], dict(settings=config, points=[], drains=[]))
            loaded, active, config = project_file.load(path, with_plates=True)
            self.assertEqual((len(loaded), active), (1, 0))
            self.assertEqual(config["prints"]["layoutScope"], "all")

    def test_slice_all_writes_one_engine_file_per_printable_plate(self):
        engine = Path(__file__).resolve().parents[1]/"target/debug/liquid-slicer-engine"
        if not engine.exists():
            self.skipTest("debug slicer executable is unavailable")

        class Editor(PlateEditor, resin_editor.ResinEditor):
            def post_message(self, message):
                if message.get("done"):
                    self.reply = message
                    self.done.set()

            def clear_layers(self):
                pass

            def selection(self, message):
                return []

        editor = Editor()
        editor.init_plates()
        hidden_print = replace(primitive("cube", [3, 3, .6]), hidden=True)
        excluded = replace(primitive("cube", [800, 800, 800]), print_enabled=False, cutter=True)
        editor.parts = [hidden_print, excluded]
        editor.plates.extend([Plate("Второй", [primitive("cube", [6, 6, .6])]),
                              Plate("Непечатаемый", [excluded]), Plate("Пустой")])
        editor.done = threading.Event()
        message = dict(cmd="slice_all", device=self.settings["printer"], resin=self.settings["resins"], mode="none")
        with tempfile.TemporaryDirectory() as folder, patch.object(resin_editor, "APP", engine.parent), patch.object(resin_editor, "OUTPUT", Path(folder)):
            editor.slice_all_plates(message)
            self.assertTrue(editor.done.wait(45))
            self.assertTrue(editor.reply["ready"], editor.reply["text"])
            outputs = [Path(p) for p in editor.reply["plateFiles"]]
            self.assertEqual(len(outputs), 2, editor.reply["text"])
            self.assertTrue(outputs[0].name.startswith("Стол-1_"))
            self.assertTrue(outputs[1].name.startswith("Второй_"))
            self.assertTrue(all(p.is_file() for p in outputs))
            stats = []
            for path in outputs:
                output = resin_editor.subprocess.check_output([engine, "layer-analysis", path])
                stats.append(json.loads(output)["layers"][0]["pixels"])
            self.assertGreater(stats[0], 0)
            self.assertGreater(stats[1], stats[0])

    def test_batch_slices_tilted_plates_and_exports_prepared_3mf(self):
        engine = Path(__file__).resolve().parents[1]/"target/debug/liquid-slicer-engine"
        if not engine.exists():
            self.skipTest("debug slicer executable is unavailable")

        class Editor(PlateEditor, resin_editor.ResinEditor):
            def post_message(self, message):
                if message.get("done"):
                    self.reply = message
                    self.done.set()

            def clear_layers(self):
                pass

            def selection(self, message):
                return []

        from zipfile import ZipFile
        editor = Editor()
        editor.init_plates()
        editor.done, editor.batch_cancel = threading.Event(), threading.Event()
        options = dict(batchAngleX=35, batchArrange=1, batchMesh="3mf")
        editor.parts = prepare_parts([primitive("cube", [4, 4, .8])], [30, 30, 30], options)
        editor.plates.append(Plate("Другой", prepare_parts([primitive("cube", [5, 5, .6])], [30, 30, 30], options)))
        message = dict(cmd="slice_all", batch=True, batchMesh="3mf", targets=[0, 1],
                       device=self.settings["printer"], resin=self.settings["resins"], mode="auto",
                       raftStyle="plate")
        with tempfile.TemporaryDirectory() as folder, patch.object(resin_editor, "APP", engine.parent), patch.object(resin_editor, "OUTPUT", Path(folder)):
            editor.slice_all_plates(message)
            self.assertTrue(editor.done.wait(45))
            self.assertTrue(editor.reply["batchDone"])
            outputs = [Path(p) for p in editor.reply["plateFiles"]]
            machine = resin_editor.MACHINES[self.settings["printer"]["model"]]
            self.assertEqual([p.suffix for p in outputs], ["." + machine.get("format", "ctb"), ".3mf"] * 2,
                             editor.reply["text"])
            for path in outputs[1::2]:
                with ZipFile(path) as archive:
                    model = archive.read("3D/3dmodel.model")
                    self.assertIn(b'name="Models"', model)
                    self.assertIn(b'name="Supports"', model)
            self.assertEqual([p.angles[0] for p in [editor.parts[0], editor.plates[1].parts[0]]], [35, 35])
            self.assertFalse(list(Path(folder).glob(".batch-*")))

    def test_cancel_batch_keeps_completed_outputs_and_stops_before_the_next_plate(self):
        class Editor(PlateEditor):
            def post_message(self, message):
                if message.get("done"):
                    self.reply = message
                    self.done.set()

            def clear_layers(self):
                pass

            def selection(self, message):
                return []

            def slice_work(self, cmd, job, name, *_args, cancel=None, **_kwargs):
                output = self.folder / f"{name}.ctb"
                def run(_report):
                    output.write_bytes(b"slice")
                    cancel.set()
                    return {}
                return run, output, job["device"]["model"]

        editor = Editor()
        editor.init_plates()
        editor.done, editor.batch_cancel = threading.Event(), threading.Event()
        editor.parts = [primitive("cube", [3, 3, .6])]
        editor.plates.append(Plate("Другой", [primitive("cube", [6, 6, .6])]))
        message = dict(cmd="slice_all", batch=True, batchMesh="none", batchProject=self.settings,
                       device=self.settings["printer"], resin=self.settings["resins"], mode="none")
        with tempfile.TemporaryDirectory() as folder:
            editor.folder = Path(folder)
            editor.slice_all_plates(message)
            self.assertTrue(editor.done.wait(3))
            self.assertIn("отменена", editor.reply["text"])
            self.assertEqual([p.name for p in editor.folder.iterdir()], ["Стол 1.ctb"])
            self.assertIsNone(editor.batch_cancel)


if __name__ == "__main__":
    unittest.main()
