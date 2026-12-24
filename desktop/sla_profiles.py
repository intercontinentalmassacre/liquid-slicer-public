"""Independent desktop print and material presets. Prusa INIs are read-only."""
import configparser
from platform_files import lock_exclusive
import json
import re
from pathlib import Path

import resin_editor as editor
from build_plate import layout_options

# Default, minimum, maximum. Counts and density of contact points are integers.
PRINT = {
    "layer": (.05, .01, .2), "gammaCorrection": (1., 0, 1), "smoothEdges": (0, 0, 1), "transition_layers": (6, 0, 100),
    "aaBlur": (0, 0, 8), "aaMin": (0, 0, 255), "aaMax": (255, 0, 255),
    "shrinkage": (0., 0, 20), "timeCalibration": (0., -300, 300),
    **{f"batchAngle{axis}": (None, -360., 360.) for axis in "XYZ"},
    "batchScale": (None, .01, 10000), "batchOrient": (0,0,1), "batchArrange": (1,0,1), "batchProject": (1,0,1),
    "supportDensity": (100, 1, 10000), "pillarDiameter": (1., .1, 15),
    "diameter": (.4, .1, 2), "elevation": (7., 0, 100), "penetration": (.12, 0, 5),
    "supportClearance": (0., 0, 30), "maxTipOffset": (0., 0, 30),
    "baseDiameter": (0., 0, 30), "buildPlateOnly": (0, 0, 1), "cavitySupports": (0, 0, 1), "cavitySpacing": (4., 1, 30),
    "profileLowerContactShape": (0, 0, 3), "profileLowerContactDiameter": (.5, .1, 5),
    "profileLowerContactDepth": (.12, 0, 5), "profileLowerContactCount": (1, 1, 8),
    "baseHeight": (None, 0., 30.), "headWidth": (None, 0., 20.),
    "raftThickness": (1., .1, 10), "raftMargin": (1., 0, 50),
    "raftSlope": (45., 10, 80), "raftArea": (100., 1, 500), "gridOpening": (2., .1, 20), "gridSpacing": (1., .1, 10),
    "hollow": (0., 0, 20), "hollowQuality": (.5, 0, 1), "cavityClose": (0., 0, 20),
    "bakeCavityPitch": (5., 1, 30), "bakeCavityMain": (0, 0, 1), "bakeCavityPlugs": (1, 0, 1),
    "cellWeb": (None, .05, 29.99), "cellGateStart": (0., 0, 1000),
    "cellGateDiameter": (1.5, .2, 20), "cellGateSpacing": (4., .2, 1000),
    "drainDiameter": (2., .2, 20), "drainDepth": (6., .1, 50), "plugClearance": (.15, 0, 10), "autoDrain": (0, 0, 1),
    "drainSides": (20, 0, 20), "drainCustomSides": (5, 3, 64),
    "drainRotation": (0., -360, 360), "drainTip": (None, .2, 20), "drainThrough": (0, 0, 1),
    "drainLimitDepth": (0, 0, 1),
    "stemMinDiameter": (None, .2, 100.), "stemWall": (None, .1, 50.), "stemDrainSize": (None, .2, 50.),
    "bracing": (0, 0, 1), "hollowStems": (0, 0, 1),
    "braceDiameter": (None, .1, 15), "braceStartHeight": (None, 0., 300),
    "braceXyInterval": (None, .5, 100), "braceZInterval": (None, .5, 100),
}
MATERIAL = {
    "outer_compensation": (0., -5., 5.), "hole_compensation": (0., -5., 5.),
    "bottom_outer_compensation": (None, -5., 5.), "bottom_hole_compensation": (None, -5., 5.),
    "firstLayer": (0., 0, .2), "normal": (2.5, 1, 120), "bottom": (45., 1, 300), "bottom_layers": (6, 1, 100),
    "rest": (1., 0, 120), "bottom_rest": (2., 0, 120), "materialDensity": (1.1, .01, 10),
    "bottleVolume": (1000., 1, 100000), "bottleCost": (0., 0, 10000000),
}
# Empty material overrides inherit the selected print profile, even after switching it.
OVERRIDES = {"owDensity": "supportDensity", "owPillar": "pillarDiameter", "owContact": "diameter",
             "owPenetration": "penetration", "owHeadWidth": "headWidth", "owFaded": "transition_layers"}
