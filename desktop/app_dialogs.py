"""Application preferences and information dialogs for the GTK desktop."""
from platform_files import ENGINE_NAME, lock_exclusive
import json
import subprocess

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk

import resin_editor as resin
from build_plate import STEP_DETAILS


DEFAULTS = {"theme": "system", "grid": True, "ruler": True, "step_detail": "default",
            "sketchGridEnabled": False, "sketchGridSize": 1.0}
THEMES = {"system": "Системная", "light": "Светлая", "dark": "Тёмная"}


def read_preferences():
    path = resin.STATE / "preferences.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return DEFAULTS.copy()
    choices = {"theme": THEMES, "step_detail": STEP_DETAILS, "sketchGridSize": (.1, .5, 1., 2., 5., 10.)}
    prefs = DEFAULTS.copy()
    if isinstance(data, dict):
        for key, default in DEFAULTS.items():
            value = data.get(key)
            if type(value) is type(default) and (key not in choices or value in choices[key]):
                prefs[key] = value
    return prefs


def save_preferences(changes):
    resin.STATE.mkdir(parents=True, exist_ok=True)
    with (resin.STATE / ".preferences.lock").open("a") as lock:
        lock_exclusive(lock)
        prefs = {**read_preferences(), **changes}
        resin.atomic_json(resin.STATE / "preferences.json", prefs)
    return prefs


def label(text, style=None):
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(True)
    if style:
        widget.add_css_class(style)
    return widget


def choice_list():
    choices = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=True)
    choices.add_css_class("boxed-list")
    choices.set_show_separators(True)
    return choices


def combo_row(title, options=()):
    return Adw.ComboRow(title=title, use_markup=False, model=Gtk.StringList.new(list(options)))


def present_dialog(dialog, respond):
    def finish(widget, response):
        widget.disconnect(handler)
        try:
            respond(response)
        finally:
            widget.destroy()

    handler = dialog.connect("response", finish)
    dialog.set_modal(True)
    dialog.set_destroy_with_parent(True)
    dialog.present()


def connect_picker_search(dialog, search, choices, rows):
    def first_match():
        return next((row for row in rows if row.get_child_visible()), None)

    def activate_match(_):
        row = first_match()
        if row:
            choices.emit("row-activated", row)

    def navigate(_controller, keyval, keycode, state):
        if keyval == Gdk.KEY_Down:
            row = first_match()
            if row:
                row.grab_focus()
                return True
        return False

    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", navigate)
    search.add_controller(keys)
    search.connect("activate", activate_match)
    search.connect("stop-search", lambda _: dialog.response(Gtk.ResponseType.CANCEL))


def local_path(file):
    path = file.get_path() if file else None
    if not path:
        raise ValueError("Выберите локальный файл.")
    return path


def save_file(parent, title, name, extension, save, error):
    dialog = Gtk.FileChooserDialog(title=title, transient_for=parent, action=Gtk.FileChooserAction.SAVE)
    dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Сохранить", Gtk.ResponseType.ACCEPT)
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)
    dialog.set_current_name(name)
    filt = Gtk.FileFilter()
    filt.set_name(f"{extension.upper()} (*.{extension})")
    filt.add_pattern("*." + extension)
    dialog.add_filter(filt)

    def respond(response):
        try:
            save(local_path(dialog.get_file()) if response == Gtk.ResponseType.ACCEPT else None)
        except Exception as exc:
            error(exc)

    present_dialog(dialog, respond)


def choose_folder(parent, title, choose, error):
    dialog = Gtk.FileChooserDialog(title=title, transient_for=parent, action=Gtk.FileChooserAction.SELECT_FOLDER)
    dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Выбрать", Gtk.ResponseType.ACCEPT)
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)

    def respond(response):
        try:
            choose(local_path(dialog.get_file()) if response == Gtk.ResponseType.ACCEPT else None)
        except Exception as exc:
            error(exc)

    present_dialog(dialog, respond)


def mesh_export_dialog(parent, choose, *, supports_default=False):
    dialog = Gtk.Dialog(title="Экспорт выбранных моделей", transient_for=parent, use_header_bar=True)
    dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
    dialog.add_button("Далее", Gtk.ResponseType.ACCEPT).add_css_class("suggested-action")
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=18, margin_end=18,
                   margin_top=18, margin_bottom=18)
    body.set_size_request(390, -1)
    form = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    form.add_css_class("boxed-list")
    file_format = combo_row("Формат", ("STL", "OBJ", "3MF"))
    contents = combo_row("Содержимое", ("Только модели", "Все модели с опорами в одном файле", "Каждая модель со своими опорами", "Модели и опоры в двух файлах"))
    if supports_default:
        contents.set_selected(1)
    form.append(file_format)
    form.append(contents)
    body.append(form)
    dialog.get_content_area().append(body)

    def respond(response):
        if response == Gtk.ResponseType.ACCEPT:
            choose(("stl", "obj", "3mf")[file_format.get_selected()],
                   ("models", "combined", "each", "separate")[contents.get_selected()])
        else:
            choose(None, None)

    present_dialog(dialog, respond)


