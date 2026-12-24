"""Native searchable chooser for the printer profiles available on the plate."""
from gi.repository import Gtk, Pango

from app_dialogs import Adw, choice_list, connect_picker_search, present_dialog


def pick_printer(window, profiles, machines, current, select):
    dialog = Gtk.Dialog(title="Выбор принтера", transient_for=window, modal=True,
                        destroy_with_parent=True, use_header_bar=True)
    dialog.set_default_size(min(560, window.get_allocated_width()), min(540, window.get_allocated_height() - 48))
    dialog.get_header_bar().set_show_title_buttons(True)
    content = dialog.get_content_area()
    content.set_spacing(0)

    search = Gtk.SearchEntry(placeholder_text="Найти модель или профиль")
    search.set_margin_start(12)
    search.set_margin_end(12)
    search.set_margin_top(12)
    search.set_margin_bottom(6)
    search.update_property([Gtk.AccessibleProperty.LABEL], ["Найти модель или профиль"])
    content.append(search)

    filters = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_bottom=8)
    format_names = ["Все форматы", *sorted({machines[p["model"]]["format_label"] for p in profiles})]
    formats = Gtk.DropDown.new_from_strings(format_names)
    formats.update_property([Gtk.AccessibleProperty.LABEL], ["Формат файла"])
    filters.append(formats)
    network = Gtk.CheckButton(label="Передача по сети")
    network.set_tooltip_text("Профили с поддержкой SDCP, OctoPrint или сетевой папки принтера")
    filters.append(network)
    content.append(filters)

    scroll = Gtk.ScrolledWindow(has_frame=True)
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    choices = choice_list()
    empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=16, margin_end=16, margin_top=16, margin_bottom=16,
                    halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    empty.append(Gtk.Label(label="Нет подходящих профилей"))
    reset = Gtk.Button(label="Сбросить поиск и фильтры")
    empty.append(reset)
    choices.set_placeholder(empty)
    scroll.set_child(choices)
    scroll.set_vexpand(True)
    content.append(scroll)
    footer = Gtk.Box(spacing=8, margin_start=12, margin_end=8, margin_top=5, margin_bottom=5)
    count = Gtk.Label(xalign=0)
    count.add_css_class("dim-label")
    count.set_hexpand(True)
    footer.append(count)
    new_profile = Gtk.Button(label="Создать профиль…")
    new_profile.add_css_class("flat")
    footer.append(new_profile)
    content.append(footer)

    def compact(text):
        return "".join(c for c in text.casefold() if c.isalnum())

    rows = []
    for profile in sorted(profiles, key=lambda p: (p["name"] != current, machines[p["model"]]["name"].casefold(), p["name"].casefold())):
        name = profile["name"]
        spec = machines[profile["model"]]
        model = spec["name"]
        row = Adw.ActionRow(title=name, use_markup=False, title_lines=1, subtitle_lines=1, activatable=True)
        row.profile_name = name
        row.group = "Текущий профиль" if name == current else model.split()[0]
        row.terms = [compact(name), compact(model)]
        row.format_label = spec["format_label"]
        row.network = bool(spec.get("sdcp") or spec.get("transfer"))
        size = " × ".join(f"{n:g}".replace(".", ",") for n in spec["bed"]) + " мм"
        details = f"{model} · {size}" if name != model else size
        row.set_subtitle(details)
        if name == current:
            row.add_suffix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
        codec = Gtk.Label(label=row.format_label)
        codec.add_css_class("dim-label")
        row.add_suffix(codec)
        row.update_property([Gtk.AccessibleProperty.LABEL], [name + (" (выбран)" if name == current else "")])
        screen = " × ".join(map(str, spec["pixels"])) + " пкс"
        connection = (profile.get("ip") or "По сети (SDCP)") if spec.get("sdcp") else (
            {"octoprint": "Мост OctoPrint с Chituboard", "share": "Сетевая папка"}.get(spec.get("transfer"), "На носитель"))
        description = f"{details} · {row.format_label} · {screen} · {connection}"
        row.update_property([Gtk.AccessibleProperty.DESCRIPTION], [description])
        row.set_tooltip_text(name + "\n" + description)
        choices.append(row)
        rows.append(row)

    def header(row, previous):
        if previous and previous.group == row.group:
            row.set_header(None)
            return
        label = Gtk.Label(label=row.group, xalign=0, margin_start=16, margin_top=8, margin_bottom=3)
        label.add_css_class("dim-label")
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        label.set_attributes(attrs)
        row.set_header(label)
        label.show()

    choices.set_header_func(header)
    words = []

    def matches(row):
        return ((not formats.get_selected() or row.format_label == format_names[formats.get_selected()])
                and (not network.get_active() or row.network)
                and all(any(word in term for term in row.terms) for word in words))

    def update_filter(*_):
        nonlocal words
        words = [compact(word) for word in search.get_text().split()]
        choices.invalidate_filter()
        visible = sum(row.get_child_visible() for row in rows)
        count.set_text(f"Показано {visible} из {len(profiles)}")

    def clear_filters(_):
        search.set_text("")
        formats.set_selected(0)
        network.set_active(False)
        search.grab_focus()

    choices.set_filter_func(matches)
    picked = None

    def accept(name):
        nonlocal picked
        picked = name
        dialog.response(Gtk.ResponseType.ACCEPT)

    choices.connect("row-activated", lambda _, row: accept(row.profile_name))
    search.connect("changed", update_filter)
    formats.connect("notify::selected", update_filter)
    network.connect("toggled", update_filter)
    reset.connect("clicked", clear_filters)
    connect_picker_search(dialog, search, choices, rows)
    new_profile.connect("clicked", lambda _: accept(""))
    update_filter()
    present_dialog(dialog, lambda response: select(picked) if response == Gtk.ResponseType.ACCEPT else None)
    search.grab_focus()
