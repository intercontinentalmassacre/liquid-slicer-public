"""Native chooser for resin profiles and their appearance variants."""
from gi.repository import Gtk

from profile_picker import profile_row, present_profile_picker
from sla_profiles import resin_appearance


def resin_swatch(color, clear):
    swatch = Gtk.Box(width_request=22, height_request=22, valign=Gtk.Align.CENTER)
    swatch.add_css_class("resin-swatch")
    css = Gtk.CssProvider()
    shine = "linear-gradient(135deg, transparent 45%, alpha(white, .7) 46%, alpha(white, .35) 60%, transparent 61%)" if clear else "none"
    css.load_from_data((".resin-swatch { border-radius: 50%; border: 1px solid alpha(currentColor, .45);"
                        f"background-color: {color}; background-image: {shine}; }}").encode())
    swatch.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return swatch


def pick_resin(window, profiles, current, active, select):
    rows = []
    for profile in profiles:
        name = profile["name"]
        for appearance in profile["colors"]:
            surface = resin_appearance(appearance["resinColor"], appearance["resinClear"])
            color, clear = surface["resinColor"], surface["resinClear"]
            finish = "Прозрачная" if clear else "Непрозрачная"
            shade = appearance.get("colorName") or ""
            caption = shade or (color.upper() if len(profile["colors"]) > 1 else "")
            detail = (caption + " · " if caption else "") + finish
            selected = name == current and color == active["resinColor"] and clear == active["resinClear"]
            choice = {"name": name, "appearance": {**surface, "colorName": shade}}
            row = profile_row(name, detail, profile["section"], choice, selected, resin_swatch(color, clear))
            row.terms.append(color)
            row.set_tooltip_text(f"{name}\n{detail} · {color.upper()}")
            rows.append(row)

    present_profile_picker(window, "Выбор смолы", "Найти профиль или оттенок", "Подходящих смол нет",
                           rows, {"name": "", "appearance": None}, select)
