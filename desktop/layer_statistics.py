"""GTK chart and per-layer totals for the printer preview."""
from math import log1p

from gi.repository import Gdk, Graphene, Gsk, Gtk, Pango


def caption(align=0):
    return Gtk.Label(xalign=align, css_classes=["caption"])


def value_label(value, unit):
    number = "<0,001" if 0 < value < .001 else f"{value:,.3f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")
    return number + " " + unit


class LayerPlot(Gtk.Widget, Gtk.AccessibleRange):
    def __init__(self, select, reading):
        super().__init__(focusable=True, hexpand=True, height_request=66,
                         accessible_role=Gtk.AccessibleRole.SLIDER)
        self.set_cursor_from_name("crosshair")
        self.select = select
        self.reading = reading
        self.values = []
        self.index = self.hover = 0
        self.unit = ""
        self.line = self.fill = self.jump = None
        self.stroke = Gsk.Stroke.new(1.8)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _, x, y: self.set_hover(self.index_at(x)))
        motion.connect("leave", lambda _: self.set_hover(0))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", self.press)
        self.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.add_controller(keys)

    def set_series(self, series):
        self.values, self.unit = series["values"], series["unit"]
        self.line = Gsk.Path.parse(series["path"])
        self.fill = Gsk.Path.parse(series["path"] + " L800 68 L0 68 Z")
        self.jump = series["jump"]
        self.hover = 0
        self.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.VALUE_MIN,
                              Gtk.AccessibleProperty.VALUE_MAX], [series["label"], 1., float(len(self.values))])
        self.queue_draw()

    def set_index(self, index):
        self.index = index
        self.update_reading()
        self.queue_draw()
        if 1 <= index <= len(self.values):
            self.update_property([Gtk.AccessibleProperty.VALUE_NOW, Gtk.AccessibleProperty.VALUE_TEXT],
                                 [float(index), f"Слой {index} · {value_label(self.values[index - 1], self.unit)}"])
        else:
            self.reset_property(Gtk.AccessibleProperty.VALUE_NOW)
            self.reset_property(Gtk.AccessibleProperty.VALUE_TEXT)

    def update_reading(self):
        n = self.hover or self.index
        self.reading.set_label(f"№ {n} · {value_label(self.values[n - 1], self.unit)}"
                               if 1 <= n <= len(self.values) else "")

    def index_at(self, x):
        if not self.values:
            return 0
        fraction = max(0., min(1., x / max(1, self.get_width())))
        return 1 + int(fraction * (len(self.values) - 1) + .5)

    def set_hover(self, n):
        if n != self.hover:
            self.hover = n
            self.update_reading()
            self.queue_draw()

    def press(self, _click, _count, x, _y):
        self.grab_focus()
        self.do_set_current_value(self.index_at(x))

    def do_set_current_value(self, value):
        if not self.values:
            return False
        self.select(max(1, min(len(self.values), round(value))))
        return True

    def key_pressed(self, _keys, key, _code, modifiers):
        if modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        # Resolve relative moves against the viewer's latest requested layer during fast repeats.
        target = {Gdk.KEY_Left: "previous", Gdk.KEY_Right: "next",
                  Gdk.KEY_Home: 1, Gdk.KEY_End: len(self.values)}.get(key)
        if target is None or not self.values:
            return False
        self.set_hover(0)
        self.select(target)
        return True

    def do_snapshot(self, snapshot):
        if not self.values or not self.line:
            return
        w, h = self.get_width(), self.get_height()
        fg = self.get_color()
        found, accent = self.get_style_context().lookup_color("accent_color")
        if not found:
            accent = fg
        def rect(color, x, y, width, height):
            snapshot.append_color(color, Graphene.Rect().init(x, y, width, height))
        grid = fg.copy()
        grid.alpha = .16
        for y in (1, h / 2, h - 2):
            rect(grid, 0, y, w, 1)
        wash = accent.copy()
        wash.alpha = .14
        snapshot.save()
        snapshot.scale(w / 800, h / 70)
        snapshot.append_fill(self.fill, Gsk.FillRule.WINDING, wash)
        snapshot.append_stroke(self.line, self.stroke, accent)
        snapshot.restore()
        if self.jump:
            x, y = self.jump
            rect(accent, max(0, min(w - 5, x * w / 800 - 2)), y * h / 70 - 2, 5, 5)
        count = len(self.values)
        for n, color, thickness in ((self.index, fg, 2), (self.hover, accent, 1)):
            if 1 <= n <= count:
                x = w * ((n - 1) / (count - 1) if count > 1 else .5)
                rect(color, max(0, min(w - thickness, x)), 0, thickness, h)
        if self.has_visible_focus():
            snapshot.render_focus(self.get_style_context(), 0, 0, w, h)


