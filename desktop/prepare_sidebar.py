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


def sketch_scale(profile, width, height):
    profile = profile or {}
    center = profile.get("center") or [0, 0]
    size = profile.get("size") or [0, 0]
    radius = profile.get("radius") or 0
    contours = profile.get("contours") or [profile.get("points") or []]
    handles = profile.get("handles") if isinstance(profile.get("handles"), list) else contours
    points = ([point for ring in (*contours, *handles) for point in ring] +
              ([profile["pendingPoint"]] if isinstance(profile.get("pendingPoint"), list) else []) +
              (profile.get("toolPicks") or [])) if profile.get("shape") == "polygon" else []
    extent = max(20, abs(center[0])+abs(size[0])/2, abs(center[1])+abs(size[1])/2,
                 abs(center[0])+abs(radius), abs(center[1])+abs(radius),
                 *(abs(value) for point in points for value in point))
    return max(.001, min(width, height)*.42/extent)


def draw_sketch_profile(area, cr, width, height):
    profile = area.profile or {}
    scale = getattr(area, "drag_scale", None) or sketch_scale(profile, width, height)
    cr.set_source_rgb(.14,.16,.18); cr.paint()
    cr.set_line_width(1)
    grid_step = profile.get("gridStep") or 0
    step = grid_step if isinstance(grid_step, (int, float)) and grid_step > 0 else 10
    while step*scale < 18: step *= 2
    cr.set_source_rgb(.25,.28,.30)
    x = width/2 % (step*scale)
    while x < width:
        cr.move_to(x,0); cr.line_to(x,height); x += step*scale
    y = height/2 % (step*scale)
    while y < height:
        cr.move_to(0,y); cr.line_to(width,y); y += step*scale
    cr.stroke()
    cr.set_source_rgb(.50,.55,.57)
    cr.move_to(width/2,0); cr.line_to(width/2,height)
    cr.move_to(0,height/2); cr.line_to(width,height/2); cr.stroke()
    if profile.get("shape") == "polygon":
        import cairo
        contours = profile.get("contours") or [profile.get("points") or []]
        closed = profile.get("closedContours")
        if not isinstance(closed, list):
            closed = [bool(profile.get("closed"))]
        active = profile.get("activeContour")
        active = active if type(active) is int else 0
        positions = [[(width/2+u*scale, height/2-v*scale) for u, v in ring] for ring in contours]
        for index, coords in enumerate(positions):
            if index >= len(closed) or not closed[index] or len(coords) < 3:
                continue
            cr.move_to(*coords[0])
            for point in coords[1:]: cr.line_to(*point)
            cr.close_path()
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.set_source_rgba(.30,.75,.95,.25); cr.fill()
        cr.set_fill_rule(cairo.FILL_RULE_WINDING)
        for contour, coords in enumerate(positions):
            if not coords: continue
            cr.move_to(*coords[0])
            for point in coords[1:]: cr.line_to(*point)
            if contour < len(closed) and closed[contour] and len(coords) >= 3: cr.close_path()
            cr.set_source_rgb(*((.55,.85,1.) if contour == active else (.55,.67,.72)))
            cr.set_line_width(2 if contour == active else 1.5); cr.stroke()
        handles = profile.get("handles") if isinstance(profile.get("handles"), list) else contours
        for contour, ring in enumerate(handles):
            for index, (u, v) in enumerate(ring):
                x,y = width/2+u*scale, height/2-v*scale
                selected = contour == active and index == profile.get("selected")
                cr.arc(x,y,5 if selected else 3.5,0,6.283185307)
                color = (1.,.88,.5) if selected else ((.55,.85,1.) if contour == active else (.55,.67,.72))
                cr.set_source_rgb(*color); cr.fill_preserve()
                cr.set_source_rgb(.09,.20,.30); cr.set_line_width(1); cr.stroke()
        pending = profile.get("pendingPoint")
        if isinstance(pending, (list, tuple)) and len(pending) == 2:
            x,y = width/2+pending[0]*scale, height/2-pending[1]*scale
            cr.arc(x,y,5,0,6.283185307); cr.set_source_rgb(1.,.74,.39); cr.fill_preserve()
            cr.set_source_rgb(.29,.17,.03); cr.set_line_width(1.5); cr.stroke()
        picks = profile.get("toolPicks") or []
        if len(picks) > 1:
            cr.move_to(width/2+picks[0][0]*scale, height/2-picks[0][1]*scale)
            for u, v in picks[1:]: cr.line_to(width/2+u*scale, height/2-v*scale)
            cr.set_source_rgb(1.,.74,.39); cr.set_line_width(1.5); cr.stroke()
        for u, v in picks:
            cr.arc(width/2+u*scale,height/2-v*scale,5,0,6.283185307)
            cr.set_source_rgb(1.,.74,.39); cr.fill_preserve()
            cr.set_source_rgb(.29,.17,.03); cr.set_line_width(1.5); cr.stroke()
    else:
        center = profile.get("center") or [0,0]
        x,y = width/2+center[0]*scale,height/2-center[1]*scale
        cr.set_source_rgba(.30,.75,.95,.25)
        if profile.get("shape") == "circle":
            cr.arc(x,y,abs(profile.get("radius") or 0)*scale,0,6.283185307)
        else:
            size = profile.get("size") or [0,0]
            w,h = abs(size[0])*scale,abs(size[1])*scale
            cr.rectangle(x-w/2,y-h/2,w,h)
        cr.fill_preserve(); cr.set_source_rgb(.55,.85,1); cr.set_line_width(2); cr.stroke()
        cr.arc(x,y,3,0,6.283185307); cr.fill()
    cr.set_source_rgb(.81,.84,.85)
    cr.select_font_face("sans")
    cr.set_font_size(11)
    cr.move_to(8,15)
    shown = grid_step if grid_step else step
    cr.show_text(str(profile.get("plane") or "XY") + " · " + format(shown, "g").replace(".", ",") + " мм")
    axes = {"XY": ("X", "Y"), "XZ": ("X", "Z"), "YZ": ("Y", "Z")}.get(profile.get("plane"), ("U", "V"))
    cr.move_to(width-14, max(14, min(height-5, height/2-5))); cr.show_text(axes[0])
    cr.move_to(max(4, min(width-14, width/2+5)), 14); cr.show_text(axes[1])


