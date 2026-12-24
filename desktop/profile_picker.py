"""Searchable GTK list shared by the print and resin profile pickers."""
from gi.repository import Gtk

from app_dialogs import Adw, choice_list, connect_picker_search, present_dialog


def profile_row(name, detail, section, choice, current, swatch=None):
    row = Adw.ActionRow(title=name, subtitle=detail, use_markup=False, title_lines=1, subtitle_lines=1, activatable=True)
    row.choice, row.section, row.current = choice, section, current
    row.terms = (name + " " + detail).casefold().replace(",", ".").split()
    row.update_property([Gtk.AccessibleProperty.LABEL], [f"{name}, {detail}" + (", выбран" if current else "")])
    row.set_tooltip_text(f"{name}\n{detail}")
    if swatch is not None:
        row.add_prefix(swatch)
    if current:
        row.add_suffix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
    return row


def present_profile_picker(window, title, hint, empty, rows, new_choice, select):
    dialog = Gtk.Dialog(title=title, transient_for=window, use_header_bar=True)
    dialog.get_header_bar().set_show_title_buttons(True)
    width = min(520, window.get_width())
    dialog.set_default_size(width, -1)
    content = dialog.get_content_area()
    search = Gtk.SearchEntry(placeholder_text=hint,
                             margin_start=12, margin_end=12, margin_top=12, margin_bottom=10)
    search.update_property([Gtk.AccessibleProperty.LABEL], [hint])
    content.append(search)

    choices = choice_list()
    choices.set_placeholder(Gtk.Label(label=empty, margin_top=16, margin_bottom=16))
    scroll = Gtk.ScrolledWindow(has_frame=True, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    scroll.set_child(choices)
    content.append(scroll)
    create = Gtk.Button(label="Новый профиль…", halign=Gtk.Align.START, margin_start=8,
                        margin_end=8, margin_top=6, margin_bottom=6)
    create.add_css_class("flat")
    content.append(create)

    for row in rows:
        choices.append(row)

    def header(row, previous):
        if previous and previous.section == row.section:
            row.set_header(None)
        else:
            caption = Gtk.Label(label=row.section, xalign=0, margin_start=16, margin_top=10, margin_bottom=4)
            caption.add_css_class("heading")
            row.set_header(caption)

    choices.set_header_func(header)
    # Size once from the unfiltered list so typing keeps the dialog steady.
    list_height = choices.measure(Gtk.Orientation.VERTICAL, width)[1]
    limit = min(390, max(90, window.get_height() - 200))
    scroll.set_min_content_height(min(limit, max(90, list_height)))
    words = []

    def matches(row):
        return all(any(term.startswith(word) for term in row.terms) for word in words)

    choices.set_filter_func(matches)

    def filter_rows(*_):
        words[:] = search.get_text().casefold().replace(",", ".").split()
        choices.invalidate_filter()

    picked = None

    def accept(choice):
        nonlocal picked
        picked = choice
        dialog.response(Gtk.ResponseType.ACCEPT)

    connect_picker_search(dialog, search, choices, rows)
    search.set_key_capture_widget(dialog)
    search.connect("changed", filter_rows)
    choices.connect("row-activated", lambda _, row: accept(row.choice))
    create.connect("clicked", lambda _: accept(new_choice))
    present_dialog(dialog, lambda response: select(picked) if response == Gtk.ResponseType.ACCEPT else None)
    current = next((row for row in rows if row.current), search)
    current.grab_focus()


def pick_print(window, profiles, printer_name, select):
    rows = []
    for profile in profiles:
        name = profile["name"]
        project = profile["project"]
        section = "В проекте" if project else printer_name
        choice = {"name": name, "project": project}
        rows.append(profile_row(name, profile["detail"], section, choice, profile["current"]))
    present_profile_picker(window, "Выбор профиля печати", "Найти профиль печати", "Подходящих профилей нет",
                           rows, {"name": "", "project": False}, select)
