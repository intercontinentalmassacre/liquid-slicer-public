"""GTK controls for exporting a range of printer masks."""
from gi.repository import Gtk, Pango

from app_dialogs import choice_list, combo_row, label, save_file
from layer_preview import STACK_OPTIONS


MODES = {
    "zip": "Исходные PNG в ZIP",
    "maximum": "Максимальная проекция по Z",
    "heatmap": "Тепловая карта засвеченных слоёв",
    "gif": "Анимированный GIF",
    "html": "Автономный HTML-просмотрщик",
    "stl": "3D-поверхность в STL",
}

OPTION_FIELDS = {
    "max_size": ("Макс. сторона, пикс.", ("gif", "html")),
    "delay_ms": ("Интервал кадров, мс", ("gif",)),
    "threshold": ("Порог яркости", ("stl",)),
    "xy_step": ("Шаг XY, пикс.", ("stl",)),
}


class StackDialog(Gtk.Dialog):
    def __init__(self, parent, preview, preferences):
        super().__init__(title="Экспорт слоёв", transient_for=parent, modal=True, destroy_with_parent=True,
                         hide_on_close=True, use_header_bar=True)
        self.preview = preview
        self.preferences = preferences
        self.busy = False
        self.count = len(preview.layers)
        self.set_default_size(min(480, parent.get_width()), -1)
        self.get_header_bar().set_show_title_buttons(True)
        self.save = self.add_button("Сохранить…", Gtk.ResponseType.APPLY)
        self.save.add_css_class("suggested-action")
        self.connect("response", self.respond)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=16, margin_end=16,
                       margin_top=16, margin_bottom=16)
        self.get_content_area().append(body)
        self.fields = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.append(self.fields)
        self.mode = combo_row("Операция", MODES.values())
        self.mode.set_selected(list(MODES).index(preferences.get("mode", "zip")))
        operations = choice_list()
        operations.append(self.mode)
        self.fields.append(operations)

        self.start = self.spin(1, self.count, 1)
        self.end = self.spin(1, self.count, self.count)
        self.add_row("Со слоя", self.start)
        self.add_row("По слой включительно", self.end)
        self.options = {}
        for key, (caption, _) in OPTION_FIELDS.items():
            default, low, high = STACK_OPTIONS[key]
            field = self.spin(low, high, preferences.get(key, default), 10 if key == "delay_ms" else 1)
            self.options[key] = (field, self.add_row(caption, field))

        self.scale = Gtk.Box(height_request=8)
        css = Gtk.CssProvider()
        css.load_from_data(b".heat-scale { background-image: linear-gradient(to right, black, yellow); border-radius: 4px; }")
        self.scale.add_css_class("heat-scale")
        self.scale.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.fields.append(self.scale)
        self.explanation = label("", "dim-label")
        self.fields.append(self.explanation)
        self.status = label("")
        self.status.set_selectable(True)
        self.status.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        body.append(self.status)
        self.cancel = Gtk.Button(label="Отменить экспорт", halign=Gtk.Align.START, visible=False)
        self.cancel.connect("clicked", self.cancel_export)
        body.append(self.cancel)

        for spin in (self.start, self.end, *(field for field, row in self.options.values())):
            spin.connect("changed", self.refresh)
        self.mode.connect("notify::selected", self.refresh)
        self.refresh()

    def add_row(self, caption, control):
        row = Gtk.Box(spacing=12)
        text = label(caption)
        text.set_hexpand(True)
        text.set_mnemonic_widget(control)
        control.update_property([Gtk.AccessibleProperty.LABEL], [caption])
        row.append(text)
        row.append(control)
        self.fields.append(row)
        return row

    @staticmethod
    def spin(low, high, value, step=1):
        field = Gtk.SpinButton.new_with_range(low, high, step)
        field.set_value(value)
        field.set_numeric(True)
        return field

    @property
    def operation(self):
        return list(MODES)[self.mode.get_selected()]

    @staticmethod
    def number(field):
        text = field.get_text().strip()
        if len(text) <= 12 and text.isdecimal():
            value = int(text)
            low, high = field.get_range()
            if low <= value <= high:
                return value
        return None

    def refresh(self, *_):
        mode = self.operation
        self.preferences["mode"] = mode
        start, end = self.number(self.start), self.number(self.end)
        valid_range = start is not None and end is not None and start <= end
        error = ""
        if not valid_range:
            error = (f"Укажите номера слоёв от 1 до {self.count}." if start is None or end is None
                     else "Начало диапазона должно быть меньше конца или совпадать с ним.")
        for key, (field, row) in self.options.items():
            visible = mode in OPTION_FIELDS[key][1]
            row.set_visible(visible)
            value = self.number(field)
            if value is not None:
                self.preferences[key] = value
            elif visible and not error:
                low, high = STACK_OPTIONS[key][1:]
                error = f"{OPTION_FIELDS[key][0]} — введите число от {low} до {high}."
        self.scale.set_visible(mode == "heatmap")
        explanation = {"maximum": "Максимальная яркость каждого пикселя, от чёрного до белого.",
                       "heatmap": "Учитывается любая ненулевая яркость.",
                       "stl": "Сетка в мм, с реальным шагом XY и Z. Порог 0 включает фон."}.get(mode, "")
        if mode == "heatmap" and valid_range:
            explanation += f" Число засвеченных слоёв от 0 (чёрный) до {end - start + 1} (жёлтый)."
        self.explanation.set_text(explanation)
        self.explanation.set_visible(bool(explanation))
        self.save.set_sensitive(not error and not self.busy)
        if not self.busy:
            self.set_status(error)

    def set_status(self, text):
        self.status.set_text(text)
        self.status.set_visible(bool(text))

    def set_busy(self, busy, text):
        self.busy = busy
        self.fields.set_sensitive(not busy)
        self.cancel.set_visible(busy)
        self.cancel.set_sensitive(busy)
        self.refresh()
        self.set_status(text)

    def cancel_export(self, *_):
        self.preview.cancel_export()
        self.cancel.set_sensitive(False)
        self.set_status("Отмена экспорта…")

    def respond(self, _, response):
        if response != Gtk.ResponseType.APPLY:
            self.set_visible(False)
            return
        if self.busy or not self.save.get_sensitive():
            return
        mode = self.operation
        start, end = self.number(self.start), self.number(self.end)
        options = {key: self.number(field) for key, (field, row) in self.options.items() if row.get_visible()}
        ext = mode if mode in ("zip", "gif", "html", "stl") else "png"
        name = f"{self.preview.path.stem}-{mode}-{start:05d}-{end:05d}.{ext}"

        def fail(exc):
            self.preview.send(stackExport="error", text=str(exc))

        def export(destination):
            if self.preview.cancelled.is_set():
                return
            if destination:
                self.preview.export_stack(start, end, mode, destination, options)
                self.set_busy(True, "Экспорт слоёв…")
            else:
                self.preview.send(stackExport="cancelled", text="Экспорт диапазона отменён.")

        try:
            self.preview.validate_stack(start, end, mode)
            self.preview.validate_stack_options(options)
            self.set_busy(True, "Выберите файл для сохранения.")
            self.cancel.set_visible(False)
            save_file(self, "Сохранить диапазон слоёв", name, ext, export, fail)
        except (OSError, ValueError) as exc:
            fail(exc)
