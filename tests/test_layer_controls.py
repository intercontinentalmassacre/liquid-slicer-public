"""A queued report must survive a newer GTK interaction."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
try:
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, Gtk
    from layer_controls import LayerControls
except (ImportError, ValueError):
    Gtk = None


@unittest.skipUnless(Gtk and Gdk.Display.get_default(), "GTK 4 display required")
class LayerControlsTest(unittest.TestCase):
    def test_report_arriving_before_action_acknowledgement(self):
        panel = LayerControls(Mock())
        state = dict(token="job", name="test.ctb", external=False, compact=False, total="", findings=True,
                     buttons={}, tools=True, threshold=None, stats=False, histogram=False, status="", dimensions="")
        panel.sync(dict(revision=0, state=state, report=[]))
        panel.send("measureMask", "click")
        report = [dict(id="islandList", type="select", value="", label="Острова",
                       options=[["", "Острова · 1"], ["0", "Слой 4"]])]
        panel.sync(dict(revision=0, state=state, report=report))
        self.assertFalse(panel.checks.get_visible())
        panel.sync(dict(revision=1, state=state))
        self.assertTrue(panel.checks.get_visible())
        row = panel.controls["islandList"][1]
        self.assertEqual(row.get_subtitle(), "Острова · 1")
        row.set_selected(1)
        action = panel.view.evaluate_javascript.call_args.args[0]
        self.assertIn('"value": "0"', action)
        self.assertIn('"token": "job"', action)
        panel.sync(dict(revision=2, state=None))
        self.assertFalse(panel.get_visible())
        self.assertFalse(panel.analysis.get_visible())

    def test_statistics_keeps_series_until_ack_and_clears_on_exit(self):
        panel = LayerControls(Mock())
        details = dict(peak="0 мм²", last="", index=1, layer="Слой 1 из 1", remaining="",
                       rows=[None, None, None], materialHint="", geometry="Площадь: 0 мм²", note="")
        stats = dict(open=True, metric="area", options=[["area", "Площадь"]], details=details)
        state = dict(token="file", name="file.goo", external=False, compact=True, total="", findings=False,
                     buttons={}, tools=True, threshold=None, stats=stats, histogram=False, status="", dimensions="")
        series = dict(values=[0], unit="мм²", path="M0 68 L800 68", label="Площадь", jump=None)
        panel.send("printStats", "section", True)
        panel.sync(dict(state=state, series=series, revision=0))
        panel.sync(dict(state=state, revision=1))
        chart = panel.statistics.plot
        self.assertTrue(panel.statistics.get_visible())
        self.assertEqual(chart.reading.get_label(), "№ 1 · 0 мм²")
        self.assertFalse(panel.statistics.grid.get_visible())
        chart.do_set_current_value(20)
        self.assertIn('"value": 1', panel.view.evaluate_javascript.call_args.args[0])
        panel.sync(dict(state=None, revision=2))
        self.assertFalse(panel.statistics.get_visible())
        self.assertFalse(chart.values)

    def test_histogram_follows_source_counts_and_shares_level_with_keyboard(self):
        panel = LayerControls(Mock())
        bins = [0] * 256
        bins[0], bins[127], bins[255] = 2, 3, 5
        state = dict(token="goo", name="job.goo", external=True, compact=False, total="", findings=False,
                     buttons={}, tools=True, threshold=None, stats=False, histogram=dict(open=True, bins=bins),
                     status="", dimensions="")
        panel.sync(dict(state=state, revision=0))
        self.assertTrue(panel.histogram.get_visible())
        panel.level.set_value(127)
        self.assertIn("30 %", panel.chart_reading.get_label())
        panel.brightness.key_pressed(None, Gdk.KEY_End, 0, 0)
        self.assertEqual(panel.level.get_value_as_int(), 255)
        self.assertIn("50 %", panel.chart_reading.get_label())
        panel.brightness.key_pressed(None, Gdk.KEY_Right, 0, 0)
        self.assertEqual(panel.level.get_value_as_int(), 255)
        state["histogram"]["bins"] = [0] * 255 + [10]
        panel.sync(dict(state=state, revision=0))
        self.assertIn("100 %", panel.chart_reading.get_label())
        panel.sync(dict(state=None, revision=0))
        self.assertFalse(panel.histogram.get_visible())
        self.assertIsNone(panel.brightness.bins)
        panel.view.evaluate_javascript.assert_not_called()
