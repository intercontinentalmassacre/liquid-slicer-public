"""Transfer a verified slice to a removable drive, printer share or OctoPrint."""
from platform_files import ENGINE_NAME
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from app_dialogs import combo_row, choice_list, label, present_dialog


def octoprint_upload(source, address, key, report):
    url = urlsplit(address if "://" in address else "http://" + address)
    if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
            or url.query or url.fragment):
        raise ValueError("Введите адрес OctoPrint, например http://octopi.local.")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", source.name):
        raise ValueError("Для OctoPrint используйте имя файла из латинских букв и цифр.")
    prefix = url.path.rstrip("/")
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    headers = {"X-Api-Key": key} if key else {}

    def receipt(conn):
        with conn.getresponse() as response:
            if not 200 <= response.status < 300:
                raise ValueError(f"OctoPrint вернул HTTP {response.status}: {response.reason}")
            try:
                data = json.loads(response.read(1024 * 1024))
                if isinstance(data, dict):
                    return data
            except (UnicodeError, ValueError):
                pass
            raise ValueError("OctoPrint прислал нечитаемый ответ.")

    with closing(connection(url.hostname, url.port, timeout=30)) as conn:
        conn.request("GET", prefix + "/api/version", headers=headers)
        if not str(receipt(conn).get("text", "")).startswith("OctoPrint "):
            raise ValueError("По этому адресу не найден OctoPrint.")
        conn.request("GET", prefix + "/api/plugin/chituboard", headers=headers)
        if not isinstance(receipt(conn).get("layerString"), str):
            raise ValueError("Проверьте, что на этом OctoPrint включён плагин Chituboard.")
        boundary = uuid4().hex
        initial = (f'--{boundary}\r\nContent-Disposition: form-data; name="path"\r\n\r\nresin\r\n'
                   f'--{boundary}\r\nContent-Disposition: form-data; name="print"\r\n\r\nfalse\r\n'
                   f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{source.name}"\r\n'
                   'Content-Type: application/octet-stream\r\n\r\n').encode("ascii")
        final = f"\r\n--{boundary}--\r\n".encode("ascii")
        with source.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            conn.putrequest("POST", prefix + "/api/files/local")
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.putheader("Content-Type", "multipart/form-data; boundary=" + boundary)
            conn.putheader("Content-Length", str(len(initial) + size + len(final)))
            conn.endheaders(initial)
            previous = -1
            while block := stream.read(1024 * 1024):
                conn.send(block)
                percent = stream.tell() * 100 // size
                if percent != previous:
                    report(f"Передача в OctoPrint · {percent} %")
                    previous = percent
            conn.send(final)
        result = receipt(conn)
        saved = result.get("files", {}).get("local", {})
        if saved.get("path") != "resin/" + source.name:
            raise ValueError("OctoPrint не подтвердил сохранение файла в папке resin.")
    return f"Передано в OctoPrint · resin/{source.name}"


def copy_to_folder(source, folder):
    # Publish the printer-visible name only after the complete file is in place.
    temp = folder.get_child(f".liquid-{uuid4().hex}.part")
    dest = folder.get_child(source.name)
    try:
        Gio.File.new_for_path(str(source)).copy(temp, Gio.FileCopyFlags.NONE, None, None)
        if temp.is_native() and (path := temp.get_path()):
            with open(path, "rb") as stream:
                os.fsync(stream.fileno())
        temp.move(dest, Gio.FileCopyFlags.NO_FALLBACK_FOR_MOVE, None, None)
    finally:
        try:
            temp.delete(None)
        except GLib.Error:
            pass
    return "Файл передан · " + dest.get_parse_name()


def initial_folder(previous, share):
    mounts = Gio.VolumeMonitor.get().get_mounts()
    for mount in mounts:
        root = mount.get_root()
        if previous and (root.equal(previous) or previous.has_prefix(root)):
            # The local root also contains paths of disconnected drives.
            if root.get_parent() is not None or not root.is_native():
                return previous
    for mount in mounts:
        drive = mount.get_drive()
        if (share and mount.get_root().has_uri_scheme("smb")) or (
                not share and (mount.can_eject() or (drive and drive.is_removable()))):
            return mount.get_root()
    return None


