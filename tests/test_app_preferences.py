import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import app_dialogs
from liquid_slicer import parse_import_arguments


class PreferenceTests(unittest.TestCase):
    def test_partial_updates_survive_restart_and_explicit_step_option_wins(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app_dialogs.resin, "STATE", Path(tmp)):
            app_dialogs.save_preferences({"theme": "dark", "step_detail": "fine"})
            app_dialogs.save_preferences({"grid": False})
            prefs = app_dialogs.read_preferences()
            self.assertEqual(prefs, {**app_dialogs.DEFAULTS, "theme": "dark", "step_detail": "fine", "grid": False})
            app_dialogs.save_preferences({"sketchGridEnabled": True, "sketchGridSize": 0.5})
            self.assertEqual(app_dialogs.read_preferences()["sketchGridSize"], 0.5)
            self.assertTrue(app_dialogs.read_preferences()["sketchGridEnabled"])
            self.assertEqual(parse_import_arguments(["a.step"], prefs["step_detail"]).step_detail, "fine")
            self.assertEqual(parse_import_arguments(["--step-detail=draft", "a.step"], prefs["step_detail"]).step_detail, "draft")

    def test_invalid_preferences_fall_back_individually(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app_dialogs.resin, "STATE", Path(tmp)):
            path = Path(tmp) / "preferences.json"
            self.assertEqual(app_dialogs.read_preferences(), app_dialogs.DEFAULTS)
            path.write_text(json.dumps({"theme": [], "step_detail": "invalid", "ruler": "false", "grid": False, "sketchGridEnabled": "true", "sketchGridSize": 3.0}))
            self.assertEqual(app_dialogs.read_preferences(), {**app_dialogs.DEFAULTS, "grid": False})
            path.write_text("{")
            self.assertEqual(app_dialogs.read_preferences(), app_dialogs.DEFAULTS)
