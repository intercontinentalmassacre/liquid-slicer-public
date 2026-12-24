"""Preparation plate tabs and actions, shared with the workspace command handlers."""
import json

from gi.repository import Gtk, Pango


class PlateBar(Gtk.Box):
    def __init__(self, view):
        super().__init__(spacing=6, visible=False, css_classes=["toolbar"])
        self.view = view
        self.state = None
        self.tabs = Gtk.Box(spacing=2)
        self.scroll = Gtk.ScrolledWindow(hexpand=True, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                         vscrollbar_policy=Gtk.PolicyType.NEVER, child=self.tabs)
        self.scroll.set_propagate_natural_height(True)
        self.scroll.get_hadjustment().connect("changed", lambda *_: self.add_tick_callback(self.reveal_active))
        self.append(self.scroll)
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Добавить стол", css_classes=["flat"])
        add.connect("clicked", lambda *_: self.send("plateAdd"))
        self.append(add)
        self.popover = Gtk.Popover()
        self.menu = Gtk.MenuButton(icon_name="view-more-symbolic", tooltip_text="Действия со столом",
                                   popover=self.popover, css_classes=["flat"])
        self.append(self.menu)
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.popover.set_child(actions)
        self.name = Gtk.Entry(max_length=100, placeholder_text="Название стола")
        self.name.update_property([Gtk.AccessibleProperty.LABEL], ["Название стола"])
        self.name.connect("activate", lambda *_: self.rename())
        actions.append(self.name)
        self.actions = {}
        for key, label in (("plateRename", "Переименовать"), ("plateCopy", "Копировать стол"),
                           ("plateLock", "Заблокировать"), ("plateRemove", "Убрать пустой стол"),
                           ("sliceAll", "Нарезать все столы")):
            button = Gtk.Button(label=label, css_classes=["flat"])
            button.connect("clicked", lambda _, k=key: self.rename() if k == "plateRename" else self.send(k))
            actions.append(button)
            self.actions[key] = button
        self.popover.connect("show", lambda *_: self.name.set_text(self.state["rows"][self.state["active"]]["name"]))
        self.name.connect("changed", lambda entry: self.actions["plateRename"].set_sensitive(bool(entry.get_text().strip())))
        self.buttons = []

    def rename(self):
        name = self.name.get_text().strip()
        if name:
            self.send("plateRename", name)

    def send(self, key, value=None):
        if self.state and not self.state["busy"]:
            self.popover.popdown()
            args = (key, value, self.state["active"])
            self.view.evaluate_javascript("window.plateBarAction(..."+json.dumps(args)+")",
                                          -1, None, None, None, None, None)

    def sync(self, state, preview):
        self.set_visible(bool(state) and not preview)
        if not state or state == self.state:
            return
        previous, self.state = self.state, state
        active, rows = state["active"], state["rows"]
        self.set_sensitive(not state["busy"])
        while len(self.buttons) > len(rows):
            self.tabs.remove(self.buttons.pop())
        for i, row in enumerate(rows):
            if i == len(self.buttons):
                label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=20, single_line_mode=True)
                tab = Gtk.Box(spacing=5)
                tab.append(Gtk.Image.new_from_icon_name("changes-prevent-symbolic"))
                tab.append(label)
                button = Gtk.ToggleButton(child=tab, css_classes=["flat"])
                if self.buttons:
                    button.set_group(self.buttons[0])
                button.connect("clicked", lambda _, index=i: self.send("plateSelect", index)
                               if self.state["active"] != index else None)
                self.tabs.append(button)
                self.buttons.append(button)
            button = self.buttons[i]
            title = row["name"]
            tab = button.get_child()
            tab.get_first_child().set_visible(row["locked"])
            label = tab.get_last_child()
            label.set_width_chars(min(len(title), 20))
            label.set_text(title)
            hint = f"{title} · моделей: {row['parts']}" + (" · заблокирован" if row["locked"] else "")
            button.set_tooltip_text(hint)
            button.update_property([Gtk.AccessibleProperty.LABEL], [hint])
        self.buttons[active].set_active(True)
        self.actions["plateLock"].set_label("Разблокировать" if rows[active]["locked"] else "Заблокировать")
        for key, flag in (("plateCopy", "copy"), ("plateRemove", "remove"), ("sliceAll", "slice")):
            self.actions[key].set_sensitive(state[flag])
        if not previous or previous["rows"] != rows or previous["active"] != active:
            self.add_tick_callback(self.reveal_active)

    def reveal_active(self, *_):
        if not self.state:
            return False
        button = self.buttons[self.state["active"]]
        ok, bounds = button.compute_bounds(self.tabs)
        if ok:
            self.scroll.get_hadjustment().clamp_page(bounds.get_x(), bounds.get_x()+bounds.get_width())
        return False