class WifiPicker(Gtk.Box):
    def __init__(self, model, preferred, changed):
        super().__init__(spacing=8, visible=False)
        self.model = model
        self.preferred = preferred
        self.changed = changed
        self.process = None
        self.devices = []
        self.row = combo_row("Принтер", [])
        group = choice_list()
        group.set_hexpand(True)
        group.append(self.row)
        self.append(group)
        self.refresh = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER)
        self.refresh.set_tooltip_text("Повторить поиск принтеров")
        self.refresh.update_property([Gtk.AccessibleProperty.LABEL], ["Повторить поиск принтеров"])
        self.append(self.refresh)
        self.refresh.connect("clicked", lambda _: self.search())
        self.row.connect("notify::selected", changed)

    def selected_device(self):
        i = self.row.get_selected()
        return self.devices[i] if i < len(self.devices) else None

    def stop(self):
        if self.process is not None:
            self.process.force_exit()
            self.process = None

    def show_result(self, devices, message):
        ready = [i for i, d in enumerate(devices) if not d["busy"]]
        selected = next((i for i in ready if devices[i]["board"] == self.preferred), None)
        if selected is None and len(ready) == 1:
            selected = ready[0]
        names = [d["name"] + " · " + d["ip"] + (" · занят" if d["busy"] else "") for d in devices]
        self.devices = list(devices)
        if selected is None:
            self.devices.insert(0, None)
            names.insert(0, message)
            selected = 0
        self.row.set_model(Gtk.StringList.new(names))
        self.row.set_selected(selected)
        self.row.set_sensitive(bool(devices))
        self.changed()

    def search(self):
        self.stop()
        last = self.selected_device()
        if last:
            self.preferred = last["board"]
        self.show_result([], "Ищем в локальной сети…")
        self.refresh.set_sensitive(False)
        engine = Path(__file__).with_name(ENGINE_NAME)
        try:
            self.process = Gio.Subprocess.new([str(engine), "discover", "--printer", self.model],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
            self.process.communicate_utf8_async(None, None, self.finished)
        except GLib.Error as exc:
            self.show_result([], str(exc))
            self.refresh.set_sensitive(True)

    def finished(self, process, result):
        try:
            _, output, error = process.communicate_utf8_finish(result)
            if self.process != process:
                return
            if process.get_successful():
                devices = json.loads(output)
                message = ("Выберите принтер" if any(not d["busy"] for d in devices)
                           else "Все найденные принтеры заняты" if devices else "Принтеры этой модели не найдены")
                self.show_result(devices, message)
            else:
                self.show_result([], error.strip().removeprefix("Error: ") or "Ошибка поиска")
        except (GLib.Error, ValueError) as exc:
            if self.process == process:
                self.show_result([], str(exc))
        finally:
            if self.process == process:
                self.process = None
                self.refresh.set_sensitive(True)


def choose_destination(window, model, spec, ip, defaults, send, cancel):
    modes = []
    if spec.get("sdcp"):
        modes.append(("sdcp", "Напрямую по Wi-Fi" if spec.get("sdcp_version") == 1 else "По сети · SDCP"))
    auto_wifi = spec.get("sdcp_version") == 1
    if spec.get("sdcp"):
        modes.append(("fleet", "В очередь группы"))
    if auto_wifi:
        modes.append(("sdcp_manual", "Ввести IP вручную"))
    if spec.get("transfer") == "octoprint":
        modes.append(("octoprint", "Через мост OctoPrint · Chituboard"))
    if spec.get("transfer") == "share":
        modes.append(("share", "Сетевая папка принтера"))
    modes.append(("media", "USB-накопитель или папка"))

    title = spec["name"] + " · " + spec["format_label"]

    def choose_folder(mode):
        chooser = Gtk.FileChooserDialog(title=title, transient_for=window,
                                        action=Gtk.FileChooserAction.SELECT_FOLDER)
        chooser.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Передать сюда", Gtk.ResponseType.ACCEPT)
        if folder := initial_folder(defaults.get(mode), mode == "share"):
            chooser.set_current_folder(folder)
        def picked(response):
            folder = chooser.get_file()
            if response == Gtk.ResponseType.ACCEPT and folder:
                send(mode, folder, "")
            else:
                cancel()
        present_dialog(chooser, picked)

    if len(modes) == 1:
        choose_folder("media")
        return
    dialog = Gtk.Dialog(title="Отправить нарезку", transient_for=window, use_header_bar=True)
    dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
    action = dialog.add_button("Отправить", Gtk.ResponseType.ACCEPT)
    action.add_css_class("suggested-action")
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16,
                   margin_bottom=16, margin_start=18, margin_end=18)
    dialog.get_content_area().append(body)
    body.append(label(title, "heading"))
    group = choice_list()
    body.append(group)
    mode_row = combo_row("Передача", [name for _, name in modes])
    mode_row.set_selected(next((i for i, (key, _) in enumerate(modes) if key == defaults.get("mode")), 0))
    group.append(mode_row)
    address = Gtk.Entry(text=defaults.get("address", ip) or "")
    pool_label = label("Группа принтеров")
    pool = Gtk.Entry(text="Основная")
    pool_label.set_mnemonic_widget(pool)
    body.append(pool_label)
    body.append(pool)
    addr_label = label("")
    body.append(addr_label)
    body.append(address)
    secret = Gtk.PasswordEntry()
    secret.set_show_peek_icon(True)
    secret_label = label("Ключ API OctoPrint")
    body.append(secret_label)
    body.append(secret)
    help_text = label("Включите Sharing Network на принтере и выберите его общую папку.", "dim-label")
    body.append(help_text)

    def update(*_):
        mode = modes[mode_row.get_selected()][0]
        searching = auto_wifi and mode == "sdcp"
        if picker is not None and picker.get_visible() != searching:
            picker.set_visible(searching)
            if searching:
                picker.search()
            else:
                picker.stop()
        direct = mode in ("sdcp", "sdcp_manual")
        network = direct or mode == "octoprint"
        pool.set_visible(mode == "fleet")
        pool_label.set_visible(mode == "fleet")
        addr_label.set_label("IP принтера" if direct else "Адрес OctoPrint")
        address.set_placeholder_text("192.168.1.77" if direct else "http://octopi.local")
        addr_label.set_mnemonic_widget(address)
        secret_label.set_mnemonic_widget(secret)
        for widget in (address, addr_label):
            widget.set_visible(network and not searching)
        for widget in (secret_label, secret):
            widget.set_visible(mode == "octoprint")
        help_text.set_visible(mode == "share")
        action.set_label("Отправить" if network else "Выбрать папку…")
        if mode == "fleet":
            action.set_label("В очередь")
            action.set_sensitive(bool(pool.get_text().strip()))
        elif searching:
            device = picker.selected_device()
            action.set_sensitive(bool(device and not device["busy"]))
        else:
            action.set_sensitive(not network or bool(address.get_text().strip()))

    picker = None
    if auto_wifi:
        picker = WifiPicker(model, defaults.get("board"), update)
        body.insert_child_after(picker, group)
        dialog.connect("unmap", lambda _: picker.stop())
    pool.connect("changed", update)
    address.connect("changed", update)
    mode_row.connect("notify::selected", update)
    update()

    def picked(response):
        if response != Gtk.ResponseType.ACCEPT:
            cancel()
            return
        mode = modes[mode_row.get_selected()][0]
        if mode == "fleet":
            send(mode, pool.get_text().strip(), "")
        elif mode in ("share", "media"):
            choose_folder(mode)
        elif auto_wifi and mode == "sdcp":
            device = picker.selected_device()
            if device and not device["busy"]:
                send("sdcp", device["ip"], "", board_id=device["board"])
            else:
                cancel()
        else:
            send("sdcp" if mode == "sdcp_manual" else mode, address.get_text().strip(), secret.get_text())

    present_dialog(dialog, picked)
