"""Native toolbars and report controls for the printer layer viewer."""
import json

from gi.repository import Gtk, Pango

from app_dialogs import Adw
from layer_statistics import BrightnessPlot, LayerStatistics, caption
from prepare_sidebar import NativeForm, column


MASK_ICONS = {"pickMaskPixel": "color-select-symbolic", "measureMask": "liquid-ruler-symbolic",
              "compareLayers": "liquid-layers-symbolic", "binaryMaskToggle": "liquid-binary-symbolic"}
REPORT_LABELS = {"islandList": "Острова и слабая опора", "boundsList": "Касания краёв",
                 "emptyLayerList": "Пустые слои", "cupList": "Присоски"}


class LayerControls(Gtk.Box, NativeForm):
    def __init__(self, view):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.view = view
        self.mask = None
        self.revision = 0
        self.token = None
        self.updating = False
        self.controls = {}
        self.buttons = {}
        self.pending_report = None
        self.pending_series = None
        self.statistics = LayerStatistics(lambda layer: self.send("areaChart", "layer", layer))

        head = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=5, margin_bottom=5)
        head.append(Gtk.Image.new_from_icon_name("liquid-layers-symbolic"))
        file_info = column()
        self.name = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE, css_classes=["heading"])
        self.subtitle = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["caption"])
        file_info.append(self.name)
        file_info.append(self.subtitle)
        head.append(file_info)
        self.button(head, "ownLayers")
        self.report = column(6)
        report_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                          max_content_height=360, min_content_width=290)
        report_scroll.set_child(self.report)
        report_scroll.set_size_request(350, -1)
        self.checks = self.menu(head, "Проверки", report_scroll)
        self.check_label = Adw.ButtonContent(label="Проверки")
        self.checks.set_child(self.check_label)
        self.checks.set_always_show_arrow(True)
        self.export_actions = column(3)
        self.export = self.menu(head, "Экспорт", self.export_actions)
        for key in ("stackTools", "exportLayer", "removeLayerIslands"):
            self.button(self.export_actions, key)
        self.append(head)
        self.append(Gtk.Separator())

        self.mask_bar = Adw.WrapBox(child_spacing=6, line_spacing=4, margin_start=10, margin_end=10,
                                    margin_top=4, margin_bottom=4)
        for key in ("pickMaskPixel", "measureMask", "clearMaskMeasure", "compareLayers", "binaryMaskToggle"):
            self.button(self.mask_bar, key, toggle=key!="clearMaskMeasure")
        self.button(self.mask_bar, "editLayerMask")
        self.button(self.mask_bar, "editCtbParameters")
        clear = self.buttons["clearMaskMeasure"]
        clear.set_label("×")
        clear.set_tooltip_text("Очистить измерение")
        clear.update_property([Gtk.AccessibleProperty.LABEL], ["Очистить измерение"])
        self.threshold_box, self.threshold = self.level_field(self.mask_bar, "Порог", "binaryThreshold")
        zoom = Gtk.Box(css_classes=["linked"], hexpand=True, halign=Gtk.Align.END)
        for key in ("fitSection", "zoomOut", "zoomFit", "zoomIn"):
            self.button(zoom, key)
        self.mask_bar.append(zoom)
        self.append(self.mask_bar)

        self.analysis = Adw.WrapBox(visible=False, child_spacing=8, line_spacing=4,
                                    margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
        self.stats = self.section_button("Статистика печати", "printStats")
        self.metric = Gtk.DropDown()
        self.metric.update_property([Gtk.AccessibleProperty.LABEL], ["Показатель графика по слоям"])
        self.metric_options = []
        self.metric.connect("notify::selected", self.choose_metric)
        self.analysis.append(self.metric)
        peaks = column(3)
        self.peaks = self.menu(self.analysis, "Максимумы", peaks)
        for key in ("maximumAreaLayer", "maximumAreaJumpLayer"):
            self.button(peaks, key)
        self.hist = self.section_button("Яркость слоя", "histogramPanel")
        self.histogram = column(2)
        self.histogram.set_visible(False)
        self.histogram.set_margin_start(14)
        self.histogram.set_margin_end(14)
        self.chart_reading = caption(1)
        self.chart_reading.set_selectable(True)
        hist_head = Gtk.Box(spacing=8)
        self.histogram.append(hist_head)
        _, self.level = self.level_field(hist_head, "Уровень яркости")
        self.chart_reading.set_hexpand(True)
        hist_head.append(self.chart_reading)
        self.brightness = BrightnessPlot(self.level.get_adjustment(), self.chart_reading)
        self.histogram.append(self.brightness)
        axis = Gtk.Box()
        axis.add_css_class("dim-label")
        for text, align in (("0", 0), ("255", 1)):
            tick = caption(align)
            tick.set_label(text)
            tick.set_hexpand(True)
            axis.append(tick)
        self.histogram.append(axis)
        self.charts = Gtk.ScrolledWindow(visible=False, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                         propagate_natural_height=True, max_content_height=270)
        chart_panels = column(0)
        chart_panels.append(self.histogram)
        chart_panels.append(self.statistics)
        self.charts.set_child(chart_panels)
        self.status_bar = Gtk.Box(visible=False, spacing=12, margin_start=12, margin_end=12,
                                  margin_top=3, margin_bottom=3, css_classes=["caption"])
        self.status = Gtk.Label(xalign=0, hexpand=True, selectable=True, accessible_role=Gtk.AccessibleRole.STATUS,
                                ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.dimensions = Gtk.Label()
        self.status_bar.append(self.status)
        self.status_bar.append(self.dimensions)

    def menu(self, box, label, child):
        for side in ("top", "bottom", "start", "end"):
            getattr(child, "set_margin_" + side)(6)
        popover = Gtk.Popover(child=child)
        button = Gtk.MenuButton(label=label, popover=popover)
        box.append(button)
        return button

    def button(self, box, key, toggle=False):
        button = Gtk.ToggleButton() if toggle else Gtk.Button()
        if not box.has_css_class("linked"):
            button.add_css_class("flat")
        if key in MASK_ICONS:
            button.set_child(Adw.ButtonContent(icon_name=MASK_ICONS[key]))
        button.connect("clicked", self.click, key)
        self.buttons[key] = button
        box.append(button)

    def section_button(self, label, key):
        button = Gtk.ToggleButton(label=label)
        button.connect("toggled", lambda widget: self.send(key, "section", widget.get_active()))
        self.analysis.append(button)
        return button

    def level_field(self, box, label, key=None):
        line = Gtk.Box(spacing=5)
        spin = Gtk.SpinButton.new_with_range(0, 255, 1)
        spin.set_numeric(True)
        spin.set_width_chars(3)
        spin.update_property([Gtk.AccessibleProperty.LABEL], [label])
        line.append(Gtk.Label(label=label, mnemonic_widget=spin))
        line.append(spin)
        if key:
            spin.connect("value-changed", lambda widget: self.send(key, "input", widget.get_value_as_int()))
        box.append(line)
        return line, spin

    def click(self, button, key):
        if self.updating:
            return
        if self.mask and key in self.mask.actions:
            self.mask.action(key)
            return
        popover = button.get_ancestor(Gtk.Popover)
        if popover:
            popover.popdown()
        if key in ("measureMask", "pickMaskPixel", "clearMaskMeasure"):
            self.view.grab_focus()
        self.send(key, "click")

    def choose_metric(self, widget, *_):
        index = widget.get_selected()
        if index < len(self.metric_options):
            self.send("statsMetric", "choose", self.metric_options[index][0])

    def _make(self, item):
        widgets = NativeForm._make(self, item)
        if item["type"] == "select":
            widgets[1].set_use_subtitle(True)
        return widgets

    def send(self, key, action, value=None):
        if self.updating:
            return
        self.revision += 1
        msg = dict(id=key, action=action, value=value, revision=self.revision, token=self.token)
        self.view.evaluate_javascript("window.layerControlAction(" + json.dumps(msg) + ")",
                                      -1, None, None, None, None, None)

    def sync(self, message):
        if "series" in message:
            state = message["state"]
            self.pending_series = (state["token"], state["stats"]["metric"], message["series"])
        if "report" in message:
            self.pending_report = message["report"]
        if message["revision"] < self.revision:
            return
        state = message["state"]
        self.set_visible(state is not None)
        self.token = state["token"] if state else None
        if state is None:
            self.pending_series = None
            self.statistics.plot.values = []
            self.statistics.set_visible(False)
            self.histogram.set_visible(False)
            self.charts.set_visible(False)
            self.brightness.set_bins(None)
            self.analysis.set_visible(False)
            self.status_bar.set_visible(False)
            return
        self.updating = True
        try:
            self.name.set_label(state["name"])
            self.name.set_tooltip_text(state["name"])
            text = " · ".join(filter(None, ["Внешний файл" if state["external"] else "", state["total"]]))
            self.subtitle.set_label(text)
            self.subtitle.set_visible(bool(text))
            self.check_label.set_icon_name("dialog-warning-symbolic" if state["findings"] else "view-list-symbolic")
            self.checks.set_tooltip_text("Есть результаты для проверки" if state["findings"] else "Проверки нарезки")
            if self.pending_report is not None:
                self.checks.set_visible(bool(self.pending_report))
                for item in self.pending_report:
                    if item["id"] in REPORT_LABELS:
                        item["label"] = REPORT_LABELS[item["id"]]
                self.live = set()
                self._fill(self.report, self.pending_report)
                for key in self.controls.keys() - self.live:
                    self.report.remove(self.controls.pop(key)[0])
                self.pending_report = None

            for key, button in self.buttons.items():
                item = state["buttons"].get(key)
                button.set_visible(item is not None)
                if item is None:
                    continue
                if key in MASK_ICONS:
                    button.get_child().set_label("" if state["compact"] else item["label"])
                else:
                    button.set_label(item["label"])
                button.set_sensitive(item["enabled"])
                button.set_tooltip_text(item["hint"] or None)
                button.update_property([Gtk.AccessibleProperty.LABEL], [item["name"] or item["label"]])
                if isinstance(button, Gtk.ToggleButton):
                    button.set_active(item["pressed"])
            if self.mask:
                self.mask.sync_buttons()
            self.mask_bar.set_visible(state["tools"])
            self.export.set_visible(state["tools"])
            self.threshold_box.set_visible(state["threshold"] is not None)
            if state["threshold"] is not None:
                self.threshold.set_value(state["threshold"])
            stats, hist = state["stats"], state["histogram"]
            self.statistics.set_visible(bool(stats and stats["open"]))
            if stats and stats["open"]:
                if self.pending_series and self.pending_series[:2] == (self.token, stats["metric"]):
                    self.statistics.plot.set_series(self.pending_series[2])
                    self.pending_series = None
                self.statistics.sync(stats["details"], state["compact"])
            self.analysis.set_visible(bool(stats or hist))
            self.stats.set_visible(bool(stats))
            self.hist.set_visible(bool(hist))
            self.metric.set_visible(bool(stats and stats["open"]))
            self.peaks.set_visible(bool(stats and stats["open"]))
            if stats:
                self.stats.set_active(stats["open"])
                options = stats["options"]
                if self.metric_options != options:
                    self.metric_options = options
                    self.metric.set_model(Gtk.StringList.new([label for _, label in options]))
                self.metric.set_selected(next(i for i, (key, _) in enumerate(options) if key == stats["metric"]))
            show_histogram = bool(hist and hist["open"])
            self.charts.set_max_content_height(230 if state["compact"] else 270)
            self.charts.set_visible(self.statistics.get_visible() or show_histogram)
            self.histogram.set_visible(show_histogram)
            self.brightness.set_bins(hist["bins"] if show_histogram else None)
            if hist:
                self.hist.set_active(hist["open"])
            self.status_bar.set_visible(bool(state["status"] or state["dimensions"]))
            self.status.set_label(state["status"])
            self.status.set_tooltip_text(state["status"])
            self.dimensions.set_label(state["dimensions"])
        finally:
            self.updating = False
