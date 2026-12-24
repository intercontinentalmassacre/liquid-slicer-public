import base64
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part
from geometry_diagnostics import inspect_shells

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


def mesh(name, large=True):
    vertices = np.array([[0, 0, 0], [3, 0, 0], [0, 2, 0], [0, 0, 4], [-1, 0, 0], [0, -1, 0]])
    faces = [[0, 1, 2]]
    if large:
        faces += [[1, 0, 3]] * 4200 + [[0, 4, 5]]
    return Part.load(name, vertices, np.array(faces, dtype="<u4"))


class ShellList(unittest.TestCase):
    def test_edge_connected_shells_keep_all_incident_faces_but_skip_vertex_contacts(self):
        components, rows = inspect_shells(mesh("component"))
        self.assertEqual(components, [list(range(4201)), [4201]])
        self.assertEqual(rows, [dict(count=4201, size=[3, 2, 4]), dict(count=1, size=[1, 1, 0])])


@unittest.skipIf(desktop is None, "GTK/WebKit desktop bindings unavailable")
class ShellHandler(unittest.TestCase):
    def setUp(self):
        self.model = mesh("component")
        self.before = mesh("before", large=False)
        self.after = mesh("after", large=False)
        self.editor = Mock(parts=[self.before, self.model, self.after], scene=("scene",), shell_inspection=None, closed=False)

    def invoke(self, cmd, **fields):
        desktop.DesktopEditor.inspect_geometry(self.editor, dict(
            cmd=cmd, token="scene", selection=[self.model.id], shellRequest=1, **fields))

    def list_shells(self):
        with patch.object(desktop.threading, "Thread") as thread, patch.object(
                desktop.GLib, "idle_add", side_effect=lambda callback, *args: callback(*args)):
            thread.side_effect = lambda *, target, daemon: Mock(start=target)
            self.invoke("inspect_shells")
        return self.editor.post_message.call_args.args[0]

    def test_list_does_not_send_face_ids_and_explicitly_shown_shell_is_complete(self):
        listed = self.list_shells()
        self.assertEqual(listed["shellRows"][0]["count"], 4201)
        self.assertNotIn("shellFaces", listed)
        self.invoke("show_shell", shell=0)
        reply = self.editor.post_message.call_args.args[0]
        faces = np.frombuffer(base64.b64decode(reply["shellFaces"]), dtype="<u4")
        np.testing.assert_array_equal(faces, np.arange(1, 4202))
        with self.assertRaisesRegex(ValueError, "устарел"):
            self.invoke("show_shell", shell=-1)
        self.editor.scene = ("new-token",)
        with self.assertRaisesRegex(ValueError, "Геометрия изменилась"):
            self.invoke("edit_faces", shell=0)
        with self.assertRaisesRegex(ValueError, "устарел"):
            desktop.DesktopEditor.inspect_geometry(self.editor, dict(
                cmd="edit_faces", token="new-token", selection=[self.model.id], shellRequest=1, shell=0))
        self.editor.commit_layout.assert_not_called()

    def test_removal_preserves_other_parts_and_remaps_support_and_drain_anchors(self):
        self.list_shells()
        removed = [1, .2, .3]
        survivor = [4202, .2, .3]
        after = [4203, .3, .4]
        retained = dict(kind="branch", source=survivor, target=after, targetAt=.4)
        dropped = dict(kind="branch", source=removed, target=after, targetAt=.4)
        self.invoke("edit_faces", shell=0, points=[removed, survivor, after],
                    drains=[removed, survivor], supportLinks=[retained, dropped])
        commit = self.editor.commit_layout.call_args
        parts, selected, _ = commit.args
        self.assertIs(parts[0], self.before)
        self.assertIs(parts[2], self.after)
        self.assertEqual(selected, [self.model.id])
        self.assertEqual(len(parts[1].faces), 1)
        self.assertTrue(commit.kwargs["preserve_floor"])
        self.assertEqual(commit.kwargs["marks"], (
            [[1, .2, .3], [2, .3, .4]], [[1, .2, .3]],
            [dict(retained, source=[1, .2, .3], target=[2, .3, .4])]))

    def test_cannot_remove_the_complete_part_using_a_shell_token(self):
        self.model = self.before
        self.list_shells()
        with self.assertRaisesRegex(ValueError, "Удалить модель"):
            self.invoke("edit_faces", shell=0)
        self.editor.commit_layout.assert_not_called()