class LayerStatistics(Gtk.Box):
    def __init__(self, select):
        super().__init__(visible=False, spacing=14, margin_start=14, margin_end=14, margin_top=6, margin_bottom=6)
        chart = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        self.append(chart)
        head = Gtk.Box(spacing=8)
        self.peak = caption()
        self.peak.add_css_class("dim-label")
        self.peak.set_tooltip_text("Максимальное значение показателя")
        self.reading = caption(1)
        self.reading.set_hexpand(True)
        head.append(self.peak)
        head.append(self.reading)
        chart.append(head)
        self.plot = LayerPlot(select, self.reading)
        chart.append(self.plot)
        axis = Gtk.Box()
        axis.add_css_class("dim-label")
        first = caption()
        first.set_label("Слой 1")
        first.set_hexpand(True)
        self.last = caption(1)
        axis.append(first)
        axis.append(self.last)
        chart.append(axis)
        self.separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        self.append(self.separator)

        table = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=False)
        self.append(table)
        heading = Gtk.Box(spacing=8)
        self.layer = Gtk.Label(xalign=0, hexpand=True, css_classes=["heading"])
        self.remaining = caption(1)
        heading.append(self.layer)
        heading.append(self.remaining)
        table.append(heading)
        self.grid = Gtk.Grid(column_spacing=14, row_spacing=2, column_homogeneous=False)
        table.append(self.grid)
        for col, title in enumerate(("Показатель", "За слой", "К концу слоя")):
            cell = caption(1 if col else 0)
            cell.set_label(title)
            cell.set_hexpand(col > 0)
            cell.add_css_class("dim-label")
            self.grid.attach(cell, col, 0, 1, 1)
        self.rows = []
        for row, title in enumerate(("Время", "Смола", "Материал"), 1):
            cells = [caption(), caption(1), caption(1)]
            cells[0].set_label(title)
            for col, cell in enumerate(cells):
                self.grid.attach(cell, col, row, 1, 1)
            self.rows.append(cells)
        self.geometry = caption()
        self.note = caption()
        for widget in (self.geometry, self.note):
            widget.set_wrap(True)
            widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            widget.set_max_width_chars(46)
            table.append(widget)
        self.note.add_css_class("dim-label")

    def sync(self, state, compact):
        self.plot.set_size_request(-1, 50 if compact else 66)
        self.set_orientation(Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL)
        self.separator.set_orientation(Gtk.Orientation.HORIZONTAL if compact else Gtk.Orientation.VERTICAL)
        self.peak.set_label(state["peak"])
        self.last.set_label(state["last"])
        self.plot.set_index(state["index"])
        self.layer.set_label(state["layer"])
        self.remaining.set_label(state["remaining"])
        self.grid.set_visible(any(state["rows"]))
        for cells, values in zip(self.rows, state["rows"]):
            for cell in cells:
                cell.set_visible(bool(values))
            if values:
                cells[1].set_label(values[0])
                cells[2].set_label(values[1])
        self.rows[2][0].set_tooltip_text(state["materialHint"] or None)
        for widget, text in ((self.geometry, state["geometry"]), (self.note, state["note"])):
            widget.set_label(text)
            widget.set_visible(bool(text))


class BrightnessPlot(Gtk.Widget, Gtk.AccessibleRange):
    def __init__(self, adjustment, reading):
        super().__init__(focusable=True, hexpand=True, height_request=48,
                         accessible_role=Gtk.AccessibleRole.SLIDER)
        self.adjustment = adjustment
        self.reading = reading
        self.bins = None
        self.total = 0
        self.bars = None
        self.set_cursor_from_name("crosshair")
        self.set_tooltip_text("Яркость исходных пикселей от 0 до 255. Высота столбцов логарифмическая.")
        self.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.VALUE_MIN,
                              Gtk.AccessibleProperty.VALUE_MAX], ["Яркость исходного слоя", 0., 255.])
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _, x, y: self.pick(x))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", self.press)
        self.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.add_controller(keys)
        adjustment.connect("value-changed", self.update_reading)

    def set_bins(self, bins):
        if bins == self.bins:
            return
        self.bins = bins
        self.total = sum(bins) if bins else 0
        self.bars = None
        if self.total:
            builder = Gsk.PathBuilder.new()
            peak = log1p(max(bins))
            for index, count in enumerate(bins):
                if count:
                    height = log1p(count) / peak
                    builder.add_rect(Graphene.Rect().init(index, 1 - height, .86, height))
            self.bars = builder.to_path()
        self.update_reading()

    def update_reading(self, *_):
        level = int(self.adjustment.get_value())
        text = ""
        if self.bins is not None:
            count = self.bins[level]
            percent = f"{100 * count / self.total if self.total else 0:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            pixels = f"{count:,}".replace(",", " ")
            text = f"{level}/255 · {pixels} пикс. · {percent} %"
        self.reading.set_label(text)
        self.update_property([Gtk.AccessibleProperty.VALUE_NOW, Gtk.AccessibleProperty.VALUE_TEXT],
                             [float(level), text])
        self.queue_draw()

    def do_set_current_value(self, value):
        self.adjustment.set_value(round(value))
        return True

    def pick(self, x):
        self.adjustment.set_value(int(x * 256 / max(1, self.get_width())))

    def press(self, _click, _count, x, _y):
        self.grab_focus()
        self.pick(x)

    def key_pressed(self, _keys, key, _code, modifiers):
        if modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        level = self.adjustment.get_value()
        targets = {Gdk.KEY_Left: level - 1, Gdk.KEY_Right: level + 1, Gdk.KEY_Home: 0, Gdk.KEY_End: 255}
        if key not in targets:
            return False
        return self.do_set_current_value(targets[key])

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        fg = self.get_color()
        grid = fg.copy()
        grid.alpha = .18
        for y in (h / 2, h - 1):
            snapshot.append_color(grid, Graphene.Rect().init(0, y, w, 1))
        if self.bars is not None:
            snapshot.save()
            snapshot.scale(w / 256, h - 2)
            snapshot.append_fill(self.bars, Gsk.FillRule.WINDING, fg)
            snapshot.restore()
        found, accent = self.get_style_context().lookup_color("accent_color")
        x = (self.adjustment.get_value() + .5) * w / 256
        snapshot.append_color(accent if found else fg, Graphene.Rect().init(max(0, min(w - 2, x - 1)), 0, 2, h))
        if self.has_visible_focus():
            snapshot.render_focus(self.get_style_context(), 0, 0, w, h)