SCHEMAS = {"prints": PRINT, "resins": MATERIAL}
PRUSA = {
    "prints": {"layer_height": "layer", "gamma_correction": "gammaCorrection", "faded_layers": "transition_layers",
               "support_points_density_relative": "supportDensity", "support_head_front_diameter": "diameter",
               "support_pillar_diameter": "pillarDiameter", "support_object_elevation": "elevation",
               "support_buildplate_only": "buildPlateOnly", "support_base_height": "baseHeight",
               "support_head_width": "headWidth", "support_head_penetration": "penetration", "support_base_diameter": "baseDiameter"},
    "resins": {"initial_layer_height": "firstLayer", "exposure_time": "normal", "initial_exposure_time": "bottom",
               "material_density": "materialDensity", "bottle_volume": "bottleVolume", "bottle_cost": "bottleCost"},
}


def resin_appearance(color, clear):
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Цвет смолы должен быть в формате #RRGGBB.")
    if not isinstance(clear, bool):
        raise ValueError("Проверьте параметр прозрачности смолы.")
    return {"resinColor": color.lower(), "resinClear": clear}


def profile(kind, model, name, data):
    name = name.strip()
    if (kind == "prints" and model not in editor.MODELS) or not name.isprintable() or chr(92) in name or not 1 <= len(name) <= 80:
        raise ValueError("Проверьте имя профиля и принтер.")
    row = {"name": name}
    if kind == "prints":
        row["model"] = model
    if kind == "prints" and "aaBlur" not in data:
        data = {**data, "aaBlur": data.get("smoothEdges", 0)}
    fields = SCHEMAS[kind]
    if kind == "resins":
        fields = {**fields, **{key: PRINT[target] for key, target in OVERRIDES.items()}}
    for key, (default, low, high) in fields.items():
        optional = default is None or key in OVERRIDES
        if key in ("bottom_rest", "rest"):
            default = MATERIAL[key][0]
        raw = data.get(key, None if optional else default)
        if optional and raw is None:
            row[key] = None
            continue
        value = float(raw)
        if not low <= value <= high or (isinstance(default, int) and not value.is_integer()):
            raise ValueError(f"Параметр {key} должен быть в диапазоне {low}–{high}.")
        row[key] = int(value) if isinstance(default, int) else value
    if kind == "resins" and 0 < row["firstLayer"] < .01:
        raise ValueError("Высота первого слоя должна быть от 0,01 до 0,2 мм или 0 для обычной высоты.")
    if kind == "prints":
        row.update(layout_options(data))
        row["bakeCavityMode"] = data.get("bakeCavityMode") or "closed"
        if row["bakeCavityMode"] not in ("closed", "open", "lattice", "grid", "honeycomb", "outer"):
            raise ValueError("Неизвестный режим запекания полости.")
        row["batchMesh"] = data.get("batchMesh") or "none"
        if row["batchMesh"] not in ("none", "stl", "obj", "3mf"):
            raise ValueError("Выберите формат сетки STL, OBJ или 3MF.")
        row["batchScope"] = data.get("batchScope") or "active"
        if row["batchScope"] not in ("active", "all"):
            raise ValueError("Выберите столы для подготовки.")
        if row["drainSides"] not in (0, 3, 4, 6, 8, 20):
            raise ValueError("Проверьте форму дренажа.")
        row["supportStyle"] = data.get("supportStyle") or "pillar"
        if row["supportStyle"] not in ("pillar", "tree"):
            raise ValueError("Неверная форма опор.")
        row["raftStyle"] = data.get("raftStyle") or "none"
        if row["raftStyle"] not in ("none", "grid", "honeycomb", "plate", "linear"):
            raise ValueError("Неверный тип подложки.")
        row["mode"] = data.get("mode", "auto")
        if row["mode"] not in ("auto", "manual", "none") or row["diameter"] > row["pillarDiameter"]:
            raise ValueError("Проверьте режим опор и диаметры контакта и стойки.")
        if data.get("motion") is not None:
            row["motion"] = editor.checked_motion(data["motion"],model)
        if data.get("adaptiveLift") is not None:
            row["adaptiveLift"] = editor.checked_adaptive_lift(data["adaptiveLift"], model, row.get("motion"))
        if row["aaMin"] > row["aaMax"]:
            raise ValueError("Нижняя граница полутонов выше верхней.")
        row["modelDoseProfiles"] = editor.checked_model_doses(data.get("modelDoseProfiles", []))
        row["layerRules"] = editor.checked_layer_rules(data.get("layerRules", []))
        row["supportPasses"] = editor.checked_support_passes(data.get("supportPasses", []), row["pillarDiameter"])
    if kind == "resins":
        active = resin_appearance(data.get("resinColor", "#9cd6d4"), data.get("resinClear", False))
        palette = data.get("resinPalette", [])
        if not isinstance(palette, list):
            raise ValueError("Проверьте палитру смолы.")
        colors = {}
        for entry in palette:
            if not isinstance(entry, dict):
                raise ValueError("Проверьте цвет в палитре.")
            appearance = resin_appearance(entry.get("resinColor"), entry.get("resinClear"))
            label = entry.get("colorName", "")
            if not isinstance(label, str):
                raise ValueError("Введите название цвета текстом.")
            label = label.strip()
            if len(label) > 80 or (label and not label.isprintable()):
                raise ValueError("Название цвета должно содержать до 80 печатных символов.")
            key = (appearance["resinColor"], appearance["resinClear"])
            variant = colors.setdefault(key, appearance)
            if label:
                variant["colorName"] = label
        colors.setdefault((active["resinColor"], active["resinClear"]), active)
        row.update(active, resinPalette=list(colors.values()))
        for key in ("source", "reference"):
            if data.get(key):
                row[key] = data[key]
    return row


