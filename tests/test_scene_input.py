"""Native preparation controls use the same viewport and edit sequence as the mesh."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk, Graphene
    from scene_input import SceneInput
except (ImportError, ValueError):
    Gtk = None


@unittest.skipUnless(Gtk and Gdk.Display.get_default(), "GTK display required")
class SceneInputTests(unittest.TestCase):
    def setUp(self):
        self.surface = SceneInput(Mock())
        self.frame = dict(token="model", tool="scale", page=[600,450], rect=[0,10,600,400],
                          cube=[504,6,88,88], axes=[[1,0,0],[0,1,0],[0,0,1]], through=[90,35,80,24],
                          dark=True, shapes=[dict(kind="grip", axis=0, end=[350,200], origin=[300,200],
                                                  hit="sizeX", label="X 12 мм")])
        self.sync(self.frame)
        self.surface.allocate(1200,900,-1,None)

    def sync(self, frame):
        value = Mock()
        value.to_string.return_value = json.dumps(frame)
        self.surface.receive(None,value)

    def test_dimensions_are_visible_and_never_hit_targets(self):
        item = dict(start=[100, 100], end=[180, 100], tick=[0, 5],
                    extensions=[[[100, 84], [100, 100]], [[180, 84], [180, 100]]],
                    label=[140, 85], text="X 12 мм")
        self.sync(dict(self.frame, dimensions=[item], shapes=[]))
        self.assertTrue(any(label[2] == "X 12 мм" for label in self.surface.labels))
        self.assertTrue(any(shape.width == 1 and not shape.hit for shape in self.surface.shapes))
        self.assertEqual(self.surface.hit_at(140, 100), "")
        self.assertEqual(self.surface.hit_at(140, 85), "")
        self.sync(dict(self.frame, dimensions=[], shapes=[]))
        self.assertFalse(any(label[2] == "X 12 мм" for label in self.surface.labels))

    def test_gost_dimensions_rotate_and_clear_without_hits(self):
        item = dict(lines=[[[100, 84], [100, 100]], [[100, 100], [180, 100]]],
                    arrows=[[[100, 100], [106, 98], [106, 102]]],
                    label=[140, 92], angle=0.4, text="X 12 мм")
        self.sync(dict(self.frame, dimensions=[item], shapes=[]))
        self.assertEqual(self.surface.dimension_labels[0][:4], (140, 92, "X 12 мм", .4))
        self.assertTrue(any(shape.fill == self.surface.foreground for shape in self.surface.shapes))
        self.assertEqual(self.surface.hit_at(100, 100), "")
        self.assertEqual(self.surface.hit_at(140, 92), "")
        snapshot = Gtk.Snapshot.new()
        self.surface.do_snapshot(snapshot)
        self.sync(dict(self.frame, dimensions=[], shapes=[]))
        self.assertEqual(self.surface.dimension_labels, [])

    def test_editable_dimension_double_click_and_async_session(self):
        item = dict(lines=[], arrows=[], label=[140, 92], angle=math.pi / 2,
                    text="12 мм", edit=dict(kind="length", index=1))
        self.sync(dict(self.frame, dimensions=[item], shapes=[], sketchEditing=True))
        self.surface.dimension_action = Mock()
        self.surface.send = Mock()
        gesture = Mock()
        gesture.get_current_button.return_value = 1
        gesture.get_current_event_state.return_value = 0
        self.assertIsNotNone(self.surface.dimension_hit(140, 92))
        self.assertIsNone(self.surface.dimension_hit(160, 92))
        self.surface.point(None, 280, 204)
        self.assertEqual(self.surface.get_tooltip_text(), "Дважды щёлкните, чтобы изменить размер")
        for _ in range(2):
            self.surface.begin(gesture, 280, 204)
            self.surface.end(gesture, 0, 0)
        self.surface.send.assert_not_called()
        self.surface.dimension_action.assert_called_once_with("begin", target=item["edit"], session=1)
        self.assertIsNone(self.surface.dimension_popover)
        self.surface.dimension_field(dict(session=99, value=12))
        self.assertIsNone(self.surface.dimension_popover)
        self.surface.dimension_field(dict(session=1, close=True))
        self.assertIsNone(self.surface.dimension_active)
        self.surface.dimension_field(dict(session=1, value=12))
        self.assertIsNone(self.surface.dimension_popover)

    def test_angular_arc_hit_excludes_extensions_and_yields_to_edge_picking(self):
        item = dict(lines=[[[100, 100], [150, 100]], [[150, 100], [170, 120]]],
                    hitLines=[[[150, 100], [170, 120]]], arrows=[], label=[175, 125],
                    angle=0, text="90°", edit=dict(kind="angle", index=0, revision=3))
        frame = dict(self.frame, dimensions=[item], shapes=[], sketchEditing=True)
        self.sync(frame)
        self.assertEqual(self.surface.dimension_hit(160, 110), item["edit"])
        self.assertIsNone(self.surface.dimension_hit(120, 100))
        self.sync(dict(frame, sketchAnglePicking=True))
        self.assertIsNone(self.surface.dimension_hit(160, 110))
        self.assertIsNone(self.surface.dimension_hit(175, 125))

    def test_point_distance_hits_line_and_number_and_yields_to_point_picking(self):
        line = [[120, 110], [200, 150]]
        item = dict(lines=[[[100, 150], line[0]], [[180, 190], line[1]], line],
                    hitLines=[line], arrows=[], label=[165, 121], angle=math.atan2(40, 80),
                    text="25,5", edit=dict(kind="pointDistance", index=2))
        frame = dict(self.frame, dimensions=[item], shapes=[], sketchEditing=True)
        self.sync(frame)
        self.assertEqual(self.surface.dimension_hit(135, 117.5), item["edit"])
        self.assertEqual(self.surface.dimension_hit(185, 142.5), item["edit"])
        self.assertEqual(self.surface.dimension_hit(165, 121), item["edit"])
        self.assertIsNone(self.surface.dimension_hit(110, 130))
        self.sync(dict(frame, sketchDistancePicking=True))
        self.assertIsNone(self.surface.dimension_hit(135, 117.5))
        self.assertIsNone(self.surface.dimension_hit(165, 121))

    def test_scaled_viewport_and_hit_regions(self):
        self.assertEqual(self.surface.local(700,420),(350,200))
        self.assertEqual(self.surface.hit_at(350,200),"sizeX")
        self.assertEqual(self.surface.hit_at(300,200),"")
        self.assertEqual(self.surface.hit_at(548,50),"cube(0, 0, 1)")
        self.assertTrue(self.surface.do_contains(700,420))
        self.assertFalse(self.surface.do_contains(200,100))  # Lowest-face button
        self.assertFalse(self.surface.do_contains(50,840))  # Status bar

    def test_cad_edge_hover_uses_viewport_coordinates_and_clears_on_leave(self):
        self.sync(dict(self.frame, edgePicking=True, shapes=[]))
        self.surface.send = Mock()
        self.surface.point(None, 400, 420)
        self.assertEqual(self.surface.pending_motion,
                         dict(phase="edge-hover", x=200, y=200, token="model"))
        self.surface.leave()
        self.assertIsNone(self.surface.pending_motion)
        self.surface.send.assert_called_once_with(dict(phase="edge-hover", x=None, y=None, token="model"))

    def test_cut_pin_uses_projected_polygon_for_drawing_and_hits(self):
        points = [[-20, 0], [0, -20], [20, 0], [0, 20]]
        pin = dict(points=points, selected=True, invalid=False)
        plane = dict(kind="plane", matrix=[1, 0, 0, 1, 300, 200],
                     extent=[80, 80], segments=[], pins=[pin])
        self.sync(dict(self.frame, tool="cut", shapes=[plane]))
        self.assertEqual(self.surface.hit_at(300, 200), "pin0")
        self.assertEqual(self.surface.hit_at(316, 216), "")
        outline = next(shape for shape in self.surface.shapes if shape.hit == "pin0")
        self.assertEqual(outline.points, ((280, 200), (300, 180), (320, 200), (300, 220), (280, 200)))

    def test_switching_model_cancels_pending_drag(self):
        self.surface.send = Mock()
        self.surface.sequence = dict(id=7,token="model",tool="scale",handle="sizeX")
        self.surface.pending_motion = dict(id=7,phase="move")
        self.sync(dict(self.frame,token="next"))
        self.assertIsNone(self.surface.pending_motion)
        self.assertIsNone(self.surface.sequence)
        self.surface.send.assert_called_once_with(dict(id=7,token="model",tool="scale",handle="sizeX",phase="cancel"))
        self.sync(None)
        self.assertFalse(self.surface.get_visible())

    def test_orbit_coalesces_motion_and_cancel_drops_the_queued_position(self):
        surface = self.surface
        surface.send = Mock()
        surface.sequence = dict(id=1, token="model", tool="orbit", handle="", x=100, y=50,
                                button=2, moved=False)
        surface.move(None, 20, 0)
        source = surface.orbit_idle
        surface.move(None, 60, 0)
        self.assertEqual(surface.orbit_idle, source)
        surface.send.assert_not_called()
        from gi.repository import GLib
        while surface.orbit_idle is not None:
            GLib.MainContext.default().iteration(False)
        surface.send.assert_called_once()
        self.assertEqual(surface.send.call_args.args[0]["x"], 130)
        surface.move(None, 80, 0)
        surface.cancel()
        self.assertIsNone(surface.orbit_idle)
        self.assertIsNone(surface.pending_motion)
        self.assertEqual(surface.send.call_args.args[0]["phase"], "cancel")

    def test_face_brush_uses_css_pixels_without_changing_other_buttons(self):
        surface = self.surface
        surface.send = Mock()
        tool = ["add", 24, 0]
        self.sync(dict(self.frame, tool="orbit", shapes=[], faceSelection=tool))
        surface.point(None, 200, 140)
        self.assertEqual(surface.repair_outline(), ("add", (100, 60, 24)))
        gesture = Mock()
        gesture.get_current_event_state.return_value = 0
        for button, action in ((1, "repair"), (2, "pan"), (3, "orbit")):
            gesture.get_current_button.return_value = button
            surface.begin(gesture, 200, 140)
            surface.move(None, 24, -16)
            surface.end(None, 24, -16)
            self.assertEqual(surface.send.call_args.args[0]["action"], action)
            self.assertEqual((surface.send.call_args.args[0]["x"], surface.send.call_args.args[0]["y"]), (112, 52))
        self.sync(dict(self.frame, tool="orbit", shapes=[]))
        gesture.get_current_button.return_value = 1
        surface.begin(gesture, 200, 140)
        surface.end(None, 24, -16)
        self.assertEqual(surface.send.call_args.args[0]["action"], "orbit")

    def test_unfinished_repair_box_is_discarded_on_cancel(self):
        surface = self.surface
        surface.send = Mock()
        box = dict(self.frame, tool="orbit", shapes=[], faceSelection=["box-erase", 24, 0])
        self.sync(box)
        gesture = Mock()
        gesture.get_current_button.return_value = 1
        gesture.get_current_event_state.return_value = 0
        surface.begin(gesture, 200, 140)
        surface.move(None, -40, 60)
        self.assertEqual(surface.repair_outline(), ("box-erase", (80, 60, 20, 30)))
        self.sync(dict(box, faceSelection=["box-erase", 24, 1]))
        surface.end(None, -40, 60)
        self.assertIsNone(surface.repair_outline())
        self.assertIsNone(surface.pending_motion)
        self.assertEqual([call.args[0]["phase"] for call in surface.send.call_args_list], ["down", "cancel"])

    def test_contact_box_paints_locally_and_sends_only_one_release(self):
        surface = self.surface
        surface.send = Mock()
        frame = dict(self.frame, tool="points", shapes=[], contactBatch=True)
        self.sync(frame)
        gesture = Mock()
        gesture.get_current_button.return_value = 1
        gesture.get_current_event_state.return_value = Gdk.ModifierType.SHIFT_MASK
        surface.begin(gesture, 200, 140)
        surface.move(None, -40, 60)
        self.assertEqual(surface.contact_outline(), ("box", (80, 60, 20, 30)))
        surface.do_snapshot(Gtk.Snapshot.new())
        surface.end(None, -40, 60)
        self.assertEqual([call.args[0]["phase"] for call in surface.send.call_args_list], ["down", "up"])
        packet = surface.send.call_args.args[0]
        self.assertTrue(packet["shift"] and packet["moved"] and packet["contacts"])
        self.assertEqual((packet["action"], packet["x"], packet["y"]), ("contacts", 80, 90))
        self.assertIsNone(surface.contact_outline())
        surface.send.reset_mock()
        surface.begin(gesture, 200, 140)
        surface.move(None, -40, 60)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_Escape, 0, 0))
        surface.end(None, -40, 60)
        self.assertEqual([call.args[0]["phase"] for call in surface.send.call_args_list], ["down", "cancel"])
        self.assertIsNone(surface.contact_outline())
        surface.begin(gesture, 200, 140)
        surface.move(None, -40, 60)
        self.sync(dict(frame, contactBatch=False))
        self.assertIsNone(surface.contact_outline())
        self.assertEqual(surface.send.call_args.args[0]["phase"], "cancel")

    def test_contact_box_preserves_pan_and_orbit(self):
        surface = self.surface
        surface.send = Mock()
        self.sync(dict(self.frame, tool="points", shapes=[], contactBatch=True))
        gesture = Mock()
        for button, mods, action in ((1, Gdk.ModifierType.ALT_MASK, "orbit"), (2, 0, "pan"), (3, 0, "orbit")):
            gesture.get_current_button.return_value = button
            gesture.get_current_event_state.return_value = mods
            surface.begin(gesture, 200, 140)
            surface.move(None, -40, 60)
            surface.end(None, -40, 60)
            packet = surface.send.call_args.args[0]
            self.assertEqual(packet["action"], action)
            self.assertFalse(packet["contacts"])

    def contour(self, mode):
        self.surface.send = Mock()
        frame = dict(self.frame, tool="orbit", shapes=[], faceSelection=[mode, 24, 1])
        self.sync(frame)
        gesture = Mock()
        gesture.get_current_button.return_value = 1
        gesture.get_current_event_state.return_value = 0
        return frame, gesture

    def contour_click(self, gesture, x, y):
        self.surface.begin(gesture, x * 2, (y + 10) * 2)
        self.surface.end(gesture, 0, 0)

    def contact_contour(self, kind):
        self.surface.send = Mock()
        frame = dict(self.frame, tool="points", shapes=[], contactBatch=True, contactShape=kind, contactEpoch=8)
        self.sync(frame)
        gesture = Mock()
        gesture.get_current_button.return_value = 1
        gesture.get_current_event_state.return_value = 0
        return frame, gesture

    def test_contact_polygon_closes_once_with_press_modifiers(self):
        surface = self.surface
        _, gesture = self.contact_contour("polygon")
        points = [(100, 60), (160, 60), (132, 100)]
        for finish in ("click", "enter"):
            with self.subTest(finish=finish):
                surface.send.reset_mock()
                gesture.get_current_event_state.return_value = Gdk.ModifierType.SHIFT_MASK
                self.contour_click(gesture, *points[0])
                self.assertTrue(surface.key(Mock(), Gdk.KEY_Return, 0, 0))
                gesture.get_current_event_state.return_value = Gdk.ModifierType.CONTROL_MASK
                for point in points[1:]:
                    self.contour_click(gesture, *point)
                surface.point(None, 210, 140)
                self.assertEqual(surface.contact_outline(), ("polygon", (*points, points[0])))
                surface.do_snapshot(Gtk.Snapshot.new())
                surface.send.assert_not_called()
                if finish == "click":
                    self.contour_click(gesture, 105, 60)
                else:
                    self.assertTrue(surface.key(Mock(), Gdk.KEY_KP_Enter, 0, 0))
                surface.send.assert_called_once()
                packet = surface.send.call_args.args[0]
                self.assertEqual((packet["phase"], packet["action"], packet["contactShape"], packet["points"]),
                                 ("up", "contacts", "polygon", points))
                self.assertTrue(packet["shift"])
                self.assertFalse(packet["ctrl"])
                self.assertEqual(packet["contactEpoch"], 8)
                self.assertIsNone(surface.contact_outline())

    def test_contact_lasso_shows_trace_and_closes_on_release(self):
        surface = self.surface
        _, gesture = self.contact_contour("lasso")
        gesture.get_current_event_state.return_value = Gdk.ModifierType.CONTROL_MASK
        surface.begin(gesture, 200, 140)
        surface.move(gesture, 120, 0)
        surface.move(gesture, 64, 80)
        points = [(100, 60), (160, 60), (132, 100)]
        self.assertEqual(surface.contact_outline(), ("lasso", tuple(points)))
        snapshot = Mock()
        surface.draw_contact_outline(snapshot)
        path, fill_rule, color = snapshot.append_fill.call_args_list[0].args
        self.assertTrue(path.in_fill(Graphene.Point().init(135, 75), fill_rule))
        self.assertFalse(path.in_fill(Graphene.Point().init(105, 95), fill_rule))
        self.assertGreater(color.alpha, 0)
        self.assertLess(color.alpha, 1)
        surface.send.assert_not_called()
        surface.end(gesture, 0, 40)
        surface.send.assert_called_once()
        packet = surface.send.call_args.args[0]
        self.assertEqual((packet["phase"], packet["action"], packet["contactShape"], packet["points"]),
                         ("up", "contacts", "lasso", points + [(100, 80)]))
        self.assertTrue(packet["ctrl"])
        self.assertIsNone(surface.contact_outline())

    def test_contact_contours_cancel_without_dispatching_selection(self):
        surface = self.surface
        frame, gesture = self.contact_contour("polygon")
        self.contour_click(gesture, 100, 60)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_Escape, 0, 0))
        self.assertIsNone(surface.contact_outline())
        for updates in (dict(contactShape="lasso"), dict(contactBatch=False), dict(tool="orbit"), dict(contactEpoch=9),
                        dict(token="other"), dict(rect=[0, 12, 600, 400])):
            with self.subTest(updates=updates):
                self.sync(frame)
                self.contour_click(gesture, 100, 60)
                self.sync(dict(frame, **updates))
                self.assertIsNone(surface.contact_outline())
        self.sync(dict(frame, contactShape="lasso"))
        surface.begin(gesture, 200, 140)
        surface.move(gesture, 120, 0)
        surface.move(gesture, 64, 80)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_Escape, 0, 0))
        surface.end(gesture, 0, 40)
        self.assertIsNone(surface.contact_outline())
        surface.send.assert_not_called()

    def test_contact_contours_preserve_camera_and_ignore_degenerate_geometry(self):
        surface = self.surface
        frame, gesture = self.contact_contour("polygon")
        for x in (100, 130, 160):
            self.contour_click(gesture, x, 60)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_Return, 0, 0))
        self.assertIsNone(surface.contact_outline())
        surface.send.assert_not_called()
        self.sync(dict(frame, contactShape="lasso"))
        surface.begin(gesture, 200, 140)
        surface.move(gesture, 120, 0)
        surface.end(gesture, 120, 0)
        surface.send.assert_not_called()
        self.sync(frame)
        for button, mods, action in ((1, Gdk.ModifierType.ALT_MASK, "orbit"), (2, 0, "pan"), (3, 0, "orbit")):
            with self.subTest(action=action, button=button):
                gesture.get_current_button.return_value = 1
                gesture.get_current_event_state.return_value = 0
                self.contour_click(gesture, 100, 60)
                gesture.get_current_button.return_value = button
                gesture.get_current_event_state.return_value = mods
                surface.begin(gesture, 200, 140)
                surface.end(gesture, -40, 60)
                packet = surface.send.call_args.args[0]
                self.assertEqual(packet["action"], action)
                self.assertFalse(packet["contacts"])
                self.assertIsNone(surface.contact_outline())
        gesture.get_current_button.return_value = 1
        gesture.get_current_event_state.return_value = 0
        self.contour_click(gesture, 100, 60)
        surface.point(None, 200, 140)
        scroll = Mock()
        scroll.get_unit.return_value = Gdk.ScrollUnit.WHEEL
        self.assertTrue(surface.scroll(scroll, 0, 1))
        self.assertEqual(surface.send.call_args.args[0]["phase"], "scroll")
        self.assertIsNone(surface.contact_outline())
        self.contour_click(gesture, 100, 60)
        self.contour_click(gesture, 548, 50)
        self.assertEqual(surface.send.call_args.args[0]["phase"], "cube")
        self.assertIsNone(surface.contact_outline())

    def test_face_selection_line_shows_endpoints_and_preserves_drag_coordinates(self):
        surface = self.surface
        _, gesture = self.contour("line-add")
        surface.begin(gesture, 200, 140)
        surface.move(gesture, 104, -20)
        self.assertEqual(surface.repair_outline(), ("line-add", ((100, 60), (152, 50))))
        surface.do_snapshot(Gtk.Snapshot.new())
        surface.end(gesture, 120, -40)
        down, move, up = [call.args[0] for call in surface.send.call_args_list]
        self.assertEqual([(p["phase"], p["x"], p["y"]) for p in (down, move, up)],
                         [("down", 100, 60), ("move", 152, 50), ("up", 160, 40)])
        self.assertEqual(up["action"], "repair")
        self.assertIsNone(surface.repair_outline())

    def test_face_lasso_preview_and_release_include_every_drag_vertex(self):
        surface = self.surface
        _, gesture = self.contour("lasso-erase")
        surface.begin(gesture, 200, 140)
        surface.move(gesture, 120, 0)
        surface.move(gesture, 64, 80)
        points = [(100, 60), (160, 60), (132, 100)]
        self.assertEqual(surface.repair_outline(), ("lasso-erase", tuple(points)))
        surface.do_snapshot(Gtk.Snapshot.new())
        surface.end(gesture, 0, 40)
        self.assertEqual(surface.send.call_args.args[0]["points"], points + [(100, 80)])
        self.assertIsNone(surface.repair_outline())
        self.assertEqual(surface.repair_trace, [])

    def test_face_polygon_closes_at_first_vertex_or_with_enter(self):
        surface = self.surface
        _, gesture = self.contour("polygon-add")
        points = [(100, 60), (160, 60), (132, 100)]
        for x, y in points[:2]:
            self.contour_click(gesture, x, y)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_Return, 0, 0))
        self.assertEqual(surface.repair_polygon, points[:2])
        self.contour_click(gesture, *points[2])
        surface.point(None, 210, 140)
        self.assertEqual(surface.repair_outline(), ("polygon-add", (*points, points[0])))
        surface.do_snapshot(Gtk.Snapshot.new())
        self.contour_click(gesture, 105, 60)
        packet = surface.send.call_args.args[0]
        self.assertEqual((packet["phase"], packet["finish"], packet["points"]), ("up", True, points))
        self.assertIsNone(surface.repair_outline())
        for x, y in points:
            self.contour_click(gesture, x, y)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_KP_Enter, 0, 0))
        self.assertEqual(surface.send.call_args.args[0],
                         dict(phase="repair-finish", repair=["polygon-add", 24, 1], token="model", points=points))
        self.assertIsNone(surface.repair_outline())

    def test_face_contours_cancel_on_escape_navigation_and_frame_revision(self):
        surface = self.surface
        frame, gesture = self.contour("polygon-erase")
        self.contour_click(gesture, 100, 60)
        self.assertTrue(surface.key(Mock(), Gdk.KEY_Escape, 0, 0))
        self.assertEqual(surface.send.call_args.args[0]["phase"], "repair-cancel")
        self.assertIsNone(surface.repair_outline())
        self.contour_click(gesture, 100, 60)
        gesture.get_current_button.return_value = 2
        self.contour_click(gesture, 110, 70)
        self.assertEqual([call.args[0]["phase"] for call in surface.send.call_args_list][-3:],
                         ["repair-cancel", "down", "up"])
        self.assertIsNone(surface.repair_outline())
        gesture.get_current_button.return_value = 1
        self.contour_click(gesture, 100, 60)
        self.sync(dict(frame, faceSelection=["polygon-erase", 24, 2]))
        self.assertEqual(surface.send.call_args.args[0]["repair"], ["polygon-erase", 24, 1])
        self.assertIsNone(surface.repair_outline())
        self.sync(dict(frame, faceSelection=["lasso-add", 24, 3]))
        surface.begin(gesture, 200, 140)
        surface.move(gesture, 80, 40)
        self.sync(dict(frame, faceSelection=["lasso-add", 24, 3], rect=[0, 12, 600, 400]))
        surface.end(gesture, 80, 40)
        self.assertEqual(surface.send.call_args.args[0]["phase"], "cancel")
        self.assertIsNone(surface.pending_motion)
        self.assertIsNone(surface.repair_outline())

    def test_annotations_share_scene_coordinates_and_do_not_take_pointer_hits(self):
        ruler = dict(width=50, label="2 мм")
        measure = dict(faces=[[[100,100],[150,100],[140,120]]], points=[[100,100],[140,120]])
        self.sync(dict(self.frame, ruler=ruler, measure=measure, selection=[90,90,80,50]))
        self.assertEqual(self.surface.hit_at(100,100), "")
        markers = [shape for shape in self.surface.shapes if shape.fill=="#a5e2ff"]
        self.assertEqual(len(markers), 2)
        _, bounds = markers[1].outline.get_bounds()
        self.assertEqual((bounds.get_x(), bounds.get_y()), (136,116))
        self.assertEqual(self.surface.shapes[-1].points[-1][0]-self.surface.shapes[-1].points[0][0], 50)
        self.assertEqual(self.surface.labels[-1][2], "2 мм")
        self.sync(dict(self.frame, ruler=ruler))
        self.assertFalse(any(shape.fill=="#a5e2ff" for shape in self.surface.shapes))

    def test_diagnostic_paths_replace_previous_marks_without_intercepting_picks(self):
        edge = dict(path="M30 40L50 65M80 90L100 110", color="#ff9947", outline="#582100", width=2)
        face = dict(path="M80 100L90 130L150 110Z", color="#bd83ff", outline="#2a193080", width=1.5, fill=.36)
        self.sync(dict(self.frame, paths=[edge, face]))
        border, line, tint, rim = self.surface.shapes[:4]
        self.assertIs(border.outline, line.outline)
        self.assertEqual(line.outline.get_bounds()[1].get_width(), 70)
        self.assertEqual((tint.fill, tint.opacity, rim.stroke), ("#bd83ff", .36, "#bd83ff"))
        self.assertEqual(self.surface.hit_at(100,110), "")
        self.sync(dict(self.frame, paths=[]))
        self.assertFalse(any(shape.stroke in (line.stroke, rim.stroke) for shape in self.surface.shapes))

    def test_first_support_link_pick_is_visible_before_it_has_length(self):
        draft = dict(path="M80 100L80 100", color="#5ddfff", width=3, outline="#10343d", outlineWidth=6)
        tip = dict(path="M76 100a4 4 0 1 0 8 0a4 4 0 1 0 -8 0Z", color="#5ddfff", fill=1, width=0)
        self.sync(dict(self.frame, paths=[draft, tip]))
        border, line, point = self.surface.shapes[:3]
        self.assertEqual((border.width, line.width), (6, 3))
        self.assertEqual(point.fill, "#5ddfff")
        _, bounds = point.outline.get_bounds()
        self.assertEqual((bounds.get_x(), bounds.get_y(), bounds.get_width(), bounds.get_height()), (76,96,8,8))
        self.assertEqual(self.surface.hit_at(80,100), "")
