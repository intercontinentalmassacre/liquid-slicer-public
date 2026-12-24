"""Transient CAD previews use the committed mesh path and current scene frame."""

from base64 import b64decode
from collections import deque
from dataclasses import replace
from pathlib import Path
from queue import Queue
from threading import Event
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import combined, position_hole, resize_selection
from cad_preview import CadPreviewWorker, calculate_preview, encode_preview_chunk, scene_center
from cad_aux_preview import edit_primitive
from edge_finish import edge_finish_plate
from feature_editor import edit_edge_feature, edit_extrusion
from mesh_boolean import boolean_plate
from tests.test_cad_features import circular_pattern, feature, linear_pattern
from tests.test_edge_reference import edge_where

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def created():
    parts, _, _ = edit_extrusion([], [], {"feature": feature()})
    return parts[0]


def preview_mesh(data):
    return tuple(np.frombuffer(b64decode(data[key]), dtype=dtype).reshape(-1, 3)
                 for key, dtype in (("vertices", "<f4"), ("faces", "<u4")))


class CadPreviewTests(unittest.TestCase):
    def test_wrap_preview_and_edit_follow_resized_cylinder(self):
        primitive = dict(kind="cylinder", dimensions=[24., 24., 16.], operation="separate")
        base = edit_primitive([], [], primitive, (150., 80., 180.), [], [], [], None)[0][0]
        cylinder = base.history.steps[0]
        frame = dict(origin=[12., 0., 0.], x=[0., 0., 1.], normal=[1., 0., 0.])
        datum = dict(operation="tangentPlane", frame=frame)
        with self.assertRaisesRegex(ValueError, "стенку цилиндра"):
            edit_extrusion([base], [base], dict(part=base.id, requireCylinderAttachment=True,
                           feature=dict(datum, frame=dict(frame, origin=[11., 0., 0.]))))
        base = edit_extrusion([base], [base], dict(part=base.id, feature=datum, requireCylinderAttachment=True))[0][0]
        base_volume = trimesh.Trimesh(base.original, base.faces, process=False).volume
        _, _, xy = combined([base])
        wrap = feature(operation="wrapEmboss", plane="face", planeFeature=1, frame=frame,
                       width=5., height=12., depth=1.5)
        body = base
        for operation, index, direction in (("wrapEmboss", None, 1), ("wrapCut", 2, -1)):
            message = dict(feature=dict(wrap, operation=operation), part=base.id, index=index)
            preview = calculate_preview("cad_extrude", [body], [body], message, None, xy, Event())
            preview_body = trimesh.Trimesh(*preview_mesh(preview), process=False)
            self.assertTrue(preview_body.is_volume)
            self.assertGreater((preview_body.volume - base_volume) * direction, 1.)
            self.assertEqual(preview["replacedIds"], [body.id])
            body = edit_extrusion([body], [body], message)[0][0]
            self.assertAlmostEqual(preview_body.volume,
                                   trimesh.Trimesh(body.original, body.faces, process=False).volume, places=2)
            self.assertEqual(len(body.history.steps), 3)
        resized = edit_extrusion([body], [body], dict(part=body.id, index=0,
                                feature=dict(cylinder, width=30., height=30.)))[0][0]
        self.assertEqual(resized.history.steps[2]["frame"]["origin"], [15., 0., 0.])
        self.assertEqual(resized.history.steps[2]["operation"], "wrapCut")
        self.assertEqual(len(base.history.steps), 2)

    def test_existing_part_preview_matches_real_mesh_without_neighbours_or_mutation(self):
        block = replace(created().mirror(0).transform((19., 3., -24.), (116., 89., 150.), (27., -18.)),
                        bottom=5.)
        neighbor = replace(created(), xy=(50., -15.), bottom=20.)
        parts = [block, neighbor]
        old_buffers = [part.original.copy() for part in parts]
        old_history = [part.history for part in parts]
        xyz, _, xy = combined(parts)
        center = scene_center(parts, xy)
        position = np.array([*block.xy, block.bottom + block.size[2] / 2], dtype="<f4")
        np.testing.assert_array_equal(xyz[:len(block.xyz)], block.xyz + position - center)

        hole = feature(operation="difference", u=-4., width=1.5, height=2., offset=-1., depth=8.)
        message = {"feature": hole, "part": block.id}
        drilled = edit_extrusion(parts, [block], message)[0][0]
        self.assertEqual(preview_mesh(calculate_preview("cad_extrude", parts, [block], message, None, xy, Event()))[1].size,
                         drilled.faces.size)
        parts = [drilled, neighbor]
        for action, pattern in (("cad_linear_pattern", linear_pattern(count=2)),
                                ("cad_circular_pattern", circular_pattern(count=2))):
            with self.subTest(action=action):
                message = {"feature": pattern, "part": drilled.id}
                expected = edit_extrusion(parts, [drilled], message)[0][0]
                result = calculate_preview(action, parts, [drilled], message, None, xy, Event())
                actual, faces = preview_mesh(result)
                offset = np.array([*expected.xy, expected.bottom + expected.size[2] / 2], dtype="<f4")
                np.testing.assert_array_equal(actual, expected.xyz + offset - center)
                # Boolean rebuilds may triangulate a coplanar area differently.
                preview = trimesh.Trimesh(actual, faces, process=False)
                commit = trimesh.Trimesh(expected.xyz, expected.faces, process=False)
                self.assertTrue(preview.is_volume)
                self.assertAlmostEqual(preview.volume, commit.volume, places=3)
                self.assertEqual(result["replacedIds"], [drilled.id])
        for part, buffer, history in zip([block, neighbor], old_buffers, old_history):
            np.testing.assert_array_equal(part.original, buffer)
            self.assertIs(part.history, history)

    def test_empty_plate_preview_uses_table_frame_and_no_replacement(self):
        message = {"feature": feature(u=9., v=-7., offset=-3., depth=2.), "part": None}
        result = calculate_preview("cad_extrude", [], [], message, None, [0., 0.], Event())
        xyz, faces = preview_mesh(result)
        np.testing.assert_array_equal(xyz.min(axis=0), [-1., -14., 0.])
        np.testing.assert_array_equal(xyz.max(axis=0), [19., 0., 2.])
        self.assertEqual(len(faces), 12)
        self.assertEqual(result["replacedIds"], [])

    def test_finish_edge_and_edit_edge_preview_match_committed_geometry(self):
        block = created()
        _, _, xy = combined([block])
        face, edge = edge_where(block.original, block.faces,
                                lambda ends: np.allclose(ends[:, [0, 2]], [10., 6.]))
        message = dict(part=block.id, face=face, edge=edge, operation="chamfer", size=.4)
        edited = edge_finish_plate([block], block, face, edge, "chamfer", .4, [], [])[0][0]
        result = calculate_preview("finish_edge", [block], [block], message, None, xy, Event())
        for part, shape in ((block, edited), (edited, None)):
            if shape is None:
                request = dict(part=edited.id, index=1, size=.8)
                shape = edit_edge_feature([edited], [edited], request)[0][0]
                result = calculate_preview("edit_edge_feature", [edited], [edited], request, None, xy, Event())
            xyz, faces = preview_mesh(result)
            offset = np.array([*shape.xy, shape.bottom + shape.size[2] / 2], dtype="<f4")
            np.testing.assert_array_equal(xyz, shape.xyz + offset - scene_center([part], xy))
            np.testing.assert_array_equal(faces, shape.faces)

    def test_auxiliary_actions_use_commit_geometry_and_only_replace_changed_parts(self):
        block = replace(created(), xy=(12., -3.), bottom=2.)
        cutter = replace(created(), xy=(17., -3.), bottom=1., cutter=True, print_enabled=False)
        neighbor = replace(created(), xy=(40., 20.), bottom=0.)
        parts = [block, cutter, neighbor]
        _, _, xy = combined(parts)
        bed = (150., 80., 180.)
        center = scene_center(parts, xy)
        cancel = Event()

        primitive = dict(kind="cube", dimensions=[4., 5., 6.], operation="separate")
        added = edit_primitive(parts, [], primitive, bed, [], [], [], cancel)[0][-1]
        cut = dict(operation="difference", base=block.id)
        intersection = boolean_plate(parts, [block, cutter], "difference", block.id, [], [], cancel=cancel)[0][0]
        size = dict(dimensions=[18., 11., 5.])
        resized = resize_selection(parts, [block.id], size["dimensions"])[0]
        placement = dict(cutter=cutter.id, base=block.id, offsets=[3., 4.], sides=["min", "max"])
        moved = position_hole(parts, [cutter.id], placement)[1]

        for action, selected, args, expected, replaced_ids in (
            ("add_primitive", [], primitive, added, []),
            ("boolean", [block, cutter], cut, intersection, [block.id, cutter.id]),
            ("size_selection", [block], size, resized, [block.id]),
            ("position_hole", [cutter], placement, moved, [cutter.id]),
        ):
            with self.subTest(action=action):
                result = calculate_preview(action, parts, selected, args, bed, xy, cancel)
                self.assertEqual(result["replacedIds"], replaced_ids)
                if action == "position_hole":
                    np.testing.assert_array_equal(result["cutterXY"], moved.xy)
                vertices, faces = preview_mesh(result)
                position = np.array([*expected.xy, expected.bottom + expected.size[2] / 2], dtype="<f4")
                np.testing.assert_array_equal(vertices.min(axis=0), (expected.xyz + position - center).min(axis=0))
                np.testing.assert_array_equal(vertices.max(axis=0), (expected.xyz + position - center).max(axis=0))
                self.assertEqual(len(faces), len(expected.faces))
        self.assertEqual(parts, [block, cutter, neighbor])
        no_change = calculate_preview("size_selection", parts, [block], {"dimensions": block.size}, bed, xy, cancel)
        self.assertEqual(no_change, dict(replacedIds=[], noChange=True))

    def test_packet_boundaries_preserve_the_complete_indexed_mesh(self):
        message = {"feature": feature(), "part": None}
        small = calculate_preview("cad_extrude", [], [], message, None, [0., 0.], Event())
        with patch("cad_preview.PREVIEW_CHUNK_BYTES", 13):
            large = calculate_preview("cad_extrude", [], [], message, None, [0., 0.], Event())
            for key, actual in zip(("vertices", "faces"), preview_mesh(small)):
                pieces = [b64decode(encode_preview_chunk(large["buffers"], key, offset))
                          for offset in range(0, large[key], 13)]
                self.assertEqual(b"".join(pieces), actual.tobytes())
                self.assertIsNone(encode_preview_chunk(large["buffers"], key, large[key]))

    def test_worker_discards_stale_results_already_queued_for_delivery(self):
        tasks, deliveries = Queue(), Mock()
        worker = CadPreviewWorker(lambda callback, result: tasks.put((callback, result)))
        self.addCleanup(worker.close)
        worker.submit(1, lambda cancel: {"vertices": "old"}, deliveries)
        old_callback, old_result = tasks.get(timeout=5)
        worker.submit(2, lambda cancel: {"vertices": "new"}, deliveries)
        worker.cancel(1)
        old_callback(old_result)
        deliveries.assert_not_called()
        callback, result = tasks.get(timeout=5)
        callback(result)
        deliveries.assert_called_once_with({"vertices": "new"})

    def test_worker_cancels_running_request_and_reports_current_error(self):
        tasks, deliveries = Queue(), Mock()
        worker = CadPreviewWorker(lambda callback, result: tasks.put((callback, result)))
        self.addCleanup(worker.close)
        entered, stopped = Event(), Event()

        def running(cancel):
            entered.set()
            if cancel.wait(5):
                stopped.set()
            return {"vertices": "stale"}

        def invalid(_cancel):
            raise ValueError("Неверный размер.")

        worker.submit(1, running, deliveries)
        self.assertTrue(entered.wait(5))
        worker.submit(2, invalid, deliveries)
        callback, result = tasks.get(timeout=5)
        callback(result)
        self.assertTrue(stopped.is_set())
        deliveries.assert_called_once_with({"error": "Неверный размер."})


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class CadPreviewHandlerTests(unittest.TestCase):
    def test_host_drops_old_scene_and_request_when_delivering(self):
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.init_plates()
        editor.parts = [created()]
        editor.selected = editor.parts[0].id
        editor.printer = "mars5-ultra"
        editor.scene = ("current",)
        editor.closed = editor.busy = False
        editor.undo_stack, editor.redo_stack = deque([object()]), deque([object()])
        editor.commit_layout = Mock()
        editor.post_message = Mock()
        editor.cad_preview_worker = Mock()
        message = dict(request=1, token="current", action="cad_extrude", part=editor.selected,
                       feature=feature(operation="difference"))

        editor.request_cad_preview(dict(message, token="old"))
        editor.cad_preview_worker.submit.assert_not_called()
        editor.request_cad_preview(message)
        _, calculate, deliver = editor.cad_preview_worker.submit.call_args.args
        with patch.object(desktop, "calculate_preview", return_value={"error": "test"}) as run:
            self.assertEqual(calculate(Event()), {"error": "test"})
            self.assertIs(run.call_args.args[1], editor.parts)
        editor.request_cad_preview(message)
        self.assertEqual(editor.cad_preview_worker.submit.call_count, 1)
        editor.scene = ("next",)
        deliver({"vertices": "stale"})
        editor.post_message.assert_not_called()
        editor.commit_layout.assert_not_called()
        self.assertEqual(len(editor.undo_stack), 1)
        self.assertEqual(len(editor.redo_stack), 1)
        self.assertFalse(editor.busy)

    def test_chunk_stream_stays_with_active_empty_plate_and_releases_when_cancelled(self):
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.init_plates()
        editor.plates[0].parts = [replace(created(), xy=(64., -30.), bottom=7.)]
        editor.plates.append(desktop.Plate("Текущий"))
        editor.active_plate = 1
        editor.parts = editor.plates[1].parts
        editor.printer = "mars5-ultra"
        editor.scene = None
        editor.plate_offset = (0., 0.)
        editor.closed = editor.busy = False
        editor.post_message = Mock()
        editor.cad_preview_worker = Mock()
        message = dict(request=1, token=None, action="cad_extrude", part=None, feature=feature(u=12., v=-7.))
        editor.request_cad_preview(message)
        _, calculate, deliver = editor.cad_preview_worker.submit.call_args.args

        with patch("cad_preview.PREVIEW_CHUNK_BYTES", 13):
            deliver(calculate(Event()))
            data = editor.post_message.call_args.args[0]["cadPreview"]
            self.assertEqual(data["part"], None)
            self.assertIsInstance(data["vertices"], int)
            pieces = []
            for offset in range(0, data["vertices"], 13):
                editor.request_cad_preview_chunk(dict(request=1, token=None, stream="vertices", offset=offset))
                pieces.append(b64decode(editor.post_message.call_args.args[0]["cadPreviewChunk"]["chunk"]))
            vertices = np.frombuffer(b"".join(pieces), dtype="<f4").reshape(-1, 3)
            np.testing.assert_array_equal(vertices.min(axis=0), [2., -14., 0.])
            np.testing.assert_array_equal(vertices.max(axis=0), [22., 0., 6.])

        editor.cancel_cad_preview(1)
        self.assertIsNone(editor.cad_preview_transfer)
        editor.post_message.reset_mock()
        editor.request_cad_preview_chunk(dict(request=1, token=None, stream="vertices", offset=0))
        editor.post_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
