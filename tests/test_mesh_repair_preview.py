"""Verify that the repair forecast reports selected meshes without editing them."""
from collections import deque
from dataclasses import replace
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part
import mesh_repair

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def triangle(name):
    return Part.load(name, np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float),
                     np.array([[0, 1, 2]], dtype="<u4"))


def engine_reply(**counts):
    report = dict(duplicates=0, degenerate=0, flipped=0, holes=0, warped_holes=0,
                  open_edges=0, open_edge_sample=[], non_manifold=0, conflicts=0, face_count=1)
    report.update(counts)
    body = np.array([0, 1, 2, 0], dtype="<u4").tobytes()
    return CompletedProcess([], 0, stdout=json.dumps(report).encode() + b"\n" + body)


class MeshRepairPreview(unittest.TestCase):
    def test_sums_fix_and_residual_counts_without_preparing_geometry(self):
        first, second = triangle("first"), triangle("second")
        replies = [engine_reply(duplicates=2, degenerate=1, open_edges=6, open_edge_sample=[[42, 99]]),
                   engine_reply(duplicates=3, flipped=1, holes=2, warped_holes=1, open_edges=8,
                                non_manifold=1, conflicts=1)]
        with patch("mesh_repair.subprocess.run", side_effect=replies) as run, \
                patch("mesh_repair.repair_part", side_effect=AssertionError("prepared geometry")):
            text = mesh_repair.preview_repair(Path("engine"), [first, second])
        for call, part in zip(run.call_args_list, (first, second), strict=True):
            self.assertEqual(call.args[0], ["engine", "repair-mesh"])
            self.assertEqual(call.kwargs["input"], b"\x03\x00\x00\x00" + part.original.tobytes() + part.faces.tobytes())
        self.assertIn("дубли (5)", text)
        self.assertIn("вырожденные грани (1)", text)
        self.assertIn("переориентированные грани (1)", text)
        self.assertIn("закрытые отверстия (2), из них с неплоским контуром (1)", text)
        self.assertIn("открытые рёбра (14)", text)
        self.assertIn("рёбра с тремя и более гранями (1)", text)
        self.assertIn("оболочки с противоречивой ориентацией (1)", text)
        self.assertNotIn("42", text)
        self.assertNotIn("99", text)

    def test_clean_mesh_and_incomplete_result(self):
        part = triangle("clean")
        reply = engine_reply()
        with patch("mesh_repair.subprocess.run", return_value=reply):
            self.assertEqual(mesh_repair.preview_repair("engine", [part]), "Проверенные дефекты не обнаружены.")
            reply.stdout = reply.stdout[:-4]
            with self.assertRaisesRegex(ValueError, "Неполный результат"):
                mesh_repair.preview_repair("engine", [part])

    def test_targeted_forecast_reports_fixes_and_unrelated_defects(self):
        part = triangle("orientation")
        with patch("mesh_repair.subprocess.run", return_value=engine_reply(
                flipped=1, open_edges=3, remaining_duplicates=2, inconsistent_edges=1)) as run:
            text = mesh_repair.preview_repair("engine", [part], mode="orientation")
        self.assertEqual(run.call_args.args[0], ["engine", "repair-mesh", "--mode", "orientation"])
        self.assertIn("переориентированные грани (1)", text)
        self.assertIn("открытые рёбра (3)", text)
        self.assertIn("дублирующиеся грани (2)", text)
        self.assertIn("рёбра с несогласованными направлениями граней (1)", text)

    def test_advanced_forecast_reports_shell_removals(self):
        parts = [triangle("first"), triangle("second")]
        replies = [engine_reply(removed_shells=1, removed_shell_faces=12),
                   engine_reply(holes=1, warped_holes=1, removed_shells=2, removed_shell_faces=44)]
        with patch("mesh_repair.subprocess.run", side_effect=replies) as run:
            text = mesh_repair.preview_repair("engine", parts, mode="advanced")
        for call in run.call_args_list:
            self.assertEqual(call.args[0], ["engine", "repair-mesh", "--mode", "advanced"])
        self.assertIn("закрытые отверстия (1), из них с неплоским контуром (1)", text)
        self.assertIn("лишние внутренние оболочки (3, граней — 56)", text)

    def test_invalid_mode_is_rejected_before_launching_the_engine(self):
        part = triangle("invalid")
        with patch("mesh_repair.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "Неизвестный режим ремонта сетки"):
                mesh_repair.preview_repair("engine", [part], mode="invalid")
            with self.assertRaisesRegex(ValueError, "Неизвестный режим ремонта сетки"):
                mesh_repair.repair_plate("engine", [part], {part.id}, [], [], mode=["orientation"])
        run.assert_not_called()

    def test_detect_errors_distinguishes_defects_from_components_and_limits(self):
        merged = Part.load("merged", np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                                               [2, 0, 0], [3, 0, 0], [2, 1, 0]], dtype=float),
                           np.array([[0, 1, 2], [3, 4, 5]], dtype="<u4"))
        damaged = triangle("damaged")
        incomplete = engine_reply(open_edges=6, intersection_faces_unchecked=2, face_count=2)
        incomplete.stdout += np.array([3, 4, 5, 1], dtype="<u4").tobytes()
        with patch("mesh_repair.subprocess.run", side_effect=[incomplete, engine_reply(non_manifold=1)]) as run:
            reports = mesh_repair.detect_errors("engine", [merged, damaged])
        for call in run.call_args_list:
            self.assertEqual(call.args[0], ["engine", "repair-mesh", "--mode", "inspect"])
        self.assertEqual(reports, [
            {"name": "merged", "defects": [("открытые рёбра", 6)],
             "details": [("компоненты по общим рёбрам", 2), ("грани с неполной проверкой пересечений", 2)]},
            {"name": "damaged", "defects": [("рёбра с тремя и более гранями", 1)],
             "details": [("компоненты по общим рёбрам", 1)]},
        ])


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class RepairPreviewHandler(unittest.TestCase):
    def test_detection_rejects_an_obsolete_result_without_editing_the_plate(self):
        a = replace(triangle("a"), group=5)
        b = replace(triangle("b"), group=5)
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts = [a, b]
        editor.selected = b.id
        editor.scene = ("newest",)
        editor.busy = editor.closed = False
        editor.post_message = Mock()
        editor.commit_layout = Mock(side_effect=AssertionError("attempted to modify the plate"))
        message = {"token": "newest", "meshErrorRequest": 1, "selection": [b.id]}
        callbacks = []
        with patch.object(desktop.mesh_repair, "detect_errors", return_value=[]) as detect, \
                patch.object(desktop.threading, "Thread", side_effect=lambda target, daemon: Mock(start=target)), \
                patch.object(desktop.GLib, "idle_add", side_effect=lambda callback, *args: callbacks.append((callback, args))):
            editor.detect_mesh_errors(dict(message, token="stale"))
            detect.assert_not_called()
            editor.detect_mesh_errors(message)
            self.assertEqual(detect.call_args.args[1], [a, b])
            self.assertTrue(editor.busy)
            editor.scene = ("new selection scene",)
            finish, args = callbacks.pop()
            finish(*args)
        self.assertFalse(editor.busy)
        reply = editor.post_message.call_args.args[0]
        self.assertIn("Геометрия изменилась", reply["meshError"])
        self.assertNotIn("meshErrors", reply)
        editor.commit_layout.assert_not_called()

    def test_read_only_request_uses_group_selection_and_rejects_stale_scene(self):
        a = replace(triangle("a"), group=5)
        b = replace(triangle("b"), group=5)
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        original = [a, triangle("not selected"), b]
        editor.parts = original
        editor.selected = b.id
        editor.scene = ("newest",)
        editor.busy = editor.closed = False
        editor.undo_stack, editor.redo_stack = deque([object()]), deque([object()])
        editor.post_message = Mock()
        editor.commit_layout = Mock(side_effect=AssertionError("attempted to modify the plate"))
        message = {"token": "newest", "repairPreviewRequest": 1, "selection": [b.id], "repairMode": "orientation"}
        before_history = (tuple(editor.undo_stack), tuple(editor.redo_stack))
        with patch.object(desktop.mesh_repair, "preview_repair", return_value="forecast") as forecast, \
                patch.object(desktop.threading, "Thread", side_effect=lambda target, daemon: Mock(start=target)), \
                patch.object(desktop.GLib, "idle_add", side_effect=lambda callback, *args: callback(*args)):
            editor.preview_repair(dict(message, token="stale"))
            forecast.assert_not_called()
            self.assertIn("Геометрия изменилась", editor.post_message.call_args.args[0]["repairPreview"])

            editor.preview_repair(message)
            self.assertEqual(forecast.call_args.args[1], [a, b])
            self.assertEqual(forecast.call_args.kwargs["mode"], "orientation")
            self.assertEqual(editor.post_message.call_args.args[0], {
                "plateIdle": True, "repairPreview": "forecast", "repairPreviewRequest": 1,
                "repairPreviewScene": "newest",
            })
        self.assertFalse(editor.busy)
        self.assertIs(editor.parts, original)
        self.assertEqual((tuple(editor.undo_stack), tuple(editor.redo_stack)), before_history)
        editor.commit_layout.assert_not_called()
