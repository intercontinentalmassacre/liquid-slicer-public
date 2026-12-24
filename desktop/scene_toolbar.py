"""The floating Adwaita tool group for the preparation canvas."""
import json

from pathlib import Path

from gi.repository import Gdk, GLib, Gtk, Pango
from app_dialogs import Adw
from prepare_sidebar import NativeForm, column


def labelled_toggle(key, title, icon, hint):
    content = Adw.ButtonContent(icon_name=icon, label=title)
    toggle = Adw.Toggle(name=key, label=title, child=content, tooltip=hint)
    return toggle, content


class TransformPanel(Gtk.Box, NativeForm):
    def __init__(self, view):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False, halign=Gtk.Align.CENTER,
                         valign=Gtk.Align.END, spacing=6)
        self.view = view
        self.revision = 0
        self.updating = False
        self.controls = {}
        self.token = None
        self.add_css_class("scene-inspector")
        self.body = column(6)
        self.footer = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        self.scroll.set_child(self.body)
        for widget in (self.scroll, self.footer):
            widget.set_margin_start(10)
            widget.set_margin_end(10)
            self.append(widget)
        self.scroll.set_margin_top(8)
        self.footer.set_margin_bottom(8)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.add_controller(keys)

    def key_pressed(self, _, key, code, state):
        if key == Gdk.KEY_Escape:
            self.send("cancelTransform", "click")
            return True
        return False

    def send(self, key, action, value=None):
        if self.updating:
            return
        self.revision += 1
        message = dict(id=key, action=action, value=value, token=self.token, revision=self.revision)
        self.view.evaluate_javascript("window.sceneFieldAction("+json.dumps(message)+")", -1, None, None, None, None, None)

    def sync(self, state):
        if state["revision"] < self.revision:
            return
        self.token = state.get("token")
        self.set_visible(bool(self.token))
        if not self.token:
            return
        self.updating = True
        try:
            self.set_size_request(min(330, max(150, state["width"]-16)), -1)
            self.scroll.set_max_content_height(max(55,min(350,state["height"]-175)))
            self.live = set()
            self._fill(self.body, state["fields"])
            self._fill(self.footer, state["footer"])
            for id in self.controls.keys()-self.live:
                node=self.controls.pop(id)[0]
                if node.get_parent():
                    node.get_parent().remove(node)
            for key in ("applyTransform", "applyCut", "splitObjects"):
                if key in self.controls:
                    self.controls[key][0].add_css_class("suggested-action")
        finally:
            self.updating = False


