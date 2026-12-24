"""Check the bridge between repaired face indices and the plate's editable marks."""
import json
import sys
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part, direction_basis, mesh_history_base, world_vertices
from mesh_repair import COATED, describe, preview_repair, repair_plate
from support_links import checked_links

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def native_response(faces, destinations, *, vertices=None, **counts):
    faces = np.array(faces, dtype='<u4')
    report = dict(duplicates=0, degenerate=0, flipped=0, holes=0, face_count=len(faces), open_edge_sample=[])
    report.update(counts)
    vertex_data = b''
    if vertices is not None:
        report['vertex_count'] = len(vertices)
        vertex_data = np.asarray(vertices, dtype='<f8').tobytes()
    stdout = json.dumps(report).encode() + b'\n' + vertex_data + faces.tobytes() + np.array(destinations, dtype='<u4').tobytes()
    return CompletedProcess([], 0, stdout=stdout)


class MeshRepair(unittest.TestCase):
    def test_coated_moves_only_surface_marks_and_preserves_pose_and_drain_direction(self):
        vertices = np.array([[x, y, z] for z in (1, 3, 0) for x, y in ((0, 0), (4, 0), (0, 4))], float)
        faces = np.arange(9, dtype='<u4').reshape(3, 3)
        part = Part.load('coated', vertices, faces).mirror(0).transform((12, -48, 70), (120, 80, 150), (13, 9))
        part = mesh_history_base(replace(part, bottom=8., settings={'wall': 2.}, group=6))
        other = Part.load('other', vertices[:3], faces[:1])
        new_vertices = np.vstack((part.original[[5, 0, 4, 1, 3]], [-2, 1, 1]))
        response = native_response([[1, 3, 5], [2, 0, 4]], [0xffffffff, 1, 0xffffffff],
                                   vertices=new_vertices, removed_shells=1, removed_shell_faces=1)
        # The first mark is on a surviving fragment. The second and third lie on removed surfaces.
        points = [[0, .08, .25], [0, .6, .05], [2, .2, .2], [3, .3, .3]]
        drains = [[1, .2, .3, .5, -.8, .1], [*points[0], .4, .2, -.3]]
        link = dict(kind='brace', source=points[0], target=points[3], sourceAt=.35, targetAt=.45)
        lost = dict(kind='branch', source=points[2], target=points[3], targetAt=.45)
        with patch('mesh_repair.subprocess.run', return_value=response) as run:
            parts, (moved, moved_drains, links), changed, report, edges = repair_plate(
                'codec', [part, other], {part.id}, points, drains, links=[link, lost], mode=COATED)
            text = preview_repair('codec', [part], COATED, parts=[part, other],
                                  points=points, drains=drains, links=[link, lost])
        self.assertEqual(run.call_args.args[0], ['codec', 'repair-mesh', '--mode', COATED])
        self.assertEqual(run.call_args.kwargs['input'][:4], len(vertices).to_bytes(4, 'little'))
        self.assertIn('Будет утрачено привязок к граням — 2', text)
        self.assertIn('Будет удалено ручных связей опор — 1', text)
        self.assertTrue(changed)
        self.assertEqual(edges, [])
        fixed, unchanged = parts
        self.assertIs(unchanged, other)
        self.assertIsNone(fixed.history)
        for field in ('id', 'group', 'settings', 'angles', 'scale', 'mirrored'):
            self.assertEqual(getattr(fixed, field), getattr(part, field))
        self.assertEqual((report['lost_marks'], report['lost_links'], report['coated_new_faces']), (2, 1, 1))
        self.assertEqual(moved[1], [2, .3, .3])
        self.assertEqual(links, [{**link, 'source': moved[0], 'target': moved[1]}])

        def world_mark(p, mark):
            f, u, v, *extra = mark
            xyz = world_vertices(p)[p.faces[f]]
            return np.array([1-u-v, u, v]) @ xyz, np.asarray(extra) @ direction_basis(xyz) if extra else []

        for old, new in zip([points[0], *drains], [moved[0], *moved_drains], strict=True):
            for expected, actual in zip(world_mark(part, old), world_mark(fixed, new), strict=True):
                np.testing.assert_allclose(actual, expected, atol=1e-6)
        self.assertIn('Утрачено привязок к граням — 2', describe(report, changed, COATED))

    def test_coated_no_change_keeps_history_and_marks_and_rejects_bad_indices(self):
        part = mesh_history_base(Part.load('solid', np.eye(3), np.array([[0, 1, 2]], dtype='<u4')))
        points, drains, links = [[0, .2, .3]], [], []
        response = native_response(part.faces, [0], vertices=part.original)
        with patch('mesh_repair.subprocess.run', return_value=response):
            parts, marks, changed, _, _ = repair_plate('codec', [part], {part.id}, points, drains, links=links,
                                                        mode=COATED)
        self.assertIs(parts[0], part)
        self.assertFalse(changed)
        for actual, expected in zip(marks, (points, drains, links), strict=True):
            self.assertIs(actual, expected)
        bad = native_response([[0, 1, 3]], [0], vertices=part.original)
        with patch('mesh_repair.subprocess.run', return_value=bad):
            with self.assertRaisesRegex(ValueError, 'повреждена наружная оболочка'):
                preview_repair('codec', [part], COATED)

    def test_coated_drops_marks_equally_near_different_surfaces(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
        faces = np.array([[0, 1, 2]], dtype='<u4')
        part = Part.load('ambiguous', vertices, faces)
        layers = np.vstack((vertices - [0, 0, .000002], vertices + [0, 0, .000002]))
        response = native_response([[0, 1, 2], [3, 4, 5]], [0xffffffff], vertices=layers)
        with patch('mesh_repair.subprocess.run', return_value=response):
            _, (contacts, _, _), _, report, _ = repair_plate(
                'codec', [part], {part.id}, [[0, .2, .3]], [], mode=COATED)
        self.assertEqual(contacts, [])
        self.assertEqual(report['lost_marks'], 1)

    def test_compaction_preserves_world_positions_and_mark_order(self):
        vertices = np.array([[0,0,0], [2,0,0], [15,4,12], [0,0,2], [0,2,0]], float)
        old_faces = np.array([[0,1,4], [0,4,3], [4,0,1], [2,2,0]], dtype="<u4")
        part = Part.load("damaged", vertices, old_faces).transform((10, 20, -8), (110, 90, 130), (4, 9))
        other = Part.load("other", vertices[[0,1,4]], np.array([[0,1,2]], dtype="<u4"))
        # The duplicate and face 0 both map onto the reversed first face.
        faces = np.array([[0,4,1], [0,4,3]], dtype="<u4")
        response = native_response(faces, [0, 1, 0, 0xffffffff], duplicates=1, degenerate=1, flipped=1,
                                   open_edge_sample=[[1, 4]])
        points = [[4, .11, .22], [2, .15, .65], [1, .21, .16]]
        angled_drain = [2, .15, .65, .25, -.5, .7]
        cross_part = dict(kind="brace", source=points[1], target=points[0], sourceAt=.35, targetAt=.45)
        lost = dict(kind="branch", source=[3, .4, .1], target=points[0], targetAt=.55)
        with patch("mesh_repair.subprocess.run", return_value=response):
            parts, (mapped, drains, links), changed, counts, edges = repair_plate(
                "codec", [part, other], {part.id}, points, [[3, .4, .1], angled_drain], links=[cross_part, lost])
        self.assertEqual(edges, [(1, 3)])
        self.assertTrue(changed)
        self.assertIs(parts[1], other)
        self.assertEqual(counts["lost_marks"], 1)
        self.assertEqual(counts["lost_links"], 1)
        self.assertEqual(links, [{**cross_part, "source": mapped[1], "target": mapped[0]}])
        self.assertEqual(checked_links(links, 3, mapped), links)
        self.assertEqual(len(parts[0].xyz), 4)
        self.assertEqual(mapped[0], [2, .11, .22])

        def world(p, mark):
            f,u,v = mark
            center = [*p.xy, p.bottom + p.size[2]/2]
            return center + np.dot([1-u-v,u,v], p.xyz[p.faces[f]])

        for before, after in zip(points[1:], mapped[1:]):
            np.testing.assert_allclose(world(part, before), world(parts[0], after), atol=1e-6)
        repaired_drain, = drains
        np.testing.assert_allclose(world(part, angled_drain[:3]), world(parts[0], repaired_drain[:3]), atol=1e-6)
        original_dir = angled_drain[3:] @ direction_basis(part.xyz[part.faces[2]])
        repaired_dir = repaired_drain[3:] @ direction_basis(parts[0].xyz[parts[0].faces[0]])
        np.testing.assert_allclose(repaired_dir, original_dir, atol=1e-6)
        np.testing.assert_allclose(parts[0].transform(part.angles, part.scale, parts[0].xy).xyz,
                                   parts[0].xyz, atol=1e-6)

    def test_native_geometry_decides_whether_to_replace_a_part(self):
        part = mesh_history_base(Part.load("history", np.eye(3), np.array([[0, 1, 2]], dtype='<u4')))
        points, drains, links = [[0, .2, .5]], [], []
        response = native_response(part.faces, [0], flipped=1)
        with patch("mesh_repair.subprocess.run", return_value=response):
            parts, marks, changed, _, _ = repair_plate("codec", [part], {part.id}, points, drains, links=links)
        self.assertFalse(changed)
        self.assertIs(parts[0], part)
        for actual, expected in zip(marks, (points, drains, links)):
            self.assertIs(actual, expected)

        response = native_response([[0, 2, 1]], [0])
        with patch("mesh_repair.subprocess.run", return_value=response):
            parts, (contacts, _, _), changed, _, _ = repair_plate("codec", [part], {part.id}, points, drains)
        self.assertTrue(changed)
        self.assertIsNone(parts[0].history)
        self.assertNotEqual(parts[0].instance, part.instance)
        self.assertIs(parts[0].xyz, part.xyz)
        self.assertIs(parts[0].original, part.original)
        self.assertEqual(contacts, [[0, .5, .2]])

    def test_duplicate_contacts_do_not_leave_a_brace_between_the_same_anchor(self):
        part = Part.load("duplicates", np.eye(3), np.array([[0, 1, 2], [0, 1, 2]], dtype='<u4'))
        points = [[0, .2, .5], [1, .2, .5]]
        brace = dict(kind="brace", source=points[0], target=points[1], sourceAt=.35, targetAt=.45)
        with patch("mesh_repair.subprocess.run", return_value=native_response([[0, 1, 2]], [0, 0], duplicates=1)):
            _, (contacts, _, links), _, counts, _ = repair_plate("codec", [part], {part.id}, points, [], links=[brace])
        self.assertEqual(contacts, [points[0], points[0]])
        self.assertEqual(links, [])
        self.assertEqual(counts["lost_links"], 1)

    def test_targeted_repair_keeps_unused_vertices_and_existing_face_indices(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [10, 10, 10]], float)
        part = Part.load("small hole", vertices, np.array([[0, 1, 2], [0, 3, 1], [0, 2, 3]], dtype="<u4"))
        point = [1, .2, .5]
        faces = [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]]
        response = native_response(faces, [0, 1, 2], holes=1)
        with patch("mesh_repair.subprocess.run", return_value=response) as run:
            (fixed,), (points, _, _), changed, report, _ = repair_plate(
                "codec", [part], {part.id}, [point], [], mode="small-holes")
        self.assertEqual(run.call_args.args[0], ["codec", "repair-mesh", "--mode", "small-holes"])
        self.assertTrue(changed)
        self.assertIs(fixed.original, part.original)
        self.assertIs(fixed.xyz, part.xyz)
        np.testing.assert_array_equal(fixed.faces, faces)
        self.assertEqual(points, [point])
        self.assertEqual(report["holes"], 1)

    def test_advanced_repair_compacts_removed_shell_and_relocates_surviving_marks(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
                             [0.2, 0.2, 0.2], [0.3, 0.2, 0.2], [0.2, 0.3, 0.2]], float)
        input_faces = np.array([[4, 5, 6], [0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]], dtype="<u4")
        part = Part.load("with an inner shell", vertices, input_faces)
        points = [[0, .2, .3], [2, .4, .5]]
        response = native_response(input_faces[1:], [0xffffffff, 0, 1, 2, 3],
                                   removed_shells=1, removed_shell_faces=1)
        with patch("mesh_repair.subprocess.run", return_value=response) as run:
            (fixed,), (mapped, _, _), changed, report, _ = repair_plate(
                "codec", [part], {part.id}, points, [], mode="advanced")
        self.assertEqual(run.call_args.args[0], ["codec", "repair-mesh", "--mode", "advanced"])
        self.assertTrue(changed)
        np.testing.assert_array_equal(fixed.original, vertices[:4])
        self.assertEqual(mapped, [[1, .4, .5]])
        self.assertIn("Лишние внутренние оболочки (1, граней — 1)", describe(report, changed))
        self.assertIn("Утрачено привязок к граням — 1", describe(report, changed))

    def test_all_holes_preserves_surface_anchors_and_shifts_later_parts(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [10, 10, 10]], float)
        input_faces = np.array([[0, 1, 2], [0, 3, 1], [0, 2, 3]], dtype="<u4")
        part = Part.load("open", vertices, input_faces).transform((8., -20., 10.), (95., 103., 89.), (1., 8.))
        later = Part.load("later", vertices, input_faces)
        points = [[1, .2, .5], [3, .3, .4]]
        drain = [2, .4, .4, .1, .2, .9]
        link = dict(kind="brace", source=points[0], target=points[1], sourceAt=.35, targetAt=.45)
        faces = [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]]
        with patch("mesh_repair.subprocess.run", return_value=native_response(faces, [0, 1, 2], holes=1)) as run:
            (fixed, later_fixed), (mapped, drains, links), changed, report, _ = repair_plate(
                "codec", [part, later], {part.id}, points, [drain], links=[link], mode="all-holes")
        self.assertEqual(run.call_args.args[0], ["codec", "repair-mesh", "--mode", "all-holes"])
        self.assertTrue(changed)
        self.assertIs(later_fixed, later)
        self.assertIs(fixed.original, part.original)
        self.assertIs(fixed.xyz, part.xyz)
        self.assertEqual((fixed.angles, fixed.bottom, fixed.scale, fixed.xy),
                         (part.angles, part.bottom, part.scale, part.xy))
        np.testing.assert_array_equal(fixed.faces, faces)
        self.assertEqual(mapped, [points[0], [4, .3, .4]])
        self.assertEqual(drains, [drain])
        self.assertEqual(links, [{**link, "target": mapped[1]}])
        self.assertEqual((report["holes"], report["lost_marks"], report["lost_links"]), (1, 0, 0))


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class DesktopMeshRepair(unittest.TestCase):
    def test_coated_transaction_aborts_on_second_failure_and_retries_with_undo(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2]], dtype='<u4')
        a = mesh_history_base(Part.load('a', vertices, faces))
        b = mesh_history_base(replace(a, id='b', name='b', xy=(5., 5.)))
        initial = [a, b]
        selection = [a.id, b.id]
        points = [[0, .2, .3], [3, .3, .4]]
        message = dict(cmd='repair', token='current', selection=selection, repairMode=COATED,
                       repairApplyRequest=3, points=points)
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts = initial
        editor.scene = ('current',)
        editor.selected = None
        editor.model_id = 'initial'
        editor.printer = 'mars5-ultra'
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.layer_preview = editor.window = None
        editor.closed = False
        editor.post_message = MagicMock()
        solid_faces = np.vstack((faces, [1, 2, 3]))
        repaired = native_response(solid_faces, [0, 1, 2], vertices=vertices, holes=1)
        failure = CompletedProcess([], 1, stderr=b'Error: cannot close surface\n')

        with (patch.object(desktop.GLib, 'idle_add', side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, 'Thread', side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, 'contact_file', return_value=Path('neutral')),
              patch('mesh_repair.subprocess.run', side_effect=[repaired, failure, repaired, failure, repaired, repaired])):
            editor.preview_repair(dict(message, repairPreviewRequest=2))
            reply = editor.post_message.call_args.args[0]
            self.assertIn('b — cannot close surface', reply['repairPreview'])
            self.assertIs(editor.parts, initial)
            self.assertFalse(editor.undo_stack)

            editor.repair_models(message)
            reply = editor.post_message.call_args.args[0]
            self.assertIn('b — cannot close surface', reply['repairReport'])
            self.assertIs(editor.parts, initial)
            self.assertEqual(editor.model_id, 'initial')
            self.assertFalse(editor.undo_stack)
            editor.repair_models(message)
            moved = editor.post_message.call_args_list[-2].args[0]
            self.assertEqual(moved['carryPoints'], [points[0], [4, .3, .4]])
            self.assertEqual(len(editor.undo_stack), 1)
            self.assertIn('Деталей с изменениями — 2', editor.post_message.call_args.args[0]['repairReport'])
            editor.edit_plate(dict(message, cmd='undo_plate', token=None, points=moved['carryPoints']))
            self.assertIs(editor.parts, initial)
            self.assertEqual(editor.post_message.call_args.args[0]['carryPoints'], points)

    def test_apply_passes_mode_and_tags_report_for_the_new_plate(self):
        part = Part.load("orientation", np.eye(3), np.array([[0, 1, 2]], dtype="<u4"))
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts = [part]
        editor.scene = ("current",)
        editor.selected = part.id
        editor.model_id = "repaired"
        editor.closed = False
        editor.post_message = MagicMock()
        editor.commit_layout = MagicMock()
        message = dict(token="current", selection=[part.id], repairMode="orientation", repairApplyRequest=6)
        response = native_response([[0, 2, 1]], [0], flipped=1)
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch("mesh_repair.subprocess.run", return_value=response) as native):
            editor.repair_models(dict(message, token="stale"))
            native.assert_not_called()
            editor.repair_models(message)
            self.assertEqual(native.call_args.args[0][1:], ["repair-mesh", "--mode", "orientation"])
        self.assertEqual(editor.commit_layout.call_args.kwargs["repair_request"], 6)
        reply = editor.post_message.call_args.args[0]
        self.assertEqual((reply["repairApplyRequest"], reply["repairModel"]), (6, "repaired"))
        self.assertIn("Переориентированные грани", reply["repairReport"])

    def test_selected_healthy_model_and_repaired_placement_survive_undo_redo(self):
        damaged = Part.load("damaged", np.array([[0, 0, 5], [2, 0, 5], [0, 3, 5], [0, 0, 0]], float),
                            np.array([[0, 1, 2], [3, 3, 3]], dtype='<u4'))
        damaged = mesh_history_base(damaged)
        healthy = mesh_history_base(replace(damaged, id="copy", name="healthy", xy=(10., 8.), bottom=7.,
                                            original=damaged.original[:3], faces=damaged.faces[:1]).transform(
                                                (0, 0, 0), (100, 100, 100), (10., 8.)))
        initial = [damaged, healthy]
        selection = [p.id for p in initial]
        points, drains = [[0, .2, .3], [2, .25, .35]], [[0, .3, .4]]
        links = [dict(kind="brace", source=points[0], target=points[1], sourceAt=.35, targetAt=.45)]
        message = dict(cmd="repair", selection=selection, points=points, drains=drains, supportLinks=links)
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts = initial
        editor.selected = None
        editor.printer = "mars5-ultra"
        editor.undo_stack, editor.redo_stack = deque(), deque()
        editor.layer_preview = editor.window = None
        editor.closed = False
        editor.post_message = MagicMock()
        repaired = native_response([[0, 2, 1]], [0, 0xffffffff], degenerate=1, flipped=1)
        unchanged = native_response(healthy.faces, [0])

        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("neutral")),
              patch("mesh_repair.subprocess.run", side_effect=[repaired, unchanged]) as native):
            editor.repair_models(message)
            self.assertEqual(native.call_count, 2)
            fixed = editor.parts
            self.assertIs(fixed[1], healthy)
            self.assertIsNone(fixed[0].history)
            np.testing.assert_allclose(world_vertices(fixed[0]), world_vertices(damaged)[:3])
            self.assertEqual(len(editor.undo_stack), 1)
            result = editor.post_message.call_args_list[-2].args[0]
            self.assertEqual(result["selection"], selection)
            self.assertEqual(result["carryPoints"], [[0, .3, .2], [1, .25, .35]])
            self.assertEqual(result["carrySupportLinks"], [{**links[0], "source": [0, .3, .2], "target": [1, .25, .35]}])
            updated = dict(message, points=result["carryPoints"], drains=result["carryDrains"],
                           supportLinks=result["carrySupportLinks"])

            editor.edit_plate(dict(updated, cmd="undo_plate"))
            self.assertIs(editor.parts, initial)
            undone = editor.post_message.call_args.args[0]
            self.assertEqual((undone["selection"], undone["carrySupportLinks"]), (selection, links))
            editor.edit_plate(dict(message, cmd="redo_plate"))
            self.assertIs(editor.parts, fixed)
            redone = editor.post_message.call_args.args[0]
            self.assertEqual((redone["selection"], redone["carrySupportLinks"]), (selection, updated["supportLinks"]))

            native.side_effect = [native_response(fixed[0].faces, [0]), unchanged]
            model_id = editor.model_id
            editor.repair_models(updated)
            self.assertIs(editor.parts, fixed)
            self.assertEqual(editor.model_id, model_id)
            self.assertEqual(len(editor.undo_stack), 1)
