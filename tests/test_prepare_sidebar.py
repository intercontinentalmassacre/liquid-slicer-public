"""Keep GTK edits ordered and list actions bound to their original rows."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, GLib, Gtk
    from prepare_sidebar import PrepareSidebar
except (ImportError, ValueError):
    Gtk = None


@unittest.skipUnless(Gtk and Gdk.Display.get_default(), "GTK 4 display required")
class PrepareSidebarTests(unittest.TestCase):
    def test_support_display_choices_round_trip(self):
        import json
        view = Mock()
        panel = PrepareSidebar(view)
        item = dict(id="supportDisplayMode", type="select", label="Вид опор", value="full", options=[
            ["full", "Все опоры"], ["tops", "Верхние сегменты"], ["contacts", "Только контакты"],
        ])
        state = dict(visible=True, enabled=True, page="/sideSupportsTab", presets=[], tabs=[], body=[item], footer=[])
        panel.sync(dict(state=state, revision=0))
        combo = panel.controls[item["id"]][-1]
        self.assertEqual(combo.get_title(), "Вид опор")
        self.assertEqual(combo.get_selected_item().get_string(), "Все опоры")

        for index, (value, label) in enumerate(item["options"][1:], 1):
            view.evaluate_javascript.reset_mock()
            combo.set_selected(index)
            self.assertEqual(combo.get_selected_item().get_string(), label)
            script = view.evaluate_javascript.call_args.args[0]
            action = json.loads(script[script.index("(") + 1:script.rindex(")")])
            self.assertEqual((action["id"], action["action"], action["value"]), (item["id"], "choose", value))
            item["value"] = value
            panel.sync(dict(state=state, revision=panel.revision))
            view.evaluate_javascript.assert_called_once()

        item["disabled"] = True
        panel.sync(dict(state=state, revision=panel.revision))
        self.assertFalse(combo.is_sensitive())
        state["body"] = []
        panel.sync(dict(state=state, revision=panel.revision))
        self.assertNotIn(item["id"], panel.controls)

    def test_sketch_preview_uses_memory_texture_and_preserves_input(self):
        panel = PrepareSidebar(Mock())
        item = dict(id="sketchProfile", type="sketch-profile", label="Эскиз",
                    profile=dict(shape="rectangle", center=[2, 3], size=[20, 10], radius=0, plane="XY"))
        state = dict(visible=True, enabled=True, page="/sideObjectsTab", presets=[], tabs=[], body=[item], footer=[])
        panel.sync(dict(state=state, revision=0))
        area = panel.controls["sketchProfile"][0]
        self.assertIsInstance(area, Gtk.Picture)
        window = Gtk.Window(default_width=320, default_height=400, child=panel)
        window.present()
        import time
        deadline = time.monotonic() + 2
        context = GLib.MainContext.default()
        while area.get_paintable() is None and time.monotonic() < deadline:
            while context.pending(): context.iteration(False)
            time.sleep(.01)
        self.assertIsNotNone(area.get_paintable())
        self.assertEqual(area.get_paintable().get_width(), area.get_width())
        self.assertEqual(area.get_paintable().get_height(), area.get_height())
        item["profile"] = dict(shape="circle", center=[-2, 4], size=[12, 12], radius=6, plane="XZ")
        panel.sync(dict(state=state, revision=0))
        self.assertIsNone(area.render_key)
        self.assertEqual(area.profile["center"], [-2, 4])
        self.assertTrue(any(isinstance(controller, Gtk.GestureDrag) for controller in area.observe_controllers()))
        window.destroy()

    def test_polygon_preview_renders_open_closed_selected_and_pins_scale_during_drag(self):
        import cairo
        from prepare_sidebar import draw_sketch_profile, sketch_scale
        area = Mock()
        area.drag_scale = None
        area.profile = dict(shape="polygon", points=[[-8, -5], [8, -5], [8, 6]],
                            closed=False, selected=None, plane="YZ", offset=3)
        def pixels():
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 220, 190)
            draw_sketch_profile(area, cairo.Context(surface), 220, 190)
            return bytes(surface.get_data())
        opened = pixels()
        area.profile = dict(area.profile, closed=True, selected=1)
        closed = pixels()
        self.assertNotEqual(opened, closed)
        area.drag_scale = sketch_scale(area.profile, 220, 190)
        before = area.drag_scale
        area.profile = dict(area.profile, points=[[-8, -5], [800, -5], [8, 6]])
        self.assertNotEqual(sketch_scale(area.profile, 220, 190), before)
        self.assertEqual(area.drag_scale, before)
        self.assertEqual(len(pixels()), len(opened))

    def test_curved_outline_shows_only_handles_and_pending_point(self):
        import cairo
        from prepare_sidebar import draw_sketch_profile
        area = Mock(); area.drag_scale = None
        profile = dict(shape="polygon",contours=[[[0,0],[4,2],[8,0]]],
                       handles=[[[0,0],[8,0]]],closedContours=[False],activeContour=0,
                       selected=1,plane="XY",pendingPoint=[4,4])
        area.profile = profile
        def render():
            surface=cairo.ImageSurface(cairo.FORMAT_ARGB32,220,190)
            draw_sketch_profile(area,cairo.Context(surface),220,190)
            return bytes(surface.get_data())
        with_pending=render()
        area.profile=dict(profile,pendingPoint=None)
        without_pending=render()
        self.assertNotEqual(with_pending,without_pending)
        # Adding a control handle changes the marker, independent of the sampled stroke.
        area.profile=dict(profile,pendingPoint=None,handles=[[[0,0],[4,2],[8,0]]])
        self.assertNotEqual(without_pending,render())

    def test_tool_picks_render_axis_and_affect_scale(self):
        import cairo
        from prepare_sidebar import draw_sketch_profile, sketch_scale
        area = Mock(); area.drag_scale = None
        profile = dict(shape="polygon", contours=[[[0,0],[4,0],[4,4]]],
                       closedContours=[True], activeContour=0, plane="XY", drawingCurve="slot")
        def render(picks):
            area.profile = dict(profile, toolPicks=picks)
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 220, 190)
            draw_sketch_profile(area, cairo.Context(surface), 220, 190)
            return bytes(surface.get_data())
        empty = render([])
        one = render([[2,2]])
        two = render([[2,2],[8,2]])
        self.assertNotEqual(empty, one)
        self.assertNotEqual(one, two)
        self.assertLess(sketch_scale(dict(profile, toolPicks=[[100,0]]), 220, 190),
                        sketch_scale(profile, 220, 190))

    def test_multiple_contours_fill_holes_with_even_odd_rule(self):
        import cairo
        from prepare_sidebar import draw_sketch_profile
        area = Mock()
        area.drag_scale = None
        outer = [[-8,-8],[8,-8],[8,8],[-8,8]]
        inner = [[-3,-3],[3,-3],[3,3],[-3,3]]
        area.profile = dict(shape="polygon",contours=[outer,inner],closedContours=[True,True],
                            activeContour=1,selected=0,plane="XY")
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32,220,190)
        draw_sketch_profile(area,cairo.Context(surface),220,190)
        pixels=bytes(surface.get_data())
        def pixel(x,y):
            at=y*surface.get_stride()+x*4
            return pixels[at:at+4]
        # A hole retains the dark canvas while the surrounding material is tinted.
        self.assertNotEqual(pixel(114,100),pixel(138,100))
        area.profile = dict(area.profile,closedContours=[True,False])
        surface2 = cairo.ImageSurface(cairo.FORMAT_ARGB32,220,190)
        draw_sketch_profile(area,cairo.Context(surface2),220,190)
        self.assertNotEqual(pixels,bytes(surface2.get_data()))

    def test_polygon_native_gesture_sends_u_v_with_frozen_scale(self):
        import json
        view = Mock()
        panel = PrepareSidebar(view)
        profile = dict(shape="polygon",points=[[0,0],[5,0],[5,5]],closed=False,selected=1,plane="XZ",offset=9)
        item = dict(id="sketchProfile",type="sketch-profile",label="Эскиз",profile=profile)
        state = dict(visible=True,enabled=True,page="/sideObjectsTab",presets=[],tabs=[],body=[item],footer=[])
        panel.sync(dict(state=state,revision=0))
        area = panel.controls["sketchProfile"][0]
        area.allocate(200, 200, -1, None)
        drag = next(controller for controller in area.observe_controllers() if isinstance(controller, Gtk.GestureDrag))
        drag.emit("drag-begin", 121., 79.)
        drag.emit("drag-update", 21., 21.)
        drag.emit("drag-end", 21., 21.)
        calls = [call.args[0] for call in view.evaluate_javascript.call_args_list]
        messages = [json.loads(call[call.index("(")+1:call.rindex(")")]) for call in calls]
        self.assertEqual([msg["value"]["phase"] for msg in messages], ["start", "move", "end"])
        self.assertEqual(messages[0]["value"]["zoom"], 4.2)
        self.assertAlmostEqual(messages[0]["value"]["x"], 5)
        self.assertAlmostEqual(messages[0]["value"]["y"], 5)
        self.assertAlmostEqual(messages[1]["value"]["x"], 10)
        self.assertAlmostEqual(messages[1]["value"]["y"], 0)

    def test_edit_survives_queued_state_and_section_collapse(self):
        view = Mock()
        panel = PrepareSidebar(view)
        number = dict(id="layer", type="number", label="Высота слоя", value="0.05")
        section = dict(id="group", type="section", active=True, label="Слои", children=[number])
        state = dict(visible=True, enabled=True, page="/sideLayersTab", presets=[], tabs=[], body=[section], footer=[])
        panel.sync(dict(state=state, revision=0))
        entry = panel.controls["layer"][-1]
        self.assertEqual(entry.get_text(), "0,05")
        entry.set_text("0,12")
        revision = panel.revision
        self.assertGreater(revision, 0)
        panel.sync(dict(state=state, revision=revision-1))
        self.assertEqual(entry.get_text(), "0,12")
        number["value"] = "0.12"
        panel.sync(dict(state=state, revision=revision))
        self.assertEqual(entry.get_text(), "0,12")
        view.evaluate_javascript.reset_mock()
        section.update(active=False, children=[])
        panel.sync(dict(state=state, revision=revision))
        self.assertNotIn("layer", panel.controls)
        view.evaluate_javascript.assert_not_called()

    def test_profiles_and_parts_are_activatable_list_rows(self):
        view = Mock()
        panel = PrepareSidebar(view)
        parts = [dict(id=id, type="part", label=id, active=id=="a") for id in ("a", "b")]
        group = dict(type="list", id="part", children=parts)
        state = dict(visible=True, enabled=True, page="/sideObjectsTab", presets=[], tabs=[], body=[group], footer=[])
        panel.sync(dict(state=state, revision=0))
        row = panel.controls["b"][0]
        self.assertIsInstance(row, Gtk.ListBoxRow)
        row.extend = True
        row.get_parent().emit("row-activated", row)
        call = view.evaluate_javascript.call_args.args[0]
        self.assertIn('"id": "b"', call)
        self.assertIn('"extend": true', call)

    def test_action_groups_and_long_labels_fit_the_sidebar(self):
        panel = PrepareSidebar(Mock())
        buttons = [dict(id=f"action-{n}", type="button", label="Добавить вырезанные пробки на стол") for n in range(3)]
        section = dict(id="section", type="section", label="Действия", active=True,
                       children=[dict(id="actions", type="row", children=buttons)])
        state = dict(visible=True, enabled=True, page="/sideObjectsTab", presets=[],
                     tabs=[dict(id="tab", type="tab", label="Модели")], body=[section],
                     footer=[dict(item, id="footer-"+item["id"]) for item in buttons])
        panel.sync(dict(state=state, revision=0))
        width = 320
        self.assertLessEqual(panel.measure(Gtk.Orientation.HORIZONTAL, -1)[0], width)
        # At the sidebar width, the group gains height to accommodate every action.
        group = panel.controls["actions"][0]
        one = panel.controls["action-0"][0]
        self.assertGreater(group.measure(Gtk.Orientation.VERTICAL, width-36)[1],
                           one.measure(Gtk.Orientation.VERTICAL, width-36)[1])

    def test_adjacent_expanders_keep_their_controls_when_group_changes(self):
        panel = PrepareSidebar(Mock())
        sections = [dict(id=key, type="section-row", label=key, active=False, children=[])
                    for key in ("first", "second")]
        state = dict(visible=True, enabled=True, page="/sideObjectsTab", presets=[], tabs=[], footer=[],
                     body=[dict(id="first-list", type="section-list", children=sections)])
        panel.sync(dict(state=state, revision=0))
        first, second = (panel.controls[key][0] for key in ("first", "second"))
        self.assertIsInstance(first.get_parent(), Gtk.ListBox)
        self.assertIs(first.get_parent(), second.get_parent())
        state["body"] = [dict(id="second-list", type="section-list", children=sections[1:])]
        panel.sync(dict(state=state, revision=0))
        self.assertIs(second.get_parent(), panel.controls["second-list"][0])