def initial(legacy):
    db = {"prints": [], "resins": [], "chosen": {"prints": {}, "resins": {}}}
    for model in editor.MODELS:
        printer = next((p for p in legacy["printers"] if p["model"] == model and p["name"] == legacy.get("selected_printers")),
                       next((p for p in legacy["printers"] if p["model"] == model), {}))
        rows = [p for p in legacy["resins"] if p["model"] == model]
        for old in rows:
            row = profile("resins", model, old["name"], {**printer, **old})
            db["resins"].append({**row, "model": model})
            if model not in db["chosen"]["resins"] or old["name"] == legacy.get("selected_resins"):
                db["chosen"]["resins"][model] = old["name"]
        for old in rows or [{}]:
            # Older versions stored layer height and transition count with each resin.
            name = f'{old.get("layer", .05):g} мм · {old.get("transition_layers", 6)} переходных'
            preset = profile("prints", model, name, old)
            if preset not in db["prints"]:
                db["prints"].append(preset)
            if model not in db["chosen"]["prints"] or old.get("name") == legacy.get("selected_resins"):
                db["chosen"]["prints"][model] = name
    return db


def _global_resins(rows, chosen, legacy):
    active = next((p["model"] for p in legacy["printers"] if p["name"] == legacy.get("selected_printers")), legacy["printers"][0]["model"])
    selected = chosen.get(active) if isinstance(chosen, dict) else chosen
    first = next((r for r in rows if r["name"] == selected and r.get("model", active) == active), None)
    result = []
    recipes = []
    selected_name = None
    for old in ([first] if first else []) + [r for r in rows if r is not first]:
        row = profile("resins", old.get("model"), old["name"], old)
        if row in recipes:
            continue
        recipes.append(dict(row))
        name = row["name"]
        if any(r["name"] == name for r in result):
            row["name"] = f'{name[:55]} ({old.get("model", "2")})'[:80]
            suffix = 2
            while any(r["name"] == row["name"] for r in result):
                row["name"] = f"{name[:70]} ({suffix})"
                suffix += 1
        result.append(row)
        if old is first:
            selected_name = row["name"]
    return result, selected_name or (selected if selected in {r["name"] for r in result} else None)


def _factory_resins():
    catalog = Path(__file__).with_name("resins.json")
    items = json.loads(catalog.read_text(encoding="utf-8")) if catalog.exists() else []
    return [profile("resins", None, item["name"], item) for item in items]


def _factory_values(row, factory):
    return all(row.get(key) == value for key, value in factory.items() if key not in ("reference", "source"))


def _save(db):
    # Bundled recipes remain live defaults; the state file stores only overrides.
    factory = _factory_resins()
    saved = {k: db[k] for k in ("version", "prints", "resins", "chosen")}
    saved["resins"] = [row for row in db["resins"] if row not in factory]
    editor.atomic_json(editor.STATE / "sla-profiles.json", saved)


def _load():
    legacy = editor.read_profiles()
    path = editor.STATE / "sla-profiles.json"
    defaults = initial(legacy)
    presets = json.loads(path.read_text()) if path.is_file() else defaults
    present = {p["model"] for p in presets["prints"]}
    presets["prints"].extend(p for p in defaults["prints"] if p["model"] not in present)
    for model, name in defaults["chosen"]["prints"].items():
        presets["chosen"]["prints"].setdefault(model, name)
    presets["prints"] = [profile("prints", r["model"], r["name"], r) for r in presets["prints"]]
    migrated = presets.get("version") != 2
    factories = {row["name"]: row for row in _factory_resins()}
    if migrated:
        old_models = {row.get("model") for row in presets["resins"]}
        presets["resins"].extend(row for row in defaults["resins"] if row["model"] not in old_models)
        rows, selected = _global_resins(presets["resins"], presets["chosen"]["resins"], legacy)
        names = {row["name"] for row in rows} | factories.keys()
        for i, row in enumerate(rows):
            name = row["name"]
            if name not in factories:
                continue
            if _factory_values(row, factories[name]):
                rows[i] = factories[name]
                continue
            variant = f"{name[:70]} (свой)"
            suffix = 2
            while variant in names:
                variant = f"{name[:64]} (свой {suffix})"
                suffix += 1
            row["name"] = variant
            names.add(variant)
            if selected == name:
                selected = variant
    else:
        rows = [profile("resins", None, row["name"], row) for row in presets["resins"]]
        selected = presets["chosen"]["resins"]
    names = {row["name"] for row in rows}
    rows.extend(row for name, row in factories.items() if name not in names)
    presets["resins"] = rows
    presets["chosen"]["resins"] = selected if selected in {row["name"] for row in rows} else (rows[0]["name"] if rows else "")
    presets["version"] = 2
    if migrated:
        _save(presets)
    return {**legacy, **presets}


