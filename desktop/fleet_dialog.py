"""GTK management of printer groups, loaded resin and queued files."""
from gi.repository import Adw, GLib, Gtk

from app_dialogs import choice_list, combo_row, label, present_dialog
from resin_editor import MACHINES


STATES = {"waiting": "В очереди", "sending": "Передача", "sent": "Передано · запуск на принтере",
          "printing": "Печать", "done": "Завершено", "check": "Проверьте файл на принтере"}
DEVICE_STATES = {"idle": "Свободен", "printing": "Печатает", "busy": "Занят"}


def manage(window, queue, model, material, ip):
    dialog = Gtk.Dialog(title="Очередь принтеров", transient_for=window, use_header_bar=True,
                        default_width=560, default_height=480)
    dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
    scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=16,
                   margin_end=16, margin_top=16, margin_bottom=16)
    scroll.set_child(body)
    dialog.get_content_area().append(scroll)
    body.append(label("Задания", "heading"))
    jobs = choice_list()
    body.append(jobs)
    heading = Gtk.Box(spacing=8)
    title = label("Принтеры", "heading")
    title.set_hexpand(True)
    heading.append(title)
    add = Gtk.Button(label="Добавить принтер…")
    heading.append(add)
    body.append(heading)
    devices = choice_list()
    body.append(devices)
    note = label("", "error")
    body.append(note)

    def form(existing=None):
        entry = Gtk.Dialog(title="Принтер группы", transient_for=dialog, use_header_bar=True,
                           default_width=420)
        entry.add_button("Отмена", Gtk.ResponseType.CANCEL)
        entry.add_button("Сохранить", Gtk.ResponseType.ACCEPT).add_css_class("suggested-action")
        fields = choice_list()
        for side in ("top", "bottom", "start", "end"):
            getattr(fields, "set_margin_" + side)(12)
        entry.get_content_area().append(fields)
        models = [key for key, spec in MACHINES.items() if spec.get("sdcp")]
        picker = combo_row("Модель", [MACHINES[key]["name"] for key in models])
        current = existing["model"] if existing else model
        picker.set_selected(models.index(current) if current in models else 0)
        fields.append(picker)
        def text_row(title, value):
            row = Adw.EntryRow(title=title, text=value or "")
            fields.append(row)
            return row
        address = text_row("IP-адрес", existing["ip"] if existing else ip)
        address.set_editable(not existing)
        group = text_row("Группа", existing["pool"] if existing else "Основная")
        resin = text_row("Смола в ванне", existing["material"] if existing else material)
        error_label = label("", "error")
        entry.get_content_area().append(error_label)
        def save(widget, response):
            if response == Gtk.ResponseType.ACCEPT:
                try:
                    queue.register(address.get_text(), models[picker.get_selected()], resin.get_text(), group.get_text())
                except (ValueError, OSError) as exc:
                    error_label.set_label(str(exc))
                    return
            widget.destroy()
            refresh()
        entry.connect("response", save)
        entry.set_modal(True)
        entry.set_destroy_with_parent(True)
        entry.present()

    def action(row, caption, fn):
        button = Gtk.Button(label=caption, valign=Gtk.Align.CENTER, css_classes=["flat"])
        def clicked(_):
            try:
                fn()
                note.set_label("")
            except (OSError, ValueError) as exc:
                note.set_label(str(exc))
            refresh()
        button.connect("clicked", clicked)
        row.add_suffix(button)

    previous = [None]
    def refresh():
        if not dialog.get_visible():
            return False
        machine_rows, file_rows = queue.list()
        signature = [tuple(r) for r in machine_rows + file_rows]
        if previous[0] == signature:
            return True
        previous[0] = signature
        devices.remove_all()
        jobs.remove_all()
        for d in machine_rows:
            row = Adw.ActionRow(title=MACHINES[d["model"]]["name"] + " · " + d["ip"], use_markup=False,
                                subtitle=f"{d['pool']} · {d['material']} · {DEVICE_STATES.get(d['status'], d['status'])}")
            action(row, "Изменить", lambda d=d: form(d))
            action(row, "Убрать", lambda d=d: queue.unregister(d["ip"]))
            devices.append(row)
        for j in file_rows:
            row = Adw.ActionRow(title=j["name"], use_markup=False,
                                subtitle=" · ".join(filter(None, [j["pool"], j["material"], j["device"] or j["pinned"],
                                                                  STATES[j["state"]], j["file"] if j["device"] else "", j["error"]])))
            if j["state"] == "check":
                action(row, "Повторить", lambda j=j: queue.change(j["id"], "retry"))
            if j["state"] in ("sent", "printing", "check"):
                action(row, "Завершить", lambda j=j: queue.change(j["id"], "finish"))
            if j["state"] in ("waiting","done"):
                action(row, "Убрать", lambda j=j: queue.change(j["id"], "remove"))
            jobs.append(row)
        if not file_rows:
            jobs.append(Adw.ActionRow(title="Заданий пока нет", subtitle="После нарезки выберите «Отправить → В очередь группы»."))
        if not machine_rows:
            devices.append(Adw.ActionRow(title="Добавьте сетевой принтер", subtitle="Для назначения задания должны совпасть группа, модель и смола."))
        return True
    add.connect("clicked", lambda _: form())
    present_dialog(dialog, lambda _: None)
    refresh()
    GLib.timeout_add_seconds(2, refresh)
