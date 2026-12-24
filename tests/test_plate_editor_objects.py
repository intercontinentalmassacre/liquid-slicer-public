"""Desktop command history and native-dialog flow, without creating a window."""
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None
from build_plate import Part, combined, orient, primitive, world_vertices


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class PlateEditorObjects(unittest.TestCase):
    def editor(self, part):
        editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
        editor.parts = [part]
        editor.selected = part.id
        editor.printer = "mars5-ultra"
        editor.undo_stack = deque(maxlen=20)
        editor.redo_stack = deque(maxlen=20)
        editor.layer_preview = None
        editor.window = None
        editor.post_message = MagicMock()
        editor.model = editor.scene = editor.result = editor.support_mesh = None
        return editor

    def test_edit_edge_set_rejects_released_or_unrelated_input(self):
        part = primitive("cube", [8, 10, 12])
        editor = self.editor(part)
        editor.scene = ("scene",)
        editor.edge_input_key = ("scene", part.id, 1, 5)
        editor.edge_input_mesh = (part.original, part.faces)
        message = dict(cmd="edit_edge_feature", part=part.id, index=1, token="scene", inputRequest=4,
                       size=1, picks=[{"face": 0, "edge": 0}], selection=[part.id])
        editor.edit_solid(message)
        self.assertTrue(editor.post_message.call_args.args[0]["plateIdle"])
        editor.release_edge_input()
        editor.edit_solid(dict(message, inputRequest=5))
        self.assertEqual(editor.post_message.call_count, 2)
        self.assertIs(editor.parts[0], part)
        self.assertFalse(editor.undo_stack)

    def test_mesh_history_source_survives_mirror_undo_and_redo(self):
        from build_plate import mesh_history_base
        part = mesh_history_base(primitive("cube", [3, 4, 5]))
        editor = self.editor(part)
        message = dict(cmd="mirror", selection=[part.id], points=[], drains=[], supportLinks=[], axis=1)
        with patch.object(desktop.resin, "contact_file", return_value=Path("neutral")):
            editor.edit_plate(message)
            mirrored = editor.parts[0]
            self.assertIs(mirrored.history.source[0], part.history.source[0])
            self.assertIs(mirrored.history.source[1], part.history.source[1])
            editor.edit_plate(dict(message, cmd="undo_plate"))
            self.assertIs(editor.parts[0], part)
            editor.edit_plate(dict(message, cmd="redo_plate"))
            self.assertIs(editor.parts[0], mirrored)
            self.assertEqual(editor.parts[0].history.steps[0]["operation"], "mesh")

    def test_reset_scale_preserves_placement_and_marks_for_group_in_one_undo_step(self):
        from build_plate import mesh_history_base
        part = mesh_history_base(primitive("cone", [5, 8, 11]).mirror(2)
                                 .transform((15, 20, 33), (110, 125, 95), (6, -7)))
        part = replace(part, bottom=4., group=1)
        member = primitive("cube", [3, 5, 7]).transform((0, 0, 60), (50, 80, 110), (18, 12))
        member = replace(member, bottom=8., group=1)
        other = primitive("cube", [9, 8, 7]).transform((0, 0, 0), (65, 75, 85), (-25, 0))
        other = replace(other, bottom=2.)
        editor = self.editor(part)
        parts = editor.parts = [part, member, other]
        a, b = [0, .2, .4], [len(part.faces), .1, .7]
        points = [a, b]
        drains = [[4, .15, .55, -.2, .3, -.5]]
        links = [dict(kind="brace", source=a, target=b, sourceAt=.5, targetAt=.55)]
        message = dict(cmd="reset_scale", selection=[part.id], points=points, drains=drains, supportLinks=links)
        with patch.object(desktop.resin, "contact_file", return_value=Path("neutral")):
            editor.edit_plate(message)
            reset = editor.parts
            self.assertEqual(len(editor.undo_stack), 1)
            self.assertEqual(editor.plates[0].selected, [part.id, member.id])
            self.assertEqual(editor.plates[0].marks, (points, drains, links))
            for before, after in zip(parts[:2], reset[:2]):
                self.assertEqual(after.scale, (100, 100, 100))
                for key in ("id", "xy", "bottom", "angles", "mirrored", "group", "instance"):
                    self.assertEqual(getattr(after, key), getattr(before, key))
                self.assertIs(after.original, before.original)
                self.assertIs(after.faces, before.faces)
                self.assertIs(after.history, before.history)
                np.testing.assert_array_equal(after.xyz, orient(before.original, before.angles, after.scale))
            self.assertIs(reset[2], other)
            editor.edit_plate(dict(message, cmd="undo_plate"))
            self.assertIs(editor.parts, parts)
            self.assertEqual(editor.plates[0].marks, (points, drains, links))
            editor.edit_plate(dict(message, cmd="redo_plate"))
            self.assertIs(editor.parts, reset)
            self.assertEqual(editor.plates[0].marks, (points, drains, links))

    def test_reset_scale_at_100_percent_is_idle_and_preserves_redo(self):
        part = primitive("cube", [3, 4, 5]).mirror(0)
        editor = self.editor(part)
        result = editor.result = object()
        redo = object()
        editor.redo_stack.append(redo)
        editor.edit_plate(dict(cmd="reset_scale", selection=[part.id]))
        editor.post_message.assert_called_once_with({"plateIdle": True})
        self.assertIs(editor.parts[0], part)
        self.assertIs(editor.result, result)
        self.assertFalse(editor.undo_stack)
        self.assertEqual(list(editor.redo_stack), [redo])

    def test_keep_original_mirrors_copy_and_its_marks_in_one_undo_step(self):
        from build_plate import mesh_history_base
        part = mesh_history_base(primitive("cone", [5, 8, 11]).mirror(2)
                                 .transform((15, 20, 33), (110, 125, 95), (6, -7)))
        part = replace(part, bottom=4.)
        other = replace(primitive("cube", [9, 8, 7]), xy=(-25, 0), bottom=2.)
        editor = self.editor(part)
        parts = editor.parts = [other, part]
        first = len(other.faces)
        a, b = [first, .2, .4], [first+2, .1, .7]
        remote = [0, .1, .3]
        drain = [first+4, .15, .55, -.2, .3, -.5]
        internal = dict(kind="brace", source=a, target=b, sourceAt=.5, targetAt=.55)
        external = dict(kind="branch", source=remote, target=a, targetAt=.7)
        message = dict(cmd="mirror", selection=[part.id], axis=1, keepOriginal=True,
                       points=[a, remote, b], drains=[drain], supportLinks=[external, internal])
        editor.edit_plate(message)
        self.assertIs(editor.parts[0], other)
        self.assertIs(editor.parts[1], part)
        copy = editor.parts[2]
        self.assertNotEqual(copy.id, part.id)
        self.assertEqual((copy.angles, copy.scale, copy.bottom), (part.angles, part.scale, part.bottom))
        self.assertEqual(copy.mirrored, (False, True, True))
        np.testing.assert_array_equal(copy.original, part.original * [1, -1, 1])
        np.testing.assert_array_equal(copy.faces, part.faces[:, [0, 2, 1]])
        self.assertIs(copy.history.source[0], part.history.source[0])
        for existing in parts:
            self.assertTrue(any(2 * abs(copy.xy[k]-existing.xy[k]) >= copy.size[k]+existing.size[k]-.0001
                                for k in (0, 1)))
        self.assertEqual(editor.selected, copy.id)

        start = first + len(part.faces)
        copy_a, copy_b = [start, .4, .2], [start+2, .7, .1]
        points = [a, remote, b, copy_a, copy_b]
        drains = [drain, [start+4, .55, .15, .3, -.2, -.5]]
        links = [external, internal, dict(internal, source=copy_a, target=copy_b)]
        self.assertEqual(editor.plates[0].marks, (points, drains, links))
        self.assertEqual(len(editor.undo_stack), 1)

        editor.edit_plate(dict(message, cmd="undo_plate", selection=[copy.id], points=points,
                               drains=drains, supportLinks=links))
        self.assertIs(editor.parts, parts)
        self.assertEqual(editor.selected, part.id)
        self.assertEqual(editor.plates[0].marks, ([a, remote, b], [drain], [external, internal]))
        editor.edit_plate(dict(message, cmd="redo_plate"))
        self.assertIs(editor.parts[2], copy)
        self.assertEqual(editor.selected, copy.id)
        self.assertEqual(editor.plates[0].marks, (points, drains, links))

    def test_keep_original_does_not_change_plate_when_copy_cannot_fit(self):
        part = primitive("cube", list(desktop.BEDS["mars5-ultra"][:2]) + [8])
        editor = self.editor(part)
        points = [[0, .2, .4]]
        marks = (points, [], [])
        parts = editor.parts
        editor.plates = [desktop.Plate("Стол 1", parts, [part.id], marks)]
        editor.active_plate = 0
        redo = object()
        editor.redo_stack.append(redo)
        with self.assertRaisesRegex(ValueError, "нет места для зеркальной копии"):
            editor.edit_plate(dict(cmd="mirror", selection=[part.id], points=points,
                                   axis=0, keepOriginal=True))
        self.assertIs(editor.parts, parts)
        self.assertIs(editor.plates[0].parts, parts)
        self.assertIs(editor.plates[0].marks, marks)
        self.assertEqual(editor.selected, part.id)
        self.assertFalse(editor.undo_stack)
        self.assertEqual(list(editor.redo_stack), [redo])

    def test_feature_tip_commits_one_undo_and_redo(self):
        from cad_features import build_features
        from tests.test_cad_features import feature
        steps = [feature(), feature(operation="union", u=8, width=10)]
        vertices, faces = build_features(steps)
        part = Part.load("Деталь", vertices, faces).with_features(steps)
        editor = self.editor(part)
        editor.closed = False
        editor.scene = ("token",)
        message = dict(cmd="set_feature_tip", token="token", selection=[part.id], part=part.id,
                       tip=0, points=[], drains=[], supportLinks=[])
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("neutral"))):
            editor.edit_solid(message)
            self.assertEqual(editor.parts[0].history.tip, 0)
            self.assertEqual(len(editor.undo_stack), 1)
            response = editor.post_message.call_args.args[0]
            self.assertEqual(response["parts"][0]["featureTip"], 0)
            self.assertEqual(len(response["parts"][0]["cadOrigin"]), 3)
            editor.edit_plate(dict(message, cmd="undo_plate"))
            self.assertEqual(editor.parts[0].history.tip, 1)
            editor.edit_plate(dict(message, cmd="redo_plate"))
            self.assertEqual(editor.parts[0].history.tip, 0)

    def test_remove_feature_worker_is_undoable(self):
        from cad_features import build_features
        from tests.test_cad_features import feature
        steps = [feature(), feature(operation="union", u=8, width=10),
                 feature(operation="difference", u=2, width=2, height=2, offset=-1, depth=8)]
        vertices, faces = build_features(steps)
        part = Part.load("Деталь", vertices, faces).with_features(steps)
        editor = self.editor(part)
        editor.closed = False
        editor.scene = ("token",)
        message = dict(cmd="remove_feature", token="token", selection=[part.id], part=part.id,
                       index=1, points=[], drains=[], supportLinks=[])
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("neutral"))):
            editor.edit_solid(message)
            self.assertEqual(len(editor.parts[0].history.steps),2)
            self.assertEqual(editor.parts[0].history.steps[1]["operation"],"difference")
            self.assertEqual(len(editor.undo_stack),1)
            editor.edit_plate(dict(message,cmd="undo_plate"))
            self.assertEqual(len(editor.parts[0].history.steps),3)
            editor.edit_plate(dict(message,cmd="redo_plate"))
            self.assertEqual(len(editor.parts[0].history.steps),2)

    def test_remove_feature_failed_rebuild_does_not_commit(self):
        from cad_features import build_features
        from tests.test_cad_features import feature
        steps = [feature(width=10), feature(operation="union",u=9,width=10),
                 feature(operation="intersection",u=9,width=4,height=4)]
        vertices,faces=build_features(steps)
        part=Part.load("Деталь",vertices,faces).with_features(steps)
        editor=self.editor(part)
        editor.closed=False
        editor.scene=("token",)
        message=dict(cmd="remove_feature",token="token",selection=[part.id],part=part.id,
                     index=1,points=[],drains=[],supportLinks=[])
        with (patch.object(desktop.GLib,"idle_add",side_effect=lambda fn,*args:fn(*args)),
              patch.object(desktop.threading,"Thread",side_effect=lambda target,**_:MagicMock(start=target))):
            editor.edit_solid(message)
        self.assertIs(editor.parts[0],part)
        self.assertFalse(editor.undo_stack)
        self.assertTrue(editor.post_message.call_args.args[0]["plateIdle"])

    def test_exact_sizes_preserve_history_and_round_trip_rotated_cutter_instance(self):
        seed = primitive("cone", [4., 6., 8.])
        cutter = replace(seed.mirror(1).transform((19, 34, 20), (80, 120, 95), (6, -7)),
                         bottom=2., hidden=True, cutter=True, print_enabled=False)
        sibling = replace(seed, id="sibling", xy=(20, 12))
        editor = self.editor(cutter)
        editor.closed = False
        initial = editor.parts = [cutter, sibling]
        contacts = [[0, .2, .4], [2, .2, .3]]
        drains = [[4, .3, .2, -.2, .3, .5]]
        links = [dict(kind="brace", source=contacts[0], target=contacts[1], sourceAt=.5, targetAt=.55)]
        message = dict(cmd="size_selection", selection=[cutter.id], points=contacts, drains=drains, supportLinks=links)
        with (patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)),
              patch.object(desktop.threading, "Thread", side_effect=lambda target, **_: MagicMock(start=target)),
              patch.object(desktop.resin, "contact_file", return_value=Path("neutral"))):
            editor.edit_plate(dict(message, dimensions=[12., 9., 7.]))
            edited = editor.parts
            resized = edited[0]
            self.assertIs(edited[1], sibling)
            self.assertEqual((resized.xy, resized.bottom, resized.mirrored), (cutter.xy, cutter.bottom, cutter.mirrored))
            self.assertEqual(resized.instance, sibling.instance)
            np.testing.assert_allclose(resized.size, [12., 9., 7.], atol=2e-6)
            self.assertEqual(len(editor.undo_stack), 1)
            response = editor.post_message.call_args.args[0]
            self.assertEqual(response["carryPoints"], contacts)
            self.assertEqual(response["carryDrains"], drains)
            self.assertEqual(response["carrySupportLinks"], links)
            editor.edit_plate(dict(message, dimensions=[12., 9., 7.]))
            editor.edit_plate(dict(message, selection=["stale"], dimensions=[15., 9., 7.]))
            self.assertIs(editor.parts, edited)
            self.assertEqual(len(editor.undo_stack), 1)
            editor.edit_plate(dict(message, cmd="undo_plate"))
            self.assertIs(editor.parts, initial)
            editor.edit_plate(dict(message, cmd="redo_plate"))
            self.assertIs(editor.parts, edited)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "size.liquid"
            settings = dict(printer=desktop.resin.DEFAULTS["printers"][0], prints={"name": "Печать"},
                            resins={"name": "Смола"})
            desktop.project_file.save(path, edited, dict(message, settings=settings))
            loaded, _, marks = desktop.project_file.load(path)
        self.assertTrue(loaded[0].hidden and loaded[0].cutter)
        self.assertFalse(loaded[0].print_enabled)
        self.assertEqual(loaded[0].instance, loaded[1].instance)
        np.testing.assert_array_equal(loaded[0].faces, cutter.faces)
        np.testing.assert_allclose(world_vertices(loaded[0]), world_vertices(resized), atol=3e-6)
        self.assertEqual(marks, (contacts, drains, links))

    def test_instances_and_split_undo_redo_restore_selection_and_marks(self):
        left = trimesh.creation.box(extents=(3, 4, 5))
        right = left.copy()
        right.apply_translation([10, 0, 3])
        mesh = trimesh.util.concatenate([left, right])
        parent = Part.load("shells", mesh.vertices, np.asarray(mesh.faces, dtype="<u4"))
        for cmd, extra in [("split_objects", {}), ("set_instances", {"number": 3})]:
            with self.subTest(cmd=cmd), patch.object(desktop.resin, "contact_file", return_value=Path("neutral")):
                editor = self.editor(parent)
                original_marks = [[0, .2, .3], [15, .1, .4]]
                message = dict(cmd=cmd, selection=[parent.id], points=original_marks, drains=original_marks, **extra)
                editor.edit_plate(message)
                changed = editor.parts
                response = editor.post_message.call_args.args[0]
                self.assertGreater(len(changed), 1)
                self.assertEqual(len(editor.undo_stack), 1)
                editor.edit_plate(dict(cmd="undo_plate", selection=response["selection"], points=response["carryPoints"], drains=response["carryDrains"]))
                self.assertEqual([p.id for p in editor.parts], [parent.id])
                undo_response = editor.post_message.call_args.args[0]
                self.assertEqual(undo_response["selection"], [parent.id])
                self.assertEqual(undo_response["carryPoints"], original_marks)
                self.assertEqual(undo_response["carryDrains"], original_marks)
                editor.edit_plate(dict(cmd="redo_plate", selection=[parent.id], points=original_marks, drains=original_marks))
                self.assertEqual([p.id for p in editor.parts], [p.id for p in changed])
                redo_response = editor.post_message.call_args.args[0]
                self.assertEqual(redo_response["carryPoints"], response["carryPoints"])
                self.assertEqual(redo_response["carryDrains"], response["carryDrains"])

    def test_shell_edits_preserve_manual_support_links(self):
        left = primitive("cube", [3, 4, 5])
        right = left.transform((0, 0, 0), 100, (10, 0))
        vertex_count = len(left.original)
        # Interleaved faces change IDs when the shells are split.
        faces = np.stack([left.faces, right.faces+vertex_count], axis=1).reshape(-1, 3)
        parent = Part.load("shells", np.vstack([world_vertices(left), world_vertices(right)]), faces)
        middle = left.transform((0, 0, 0), 100, (30, 0))
        other = left.transform((0, 0, 0), 100, (-30, 0))
        other = replace(other, id="other")
        middle = replace(middle, id="middle")
        points = [[2, .2, .3, .7], [3, .1, .4], [36, .3, .2]]
        links = [dict(kind="branch", source=[5, .15, .25], target=points[0][:3], targetAt=.45),
                 dict(kind="brace", source=points[1], target=points[2], sourceAt=.35, targetAt=.6)]
        cases = [
            ("split_objects", [parent.id], [[14, .15, .25], [13, .1, .4]], [[1, .2, .3], points[2]]),
            ("merge_objects", [parent.id, other.id], [links[0]["source"], points[1]],
             [points[0][:3], [24, .3, .2]]),
        ]
        with patch.object(desktop.resin, "contact_file", return_value=Path("neutral")):
            for cmd, selection, sources, targets in cases:
                with self.subTest(cmd=cmd):
                    editor = self.editor(parent)
                    editor.parts = [parent, middle, other]
                    original = dict(selection=selection, points=points, supportLinks=links)
                    expected = [dict(link, source=source, target=target)
                                for link, source, target in zip(links, sources, targets)]
                    editor.edit_plate(dict(original, cmd=cmd))
                    response = editor.post_message.call_args.args[0]
                    self.assertEqual(response["carrySupportLinks"], expected)
                    editor.edit_plate(dict(cmd="undo_plate", selection=response["selection"],
                                           points=response["carryPoints"], supportLinks=expected))
                    self.assertEqual(editor.post_message.call_args.args[0]["carrySupportLinks"], links)
                    editor.edit_plate(dict(original, cmd="redo_plate"))
                    self.assertEqual(editor.post_message.call_args.args[0]["carrySupportLinks"], expected)

    def test_instance_copies_keep_only_internal_manual_links(self):
        template = primitive("cube", [3, 4, 5])
        other = primitive("cube", [3, 4, 5]).transform((0, 0, 0), 100, (20, 0))
        editor = self.editor(template)
        editor.parts = [other, template]
        points = [[1, .2, .2], [12, .2, .3, .7], [14, .1, .2]]
        internal = dict(kind="branch", source=[13, .3, .4], target=points[1][:3], targetAt=.4)
        between = dict(kind="brace", source=points[0], target=points[2], sourceAt=.3, targetAt=.5)
        links = [internal, between]
        original = dict(selection=[template.id], points=points, supportLinks=links)
        copied = dict(internal, source=[25, .3, .4], target=[24, .2, .3])
        expected = [internal, between, copied]
        with patch.object(desktop.resin, "contact_file", return_value=Path("neutral")):
            editor.edit_plate(dict(original, cmd="set_instances", number=2))
            response = editor.post_message.call_args.args[0]
            self.assertEqual(response["carrySupportLinks"], expected)
            changed = dict(selection=response["selection"], points=response["carryPoints"], supportLinks=expected)
            editor.edit_plate(dict(changed, cmd="undo_plate"))
            self.assertEqual(editor.post_message.call_args.args[0]["carrySupportLinks"], links)
            editor.edit_plate(dict(original, cmd="redo_plate"))
            self.assertEqual(editor.post_message.call_args.args[0]["carrySupportLinks"], expected)
            editor.edit_plate(dict(changed, cmd="set_instances", number=1))
            self.assertEqual(editor.post_message.call_args.args[0]["carrySupportLinks"], links)

        before, history = editor.parts, list(editor.undo_stack)
        many_links = links + [dict(internal, targetAt=.5), dict(internal, targetAt=.6)]
        with self.assertRaisesRegex(ValueError, "2000"):
            editor.edit_plate(dict(original, cmd="set_instances", number=1000, supportLinks=many_links))
        self.assertIs(editor.parts, before)
        self.assertEqual(list(editor.undo_stack), history)

    def test_align_faces_uses_the_reference_without_changing_its_pose_and_undo_restores_marks(self):
        first = replace(primitive("cube", [8, 8, 4]).transform((0, 0, 0), 100, (-12, 4)), bottom=2.)
        reference = replace(primitive("cube", [8, 8, 4]).transform((45, 0, 0), 100, (12, -4)), bottom=4.)
        editor = self.editor(first)
        editor.parts = [first, reference]
        editor.scene = ("preview",)
        points = [[0, .2, .3, .7], [1, .2, .3], [len(first.faces), .3, .25]]
        links = [dict(kind="brace", source=points[0][:3], target=points[1], height=.5)]
        message = dict(selection=[first.id], points=points, drains=[[0, .3, .2]], supportLinks=links)
        request = dict(message, cmd="align_faces", token="preview", sourceFace=0,
                       reference=reference.id, referenceFace=4)
        with patch.object(desktop.resin, "contact_file", return_value=Path("neutral")):
            for bad in (dict(token="stale"), dict(reference=first.id), dict(sourceFace=-1)):
                with self.assertRaises(ValueError):
                    editor.edit_plate(dict(request, **bad))
            self.assertFalse(editor.undo_stack)
            editor.edit_plate(request)
            changed, other = editor.parts
            np.testing.assert_allclose(changed.face_normal(0), reference.face_normal(4), atol=1e-10)
            self.assertEqual(changed.xy, first.xy)
            self.assertEqual(changed.bottom, first.bottom)
            self.assertIs(other, reference)
            response = editor.post_message.call_args.args[0]
            self.assertEqual(response["carryPoints"], points)
            self.assertEqual(response["carryDrains"], message["drains"])
            self.assertEqual(response["carrySupportLinks"], links)
            editor.edit_plate(dict(message, cmd="undo_plate"))
            self.assertIs(editor.parts[0], first)
            self.assertEqual(editor.post_message.call_args.args[0]["carryPoints"], points)
            editor.edit_plate(dict(message, cmd="redo_plate"))
            self.assertIs(editor.parts[0], changed)

    def test_replace_model_transfers_marks_and_undo_restores_geometry_and_links(self):
        part = primitive("cube", [8, 8, 4])
        revised = primitive("cube", [8, 8, 7])
        z = world_vertices(part)[part.faces][:, :, 2]
        bottom = int(np.where(np.all(z == 0., axis=1))[0][0])
        top = int(np.where(np.all(z == 4., axis=1))[0][0])
        points = [[bottom, .2, .3, .7], [top, .3, .25]]
        drains = [[bottom, .3, .2]]
        links = [dict(kind="branch", source=[bottom, .3, .25], target=points[0][:3], targetAt=.45)]
        editor = self.editor(part)
        editor.step_detail = "default"
        editor.closed = False
        message = dict(cmd="replace_model", selection=[part.id], supportMode="manual",
                       points=points, drains=drains, supportLinks=links)

        with (patch.object(desktop, "read_model", return_value=(revised.original, revised.faces[::-1])),
              patch.object(desktop.resin, "contact_file", return_value=Path("neutral")),
              patch.object(desktop.GLib, "idle_add", side_effect=lambda call, *args: call(*args)),
              patch.object(desktop.threading, "Thread") as thread):
            editor.replace_model(Path("revised.stl"), part, message)
            thread.call_args.kwargs["target"]()
            response = editor.post_message.call_args.args[0]
            self.assertEqual(editor.parts[0].name, "revised.stl")
            self.assertEqual(editor.parts[0].id, part.id)
            self.assertEqual(response["carryPoints"][0][3], .7)
            self.assertEqual(len(response["carrySupportLinks"]), 1)
            self.assertEqual(len(response["carryPoints"]), 1)
            self.assertIn("снято 1", response["layoutResult"])
            editor.edit_plate(dict(cmd="undo_plate", selection=[part.id], points=response["carryPoints"],
                                   drains=response["carryDrains"], supportLinks=response["carrySupportLinks"]))
            undo = editor.post_message.call_args.args[0]
            self.assertIs(editor.parts[0], part)
            self.assertEqual((undo["carryPoints"], undo["carryDrains"], undo["carrySupportLinks"]),
                             (points, drains, links))

    def test_native_export_dialog_cancel_success_and_error(self):
        import model_export

        part = primitive("cube", [2, 3, 4])
        editor = self.editor(part)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "selected.obj"
            for destination, fail in [(None, False), (str(target), False), (str(target), True)]:
                with self.subTest(destination=destination, fail=fail):
                    with (patch.object(desktop.app_dialogs, "mesh_export_dialog",
                                       side_effect=lambda parent, choose, **_: choose("obj", "models")),
                          patch.object(desktop.app_dialogs, "save_file",
                                       side_effect=lambda parent, title, name, ext, save, error: save(destination)),
                          patch.object(desktop.threading, "Thread") as thread,
                          patch.object(model_export, "save") as export):
                        export.return_value = [target]
                        if fail:
                            export.side_effect = OSError("read only")
                        editor.export_selected(dict(selection=[part.id]))
                        if destination is None:
                            thread.assert_not_called()
                            export.assert_not_called()
                        else:
                            thread.call_args.kwargs["target"]()
                            export.assert_called_once()
                            self.assertEqual(export.call_args.args[:2], (str(target), "obj"))
                        self.assertTrue(editor.post_message.call_args.args[0]["plateIdle"])
                        self.assertEqual(len(editor.undo_stack), 0)
                        if fail:
                            self.assertIn("read only", editor.post_message.call_args.args[0]["text"])

    def test_export_each_from_native_dialog_preserves_world_placement_and_skips_nonprinting(self):
        root = Path(__file__).resolve().parents[1]
        engine = next((root / "target" / kind / "liquid-slicer-engine"
                       for kind in ("debug", "release") if (root / "target" / kind / "liquid-slicer-engine").is_file()), None)
        if engine is None:
            self.skipTest("Rust engine unavailable")
        left = replace(primitive("cube", [6, 6, 3]), name="left.stl", xy=(-15, 0), bottom=1.)
        disabled = replace(primitive("cube", [6, 6, 4]), name="disabled.stl", print_enabled=False)
        right = replace(primitive("cube", [8, 8, 3]), name="right.stl", xy=(15, 0), bottom=3.)
        editor = self.editor(left)
        editor.init_plates()
        editor.parts = [left, disabled, right]
        xyz, faces, editor.plate_offset = combined(editor.parts)
        editor.scene = ("scene", "plate", xyz, faces, None)
        settings = dict(selection=[right.id, disabled.id, left.id], token="scene",
                        mode="auto", elevation=5, points=[], drains=[],
                        supportPasses=[dict(target="islands", density=100, diameter=.4, baseDiameter=1.1)],
                        device=desktop.resin.DEFAULTS["printers"][0], resin=desktop.resin.DEFAULTS["resins"][0])

        def run(args, report):
            result = subprocess.run([engine, *map(str, args)], capture_output=True, text=True)
            if result.returncode:
                raise ValueError(result.stderr)
            return result.stdout

        with (tempfile.TemporaryDirectory() as folder,
            patch.object(desktop.app_dialogs, "mesh_export_dialog",
                         side_effect=lambda parent, choose, **_: choose("stl", "each")),
            patch.object(desktop.app_dialogs, "choose_folder",
                         side_effect=lambda parent, title, choose, error: choose(folder)),
            patch.object(desktop.threading, "Thread") as thread,
            patch.object(desktop.resin, "STATE", Path(folder)),
            patch.object(desktop.resin, "run_job", side_effect=run),
        ):
            editor.export_selected(settings)
            thread.call_args.kwargs["target"]()
            paths = sorted(Path(folder).glob("*.stl"))
            self.assertEqual([path.name for path in paths], ["01-left.stl", "02-right.stl"],
                             editor.post_message.call_args.args[0])
            for path, part, high in zip(paths, (left, right), (8, 10)):
                mesh = trimesh.load_mesh(path)
                self.assertGreater(len(mesh.faces), len(part.faces))
                np.testing.assert_allclose(mesh.bounds[:, 0],
                                           [part.xy[0]-part.size[0]/2, part.xy[0]+part.size[0]/2])
                np.testing.assert_allclose(mesh.bounds[:, 2], [0, high])

    def test_prepared_export_keeps_independent_rafts_from_preview(self):
        engine = Path(__file__).resolve().parents[1] / "target/debug/liquid-slicer-engine"
        if not engine.is_file():
            self.skipTest("Rust debug engine unavailable")
        left = replace(primitive("cube", [6, 6, 3]), xy=(-14, 0), settings={"diameter": .8, "density": 70})
        ignored = replace(primitive("cube", [6, 6, 8]), print_enabled=False, xy=(2, 0))
        right = replace(primitive("cube", [6, 6, 3]), xy=(14, 0), hidden=True)
        editor = self.editor(left)
        editor.init_plates()
        editor.plates[0].raft_overlap = False
        editor.parts = [left, ignored, right]
        xyz, faces, editor.plate_offset = combined(editor.parts)
        editor.scene = ("scene", "plate", xyz, faces, None)
        counts = tuple(len(p.faces) for p in editor.parts)
        bottom_face = int(np.flatnonzero(np.all(left.xyz[left.faces, 2] == left.xyz[:, 2].min(), axis=1))[0])
        points = [[bottom_face + start, .3, .3] for start in (sum(counts[:2]), counts[0], 0)]
        message = dict(token="scene", elevation=5, points=points, drains=[],
                       raftStyle="plate", raftThickness=1, raftMargin=2,
                       device=desktop.resin.DEFAULTS["printers"][0], resin=desktop.resin.DEFAULTS["resins"][0])

        def assert_independent_rafts(triangles):
            xs = triangles[:, :, 0]
            self.assertLess(xs.min(), 0)
            self.assertGreater(xs.max(), 0)
            self.assertFalse(((xs.min(axis=1) < 0) & (xs.max(axis=1) > 0)).any())

        with (tempfile.TemporaryDirectory() as folder,
              patch.object(desktop.resin, "APP", engine.parent),
              patch.object(desktop.resin, "STATE", Path(folder)),
              patch.object(desktop.resin, "OUTPUT", Path(folder))):
            for mode in ("manual", "auto"):
                with self.subTest(mode=mode):
                    job = dict(message, mode=mode)
                    data = editor.slice_data(job, "plate", xyz, faces, counts, [p.settings for p in editor.parts])
                    self.assertEqual(data[7], [left, right])
                    self.assertEqual(data[5], [left.settings, right.settings])
                    run, _, _ = editor.slice_work("preview", *data)
                    preview = run(lambda _: None)
                    _, v, f = editor.support_mesh
                    assert_independent_rafts(v[f])
                    if mode == "manual":
                        self.assertCountEqual(preview["manualMarks"], [points[0], points[2]])
                        stems = preview["supportStems"]
                        self.assertGreater(stems[0][0][0], 0)
                        self.assertIsNone(stems[1])
                        self.assertLess(stems[2][0][0], 0)
                    destination = Path(folder) / f"{mode}.stl"
                    _, supports = editor.export_prepared(job, editor.parts, destination, "stl", True)
                    assert_independent_rafts(trimesh.load_mesh(supports).triangles)
                    run, output, _ = editor.slice_work("slice", *data)
                    sliced = run(lambda _: None)
                    self.assertTrue(output.is_file())
                    np.testing.assert_array_equal(editor.support_mesh[1], v)
                    np.testing.assert_array_equal(editor.support_mesh[2], f)
                    if mode == "manual":
                        self.assertEqual(sliced["manualMarks"], preview["manualMarks"])
                        self.assertEqual(sliced["supportStems"], preview["supportStems"])

    def test_add_drain_plug_creates_independent_solid_with_undo(self):
        mesh = trimesh.creation.box(extents=(10, 10, 10))
        part = Part.load("model", mesh.vertices, mesh.faces.astype("<u4"))
        editor = self.editor(part)
        editor.closed = False
        editor.scene = ("scene", part.name, part.xyz, part.faces, None)
        mark = [[0, .25, .25]]
        worker = MagicMock()
        with patch.object(desktop.threading, "Thread", return_value=worker) as thread, \
                patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)), \
                patch.object(editor, "prepare_drain_part", return_value=(part.xyz / 4, part.faces)) as prepare:
            editor.drain_plug(dict(cmd="add_drain_plug", token="scene", drains=mark, index=0,
                                   diameter=2, depth=6, quality=.5, wall=1.5, selection=[part.id]))
            worker.start.assert_called_once()
            thread.call_args.kwargs["target"]()
        self.assertTrue(prepare.call_args.kwargs["plug"])
        self.assertEqual(len(editor.parts), 2)
        plug = editor.parts[1]
        self.assertEqual(plug.settings, {"hollow": 0})
        self.assertEqual(editor.selected, plug.id)
        self.assertEqual(editor.post_message.call_args.args[0]["carryDrains"], mark)
        editor.edit_plate(dict(cmd="undo_plate", selection=[plug.id], drains=mark))
        self.assertEqual(len(editor.parts), 1)
        self.assertEqual(editor.parts[0].id, part.id)

    def test_failed_import_preserves_plate_and_does_not_restore_job_readiness(self):
        mesh = trimesh.creation.box()
        part = Part.load("neutral.stl", mesh.vertices, np.asarray(mesh.faces, dtype="<u4"))
        editor = self.editor(part)
        editor.result = (Path("previous.ctb"), "mars5-ultra")
        before = editor.parts

        class InlineThread:
            def __init__(self, target, **kwargs):
                self.target = target

            def start(self):
                self.target()

        with patch.object(desktop.threading, "Thread", InlineThread), \
                patch.object(desktop.GLib, "idle_add", side_effect=lambda fn, *args: fn(*args)), \
                patch.object(desktop, "read_model", side_effect=ValueError("Damaged STL")):
            editor.open_files([Path("damaged.stl")], {"cmd": "open"})
        self.assertIs(editor.parts, before)
        self.assertEqual(editor.result[0], Path("previous.ctb"))
        self.assertEqual(len(editor.undo_stack), 0)
        self.assertFalse(editor.busy)
        self.assertEqual(editor.post_message.call_args.args[0], {"done": True, "text": "Damaged STL"})


if __name__ == "__main__":
    unittest.main()