def sketch_profile_texture(area, width, height):
    import cairo
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    draw_sketch_profile(area, cairo.Context(surface), width, height)
    surface.flush()
    pixels = GLib.Bytes.new(bytes(surface.get_data()))
    return Gdk.MemoryTexture.new(width, height, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                 pixels, surface.get_stride())


class NativeForm:
    def _button(self, item):
        key = item["id"]
        toggle = item["type"] == "tab" or item.get("toggle")
        button = Gtk.ToggleButton() if toggle else Gtk.Button()
        if item["type"] == "tab" or key in ICONS or item.get("icon"):
            button.add_css_class("flat")
        if key == "modelingRemoveFeature":
            button.add_css_class("flat")
            button.set_halign(Gtk.Align.START)
            button.set_margin_top(6)
        button.connect("clicked", lambda *_: self.send(key, "click"))
        if key.startswith(("modelingEditSketch-", "modelingEditFeature-")):
            label = caption(wrap=True)
            button.set_child(label)
            button.set_hexpand(True)
            if key.startswith("modelingEditSketch-"):
                button.set_margin_start(10)
            return button, label
        if key.startswith("modelingToggleSketch-"):
            button.add_css_class("modeling-sketch-disclosure")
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
        if kind == "feature-node":
            box = column()
            box.add_css_class("feature-node")
            return (box,)
        if kind == "feature-line":
            return (Gtk.Box(spacing=0),)
        if kind == "tree-button":
            button = Gtk.Box() if item.get("static") else Gtk.Button()
            button.add_css_class("feature-tree-button")
            button.add_css_class("feature-" + item["role"])
            if not item.get("static"):
                button.connect("clicked", lambda *_: self.send(key, "click"))
            content = Gtk.Box(spacing=6)
            icon = Gtk.Image(pixel_size=16)
            label = caption()
            content.append(icon)
            content.append(label)
            if item.get("static"):
                button.append(content)
            else:
                button.set_child(content)
            if item["role"] != "disclosure":
                button.set_hexpand(True)
            return button, icon, label
        if kind == "search":
            field = Gtk.SearchEntry()
            field.set_hexpand(True)
            field.set_size_request(0, -1)
            field.connect("changed", lambda w: self.send(key, "input", w.get_text()))
            keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
            def clear_search(_, keyval, *_args):
                if keyval == Gdk.KEY_Escape and field.get_text():
                    field.set_text("")
                    return True
                return False
            keys.connect("key-pressed", clear_search)
            field.add_controller(keys)
            return (field,)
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
        if kind == "sketch-profile":
            # Cairo is bundled in the host venv, but its GI foreign converter is
            # not. Render offscreen and hand GTK a plain memory texture instead.
            area = Gtk.Picture(hexpand=True, focusable=True, can_shrink=True)
            area.set_size_request(-1, 190)
            area.set_content_fit(Gtk.ContentFit.FILL)
            area.profile = None
            area.drag_scale = None
            area.render_key = None
            def refresh(widget, _clock):
                width, height = widget.get_width(), widget.get_height()
                if width <= 0 or height <= 0:
                    return True
                current = (width, height, repr(widget.profile))
                if current != widget.render_key:
                    widget.render_key = current
                    widget.set_paintable(sketch_profile_texture(widget, width, height))
                return True
            area.add_tick_callback(refresh)
            drag = Gtk.GestureDrag(button=1)
            def point(widget, x, y):
                scale = area.drag_scale or sketch_scale(area.profile, area.get_width(), area.get_height())
                return (x-area.get_width()/2)/scale, (area.get_height()/2-y)/scale
            def begin(_, x, y):
                area.drag_scale = sketch_scale(area.profile, area.get_width(), area.get_height())
                area.drag_start = (x,y)
                px,py = point(area,x,y)
                self.send(key,"sketch",dict(phase="start",x=px,y=py,zoom=area.drag_scale))
            def move(_, x, y):
                px,py = point(area,area.drag_start[0]+x,area.drag_start[1]+y)
                self.send(key,"sketch",dict(phase="move",x=px,y=py))
            def end(_, x, y):
                px,py = point(area,area.drag_start[0]+x,area.drag_start[1]+y)
                self.send(key,"sketch",dict(phase="end",x=px,y=py))
                area.drag_scale = None
                area.render_key = None
            drag.connect("drag-begin",begin)
            drag.connect("drag-update",move)
            drag.connect("drag-end",end)
            def cancel(*_):
                if area.drag_scale is not None:
                    self.send(key,"sketch",dict(phase="cancel",x=0,y=0))
                    area.drag_scale = None
                    area.render_key = None
            drag.connect("cancel",cancel)
            area.add_controller(drag)
            return (area,)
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
            if key in ("modelingTip", "modelingPatternSource"):
                field.set_use_subtitle(True)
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
        if kind in ("row", "list", "axes", "section-list", "feature-node", "feature-line"):
            self._fill(widget, item["children"])
            return
        widget.set_tooltip_text(item.get("error") or item.get("hint") or None)
        if kind == "tree-button":
            icon, label = pieces
            role = item["role"]
            name = ("pan-down-symbolic" if item.get("expanded") else "pan-end-symbolic") if role == "disclosure" else item.get("icon") or ("document-edit-symbolic" if role == "sketch" else "applications-engineering-symbolic")
            if not name.endswith("-symbolic"):
                name = "liquid-" + name.lower() + "-symbolic"
            icon.set_from_icon_name(name)
            label.set_visible(role != "disclosure")
            label.set_label(title.replace("↳ ", " ").replace("\n", " · "))
            widget.set_tooltip_text(item.get("hint") or title)
            widget.update_property([Gtk.AccessibleProperty.LABEL], [item.get("hint") or title])
            if role == "disclosure":
                widget.update_state([Gtk.AccessibleState.EXPANDED], [int(item.get("expanded", False))])
            for css, enabled in (("selected", item.get("active")), ("muted", item.get("muted"))):
                (widget.add_css_class if enabled else widget.remove_css_class)(css)
        elif kind == "search":
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
            widget.set_placeholder_text(item.get("placeholder") or None)
            if widget.get_text() != item["value"]:
                widget.set_text(item["value"])
        elif kind in ("note", "heading", "warning"):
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
            elif key.startswith(("modelingEditSketch-", "modelingEditFeature-")):
                pieces[0].set_label(title)
            else:
                widget.set_label(title)
            accessible_name = item.get("hint") if key.startswith("modelingToggleSketch-") else title
            widget.update_property([Gtk.AccessibleProperty.LABEL], [accessible_name or title])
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
        elif kind == "sketch-profile":
            widget.profile = item.get("profile")
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title or "Эскиз профиля"])
            widget.render_key = None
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
