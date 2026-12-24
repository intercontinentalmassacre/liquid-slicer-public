"""The floating Adwaita tool group for the preparation canvas."""
import json

from pathlib import Path

from gi.repository import Gdk, GLib, Gtk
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


class SceneToolbar(Gtk.Box):
    def __init__(self, view):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.END, visible=False)
        self.view = view
        Gtk.IconTheme.get_for_display(view.get_display()).add_search_path(str(Path(__file__).with_name("scene-icons")))
        self.panel = TransformPanel(view)
        self.camera = Gtk.Box(visible=False, halign=Gtk.Align.START, valign=Gtk.Align.START,
                              margin_start=10, margin_top=12)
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

    def selected(self, group, *_):
        key = group.get_active_name()
        if not self.updating and key:
            self.view.grab_focus()
            self.view.evaluate_javascript("window.selectSceneTool("+json.dumps(key)+")",
                                          -1, None, None, None, None, None)

    def sync(self, state):
        self.panel.sync(state)
        self.camera.set_visible(state["cameraVisible"])
        self.set_visible(bool(state["visible"]))
        self.updating = True
        try:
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
