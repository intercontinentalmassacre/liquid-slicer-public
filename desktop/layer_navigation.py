"""GTK layer controls shared by the model section and printer masks."""
import json

from gi.repository import Gtk


class LayerNavigation(Gtk.Box):
    def __init__(self, view):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.view = view
        self.token = None
        self.revision = 0
        self.pending = 0
        self.updating = False
        self.append(Gtk.Separator())
        bar = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=5, margin_bottom=5)
        self.append(bar)

        self.play = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play.add_css_class("flat")
        self.play.connect("clicked", lambda _: self.navigate("play"))
        bar.append(self.play)
        self.adjustment = Gtk.Adjustment(value=1, lower=1, upper=1, step_increment=1, page_increment=1)
        self.number = Gtk.SpinButton(adjustment=self.adjustment, numeric=True)
        self.number.set_width_chars(2)
        self.number.update_property([Gtk.AccessibleProperty.LABEL], ["Номер слоя"])
        bar.append(Gtk.Label(label="Слой", mnemonic_widget=self.number))
        bar.append(self.number)
        self.total = Gtk.Label()
        self.total.add_css_class("dim-label")
        bar.append(self.total)
        self.slider = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self.adjustment,
                                draw_value=False, hexpand=True, round_digits=0)
        bar.append(self.slider)
        self.readouts = Gtk.Stack()
        self.readouts.add_named(Gtk.Box(), "pending")
        frame = Gtk.Box(spacing=8)
        self.readouts.add_named(frame, "frame")
        bar.append(self.readouts)
        self.height = Gtk.Label()
        self.exposure = Gtk.Label()
        self.exposure.set_tooltip_text("Время засветки слоя")
        for widget in (self.height, self.exposure):
            frame.append(widget)
        self.whole = Gtk.ToggleButton(label="Целиком", visible=False)
        self.whole.connect("toggled", lambda button: self.navigate("whole", button.get_active()))
        bar.append(self.whole)
        self.adjustment.connect("value-changed", self.choose_layer)

    def navigate(self, action, value=None):
        if self.updating or not self.token:
            return
        self.revision += 1
        self.pending = self.revision
        args = json.dumps({"token": self.token, "revision": self.revision, "action": action, "value": value})
        self.view.evaluate_javascript("window.navigateLayers(" + args + ")", -1, None, None, None, None, None)

    def choose_layer(self, adjustment):
        if not self.updating:
            self.readouts.set_visible_child_name("pending")
            self.navigate("layer", round(adjustment.get_value()))

    def sync(self, state):
        token = state["token"] if state else None
        if token != self.token:
            self.pending = 0
            self.token = token
        self.set_visible(state is not None)
        if state is None or state["revision"] < self.pending:
            return
        self.updating = True
        try:
            count, index = state["count"], state["index"]
            if count != self.adjustment.get_upper():
                self.adjustment.configure(index, 1, count, 1, 1, 0)
            elif index != self.adjustment.get_value():
                self.adjustment.set_value(index)
            self.number.set_width_chars(max(2, len(str(count))))
            self.total.set_text("из " + str(count))
            self.slider.set_sensitive(count > 1)
            self.slider.update_property([Gtk.AccessibleProperty.VALUE_TEXT], [f"{index} из {count}"])
            prepare = state["page"] == "prepare"
            self.height.set_tooltip_text("Высота плоскости среза над столом" if prepare else "Высота слоя из файла печати")
            self.set_sensitive(state.get("enabled", True))
            self.slider.update_property([Gtk.AccessibleProperty.LABEL], ["Слой среза модели" if prepare else "Слой маски принтера"])
            self.whole.set_visible(prepare)
            self.play.set_visible(not prepare)
            self.exposure.set_visible(not prepare)
            if prepare:
                self.whole.set_active(state["whole"])
                self.whole.set_tooltip_text(f"Вернуться к слою {index}" if state["whole"] else "Показать модель целиком")
            else:
                playing = state["playing"]
                self.play.set_icon_name("media-playback-pause-symbolic" if playing else "media-playback-start-symbolic")
                hint = "Остановить просмотр" if playing else "Воспроизвести слои"
                self.play.update_property([Gtk.AccessibleProperty.LABEL], [hint])
                self.play.set_tooltip_text(hint if playing else "Последовательный просмотр, 4 слоя в секунду")
                self.play.set_sensitive(count > 1 and state["playable"])
            if state["height"]:
                self.height.set_text(state["height"])
                self.exposure.set_text(state.get("exposure", ""))
                self.readouts.set_visible_child_name("frame")
            else:
                self.readouts.set_visible_child_name("pending")
        finally:
            self.updating = False
