"""Native controls for the preparation workspace."""
import json

from gi.repository import Gdk, GLib, Gtk, Pango

from app_dialogs import Adw, choice_list, combo_row
from resin_picker import resin_swatch


ICONS = {
    "editPrinter": "liquid-edit-symbolic", "openPrint": "liquid-edit-symbolic",
    "openMaterial": "liquid-edit-symbolic", "exportSelected": "liquid-export-symbolic",
    "duplicate": "liquid-copy-symbolic", "remove": "liquid-remove-symbolic", "undo": "liquid-undopoint-symbolic",
    "convertUnits": "liquid-check-symbolic",
    "closePrinter": "go-previous-symbolic", "closePrint": "go-previous-symbolic",
    "closeMaterial": "go-previous-symbolic",
}


def caption(style=None, wrap=False):
    widget = Gtk.Label(xalign=0, wrap=wrap, hexpand=True)
    if wrap:
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    else:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
    if style:
        widget.add_css_class(style)
    return widget


def column(spacing=0):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


class NativeForm:
    def _button(self, item):
        key = item["id"]
        toggle = item["type"] == "tab" or item.get("toggle")
        button = Gtk.ToggleButton() if toggle else Gtk.Button()
        if item["type"] == "tab" or key in ICONS or item.get("icon"):
            button.add_css_class("flat")
        button.connect("clicked", lambda *_: self.send(key, "click"))
        return (button,)

    def _field(self, item):
        key, kind = item["id"], item["type"]
        # Machine and unit names need a full line. Short choices sit next to their label.
        stack = key in ("machine", "unitDirection") or (kind == "text" and key != "partName")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if stack else Gtk.Orientation.HORIZONTAL, spacing=5)
        labels = column()
        title, note = caption(wrap=True), caption("dim-label", wrap=True)
        note.add_css_class("caption")
        labels.append(title)
        labels.append(note)
        box.append(labels)
        if kind == "color":
            field = Gtk.ColorDialogButton.new(Gtk.ColorDialog(title="Цвет смолы", with_alpha=False))
            def color(widget, *_):
                c = widget.get_rgba()
                self.send(key, "choose", "#%02x%02x%02x" % tuple(round(v*255) for v in (c.red, c.green, c.blue)))
            field.connect("notify::rgba", color)
        elif kind == "range":
            field = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, float(item["min"]), float(item["max"]), float(item["step"]) if item["step"] not in ("", "any") else .01)
            field.set_hexpand(True)
            field.connect("value-changed", lambda w: self.send(key, "input", str(w.get_value())))
        else:
            field = Gtk.Entry()
            field.set_width_chars(7)
            field.set_max_width_chars(12 if kind == "number" else 28)
            field.set_hexpand(stack or kind == "text")
            if kind == "number":
                field.set_input_purpose(Gtk.InputPurpose.NUMBER)
                field.set_alignment(1)
            if item.get("length", -1) > 0:
                field.set_max_length(item["length"])
            field.edited = False
            def changed(widget):
                if not self.updating:
                    widget.edited = True
                    self.send(key, "input", widget.get_text())
            def commit(*_):
                if field.edited:
                    field.edited = False
                    self.send(key, "commit")
            field.connect("changed", changed)
            focus = Gtk.EventControllerFocus()
            focus.connect("leave", commit)
            field.add_controller(focus)
            def activate(*_):
                commit()
                self.send(key, "enter")
            field.connect("activate", activate)
        field.set_valign(Gtk.Align.CENTER)
        box.append(field)
        return box, title, note, field

    def _make(self, item):
        key, kind = item["id"], item["type"]
        if kind == "row":
            return (Gtk.Box(spacing=3),)
        if kind == "axes":
            return (Gtk.Box(spacing=6, homogeneous=True),)
        if kind == "axis":
            box = column(3)
            label = caption("heading")
            field = Gtk.SpinButton.new_with_range(float(item.get("min") or -1e12), float(item.get("max") or 1e12), 1)
            field.set_digits(6)
            field.set_width_chars(3)
            field.set_max_width_chars(7)
            field.set_hexpand(True)
            field.connect("changed", lambda w: self.send(key, "input", w.get_text()))
            keys = Gtk.EventControllerKey()
            def submit(_, keyval, *_args):
                if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                    self.send(key, "enter")
                    return True
                return False
            keys.connect("key-pressed", submit)
            field.add_controller(keys)
            box.append(label)
            box.append(field)
            return box, label, field
        if kind in ("note", "heading", "warning"):
            return (caption({"note":"dim-label", "heading":"heading", "warning":"warning"}[kind], wrap=True),)
        if kind == "list":
            choices = choice_list()
            choices.add_css_class("primary-list")
            choices.connect("row-activated", self._activate_row)
            return (choices,)
        if kind in ("part", "preset"):
            return self._choice(item)
        if kind == "property":
            choices = choice_list()
            field = Adw.EntryRow(title=item["label"], show_apply_button=False, use_markup=False)
            field.set_input_purpose(Gtk.InputPurpose.DIGITS if key == "instanceCount" else Gtk.InputPurpose.FREE_FORM)
            if key == "partName":
                field.set_max_length(200)
            field.original = None
            field.owner = None
            def commit(*_):
                if self.updating or field.original == field.get_text():
                    return
                field.original = field.get_text()
                self.send(key, "property", dict(owner=field.owner, text=field.original))
            focus = Gtk.EventControllerFocus()
            focus.connect("leave", commit)
            field.add_controller(focus)
            field.connect("entry-activated", commit)
            choices.append(field)
            return choices, field
        if kind == "multiline":
            box, label = column(4), caption(wrap=True)
            view = Gtk.TextView(wrap_mode=Gtk.WrapMode.NONE)
            field = view.get_buffer()
            field.connect("changed", lambda w: self.send(key, "input", w.get_text(*w.get_bounds(), True)))
            scroll = Gtk.ScrolledWindow(min_content_height=105)
            scroll.set_child(view)
            box.append(label)
            box.append(scroll)
            return box, label, view
        if kind == "gain-preview":
            area = Gtk.DrawingArea(content_height=90, hexpand=True)
            area.grid = []
            def draw(widget, cr, width, height):
                grid = widget.grid
                if not grid:
                    return
                dy, dx = height/len(grid), width/len(grid[0])
                for y, row in enumerate(grid):
                    for x, gain in enumerate(row):
                        value = gain / 100
                        cr.set_source_rgb(value, value, value)
                        left, top = round(x*dx), round(y*dy)
                        cr.rectangle(left, top, round((x+1)*dx)-left, round((y+1)*dy)-top)
                        cr.fill()
            area.set_draw_func(draw)
            return (area,)
        if kind == "checkbox":
            choices = choice_list()
            field = Adw.SwitchRow(title=item["label"], use_markup=False)
            field.connect("notify::active", lambda w, *_: self.send(key, "choose", w.get_active()))
            choices.append(field)
            return choices, field
        if kind == "select":
            choices = choice_list()
            field = combo_row(item["label"])
            field.set_enable_search(key == "machine")
            field.options = []
            def choose(widget, *_):
                index = widget.get_selected()
                if index < len(widget.options):
                    self.send(key, "choose", widget.options[index][0])
            field.connect("notify::selected", choose)
            choices.append(field)
            return choices, field
        if kind in ("section", "section-row"):
            section = Adw.ExpanderRow(title=item["label"], use_markup=False)
            content = column(7)
            for side in ("start", "end", "top", "bottom"):
                getattr(content, "set_margin_" + side)(8)
            section.add_row(content)
            section.connect("notify::expanded", lambda w, *_: self.send(key, "section", w.get_expanded()))
            if kind == "section-row":
                return section, section, content
            choices = choice_list()
            choices.append(section)
            return choices, section, content
        if kind in ("button", "tab"):
            return self._button(item)
        return self._field(item)

    def _update(self, item, widgets):
        widget, *pieces = widgets
        kind, key, title = item["type"], item["id"], item.get("label", "")
        widget.set_sensitive(not item.get("disabled"))
        if kind in ("row", "list", "axes", "section-list"):
            self._fill(widget, item["children"])
            return
        widget.set_tooltip_text(item.get("error") or item.get("hint") or None)
        if kind in ("note", "heading", "warning"):
            widget.set_label(title)
        elif kind in ("preset", "part"):
            label, note, icon, end = pieces
            label.set_label(title)
            note.set_label(item.get("note") or "")
            note.set_visible(bool(note.get_label()))
            widget.set_hexpand(True)
            if kind == "part":
                if item["active"]:
                    widget.add_css_class("chosen")
                else:
                    widget.remove_css_class("chosen")
                widget.update_state([Gtk.AccessibleState.SELECTED], [int(item["active"])])
                end.set_opacity(1 if item["active"] else 0)
            else:
                edit = item["edit"]
                pencil = widget.get_child().get_last_child()
                pencil.set_sensitive(not edit["disabled"])
                pencil.set_tooltip_text(edit["hint"])
                pencil.update_property([Gtk.AccessibleProperty.LABEL], [edit["label"]])
                pencil.update_state([Gtk.AccessibleState.EXPANDED], [int(edit.get("expanded", False))])
                if edit.get("expanded"):
                    pencil.add_css_class("active-profile")
                else:
                    pencil.remove_css_class("active-profile")
                color = item.get("color")
                icon.set_visible(bool(color))
                appearance = (color, bool(item.get("clear")))
                if color and getattr(icon, "appearance", None) != appearance:
                    if icon.get_first_child():
                        icon.remove(icon.get_first_child())
                    icon.append(resin_swatch(*appearance))
                    icon.appearance = appearance
            widget.update_property([Gtk.AccessibleProperty.LABEL], [" ".join(filter(None,(note.get_label(),title)))])
        elif kind in ("section", "section-row"):
            pieces[0].set_title(title)
            pieces[0].set_expanded(item["active"])
            self._fill(pieces[1], item["children"])
        elif kind in ("tab", "button"):
            icon = item.get("icon") or ICONS.get(key)
            if icon:
                widget.set_icon_name(icon)
                widget.set_tooltip_text(item.get("hint") or title)
            elif item.get("color"):
                widget.set_child(resin_swatch(item["color"], bool(item.get("clear"))))
            else:
                widget.set_label(title)
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
            if isinstance(widget, Gtk.ToggleButton):
                widget.set_active(item.get("active", False))
        elif kind == "axis":
            label, field = pieces
            label.set_label(item["axis"])
            field.update_property([Gtk.AccessibleProperty.LABEL], [title])
            value = item["value"]
            field.set_range(float(item.get("min") or -1e12), float(item.get("max") or 1e12))
            if field.get_text().replace(",", ".") != value:
                if value:
                    field.set_value(float(value))
                field.set_text(value)
        elif kind == "property":
            field = pieces[0]
            if field.owner != item["owner"] or field.original != item["value"]:
                field.owner = item["owner"]
                field.original = item["value"]
                field.set_text(item["value"])
        elif kind == "multiline":
            label, view = pieces
            label.set_label(title)
            view.update_property([Gtk.AccessibleProperty.LABEL], [title])
            field = view.get_buffer()
            if field.get_text(*field.get_bounds(), True) != item["value"]:
                field.set_text(item["value"])
        elif kind == "gain-preview":
            widget.grid = item["grid"]
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
            widget.queue_draw()
        elif kind == "checkbox":
            field = pieces[0]
            field.set_title(title)
            field.set_subtitle(item.get("note") or "")
            field.set_active(item["active"])
        elif kind == "select":
            field = pieces[0]
            field.set_title(title)
            options = item["options"]
            if field.options != options:
                field.options = options
                field.set_model(Gtk.StringList.new([option[1] for option in options]))
            field.set_selected(next((i for i, option in enumerate(options) if option[0] == item["value"]), Gtk.INVALID_LIST_POSITION))
        else:
            label, note, field = pieces
            label.set_label(title)
            note.set_label(item.get("note") or "")
            note.set_visible(bool(note.get_label()))
            field.update_property([Gtk.AccessibleProperty.LABEL], [title])
            value = item["value"]
            if kind == "color":
                rgba = Gdk.RGBA()
                if rgba.parse(value) and not field.get_rgba().equal(rgba):
                    field.set_rgba(rgba)
            elif kind == "range":
                field.set_range(float(item["min"]), float(item["max"]))
                field.set_value(float(value))
            else:
                field.set_placeholder_text(item.get("placeholder") or None)
                current = field.get_text()
                local_number = kind == "number" and field.edited and (
                    current.replace(",", ".") == value or (not value and item.get("error")))
                display = value.replace(".", ",") if kind == "number" else value
                if current != display and not local_number:
                    field.edited = False
                    field.set_text(display)
                if item.get("error"):
                    field.add_css_class("error")
                else:
                    field.remove_css_class("error")

    def _fill(self, box, items):
        last = None
        for position, item in enumerate(items):
            key = item["id"]
            if key not in self.controls:
                self.controls[key] = self._make(item)
            widgets = self.controls[key]
            widget = widgets[0]
            self.live.add(key)
            parent = widget.get_parent()
            if parent is not None and parent != box:
                parent.remove(widget)
            if isinstance(box, Gtk.ListBox):
                if widget.get_parent() is None:
                    box.insert(widget, position)
                elif widget.get_index() != position:
                    box.remove(widget)
                    box.insert(widget, position)
            elif widget.get_parent() is None:
                box.insert_child_after(widget, last)
            elif widget.get_prev_sibling() != last:
                box.reorder_child_after(widget, last)
            self._update(item, widgets)
            last = widget


