"""GTK window controls and the GTK theme shared with the WebKit workspace."""
import json

import gi
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk, Pango

from scene_toolbar import labelled_toggle


class WindowChrome:
    def __init__(self, window, view):
        Adw.init()
        self.window, self.view = window, view
        self.loaded = False
        self.updating = False
        self.theme = {}
        self.compact_preview = None
        self.header_layout = None
        self.in_preview = False
        self.in_modeling = False
        self.inspector_handler = None
        self.layout_changed = None
        self.buttons = {}
        self.bar = Adw.HeaderBar()

        self.labels = {}
        self.sidebar = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", active=True, sensitive=False)
        self.sidebar.add_css_class("flat")
        self.sidebar.update_property([Gtk.AccessibleProperty.LABEL], ["Панель настроек"])
        self.sidebar.set_tooltip_text("Свернуть панель настроек")
        self.sidebar.connect("clicked", lambda _: self.activate_action("toggleSidebar"))
        self.bar.pack_start(self.sidebar)
        self.inspector = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", visible=False)
        self.inspector.add_css_class("flat")
        self.inspector.set_tooltip_text("Показать инспектор моделирования")
        self.inspector.update_property([Gtk.AccessibleProperty.LABEL], ["Инспектор моделирования"])
        self.inspector.connect("toggled", self.inspector_toggled)
        self.bar.pack_end(self.inspector)
        self.add = self.button("refresh", "Добавить модели…", "list-add-symbolic", "Добавить модели (Ctrl+O)")
        self.bar.pack_start(self.add)
        self.pages = Adw.ToggleGroup()
        self.page_toggles = {}
        for key, title, icon in (("prepareTab", "Подготовка", "document-edit-symbolic"),
                                 ("modelingTab", "Моделирование", "liquid-modeling-symbolic"),
                                 ("layersTab", "Слои", "view-paged-symbolic")):
            toggle, content = labelled_toggle(key, title, icon, title)
            self.pages.add(toggle)
            self.page_toggles[key] = toggle, content, title
        self.pages.set_active_name("prepareTab")
        self.pages.connect("notify::active-name", lambda group, *_: self.activate_action(group.get_active_name()))
        self.bar.set_title_widget(self.pages)

        app = window.get_application()
        self.menu_items = {}
        commands = Gio.Menu()
        for entries in (
            (("openProject", "Открыть проект…", "<Primary><Shift>o"),
             ("mergeProject", "Добавить столы из проекта…", None),
             ("saveProject", "Сохранить проект", "<Primary>s"),
             ("saveProjectAs", "Сохранить проект как…", "<Primary><Shift>s"),
             ("saveSelectionProject", "Сохранить выделение как проект…", None),
             ("saveModelFile", "Сохранить модель как…", None)),
            (("exportSupports", "Сохранить опоры модели…", None),
             ("importSupports", "Применить опоры из файла…", None)),
            (("openLayerFile", "Открыть готовую нарезку…", None),
             ("fleetQueue", "Очередь принтеров…", None)),
            (("preferences", "Параметры программы…", None), ("about", "О программе и лицензии", None)),
        ):
            section = Gio.Menu()
            for key, label, shortcut in entries:
                action = Gio.SimpleAction.new(key, None)
                action.set_enabled(False)
                action.connect("activate", lambda _, param, key=key: self.activate_action(key))
                window.add_action(action)
                section.append(label, "win." + key)
                if shortcut:
                    app.set_accels_for_action("win." + key, [shortcut])
                self.menu_items[key] = action
            commands.append_section(None, section)

        self.menu = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=commands)
        self.menu.add_css_class("flat")
        self.menu.set_tooltip_text("Главное меню (F10)")
        self.menu.update_property([Gtk.AccessibleProperty.LABEL], ["Главное меню"])
        self.bar.pack_end(self.menu)
        self.upload = self.button("upload", "Отправить", "document-send-symbolic", "Отправить нарезку на принтер")
        self.upload.set_visible(False)
        self.bar.pack_end(self.upload)
        cancel_batch = self.button("cancelBatch", "Отменить партию", "process-stop-symbolic", "Отменить подготовку партии")
        cancel_batch.set_visible(False)
        self.bar.pack_end(cancel_batch)
        self.bar.pack_end(self.button("slice", "Нарезать", "view-continuous-symbolic", "Нарезать модели"))
        open_action = Gio.SimpleAction.new("open", None)
        open_action.connect("activate", lambda *_: self.activate(self.add, "refresh"))
        window.add_action(open_action)
        self.open_action = open_action
        open_action.set_enabled(False)
        app.set_accels_for_action("win.open", ["<Primary>o"])
        self.empty_desk = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.empty_desk.append(Gtk.Separator())
        welcome = Adw.WrapBox(child_spacing=18, line_spacing=8, valign=Gtk.Align.CENTER,
                              margin_start=16, margin_end=16, margin_top=10, margin_bottom=10)
        self.empty_desk.append(welcome)
        message = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        message.append(Gtk.Label(label="Стол пуст", xalign=0, css_classes=["heading"]))
        message.append(Gtk.Label(label="Добавьте STL, OBJ, 3MF, STEP, IGES или 3DM", xalign=0, wrap=True))
        welcome.append(message)
        actions = Adw.WrapBox(child_spacing=6, line_spacing=6, valign=Gtk.Align.CENTER)
        actions.append(Gtk.Button(label="Добавить модели…", action_name="win.open", css_classes=["suggested-action"]))
        actions.append(Gtk.Button(label="Открыть проект…", action_name="win.openProject"))
        welcome.append(actions)
        self.menu.set_primary(True)
        window.connect("realize", self.watch_size)
        window.connect("destroy", self.cancel_layout)
        self.style_manager = Adw.StyleManager.get_for_display(window.get_display())
        # Yaru overrides --accent-bg-color after defining the legacy named color.
        # WebKit paints its text in the document, so its GTK foreground can expose the resolved fill.
        palette = Gtk.CssProvider()
        palette.load_from_data(b"* { color: var(--accent-bg-color); }")
        view.get_style_context().add_provider(palette, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for source, prop in ((self.style_manager, "dark"), (self.style_manager, "high-contrast"),
                             (window.get_settings(), "gtk-font-name")):
            handler = source.connect("notify::" + prop, self.resize)
            window.connect("destroy", lambda *_, obj=source, h=handler: obj.disconnect(h))
        if self.style_manager.find_property("accent-color"):
            handler = self.style_manager.connect("notify::accent-color", self.resize)
            window.connect("destroy", lambda *_: self.style_manager.disconnect(handler))
        view.connect("load-changed", self.load_changed)

    def set_theme(self, mode):
        schemes = {"system": Adw.ColorScheme.DEFAULT, "light": Adw.ColorScheme.FORCE_LIGHT,
                   "dark": Adw.ColorScheme.FORCE_DARK}
        self.style_manager.set_color_scheme(schemes[mode])
        self.sync_theme()

    def button(self, key, label, icon, hint):
        button = Gtk.Button()
        button.add_css_class("flat")
        content = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        image = Gtk.Image.new_from_icon_name(icon)
        content.append(image)
        text = Gtk.Label(label=label)
        text.set_ellipsize(Pango.EllipsizeMode.END)
        content.append(text)
        button.set_child(content)
        self.labels[key] = text
        if key == "refresh":
            self.open_icon = image
        button.set_tooltip_text(hint)
        button.update_property([Gtk.AccessibleProperty.LABEL], [label or hint])
        button.set_sensitive(False)
        button.connect("clicked", self.activate, key)
        self.buttons[key] = button
        return button

    def watch_size(self, window):
        surface = window.get_surface()
        surface.connect("notify::width", self.resize)
        surface.connect("layout", self.sync_preview_size)
        self.resize()

    def sync_preview_size(self, surface, width, height):
        compact = {"stats": width <= 820 or height <= 650, "tools": width <= 864}
        if self.loaded and width > 0 and height > 0 and compact != self.compact_preview:
            self.compact_preview = compact
            self.view.evaluate_javascript("window.fitPreviewStats(" + json.dumps(compact) + ")",
                                          -1, None, None, None, None, None)

    def resize(self, *_):
        # GTK must finish allocating the header before its children change size.
        if self.header_layout is None:
            self.header_layout = GLib.idle_add(self.layout_header)

    def layout_header(self):
        self.header_layout = None
        self.sync_theme()
        # Use the theme's font metrics so large text gets the compact layout sooner.
        em = self.bar.create_pango_layout("M").get_pixel_size()[0]
        width = self.window.get_allocated_width()
        if self.layout_changed:
            self.layout_changed(width)
        self.labels["refresh"].set_visible(width >= 76 * em)
        self.labels["upload"].set_visible(width >= 84 * em)
        self.labels["cancelBatch"].set_visible(width >= 51 * em)
        for key, (_, content, title) in self.page_toggles.items():
            content.set_label(title if width >= 57 * em or key == self.pages.get_active_name() else "")
        return False

    def cancel_layout(self, *_):
        if self.header_layout is not None:
            GLib.source_remove(self.header_layout)
            self.header_layout = None

    def activate(self, button, key):
        if not isinstance(button, Gtk.ToggleButton) or button.get_active():
            self.activate_action("openLayerFile" if key == "refresh" and self.in_preview else key)

    def activate_action(self, key):
        if key and self.loaded and not self.updating:
            self.view.grab_focus()
            self.view.evaluate_javascript("document.getElementById(" + json.dumps(key) + ").click()",
                                          -1, None, None, None, None, None)

    def inspector_toggled(self, button):
        if not self.updating and self.inspector_handler:
            self.inspector_handler(button.get_active())

    def set_inspector_state(self, visible, opened):
        self.updating = True
        try:
            self.inspector.set_visible(visible)
            self.inspector.set_active(opened)
            self.inspector.set_tooltip_text("Скрыть инспектор моделирования" if opened else "Показать инспектор моделирования")
        finally:
            self.updating = False

    def set_controls(self, state):
        self.updating = True
        try:
            self.in_preview = state["page"] == "layersTab"
            self.in_modeling = state["page"] == "modelingTab"
            self.empty_desk.set_visible(state["emptyDesk"] and not self.in_preview and not self.in_modeling)
            self.sidebar.set_visible(not self.in_preview and not self.in_modeling)
            self.sidebar.set_sensitive(state["toggleSidebar"])
            self.sidebar.set_active(state["sidebarExpanded"])
            self.sidebar.set_tooltip_text("Свернуть панель настроек" if state["sidebarExpanded"] else "Развернуть панель настроек")
            for key, button in self.buttons.items():
                button.set_sensitive(bool(state.get(key)))
            for key, item in self.menu_items.items():
                item.set_enabled(bool(state.get(key)))
            self.buttons["slice"].set_tooltip_text("Нарезать модели и сохранить " + state["format"].upper())
            self.buttons["slice"].set_visible(not self.in_preview and not self.in_modeling and not state.get("showCancelBatch"))
            self.buttons["cancelBatch"].set_visible(not self.in_preview and not self.in_modeling and bool(state.get("showCancelBatch")))
            self.upload.set_visible(not self.in_modeling and bool(state.get("showUpload")))
            for key in ("slice", "upload"):
                button = self.buttons[key]
                primary = key == state.get("primary")
                if primary:
                    button.add_css_class("suggested-action")
                    button.remove_css_class("flat")
                else:
                    button.remove_css_class("suggested-action")
                    button.add_css_class("flat")
            self.labels["refresh"].set_text("Открыть нарезку…" if self.in_preview else "Добавить модели…")
            self.open_icon.set_from_icon_name("document-open-symbolic" if self.in_preview else "list-add-symbolic")
            hint = ("Открыть CTB, GOO или FDG (Ctrl+O)" if self.in_preview
                    else "Добавить файлы STL, OBJ, 3MF, STEP, IGES или 3DM (Ctrl+O)")
            self.add.update_property([Gtk.AccessibleProperty.LABEL], [self.labels["refresh"].get_text()])
            self.add.set_tooltip_text(hint)
            self.add.set_sensitive(bool(state.get("openLayerFile" if self.in_preview else "refresh")))
            self.open_action.set_enabled(self.add.get_sensitive())
            for key, (toggle, _, _) in self.page_toggles.items():
                toggle.set_enabled(state[key])
            self.pages.set_active_name(state["page"])
            self.resize(self.window, None)
        finally:
            self.updating = False

    def load_changed(self, view, event):
        event = getattr(event, "value_nick", event)
        if event == "started":
            self.loaded = False
            self.theme = {}
            self.compact_preview = None
        elif event == "finished":
            self.loaded = True
            self.sync_theme()
            surface = self.window.get_surface()
            if surface:
                self.sync_preview_size(surface, surface.get_width(), surface.get_height())

    def sync_theme(self, *_):
        if not self.loaded:
            return
        style = self.window.get_style_context()
        dark = self.style_manager.get_dark()
        colors = {"action-bg": self.view.get_color().to_string()}
        for token, name in (("window", "window_bg_color"), ("text", "window_fg_color"),
                            ("surface", "view_bg_color"), ("border", "borders"),
                            ("accent", "accent_color"), ("action-fg", "accent_fg_color"),
                            ("warning", "warning_color")):
            found, color = style.lookup_color(name)
            if found:
                colors[token] = color.to_string()
        font = Pango.FontDescription.from_string(self.window.get_settings().get_property("gtk-font-name"))
        theme = {"dark": dark, "colors": colors,
                 "family": font.get_family(), "points": font.get_size()/Pango.SCALE}
        if self.theme != theme:
            self.theme = theme
            self.view.evaluate_javascript("window.applyGtkTheme(" + json.dumps(theme) + ")",
                                          -1, None, None, None, None, None)
