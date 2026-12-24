"""Edit selected per-layer CTB settings without rasterizing the model."""
import json
import threading
from pathlib import Path

from gi.repository import GLib, Gtk

from app_dialogs import Adw, save_file


FIELDS = {
    "exposure": ("Экспозиция, с", .01, 300),
    "rest": ("Пауза до засветки, с", 0, 120),
    "lift_speed": ("Скорость подъёма, мм/мин", .01, 2000),
    "retract_speed": ("Скорость возврата, мм/мин", .01, 2000),
}


class ParameterEditor(Adw.Window):
    def __init__(self, parent, preview, index, saved, closed):
        super().__init__(title="Параметры слоёв CTB", transient_for=parent, modal=True,
                         destroy_with_parent=True, default_width=440, default_height=500)
        self.preview, self.index = preview, index
        self.saved, self.closed = saved, closed
        self.dead, self.busy = False, False
        self.entries = {}
        bar = Adw.ToolbarView()
        head = Adw.HeaderBar()
        head.set_title_widget(Adw.WindowTitle(title="Параметры слоёв CTB", subtitle=preview.path.name))
        self.save = Gtk.Button(label="Сохранить копию…", css_classes=["suggested-action"], sensitive=False)
        self.save.connect("clicked", self.choose)
        head.pack_end(self.save)
        bar.add_top_bar(head)

        page = Adw.PreferencesPage()
        scope = Adw.PreferencesGroup(title="Диапазон слоёв")
        page.add(scope)
        self.bounds = []
        for title in ("Первый слой", "Последний слой"):
            spin = Adw.SpinRow.new_with_range(1, max(2, len(preview.layers)), 1)
            spin.get_adjustment().set_upper(len(preview.layers))
            spin.set_title(title)
            spin.set_value(index + 1)
            spin.connect("notify::value", lambda *_: self.changed())
            scope.add(spin)
            self.bounds.append(spin)
        self.group = Adw.PreferencesGroup(title="Изменить параметры", description=(
            f"Подсказки показывают значения слоя {index+1}. Заполните поля для изменения во всём диапазоне."))
        page.add(self.group)
        self.status = Gtk.Label(xalign=0, wrap=True)
        footer = Adw.PreferencesGroup()
        footer.add(self.status)
        page.add(footer)
        bar.set_content(page)
        self.set_content(bar)
        self.connect("close-request", self.close_request)
        self.run(lambda: json.loads(preview.command("ctb-parameters", str(index))), self.loaded)

    def loaded(self, values):
        for key, (title, _, _) in FIELDS.items():
            if values.get(key) is None:
                continue
            row = Adw.ActionRow(title=title)
            entry = Gtk.Entry(placeholder_text=f"{values[key]:.4g}", width_chars=7, max_width_chars=8,
                              input_purpose=Gtk.InputPurpose.NUMBER, valign=Gtk.Align.CENTER)
            entry.update_property([Gtk.AccessibleProperty.LABEL], [title])
            entry.connect("changed", lambda *_: self.changed())
            row.add_suffix(entry)
            row.set_activatable_widget(entry)
            self.group.add(row)
            self.entries[key] = entry
        self.changed()

    def values(self):
        changes = {}
        for key, entry in self.entries.items():
            raw = entry.get_text().strip().replace(",", ".")
            if not raw:
                continue
            title, low, high = FIELDS[key]
            try:
                value = float(raw)
            except ValueError:
                value = float("nan")
            if not low <= value <= high:
                raise ValueError(f"{title} — от {low:g} до {high:g}.")
            changes[key] = value
        first, last = (int(spin.get_value()) - 1 for spin in self.bounds)
        if first > last:
            raise ValueError("Начало диапазона должно быть не выше его конца.")
        return first, last, changes

    def changed(self):
        if len(self.bounds) < 2 or self.busy:
            return
        try:
            _, _, changes = self.values()
        except ValueError as exc:
            self.status.set_label(str(exc))
            self.save.set_sensitive(False)
        else:
            self.status.set_label("")
            self.save.set_sensitive(bool(changes))

    def run(self, job, finish):
        self.busy = True
        self.save.set_sensitive(False)
        self.group.set_sensitive(False)
        for field in self.bounds:
            field.set_sensitive(False)

        def done(result, error):
            if not self.dead:
                self.busy = False
                self.group.set_sensitive(True)
                for field in self.bounds:
                    field.set_sensitive(True)
                if error:
                    self.changed()
                    self.status.set_label(error)
                else:
                    finish(result)
            return False

        def worker():
            try:
                result = job()
            except (OSError, ValueError) as exc:
                GLib.idle_add(done, None, str(exc))
            else:
                GLib.idle_add(done, result, None)
        threading.Thread(target=worker, daemon=True).start()

    def choose(self, *_):
        first, last, changes = self.values()
        src = self.preview.path
        ext = ".gktwo.ctb" if src.name.lower().endswith(".gktwo.ctb") else ".ctb"

        def write(destination):
            if not destination:
                return
            target = Path(destination)
            if not target.suffix:
                target = target.with_suffix(ext)

            def worker():
                self.preview.command("edit-ctb-parameters", str(first), str(last), json.dumps(changes), str(target))
                return target
            self.status.set_label("Сохранение копии…")
            self.run(worker, lambda result: self.saved(result, first))

        save_file(self, "Сохранить печатаемую копию", src.name[:-len(ext)] + "-parameters" + ext,
                  "ctb", write, lambda exc: self.status.set_label(str(exc)))

    def close_request(self, *_):
        if not self.busy:
            self.closed()
        return True

    def dispose_editor(self):
        self.dead = True
        self.destroy()
