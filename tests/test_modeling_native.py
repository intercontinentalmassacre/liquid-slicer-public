"""The native inspector is independent of the selected workspace and scene tool."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
try:
    import gi
    gi.require_version('Gtk', '4.0')
    gi.require_version('Adw', '1')
    from gi.repository import Gtk, Gdk, Adw
    from scene_toolbar import SceneToolbar
except (ImportError, ValueError):
    Gtk = None


@unittest.skipUnless(Gtk and Gdk.Display.get_default(), 'GTK display required')
class ModelingNativeTests(unittest.TestCase):
    def test_tree_and_search_keep_widgets_and_send_edits(self):
        view = Gtk.Box()
        view.evaluate_javascript = Mock()
        panel = SceneToolbar(view).model_panel
        search = dict(id='modelingHistorySearch', type='search', label='Поиск', value='', placeholder='Поиск')
        operation = dict(id='modelingEditFeature-0', type='tree-button', role='operation',
                         label='Выдавливание', icon='sketchAdvance', active=True, muted=False)
        disclosure = dict(id='modelingToggleSketch-0', type='tree-button', role='disclosure',
                          label='▾', hint='Свернуть', expanded=True)
        sketch = dict(id='modelingEditSketch-0', type='tree-button', role='sketch',
                      label='Эскиз', active=False, muted=False)
        mesh = dict(id='modelingEditFeature-1', type='tree-button', role='operation',
                    label='Исходная сетка', static=True)
        tip = dict(id='modelingTip', type='select', label='Конец', value='0', options=[['0', 'Первый шаг']])
        tree = dict(id='node', type='feature-node', children=[
            dict(id='line', type='feature-line', children=[disclosure, operation]), sketch])
        state = dict(modelRevision=0, modelToken='part', modelStage='idle', modelOutline=[search, tree, mesh, tip], modelFields=[])
        panel.sync(state)
        field = panel.controls[search['id']][0]
        self.assertIsInstance(field, Gtk.SearchEntry)
        self.assertEqual(panel.controls[operation['id']][1].get_icon_name(), 'liquid-sketchadvance-symbolic')
        self.assertTrue(panel.controls[operation['id']][0].has_css_class('selected'))
        self.assertEqual(panel.controls[operation['id']][0].get_tooltip_text(), 'Выдавливание')
        self.assertIsInstance(panel.controls[mesh['id']][0], Gtk.Box)
        self.assertTrue(panel.controls[tip['id']][1].get_use_subtitle())
        self.assertTrue(panel.outline.has_css_class('modeling-outline'))
        panel.controls[operation['id']][0].emit('clicked')
        self.assertIn('modelingEditFeature-0', view.evaluate_javascript.call_args.args[0])
        state['modelRevision'] = panel.revision
        panel.sync(state)
        self.assertIs(panel.controls[search['id']][0], field)
        field.set_text('отверстие')
        self.assertIn('modelingHistorySearch', view.evaluate_javascript.call_args.args[0])
        controllers = field.observe_controllers()
        keys = next(controllers.get_item(i) for i in range(controllers.get_n_items())
                    if isinstance(controllers.get_item(i), Gtk.EventControllerKey)
                    and controllers.get_item(i).get_propagation_phase() == Gtk.PropagationPhase.CAPTURE)
        self.assertTrue(keys.emit('key-pressed', Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))
        self.assertEqual(field.get_text(), '')

    def test_command_shows_parameters_then_returns_to_tree_on_compact_layout(self):
        toolbar = SceneToolbar(Gtk.Box())
        panel = toolbar.model_panel
        toolbar.model_split = Adw.OverlaySplitView(sidebar=panel, content=Gtk.Box(), collapsed=True)
        toolbar.model_active = True
        panel.sync({"modelStage": "idle"})
        self.assertTrue(panel.switch.get_visible())
        self.assertTrue(panel.outline.get_visible())
        self.assertFalse(panel.fields.get_visible())
        panel.sync({"modelStage": "sketch", "modelTitle": "Эскиз"})
        self.assertEqual(panel.title.get_label(), "Эскиз")
        self.assertTrue(panel.fields.get_visible())
        self.assertFalse(panel.outline.get_visible())
        panel.switch.set_active_name("tree")
        panel.sync({"modelStage": "sketch", "modelTitle": "Эскиз"})
        self.assertTrue(panel.outline.get_visible())
        toolbar.set_wide(True)
        self.assertFalse(panel.switch.get_visible())
        self.assertTrue(panel.fields.get_visible())
        self.assertTrue(panel.outline.get_visible())
        toolbar.set_wide(False)
        panel.sync({"modelStage": "extrusion"})
        panel.sync({"modelStage": "idle"})
        self.assertEqual(panel.switch.get_active_name(), "tree")

    def test_collapsed_inspector_is_reopenable_without_changing_workspace(self):
        view = Gtk.Box()
        view.evaluate_javascript = Mock()
        toolbar = SceneToolbar(view)
        split = Adw.OverlaySplitView(sidebar=toolbar.model_panel, content=Gtk.Box(), collapsed=True)
        toolbar.model_split = split
        notifications = []
        toolbar.inspector_changed = lambda visible, opened: notifications.append((visible, opened))
        toolbar.model_active = True
        toolbar.sync_inspector()
        self.assertTrue(split.get_show_sidebar())
        toolbar.toggle_inspector(False)
        self.assertFalse(split.get_show_sidebar())
        self.assertTrue(toolbar.model_active)
        toolbar.toggle_inspector(True)
        self.assertTrue(split.get_show_sidebar())
        self.assertEqual(notifications[-1], (True, True))
        view.evaluate_javascript.assert_not_called()
        split.set_collapsed(False)
        toolbar.toggle_inspector(False)
        self.assertTrue(split.get_show_sidebar())
        self.assertEqual(notifications[-1], (False, True))

    def test_sketch_rail_replaces_transform_and_uses_shared_actions(self):
        view = Gtk.Box()
        view.evaluate_javascript = Mock()
        toolbar = SceneToolbar(view)
        toolbar.model_split = Adw.OverlaySplitView(sidebar=toolbar.model_panel, content=Gtk.Box())
        tools = [dict(name=name, label=label, enabled=enabled, active=name == "arc")
                 for name,label,enabled in (("line","Отрезок",True),("arc","Дуга",True),
                                            ("circle","Окружность",False),("grid","Сетка",True),("advance","К выдавливанию",True),
                                            ("cancel","Отменить эскиз",True))]
        state = dict(page="modelingTab", visible=False, cameraVisible=True, enabled=True,
                     cameraEnabled=True, width=300, height=600, bottom=0, revision=0,
                     fields=[], footer=[], token=None, camera=[], modelFields=[], modelOpen=True,
                     active="orbit", tools=[], sketchVisible=True, sketchTools=tools)
        toolbar.sync(state)
        self.assertTrue(toolbar.sketch.get_visible())
        self.assertFalse(toolbar.get_visible())
        self.assertTrue(toolbar.sketch_controls["arc"][0].get_active())
        self.assertFalse(toolbar.sketch_controls["circle"][0].get_sensitive())
        self.assertTrue(toolbar.sketch_controls["grid"][0].get_sensitive())
        self.assertEqual(toolbar.sketch_controls["arc"][1].get_label(), "Дуга")
        toolbar.sketch_controls["line"][0].emit("clicked")
        self.assertIn('window.sceneSketchAction("line")', view.evaluate_javascript.call_args.args[0])
        state.update(sketchVisible=False, visible=True)
        toolbar.sync(state)
        self.assertFalse(toolbar.sketch.get_visible())
        self.assertTrue(toolbar.get_visible())

    def test_pattern_rail_switches_from_start_to_apply_and_cancel(self):
        view = Gtk.Box()
        view.evaluate_javascript = Mock()
        toolbar = SceneToolbar(view)
        toolbar.model_split = Adw.OverlaySplitView(sidebar=toolbar.model_panel, content=Gtk.Box())
        state = dict(page="modelingTab", visible=False, cameraVisible=True, enabled=True,
                     cameraEnabled=True, width=500, height=600, bottom=0, revision=0,
                     fields=[], footer=[], token=None, camera=[], modelFields=[], modelOpen=True,
                     active="orbit", tools=[], modelStage="idle", modelTitle="Параметры", sketchVisible=True,
                     sketchTools=[dict(name="pattern",label="Линейный массив",enabled=True,active=False),
                                  dict(name="circularPattern",label="Круговой массив",enabled=True,active=False)])
        toolbar.sync(state)
        self.assertTrue(toolbar.sketch_controls["pattern"][0].get_visible())
        self.assertTrue(toolbar.sketch_controls["circularPattern"][0].get_visible())
        toolbar.sketch_controls["circularPattern"][0].emit("clicked")
        self.assertIn('window.sceneSketchAction("circularPattern")', view.evaluate_javascript.call_args.args[0])
        toolbar.sketch_controls["pattern"][0].emit("clicked")
        self.assertIn('window.sceneSketchAction("pattern")', view.evaluate_javascript.call_args.args[0])
        state.update(modelStage="pattern",modelTitle="Линейный массив",sketchTools=[
            dict(name="apply",label="Применить",enabled=False,active=False),
            dict(name="cancel",label="Отменить",enabled=True,active=False)])
        toolbar.sync(state)
        self.assertFalse(toolbar.sketch_controls["pattern"][0].get_visible())
        self.assertFalse(toolbar.sketch_controls["circularPattern"][0].get_visible())
        self.assertFalse(toolbar.sketch_controls["apply"][0].get_sensitive())
        self.assertFalse(toolbar.sketch_controls["cancel"][0].get_visible())
        self.assertFalse(toolbar.sketch.get_visible())
        self.assertFalse(toolbar.model_panel.action_buttons["apply"].get_sensitive())
        self.assertTrue(toolbar.model_panel.action_buttons["cancel"].get_visible())
        toolbar.model_panel.action_buttons["cancel"].emit("clicked")
        self.assertIn('window.sceneSketchAction("cancel")', view.evaluate_javascript.call_args.args[0])
        toolbar.model_panel.switch.set_active_name("tree")
        self.assertTrue(toolbar.sketch_controls["cancel"][0].get_visible())
        self.assertTrue(toolbar.sketch.get_visible())
        self.assertFalse(toolbar.model_panel.action_buttons["cancel"].get_visible())

    def test_new_sketch_tools_fit_compact_rail(self):
        view = Gtk.Box()
        view.evaluate_javascript = Mock()
        toolbar = SceneToolbar(view)
        toolbar.model_split = Adw.OverlaySplitView(sidebar=toolbar.model_panel, content=Gtk.Box(), collapsed=True)
        tools = [dict(name=name, label=label, enabled=name != "slot", active=name == "rectangle")
                 for name, label in (("line", "Отрезок"), ("arc", "Дуга"), ("circle", "Окружность"),
                                     ("rectangle", "Прямоугольник"), ("slot", "Паз"),
                                     ("distance", "Расстояние между точками"), ("angle", "Угловой размер"),
                                     ("grid", "Сетка"), ("advance", "К выдавливанию"), ("cancel", "Отменить"))]
        state = dict(page="modelingTab", visible=False, cameraVisible=False, width=320, bottom=0,
                     revision=0, fields=[], footer=[], modelOpen=True, modelStage="sketch",
                     sketchVisible=True, sketchTools=tools)
        toolbar.sync(state)
        rectangle, rectangle_content = toolbar.sketch_controls["rectangle"]
        slot, slot_content = toolbar.sketch_controls["slot"]
        self.assertTrue(rectangle.get_visible())
        self.assertTrue(slot.get_visible())
        self.assertTrue(rectangle.get_active())
        self.assertFalse(slot.get_sensitive())
        self.assertEqual(rectangle_content.get_icon_name(), "liquid-sketchrectangle-symbolic")
        self.assertEqual(slot_content.get_icon_name(), "liquid-sketchslot-symbolic")
        self.assertEqual(slot.get_tooltip_text(), "Паз")
        self.assertLessEqual(toolbar.sketch.measure(Gtk.Orientation.HORIZONTAL, -1).natural + 24, state["width"])
        rectangle.emit("clicked")
        self.assertIn('window.sceneSketchAction("rectangle")', view.evaluate_javascript.call_args.args[0])

    def test_mode_switch_replaces_scene_tool_toggles(self):
        view = Gtk.Box()
        view.evaluate_javascript = Mock()
        toolbar = SceneToolbar(view)
        toolbar.model_split = Adw.OverlaySplitView(sidebar=toolbar.model_panel, content=Gtk.Box())
        state = dict(page='prepareTab', visible=True, cameraVisible=True, enabled=True,
                     cameraEnabled=True, width=900, height=600, bottom=0, revision=0,
                     fields=[], footer=[], token=None, camera=[], modelFields=[], modelOpen=False,
                     active='move', tools=[dict(name='move',icon='edit-symbolic',label='Move',hint='',enabled=True)])
        toolbar.sync(state)
        self.assertEqual(set(toolbar.toggles), {'move'})
        state.update(page='modelingTab', modelOpen=True, active='orbit', tools=[dict(name='orbit',icon='edit-symbolic',label='Orbit',hint='',enabled=True)])
        toolbar.sync(state)
        self.assertEqual(set(toolbar.toggles), {'orbit'})
        self.assertTrue(toolbar.model_split.get_show_sidebar())