def load():
    editor.STATE.mkdir(parents=True, exist_ok=True)
    with (editor.STATE / ".sla-profiles.lock").open("a") as lock:
        lock_exclusive(lock)
        return _load()


def update(kind, model, name, data=None, imported=False, appearance=None):
    if kind not in SCHEMAS or (kind == "prints" and model not in editor.MODELS):
        raise ValueError("Неизвестный профиль.")
    editor.STATE.mkdir(parents=True, exist_ok=True)
    with (editor.STATE / ".sla-profiles.lock").open("a") as lock:
        lock_exclusive(lock)
        db = _load()
        existing = {p["name"]: p for p in db[kind] if kind == "resins" or p["model"] == model}
        if data is not None:
            row = profile(kind, model, name, data)
            name = row["name"]
            if kind == "resins" and not imported:
                factory = next((item for item in _factory_resins() if item["name"] == name), None)
                if factory:
                    # Keep catalog attribution when only the visual palette was customized.
                    variant = {**factory, **{k: row[k] for k in ("resinColor", "resinClear", "resinPalette")}}
                    if _factory_values(row, variant):
                        row = variant
            suffix = 2
            while imported and row["name"] in existing and row != existing[row["name"]]:
                row["name"] = f"{name[:72]} ({suffix})"
                suffix += 1
            name = row["name"]
            db[kind] = [p for p in db[kind] if not (p["name"] == name and (kind == "resins" or p["model"] == model))] + [row]
        elif name not in existing:
            raise ValueError("Профиль не найден.")
        elif kind == "resins" and appearance is not None:
            if not isinstance(appearance, dict):
                raise ValueError("Проверьте выбранный цвет смолы.")
            color = resin_appearance(appearance.get("resinColor"), appearance.get("resinClear"))
            if not any(entry["resinColor"] == color["resinColor"] and entry["resinClear"] == color["resinClear"]
                       for entry in existing[name]["resinPalette"]):
                raise ValueError("Этот цвет больше не входит в профиль смолы.")
            existing[name].update(color)
        if kind == "resins":
            db["chosen"][kind] = name
        else:
            db["chosen"][kind][model] = name
        _save(db)
    return db


def import_ini(path, kind, model):
    path = Path(path)
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string("[preset]\n" + path.read_text(encoding="utf-8-sig"))
    p = ini["preset"]
    if p.get("inherits", "").strip():
        raise ValueError("Для импорта сохраните полный профиль PrusaSlicer с параметрами родительского профиля.")
    signature = "layer_height" if kind == "prints" else "exposure_time"
    if signature not in p:
        raise ValueError("Файл не содержит параметров этой вкладки. Выберите отдельный SLA-профиль PrusaSlicer.")
    data = {dst: p[src] for src, dst in PRUSA[kind].items() if src in p and p[src] != "nil"}
    if kind == "prints":
        data["mode"] = "none" if p.get("supports_enable") == "0" else "auto"
        data["supportStyle"] = "tree" if p.get("support_tree_type", "").startswith("branching") else "pillar"
        data["hollow"] = p.get("hollowing_min_thickness", "2") if p.get("hollowing_enable") == "1" else "0"
        data["hollowQuality"] = p.get("hollowing_quality", ".5")
    else:
        print_sources = {field: source for source, field in PRUSA["prints"].items()}
        for key, target in OVERRIDES.items():
            value = p.get("material_ow_" + print_sources[target], "nil")
            if value != "nil":
                data[key] = value
        notes = p.get("material_notes", "").replace(r"\n", "\n")
        for source, key in [("WaitTimeBeforeCure", "rest"), ("BottomWaitTimeBeforeCure", "bottom_rest"),
                            ("BottomLayerCount", "bottom_layers")]:
            hit = re.search(r"^" + source + r"_([\d.]+)\s*$", notes, re.MULTILINE)
            if hit:
                data[key] = hit.group(1)
    key = "sla_print_settings_id" if kind == "prints" else "sla_material_settings_id"
    return update(kind, model, p.get(key) or path.stem, data, imported=True)