class PrepareSidebar(Gtk.Box, NativeForm):
    def __init__(self, view):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.view = view
        self.revision = 0
        self.updating = False
        self.controls = {}
        self.pencils = {}
        self.page = None
        self.scroll_positions = {}
        self.add_css_class("background")
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Настройки подготовки"])
        self.presets = choice_list()
        self.presets.connect("row-activated", self._activate_row)
        self.profile_header = Gtk.Box(spacing=8)
        self.tabs = Gtk.Box(homogeneous=True, spacing=3, accessible_role=Gtk.AccessibleRole.TAB_LIST)
        self.tabs.add_css_class("prepare-tabs")
        self.tabs.update_property([Gtk.AccessibleProperty.LABEL], ["Подготовка модели"])
        self.add_css_class("prepare-sidebar")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            .prepare-sidebar .prepare-tabs > button { padding: 5px 3px; min-width: 0; }
            .prepare-sidebar .prepare-tabs > button:checked,
            .prepare-sidebar button.active-profile { background: alpha(@theme_selected_bg_color, .16); }
            .prepare-sidebar .prepare-tabs > button:checked { font-weight: bold; }
            .prepare-sidebar button.arrange-models { padding-left: 10px; padding-right: 10px; }
            .prepare-sidebar row.chosen { background-color: alpha(@theme_selected_bg_color, .16); }
            .prepare-sidebar .primary-list { border-radius: 8px; }
        """)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.body = column(7)
        self.footer = Gtk.Box(spacing=6)
        for box in (self.presets, self.tabs, self.body, self.footer, self.profile_header):
            box.set_margin_start(10)
            box.set_margin_end(10)
            box.set_margin_top(4)
            box.set_margin_bottom(4)
        self.presets.set_margin_top(8)
        self.body.set_margin_top(10)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroll.set_child(self.body)
        for widget in (self.presets, self.profile_header, self.tabs, Gtk.Separator(), self.scroll, self.footer):
            self.append(widget)

    def _make(self, item):
        if item["type"] == "page-heading":
            heading = caption("title-3", wrap=True)
            heading.set_accessible_role(Gtk.AccessibleRole.HEADING)
            heading.update_property([Gtk.AccessibleProperty.LEVEL], [2])
            return (heading,)
        if item["type"] == "section-list":
            return (choice_list(),)
        if item["type"] == "row":
            return (Adw.WrapBox(child_spacing=3, line_spacing=3),)
        if item["id"] in ("contactBatchHint", "contactSelectionModifiers"):
            return (caption(wrap=True),)
        if item["id"] == "contactSelectionCount":
            return (caption("heading", wrap=True),)
        widgets = super()._make(item)
        if item["type"] == "select":
            widgets[1].set_use_subtitle(True)
        elif item.get("navigation"):
            widgets[0].set_accessible_role(Gtk.AccessibleRole.TAB)
            widgets[0].key = item["id"]
        elif item["id"] in ("savePrint", "saveResin"):
            widgets[0].add_css_class("suggested-action")
            widgets[0].set_hexpand(True)
            widgets[0].set_halign(Gtk.Align.END)
        elif item["id"] == "arrange":
            widgets[0].add_css_class("arrange-models")
        return widgets

    def _update(self, item, widgets):
        widget = widgets[0]
        if item["type"] == "page-heading":
            widget.set_label(item["label"])
            return
        super()._update(item, widgets)
        if item.get("navigation"):
            widget.set_focusable(item["active"])
            widget.update_state([Gtk.AccessibleState.SELECTED], [int(item["active"])])
        if item["type"] in ("button", "tab"):
            label = widget.get_child()
            if isinstance(label, Gtk.Label):
                if widget.get_parent() == self.footer and item["id"] in ("importPrint", "importResin"):
                    label.set_ellipsize(Pango.EllipsizeMode.END)
                elif item["id"] not in ("savePrint", "saveResin"):
                    label.set_wrap(True)
                    label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)

    def send(self, key, action, value=None, extend=False):
        if self.updating:
            return
        self.revision += 1
        msg = dict(id=key, action=action, value=value, extend=extend, revision=self.revision)
        self.view.evaluate_javascript("window.prepareSidebarAction(" + json.dumps(msg) + ")",
                                      -1, None, None, None, None, None)

    def _key(self, controller, keyval, code, state):
        focused = self.get_root().get_focus()
        if not focused or not self.page:
            return False
        name = Gdk.keyval_name(keyval) or ""
        if name == "Escape" and self.page.split("/")[0]:
            self.send("pickPrinter", "close")
            return True
        if focused.get_parent() == self.tabs and name in ("Left", "Right", "Home", "End"):
            tabs = list(self.tabs)
            if name in ("Left", "Right"):
                step = 1 if name == "Right" else -1
                if self.tabs.get_direction() == Gtk.TextDirection.RTL:
                    step *= -1
                target = tabs[(tabs.index(focused) + step) % len(tabs)]
            else:
                target = tabs[0 if name == "Home" else -1]
            self.send(target.key, "navigate")
            return True
        if isinstance(focused, Gtk.Editable) or focused.get_ancestor(Gtk.Entry) or focused.get_ancestor(Adw.ComboRow):
            return False
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if ctrl and name.lower() in ("a","c","x","v","d","g","z","y") or not ctrl and name in ("BackSpace","Delete"):
            self.send("pickPrinter", "shortcut", dict(ctrlKey=ctrl, shiftKey=shift,
                      code="Key"+name.upper(), key="Backspace" if name=="BackSpace" else name))
            return True
        return False

    def _activate_row(self, _, row):
        self.send(row.key, row.action, extend=getattr(row, "extend", False))
        row.extend = False

    def _choice(self, item):
        key, kind = item["id"], item["type"]
        row = Gtk.ListBoxRow()
        row.key, row.action = key, "click" if kind == "preset" else "part"
        inset = 3 if kind == "preset" else 4
        line = Gtk.Box(spacing=7, margin_start=8, margin_end=6, margin_top=inset, margin_bottom=inset)
        icon = Gtk.Box(valign=Gtk.Align.CENTER)
        line.append(icon)
        labels = column()
        title, note = caption("heading"), caption("dim-label")
        note.add_css_class("caption")
        for child in ((note, title) if kind == "preset" else (title, note)):
            labels.append(child)
        line.append(labels)
        end = Gtk.Image.new_from_icon_name("liquid-forward-symbolic" if kind == "preset" else "liquid-check-symbolic")
        line.append(end)
        row.set_child(line)
        if kind == "part":
            icon.append(Gtk.Image.new_from_icon_name("liquid-cube-symbolic"))
            gesture = Gtk.GestureClick(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
            def pressed(controller, count, *_):
                mask = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.META_MASK
                row.extend = bool(controller.get_current_event_state() & mask)
                if count == 2:
                    self.send(key, "rename")
            gesture.connect("pressed", pressed)
            row.add_controller(gesture)
        else:
            edit = item["edit"]
            pencil = Gtk.Button(icon_name=ICONS[edit["id"]], valign=Gtk.Align.CENTER)
            pencil.add_css_class("flat")
            pencil.connect("clicked", lambda *_: self.send(edit["id"], "click"))
            line.append(pencil)
            self.pencils[edit["id"]] = pencil
        return row, title, note, icon, end

    def sync(self, message):
        if message["revision"] < self.revision:
            return
        state = message["state"]
        self.set_visible(state["visible"])
        if not state["visible"]:
            return
        self.updating = True
        try:
            self.set_sensitive(state["enabled"])
            page = state["page"]
            changed_page = self.page != page
            adjustment = self.scroll.get_vadjustment()
            if changed_page and self.page is not None:
                self.scroll_positions[self.page] = adjustment.get_value()
            root = self.get_root()
            focused = root.get_focus() if root else None
            self.live = set()
            for box, items in ((self.presets, state["presets"]), (self.profile_header, state.get("header", [])),
                               (self.tabs, state["tabs"]), (self.body, state["body"]),
                               (self.footer, state["footer"])):
                self._fill(box, items)
                box.set_visible(bool(items))
            for key in self.controls.keys() - self.live:
                widget = self.controls.pop(key)[0]
                parent = widget.get_parent()
                if parent:
                    parent.remove(widget)
            self.page = page
            focus = message.get("focus")
            field_focus = focus in self.controls and self.controls[focus][0].is_ancestor(self.body)
            if changed_page and self.get_mapped() and not field_focus:
                position = self.scroll_positions.get(page, 0)
                def restore():
                    if self.page == page:
                        adjustment.set_value(position)
                    return GLib.SOURCE_REMOVE
                GLib.idle_add(restore, priority=GLib.PRIORITY_LOW)
            if not focus and changed_page and focused and focused.get_parent() == self.tabs:
                focus = next((tab["id"] for tab in state["tabs"] if tab["active"]), None)
            if focus == "view":
                self.view.grab_focus()
            elif focus in self.pencils:
                self.pencils[focus].grab_focus()
            elif focus in self.controls:
                widget = self.controls[focus][-1]
                if not widget.grab_focus():
                    self.controls[focus][0].grab_focus()
                if isinstance(widget, Gtk.Entry):
                    widget.select_region(0, -1)
        finally:
            self.updating = False
