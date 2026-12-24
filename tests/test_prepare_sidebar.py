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
