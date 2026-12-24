"""Independent SLA preset selection, legacy migration and read-only Prusa import."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
import sla_profiles as profiles


class PresetTests(unittest.TestCase):
    model = "mars5-ultra"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(profiles.editor, "STATE", self.root))

    def test_motion_profile_roundtrip_and_printer_capabilities(self):
        lift = dict(height=3, speed=75, retract=125, height2=2, speed2=150, return2=1, retract2=45)
        motion = [lift, dict(lift, speed=85)]
        row = profiles.profile("prints", "elegoo-mars-3", "Travel", {"motion": motion})
        self.assertEqual(row["motion"], motion)
        for machine in ["mars5-ultra", "voxelab-polaris-5-5", "elegoo-saturn"]:
            with self.assertRaises(ValueError):
                profiles.profile("prints", machine, "Travel", row)
        with self.assertRaises(ValueError):
            profiles.profile("prints", "elegoo-mars-3", "Travel", {"motion": [lift,dict(lift, return2=8)]})

    def test_smooth_edges_default_and_numeric_switch(self):
        disabled = profiles.profile("prints", self.model, "No blur", {})
        self.assertEqual(disabled["smoothEdges"], 0)
        enabled = profiles.profile("prints", self.model, "Blur", {"smoothEdges": 1})
        self.assertIs(type(enabled["smoothEdges"]), int)
        self.assertEqual(enabled["smoothEdges"], 1)
        for invalid in (-1, .5, 2):
            with self.assertRaises(ValueError):
                profiles.profile("prints", self.model, "Bad", {"smoothEdges": invalid})

    def test_migrates_selected_legacy_layer_and_rest(self):
        legacy = profiles.editor.read_profiles()
        new = {**legacy["resins"][0], "name": "Fine", "layer": .025, "transition_layers": 4}
        legacy["resins"].append(new)
        legacy["selected_resins"] = "Fine"
        legacy["printers"][0]["rest"] = 3
        src = json.dumps(legacy)
        (self.root / "profiles.json").write_text(src)
        db = profiles.load()
        chosen = db["chosen"]["prints"][self.model]
        self.assertEqual(next(row["layer"] for row in db["prints"] if row["name"] == chosen), .025)
        self.assertEqual(db["chosen"]["resins"], "Fine")
        self.assertEqual(next(row["rest"] for row in db["resins"] if row["name"] == "Fine"), 3)
        self.assertEqual((self.root / "profiles.json").read_text(), src)

    def test_import_and_selection_are_independent_and_persistent(self):
        job = self.root / "Medium.ini"
        job.write_text("layer_height = 0.08\ngamma_correction = 0.4\nfaded_layers = 3\nsupports_enable = 0\nsupport_tree_type = branching\n"
                       "hollowing_enable = 1\nhollowing_min_thickness = 2.5\nhollowing_quality = 0.7\n")
        material = self.root / "Conjure.ini"
        src = "exposure_time = 3.25\ninitial_layer_height = 0.03\nmaterial_notes = WaitTimeBeforeCure_2\\nBottomWaitTimeBeforeCure_4\n"
        material.write_text(src)
        profiles.import_ini(job, "prints", self.model)
        profiles.import_ini(material, "resins", self.model)
        db = profiles.import_ini(job, "prints", self.model)
        self.assertEqual(next(p for p in db["prints"] if p["name"] == "Medium")["gammaCorrection"], .4)
        self.assertEqual(len([r for r in db["prints"] if r["name"] == "Medium"]), 1)
        self.assertEqual(db["prints"][-1]["mode"], "none")
        self.assertEqual(db["prints"][-1]["supportStyle"], "tree")
        self.assertEqual((db["prints"][-1]["hollow"], db["prints"][-1]["hollowQuality"]), (2.5, .7))
        chosen = profiles.load()["chosen"]
        self.assertEqual([chosen["prints"][self.model], chosen["resins"]], ["Medium", "Conjure"])
        resin = next(r for r in db["resins"] if r["name"] == "Conjure")
        self.assertEqual((resin["firstLayer"], resin["normal"], resin["rest"], resin["bottom_rest"]), (.03, 3.25, 2, 4))
        self.assertEqual(material.read_text(), src)
        with self.assertRaises(ValueError):
            profiles.import_ini(material, "prints", self.model)
        self.assertEqual(profiles.load()["chosen"], chosen)

    def test_support_dimensions_and_material_overrides(self):
        path = self.root / "preset.ini"
        path.write_text("layer_height = 0.05\nsupport_buildplate_only = 1\nsupport_base_height = 1.5\nsupport_head_width = 3\n")
        job = profiles.import_ini(path, "prints", self.model)["prints"][-1]
        self.assertEqual((job["buildPlateOnly"], job["baseHeight"], job["headWidth"]), (1, 1.5, 3))
        path.write_text("exposure_time = 2.5\nmaterial_ow_support_head_penetration = 0\n"
                        "material_ow_support_pillar_diameter = nil\nmaterial_ow_faded_layers = 2\n")
        resin = profiles.import_ini(path, "resins", self.model)["resins"][-1]
        self.assertEqual((resin["owPenetration"], resin["owFaded"], resin["owPillar"]), (0, 2, None))
        self.assertEqual(profiles.load()["prints"][-1], job)
        job.update(raftStyle="honeycomb", raftMargin=0, raftSlope=30, gridOpening=2.5, hollowStems=1,
                   stemMinDiameter=4.5, stemWall=.8, stemDrainSize=1.5)
        profiles.update("prints", self.model, job["name"], job)
        saved = next(p for p in profiles.load()["prints"] if p["name"] == job["name"])
        self.assertEqual((saved["hollowStems"], saved["stemMinDiameter"], saved["stemWall"], saved["stemDrainSize"]),
                         (1, 4.5, .8, 1.5))
        self.assertEqual(
            (saved["raftStyle"], saved["raftMargin"], saved["raftSlope"], saved["gridOpening"]),
            ("honeycomb", 0, 30, 2.5),
        )

    def test_old_saved_print_uses_automatic_dimensions(self):
        db = profiles.initial(profiles.editor.read_profiles())
        for key in ("buildPlateOnly", "baseHeight", "headWidth", "hollowStems", "stemMinDiameter", "stemWall", "stemDrainSize"):
            del db["prints"][0][key]
        (self.root / "sla-profiles.json").write_text(json.dumps(db))
        job = profiles.load()["prints"][0]
        self.assertEqual((job["buildPlateOnly"], job["baseHeight"], job["headWidth"]), (0, None, None))
        self.assertEqual(job["hollowStems"], 0)
        self.assertEqual([job[k] for k in ("stemMinDiameter", "stemWall", "stemDrainSize")], [None] * 3)
        self.assertEqual((job["supportStyle"], job["raftStyle"], job["hollow"], job["autoDrain"], job["bracing"]), ("pillar", "none", 0, 0, 0))

    def test_catalog_upgrade_keeps_device_selection_and_adds_print_presets(self):
        legacy = profiles.editor.read_profiles()
        old_device = {**legacy["printers"][0], "name": "Рабочий принтер", "ip": "192.0.2.3"}
        legacy["printers"] = [old_device]
        legacy["selected_printers"] = old_device["name"]
        (self.root / "profiles.json").write_text(json.dumps(legacy))
        old_sla = profiles.initial(legacy)
        old_sla["prints"] = [p for p in old_sla["prints"] if p["model"] == self.model]
        old_sla["chosen"]["prints"] = {self.model: old_sla["prints"][0]["name"]}
        (self.root / "sla-profiles.json").write_text(json.dumps(old_sla))
        db = profiles.load()
        self.assertEqual(db["selected_printers"], old_device["name"])
        self.assertEqual(db["printers"][0], old_device)
        self.assertEqual({p["model"] for p in db["prints"]}, set(profiles.editor.MACHINES))
        profiles.editor.choose_printer("Elegoo Saturn 4 Ultra 16K")
        self.assertEqual(profiles.load()["selected_printers"], "Elegoo Saturn 4 Ultra 16K")
        self.assertEqual(profiles.load()["chosen"]["resins"], db["chosen"]["resins"])

    def test_resin_appearance_round_trip(self):
        legacy = profiles.profile("resins", None, "Original", {})
        self.assertEqual((legacy["resinColor"], legacy["resinClear"]), ("#9cd6d4", False))
        profiles.update("resins", None, "Amber", {"resinColor": "#EF9020", "resinClear": True})
        row = next(r for r in profiles.load()["resins"] if r["name"] == "Amber")
        self.assertEqual((row["resinColor"], row["resinClear"]), ("#ef9020", True))
        for invalid in ({"resinColor": "black"}, {"resinClear": "false"}):
            with self.assertRaises(ValueError):
                profiles.update("resins", None, "Amber", invalid)

    def test_palette_keeps_variants_and_selects_without_overwriting_recipe(self):
        opaque = {"resinColor": "#dd8800", "resinClear": False}
        clear = {**opaque, "resinClear": True}
        original = profiles.profile("resins", None, "Amber", opaque)
        self.assertEqual(original["resinPalette"], [opaque])
        profiles.update("resins", None, "Amber", {**clear, "normal": 4, "resinPalette": [opaque, clear, opaque]})
        profiles.update("resins", None, "Amber", appearance=opaque)
        row, = [p for p in profiles.load()["resins"] if p["name"] == "Amber"]
        self.assertEqual(row["resinPalette"], [opaque, clear])
        self.assertFalse(row["resinClear"])
        self.assertEqual(row["normal"], 4)
        for invalid in ({"resinColor": "#000000", "resinClear": False}, {**opaque, "resinClear": 0}):
            with self.assertRaises(ValueError):
                profiles.update("resins", None, "Amber", appearance=invalid)
        profiles.update("resins", None, "Amber", {**row, "resinPalette": [opaque]})
        with self.assertRaises(ValueError):
            profiles.update("resins", None, "Amber", appearance=clear)

    def test_palette_names_follow_variants_across_rename_and_selection(self):
        opaque = {"resinColor": "#dd8800", "resinClear": False}
        clear = {**opaque, "resinClear": True}
        palette = [{**opaque, "colorName": "  Охра  "}, clear]
        profiles.update("resins", None, "Amber", {**opaque, "resinPalette": palette})
        db = profiles.update("resins", None, "Amber", appearance=clear)
        row = next(p for p in db["resins"] if p["name"] == "Amber")
        self.assertEqual(row["resinPalette"], [{**opaque, "colorName": "Охра"}, clear])
        row["resinPalette"][0]["colorName"] = "Золото"
        row["resinPalette"][1]["colorName"] = "Янтарь"
        profiles.update("resins", None, "Amber", row)
        profiles.update("resins", None, "Amber", appearance=opaque)
        saved = next(p for p in profiles.load()["resins"] if p["name"] == "Amber")
        self.assertEqual(saved["resinPalette"], [{**opaque, "colorName": "Золото"}, {**clear, "colorName": "Янтарь"}])
        self.assertFalse(saved["resinClear"])
        for label in (False, "a" * 81, "a\nb"):
            with self.assertRaises(ValueError):
                profiles.profile("resins", None, "Amber", {"resinPalette": [{**clear, "colorName": label}]})

    def test_global_resin_update_survives_device_switch(self):
        profiles.update("resins", None, "Shared", {"normal": 3.7})
        db = profiles.load()
        self.assertEqual(db["chosen"]["resins"], "Shared")
        self.assertNotIn("model", next(r for r in db["resins"] if r["name"] == "Shared"))
        profiles.editor.choose_printer("Elegoo Saturn 4 Ultra 16K")
        self.assertEqual(profiles.load()["chosen"]["resins"], "Shared")

    def test_migrates_conflicting_names_and_preserves_active_selection(self):
        legacy = profiles.editor.read_profiles()
        active = profiles.editor.MODELS[1]
        legacy["selected_printers"] = next(p["name"] for p in legacy["printers"] if p["model"] == active)
        (self.root / "profiles.json").write_text(json.dumps(legacy))
        db = profiles.initial(legacy)
        db["resins"] = [{"name": "Same", "model": self.model, "normal": 2.1},
                        {"name": "Same", "model": active, "normal": 4.2},
                        {"name": "Same", "model": profiles.editor.MODELS[2], "normal": 2.1}]
        db["chosen"]["resins"] = {self.model: "Same", active: "Same"}
        (self.root / "sla-profiles.json").write_text(json.dumps(db))
        migrated = profiles.load()
        same = [r for r in migrated["resins"] if r["name"].startswith("Same")]
        self.assertEqual(len(same), 2)
        self.assertEqual(next(r["normal"] for r in same if r["name"] == migrated["chosen"]["resins"]), 4.2)
        profiles.update("resins", None, migrated["chosen"]["resins"])
        self.assertEqual(profiles.load()["resins"], migrated["resins"])

    def test_first_read_persists_migration_before_device_change(self):
        legacy = profiles.editor.read_profiles()
        legacy["selected_printers"] = legacy["printers"][0]["name"]
        (self.root / "profiles.json").write_text(json.dumps(legacy))
        db = profiles.initial(legacy)
        other = legacy["printers"][1]
        db["resins"] = [{"name": "Current", "model": self.model, "normal": 2.3},
                        {"name": "Other", "model": other["model"], "normal": 4.6}]
        db["chosen"]["resins"] = {self.model: "Current", other["model"]: "Other"}
        (self.root / "sla-profiles.json").write_text(json.dumps(db))
        self.assertEqual(profiles.load()["chosen"]["resins"], "Current")
        profiles.editor.choose_printer(other["name"])
        self.assertEqual(profiles.load()["chosen"]["resins"], "Current")
        self.assertEqual(json.loads((self.root / "sla-profiles.json").read_text())["version"], 2)

    def test_factory_catalog_stays_live_and_selection_does_not_materialize_it(self):
        original = profiles.profile("resins", None, "Factory regression", {"normal": 2.4})
        corrected = {**original, "normal": 3.1}
        with patch.object(profiles, "_factory_resins", return_value=[original]):
            db = profiles.update("resins", None, original["name"])
            saved = json.loads((self.root / "sla-profiles.json").read_text())
            self.assertNotIn(original, saved["resins"])
            self.assertIn(original, db["resins"])
        with patch.object(profiles, "_factory_resins", return_value=[corrected]):
            db = profiles.load()
            self.assertEqual(db["chosen"]["resins"], original["name"])
            self.assertIn(corrected, db["resins"])
            profiles.update("resins", None, original["name"], {**corrected, "normal": 4.2})
            self.assertEqual(next(r["normal"] for r in profiles.load()["resins"]
                                  if r["name"] == original["name"]), 4.2)
        with patch.object(profiles, "_factory_resins", return_value=[original]):
            self.assertEqual(next(r["normal"] for r in profiles.load()["resins"]
                                  if r["name"] == original["name"]), 4.2)

    def test_legacy_custom_named_like_factory_and_unmodified_save(self):
        factory = profiles.profile("resins", None, "Factory", {"normal": 2, "reference": "0.05 mm", "source": "catalog"})
        old = profiles.initial(profiles.editor.read_profiles())
        old["resins"] = [{"model": self.model, "name": "Factory", "normal": 3}]
        old["chosen"]["resins"] = {self.model: "Factory"}
        path = self.root / "sla-profiles.json"
        path.write_text(json.dumps(old))
        with patch.object(profiles, "_factory_resins", return_value=[factory]):
            db = profiles.load()
            chosen = db["chosen"]["resins"]
            self.assertNotEqual(chosen, "Factory")
            self.assertEqual(next(r["normal"] for r in db["resins"] if r["name"] == chosen), 3)
            self.assertIn(factory, db["resins"])
            profiles.update("resins", None, "Factory", {"normal": 2})
            self.assertNotIn("Factory", [row["name"] for row in json.loads(path.read_text())["resins"]])

    def test_v2_does_not_repeat_legacy_migration(self):
        # Global v2 entries need validation, not old per-device conflict migration.
        db = profiles.load()
        db["resins"] = [profiles.profile("resins", None, "V2 custom", {"normal": 4.1})]
        db["chosen"]["resins"] = "V2 custom"
        (self.root / "sla-profiles.json").write_text(json.dumps({k: db[k] for k in ("version", "prints", "resins", "chosen")}))
        with patch.object(profiles, "_global_resins", side_effect=AssertionError("legacy migration")):
            self.assertEqual(profiles.load()["chosen"]["resins"], "V2 custom")