class ModelingPanel(Gtk.Box, NativeForm):
    """Native controls for the persistent modeling workspace."""
    def __init__(self, view):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, width_request=294)
        self.view = view
        self.revision = 0
        self.token = None
        self.updating = False
        self.controls = {}
        self.add_css_class("modeling-panel")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            .modeling-outline .feature-tree-button { padding: 3px 5px; min-height: 0; min-width: 0; border-radius: 4px; background: transparent; box-shadow: none; }
            .modeling-outline button.feature-tree-button:hover { background: alpha(@theme_fg_color, .08); }
            .modeling-outline .feature-tree-button.selected { background: alpha(@theme_selected_bg_color, .22); }
            .modeling-outline .feature-tree-button.muted { opacity: .58; }
            .modeling-outline .feature-sketch { margin-left: 24px; }
            .modeling-outline .feature-disclosure { padding: 3px; }
        """)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        header = Gtk.Box(spacing=6, margin_start=12, margin_end=8, margin_top=10, margin_bottom=8)
        self.title = Gtk.Label(label="Параметры", xalign=0, hexpand=True)
        self.title.add_css_class("title-4")
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.context = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, visible=False)
        self.context.add_css_class("dim-label")
        self.context.add_css_class("caption")
        heading.append(self.title)
        heading.append(self.context)
        header.append(heading)
        self.actions = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
        self.action_buttons = {}
        for name, icon in (("advance", "sketchadvance"), ("apply", "check"),
                           ("closeEdge", "sketchcancel"), ("cancel", "sketchcancel")):
            button = Gtk.Button(icon_name="liquid-" + icon + "-symbolic", visible=False)
            if name in ("advance", "apply"):
                button.add_css_class("suggested-action")
            button.connect("clicked", lambda _, action=name: self.action_clicked(action))
            self.actions.append(button)
            self.action_buttons[name] = button
        header.append(self.actions)
        self.action_clicked = lambda action: None
        self.panes_changed = None
        self.append(header)
        self.switch = Adw.ToggleGroup(homogeneous=True, margin_start=12, margin_end=12, margin_bottom=8)
        for key, label in (("tree", "Дерево"), ("fields", "Параметры")):
            self.switch.add(Adw.Toggle(name=key, label=label))
        self.switch.set_active_name("tree")
        self.append(self.switch)
        self.stage = None
        self.stage_title = "Параметры"
        self.pending_focus = None
        self.body = column(6)
        self.outline = column(6)
        self.outline.add_css_class("modeling-outline")
        self.fields = column(6)
        self.body.append(self.outline)
        self.body.append(self.fields)
        self.outline_host = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        for setter in (self.body.set_margin_start, self.body.set_margin_end):
            setter(12)
        self.body.set_margin_bottom(12)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroll.set_child(self.body)
        self.append(self.scroll)
        self.switch.connect("notify::active-name", lambda *_: self.sync_panes())

    def sync_panes(self):
        separate = self.outline.get_parent() is not self.body
        fields = separate or self.switch.get_active_name() == "fields"
        self.switch.set_visible(not separate)
        self.outline.set_visible(separate or not fields)
        self.fields.set_visible(fields)
        self.title.set_label(self.stage_title if fields else "Моделирование")
        self.context.set_visible(fields and bool(self.context.get_label()))
        if self.panes_changed:
            self.panes_changed()

    def show_fields(self):
        self.switch.set_active_name("fields")
        self.scroll.get_vadjustment().set_value(0)

    def focus_field(self, key):
        self.pending_focus = key
        widgets = self.controls.get(key)
        if widgets and widgets[0].get_mapped() and widgets[0].get_sensitive():
            if widgets[-1].grab_focus() or widgets[0].grab_focus():
                self.pending_focus = None

    def send(self, key, action, value=None):
        if self.updating:
            return
        self.revision += 1
        message = dict(id=key, action=action, value=value, token=self.token, revision=self.revision)
        self.view.evaluate_javascript("window.modelingFieldAction(" + json.dumps(message) + ")",
                                      -1, None, None, None, None, None)

    def sync(self, state):
        if state.get("modelRevision", 0) < self.revision:
            return
        self.token = state.get("modelToken")
        self.updating = True
        try:
            stage = state.get("modelStage", "idle")
            self.stage_title = state.get("modelTitle") or "Параметры"
            self.context.set_label(state.get("modelContext") or "")
            self.context.set_tooltip_text(self.context.get_label() or None)
            self.title.set_tooltip_text(self.stage_title if stage != "idle" else None)
            if stage != self.stage:
                if stage == "idle":
                    self.switch.set_active_name("tree")
                else:
                    self.show_fields()
            self.stage = stage
            self.sync_panes()
            self.live = set()
            self._fill(self.outline, state.get("modelOutline", []))
            self._fill(self.fields, state.get("modelFields", []))
            for key in self.controls.keys() - self.live:
                node = self.controls.pop(key)[0]
                if node.get_parent():
                    node.get_parent().remove(node)
            if self.pending_focus and self.pending_focus in self.controls:
                focus = self.pending_focus
                self.pending_focus = None
                GLib.idle_add(self.focus_field, focus)
        finally:
            self.updating = False


class SceneToolbar(Gtk.Box):
    def __init__(self, view):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.END, visible=False)
        self.view = view
        Gtk.IconTheme.get_for_display(view.get_display()).add_search_path(str(Path(__file__).with_name("scene-icons")))
        self.panel = TransformPanel(view)
        self.model_panel = ModelingPanel(view)
        self.model_split = None
        self.sketch_state = None
        self.model_panel.action_clicked = self.sketch_clicked
        self.model_panel.panes_changed = self.sync_sketch_visibility
        self.inspector_requested = True
        self.model_active = False
        self.inspector_changed = None
        self.outline_changed = None
        self.dock_changed = None
        self.docked = False
        self.wide = False
        self.outline_on_left = False
        self.camera = Gtk.Box(visible=False, halign=Gtk.Align.START, valign=Gtk.Align.START,
                              margin_start=10, margin_top=12)
        self.sketch = Gtk.Box(visible=False, halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
        self.sketch.add_css_class("scene-toolstrip")
        self.sketch.add_css_class("scene-sketch-rail")
        self.sketch.add_css_class("card")
        self.sketch.update_property([Gtk.AccessibleProperty.LABEL], ["Инструменты моделирования"])
        self.sketch_controls = {}
        for name, icon, label in (("newSketch", "edit", "Эскиз"),
                                  ("faceSketch", "face", "Эскиз на грани"),
                                  ("tangentPlane", "tangentplane", "Касательная плоскость"),
                                  ("wrap", "cadwrap", "Обёртка"),
                                  ("orbit", "orbit", "Обзор"), ("move", "move", "Переместить"), ("rotate", "rotate", "Повернуть"),
                                  ("scale", "scale", "Масштаб"), ("chamfer", "cadchamfer", "Фаска"),
                                  ("fillet", "cadfillet", "Скругление"), ("pattern", "cadpattern", "Линейный массив"),
                                  ("circularPattern", "cadcircularpattern", "Круговой массив"),
                                  ("hole", "cadhole", "Отверстие"),
                                  ("line", "sketchline", "Отрезок"), ("arc", "sketcharc", "Дуга"),
                                  ("circle", "sketchcircle", "Окружность"), ("rectangle", "sketchrectangle", "Прямоугольник"),
                                  ("slot", "sketchslot", "Паз"), ("distance", "sketchdistance", "Расстояние между точками"),
                                  ("angle", "sketchangle", "Угловой размер"), ("grid", "sketchgrid", "Сетка"),
                                  ("advance", "sketchadvance", "К выдавливанию"),
                                  ("back", "undopoint", "К эскизу"), ("pickEdge", "cadchamfer", "Выбрать рёбра"),
                                  ("apply", "check", "Применить"), ("closeEdge", "sketchcancel", "Закрыть"),
                                  ("cancel", "sketchcancel", "Отменить")):
            button = Gtk.ToggleButton() if name in ("faceSketch", "tangentPlane", "line", "arc", "circle", "rectangle", "slot", "angle", "distance", "grid", "orbit", "move", "rotate", "scale", "pickEdge") else Gtk.Button()
            button.add_css_class("flat")
            content = Adw.ButtonContent(icon_name="liquid-"+icon+"-symbolic", label=label)
            button.set_child(content)
            button.set_tooltip_text(label)
            button.update_property([Gtk.AccessibleProperty.LABEL], [label])
            button.connect("clicked", lambda _, action=name: self.sketch_clicked(action))
            self.sketch_controls[name] = button, content
            self.sketch.append(button)
        self.camera.add_css_class("scene-toolstrip")
        self.camera.update_property([Gtk.AccessibleProperty.LABEL], ["Управление видом"])
        self.views = {}
        self.group = Adw.ToggleGroup(css_classes=["flat"])
        self.group.update_property([Gtk.AccessibleProperty.LABEL], ["Правка модели"])
        self.add_css_class("scene-toolstrip")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            .scene-inspector {
                background-color: @headerbar_bg_color; color: @headerbar_fg_color;
                border: 1px solid alpha(currentColor, .15); border-radius: 12px;
            }
            .scene-toolstrip {
                background-color: var(--popover-bg-color); color: var(--popover-fg-color);
                border-radius: 12px; padding: 3px;
            }
            .scene-sketch-rail button { min-width: 16px; padding-left: 2px; padding-right: 2px; }
            .modeling-sketch-disclosure {
                min-width: 16px; padding-left: 6px; padding-right: 6px;
            }
            .scene-toolstrip button:checked, .scene-toolstrip toggle:checked {
                background-color: color-mix(in srgb, var(--accent-bg-color) 18%, var(--popover-bg-color));
            }
            .scene-toolstrip button:checked:hover, .scene-toolstrip toggle:checked:hover {
                background-color: color-mix(in srgb, var(--accent-bg-color) 26%, var(--popover-bg-color));
            }
        """)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for strip in (self.camera, self):
            strip.add_css_class("card")
        self.append(self.group)
        self.toggles = {}
        self.updating = False
        self.group.connect("notify::active-name", self.selected)
        self.measure_idle = None

    def sketch_clicked(self, action):
        if not self.updating:
            self.view.grab_focus()
            self.view.evaluate_javascript("window.sceneSketchAction(" + json.dumps(action) + ")",
                                          -1, None, None, None, None, None)

    def sync_sketch_visibility(self):
        state = self.sketch_state
        if not state:
            return
        inspector = (self.model_active and self.model_split and self.model_split.get_show_sidebar()
                     and self.model_panel.fields.get_visible() and self.model_panel.stage != "idle")
        tools = {item["name"]: item for item in state.get("sketchTools", [])}
        pinned = tools.keys() & self.model_panel.action_buttons.keys() if inspector else set()
        for name, button in self.model_panel.action_buttons.items():
            button.set_visible(name in pinned)
            if name in pinned:
                item = tools[name]
                button.set_sensitive(item["enabled"])
                hint = item.get("hint") or item["label"]
                button.set_tooltip_text(hint)
                button.update_property([Gtk.AccessibleProperty.LABEL], [hint])
        visible = tools.keys() - pinned
        for name, (button, _) in self.sketch_controls.items():
            button.set_visible(name in visible)
        self.sketch.set_visible(bool(state.get("sketchVisible", False) and visible))

    def set_wide(self, wide):
        if self.wide == wide:
            return
        self.wide = wide
        self.sync_inspector()

    def sync_inspector(self):
        if not self.model_split:
            return
        docked = self.model_active and self.model_split.get_collapsed()
        if docked != self.docked:
            self.docked = docked
            if self.dock_changed:
                self.dock_changed(docked)
        left_outline = self.model_active and self.wide
        outline = self.model_panel.outline
        if left_outline and not self.outline_on_left:
            self.model_panel.body.remove(outline)
            self.model_panel.outline_host.set_child(outline)
            self.outline_on_left = True
        elif not left_outline and self.outline_on_left:
            self.model_panel.outline_host.set_child(None)
            self.model_panel.body.prepend(outline)
            self.outline_on_left = False
        self.model_panel.sync_panes()
        visible = self.model_active and (not self.model_split.get_collapsed() or self.inspector_requested)
        self.updating = True
        try:
            self.model_split.set_show_sidebar(visible)
            if self.inspector_changed:
                self.inspector_changed(self.model_active and self.model_split.get_collapsed(), visible)
            if self.outline_changed:
                self.outline_changed(left_outline)
            self.sync_sketch_visibility()
        finally:
            self.updating = False

    def toggle_inspector(self, opened):
        self.inspector_requested = opened
        self.sync_inspector()

    def selected(self, group, *_):
        key = group.get_active_name()
        if not self.updating and key:
            self.view.grab_focus()
            self.view.evaluate_javascript("window.selectSceneTool("+json.dumps(key)+")",
                                          -1, None, None, None, None, None)

    def sync(self, state):
        self.sketch_state = state
        self.panel.sync(state)
        previous_stage = self.model_panel.stage
        self.model_panel.sync(state)
        active = state.get("page") == "modelingTab" and bool(state.get("modelOpen", False))
        if active and (not self.model_active or self.model_panel.stage not in ("idle", previous_stage)):
            self.inspector_requested = True
        self.model_active = active
        self.sync_inspector()
        self.camera.set_visible(state["cameraVisible"])
        self.set_visible(bool(state["visible"]))
        self.updating = True
        try:
            self.sketch.set_margin_bottom(6 if self.docked else state["bottom"] + 12)
            self.sync_sketch_visibility()
            for item in state.get("sketchTools", []):
                if item["name"] not in self.sketch_controls:
                    continue
                button, content = self.sketch_controls[item["name"]]
                button.set_sensitive(item["enabled"])
                button.set_tooltip_text(item.get("hint") or item["label"])
                content.set_label(item["label"])
                if isinstance(button, Gtk.ToggleButton):
                    button.set_active(item["active"])
            if self.sketch.measure(Gtk.Orientation.HORIZONTAL, -1).natural + 24 > state["width"]:
                for _, content in self.sketch_controls.values():
                    content.set_label("")
                # Preserve the active tool's name and the primary action when
                # they fit; the other icons keep accessible names and tooltips.
                for item in state.get("sketchTools", []):
                    if not (item.get("active") and item["name"] != "grid" or item["name"] in ("advance", "apply")):
                        continue
                    content = self.sketch_controls[item["name"]][1]
                    content.set_label(item["label"])
                    if self.sketch.measure(Gtk.Orientation.HORIZONTAL, -1).natural + 24 > state["width"]:
                        content.set_label("")
            self.group.set_visible(bool(state["visible"]))
            if not state["cameraVisible"] and not state["visible"]:
                return
            self.set_margin_bottom(state["bottom"] + 12)
            self.group.set_sensitive(state["enabled"])
            self.camera.set_sensitive(state["cameraEnabled"])
            for item, icon in zip(state["camera"], ("cube", "bottom", "bed")):
                key = item["id"]
                if key not in self.views:
                    button = Gtk.Button() if key=="fitBed" else Gtk.ToggleButton()
                    button.add_css_class("flat")
                    content = Adw.ButtonContent(icon_name="liquid-"+icon+"-symbolic")
                    button.set_child(content)
                    def activate(_, key=key):
                        if not self.updating:
                            self.view.grab_focus()
                            self.view.evaluate_javascript("window.sceneCamera("+json.dumps(key)+")",
                                                          -1, None, None, None, None, None)
                    button.connect("clicked", activate)
                    self.views[key] = button, content
                    self.camera.append(button)
                button, content = self.views[key]
                button.set_tooltip_text(item["hint"])
                button.update_property([Gtk.AccessibleProperty.LABEL], [item["label"]])
                content.set_label(item["label"])
                if isinstance(button, Gtk.ToggleButton):
                    button.set_active(item["active"])
            names = {item["name"] for item in state["tools"]}
            for key in self.toggles.keys() - names:
                self.group.remove(self.toggles.pop(key)[0])
            for item in state["tools"]:
                key = item["name"]
                if key not in self.toggles:
                    toggle, content = labelled_toggle(key, item["label"], item["icon"], item["hint"])
                    self.toggles[key] = toggle, content
                    self.group.add(toggle)
                toggle, content = self.toggles[key]
                toggle.set_enabled(item["enabled"])
                content.set_label(item["label"])
            if state["active"] in names:
                self.group.set_active_name(state["active"])
            # Leave room for the orientation cube above and the scene margins below.
            for strip, controls, reserve in ((self.camera, self.views, 112), (self, self.toggles, 24)):
                natural = strip.measure(Gtk.Orientation.HORIZONTAL, -1).natural
                if natural + reserve > state["width"]:
                    for _, content in controls.values():
                        content.set_label("")
        finally:
            self.updating = False

    def position_changed(self, overlay, child, allocation):
        if child == self and self.measure_idle is None:
            self.measure_idle = GLib.idle_add(self.report_bounds)
        return False

    def report_bounds(self):
        self.measure_idle = None
        if not self.get_mapped():
            return False
        self.panel.set_margin_bottom(self.get_margin_bottom()+self.get_height()+8)
        return False