def preferences_dialog(parent, prefs, apply):
    dialog = Gtk.Dialog(title="Параметры программы", transient_for=parent, modal=True,
                        destroy_with_parent=True, use_header_bar=True)
    dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
    dialog.add_button("Применить", Gtk.ResponseType.APPLY).add_css_class("suggested-action")
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=18, margin_end=18, margin_top=18, margin_bottom=18)
    dialog.get_content_area().append(body)

    def section(title):
        heading = label(title, "heading")
        heading.set_margin_top(6)
        body.append(heading)
        group = choice_list()
        body.append(group)
        return group

    def row(group, title, control):
        item = Adw.SwitchRow(title=title, active=control)
        group.append(item)
        return item

    def combo(group, title, options, selected):
        item = combo_row(title, options.values())
        item.set_selected(list(options).index(selected))
        group.append(item)
        return item

    theme = combo(section("Оформление"), "Тема интерфейса", THEMES, prefs["theme"])
    scene = section("Рабочий стол")
    grid = row(scene, "Сетка печатного стола", prefs["grid"])
    ruler = row(scene, "Масштабная линейка", prefs["ruler"])
    detail = combo(section("Импорт моделей"), "Детализация поверхностей CAD",
                   {k: v[0].split(" — ")[0] for k, v in STEP_DETAILS.items()}, prefs["step_detail"])

    def respond(response):
        if response == Gtk.ResponseType.APPLY:
            values = {"theme": list(THEMES)[theme.get_selected()], "grid": grid.get_active(),
                      "ruler": ruler.get_active(), "step_detail": list(STEP_DETAILS)[detail.get_selected()]}
            apply({key: value for key, value in values.items() if value != prefs[key]})

    present_dialog(dialog, respond)


def about_dialog(parent, app):
    dialog = Gtk.Dialog(title="О программе", transient_for=parent, modal=True,
                        destroy_with_parent=True, use_header_bar=True)
    dialog.set_default_size(min(480, parent.get_allocated_width()), min(475, parent.get_allocated_height()))
    header = dialog.get_header_bar()
    header.set_show_title_buttons(True)
    stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vhomogeneous=False)
    stack.set_vexpand(True)
    dialog.get_content_area().append(stack)
    home = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=18, margin_end=18, margin_top=18, margin_bottom=18)
    stack.add_named(home, "home")

    hero = Gtk.Box(spacing=16)
    css = Gtk.CssProvider()
    css.load_from_data(b"""
        .about-hero { background-image: linear-gradient(110deg, #412339, #65364d);
                      border-radius: 12px; padding: 18px; color: #fff8f4; }
        .about-name { font-size: 23pt; font-weight: bold; color: #fff8f4; }
        .about-version { color: #f2d9e2; }
    """)
    def style(widget, name):
        context = widget.get_style_context()
        context.add_class(name)
        context.add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    style(hero, "about-hero")
    icon = Gtk.Image.new_from_icon_name("liquid-slicer")
    icon.set_pixel_size(76)
    hero.append(icon)
    identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
    title = label("Liquid Slicer")
    style(title, "about-name")
    identity.append(title)
    try:
        result = subprocess.run([str(app / ENGINE_NAME), "--version"], capture_output=True,
                                text=True, check=True, timeout=2)
        version = label("Версия " + result.stdout.strip().split()[-1])
        style(version, "about-version")
        identity.append(version)
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    hero.append(identity)
    home.append(hero)
    home.append(label("Подготовка моделей и заданий для фотополимерной 3D-печати."))
    resources = choice_list()
    resources.add_css_class("frame")
    home.append(resources)
    back = Gtk.Button.new_from_icon_name("go-previous-symbolic")
    back.set_tooltip_text("Назад к сведениям о программе")
    back.update_property([Gtk.AccessibleProperty.LABEL], ["Назад к сведениям о программе"])
    back.set_visible(False)
    header.pack_start(back)
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    document = Gtk.TextView(editable=False, cursor_visible=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            left_margin=18, right_margin=18, top_margin=12, bottom_margin=12)
    scroll.set_child(document)
    stack.add_named(scroll, "document")
    def read(title, path):
        contents = path.read_text(encoding="utf-8")
        document.get_buffer().set_text(contents)
        document.get_buffer().place_cursor(document.get_buffer().get_start_iter())
        scroll.get_vadjustment().set_value(0)
        dialog.set_title(title)
        stack.set_visible_child(scroll)
        back.show()
        back.grab_focus()

    def go_back(_):
        stack.set_visible_child(home)
        dialog.set_title("О программе")
        back.hide()
        resources.get_first_child().grab_focus()
    back.connect("clicked", go_back)
    for title, detail, symbol, filename in (
        ("Лицензия", "AGPL-3.0-only", "text-x-generic-symbolic", "LICENSE"),
        ("Сторонние компоненты", "Полные уведомления", "system-users-symbolic", "THIRD_PARTY.md"),
        ("Исходный код", "Архив этой сборки", "package-x-generic-symbolic", "source.tar.gz"),
    ):
        path = app / filename
        row = Gtk.ListBoxRow()
        row.path = path
        row.title = title
        line = Gtk.Box(spacing=10, margin_start=5, margin_end=5, margin_top=5, margin_bottom=5)
        line.append(Gtk.Image.new_from_icon_name(symbol))
        caption = label(title)
        caption.set_hexpand(True)
        line.append(caption)
        line.append(label(detail, "dim-label"))
        line.append(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row.set_child(line)
        row.update_property([Gtk.AccessibleProperty.LABEL], [title + ". " + detail])
        resources.append(row)
    def open_resource(_, row):
        if row.path.name == "source.tar.gz":
            Gtk.show_uri(dialog, row.path.as_uri(), Gdk.CURRENT_TIME)
        else:
            read(row.title, row.path)
    resources.connect("row-activated", open_resource)
    home.append(label("PrusaSlicer · UVtools\nБез гарантий.", "dim-label"))
    present_dialog(dialog, lambda _: None)
