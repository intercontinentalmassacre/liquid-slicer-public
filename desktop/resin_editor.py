import base64
from bisect import bisect_right
from platform_files import ENGINE_NAME, lock_exclusive
import hashlib
import json
import os
from contextlib import contextmanager, nullcontext
from datetime import datetime
from ipaddress import IPv4Address
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import threading
from uuid import uuid4

import numpy as np
from build_plate import cavity_args, direction_basis, placed_cavity_blocks

APP = Path(__file__).resolve().parent
STATE = Path(os.environ.get("LIQUID_SLICER_STATE_DIR") or Path.home() / ".local/share/liquid-slicer")
OUTPUT = Path(os.environ.get("LIQUID_SLICER_OUTPUT_DIR") or Path.home() / "Liquid Slicer")
FACET = np.dtype([("normal", "<f4", 3), ("vertices", "<f4", (3, 3)), ("attribute", "<u2")])


def checked_adaptive_lift(value, model, motion):
    machine = MACHINES[model]
    limits = {"area": (.01, 100), "extra_height": (.01, 100), "speed_percent": (1, 100)}
    if (not machine.get("lift") or machine.get("format") == "fdg" or machine.get("ctb_version") == 3
            or not isinstance(value, dict) or value.keys() != limits.keys()
            or any(type(value[k]) not in (float, int) or not lo <= value[k] <= hi for k, (lo, hi) in limits.items())):
        raise ValueError("Проверьте площадь, дополнительный подъём и скорость для CTB v4 / GOO.")
    height, speed = ((motion[1]["height"], motion[1]["speed"]) if motion is not None
                     else (machine["lift"]["height"][1], machine["lift"]["speed"][1]))
    if height + value["extra_height"] > 100 or speed * value["speed_percent"] / 100 < .01:
        raise ValueError("Адаптивный цикл выходит за диапазон хода или скорости.")
    return value


def checked_screen_gain(grid):
    if (not isinstance(grid, list) or not 1 <= len(grid) <= 64
            or not isinstance(grid[0], list) or not 1 <= len(grid[0]) <= 64
            or any(not isinstance(row, list) or len(row) != len(grid[0])
                   or any(type(v) is not int or not 1 <= v <= 100 for v in row) for row in grid)):
        raise ValueError("Карта экрана требует прямоугольную матрицу до 64×64 со значениями 1–100 %.")
    return grid


def checked_motion(rows, model):
    machine = MACHINES[model]
    if not machine.get("lift") or not isinstance(rows,list) or len(rows) != 2:
        raise ValueError("Проверьте профиль движения принтера.")
    limits = {"height": (.01,100), "speed": (.01,2000), "retract": (.01,2000),
              "height2": (0,100), "speed2": (0,2000), "return2": (0,200), "retract2": (0,2000),
              "after_cure": (0,120), "after_lift": (0,120)}
    basic = {"height","speed","retract"}
    extended = machine.get("format") != "fdg" and machine.get("ctb_version") != 3
    for row in rows:
        if (not isinstance(row, dict) or not basic <= row.keys() <= limits.keys()
                or any(type(v) not in (int,float) or not low <= v <= high
                       for k,v in row.items() for low,high in [limits[k]])
                or not extended and any(row.get(k,0) for k in limits.keys()-basic)
                or row.get("return2",0) > row["height"]+row.get("height2",0)
                or any(row.get(d,0)>0 and row.get(s,0)<.01 for d,s in [("height2","speed2"),("return2","retract2")])):
            raise ValueError("Проверьте расстояния, паузы и скорости платформы.")
    if machine.get("format") == "fdg" and rows[0]["retract"] != rows[1]["retract"]:
        raise ValueError("Для FDG задайте общую скорость возврата.")
    return rows


def checked_model_doses(rows):
    from build_plate import checked_model_dose

    if not isinstance(rows, list):
        raise ValueError("Проверьте список профилей дозы.")
    profiles = {}
    for row in rows:
        row = checked_model_dose(row)
        name = row["name"]
        if name in profiles:
            raise ValueError(f"Профиль дозы «{name}» уже есть в списке.")
        profiles[name] = {**row, "name": name}
    return list(profiles.values())


def checked_layer_rules(rules):
    if not isinstance(rules, list):
        raise ValueError("Проверьте список диапазонов слоёв.")
    for r in rules:
        if (not isinstance(r, dict) or set(r) != {"kind", "min", "max", "exposure", "rest"}
                or r["kind"] not in ("area", "height")
                or any(type(r[k]) not in (int, float) or not np.isfinite(r[k]) for k in ("min", "max", "exposure", "rest"))
                or not 0 <= r["min"] < r["max"] or r["kind"] == "area" and r["max"] > 100
                or not 1 <= r["exposure"] <= 120 or not 0 <= r["rest"] <= 120):
            raise ValueError("Проверьте условие, границы, экспозицию и паузу диапазона.")
    return rules


def checked_support_passes(passes, pillar):
    if not isinstance(passes, list):
        raise ValueError("Проверьте список проходов автоопор.")
    required = {"target", "density", "diameter"}
    dimensions = {"angle": (0, 90), "pillarDiameter": (.1, 15), "penetration": (0, 5),
                  "supportClearance": (0, 30), "maxTipOffset": (0, 30),
                  "baseDiameter": (0, 30), "baseHeight": (0, 30), "headWidth": (0, 20)}
    flags = {"buildPlateOnly", "bracing"}
    allowed = required | dimensions.keys() | flags | {"profile", "supportStyle"}
    for index, row in enumerate(passes, 1):
        if (not isinstance(row, dict) or not required <= row.keys() <= allowed
                or row["target"] not in ("overhangs", "islands", "both")
                or type(row["density"]) is not int or not 1 <= row["density"] <= 10000
                or type(row["diameter"]) not in (int, float) or not .1 <= row["diameter"] <= 2
                or row.get("supportStyle", "pillar") not in ("pillar", "tree")
                or not isinstance(row.get("profile", ""), str)
                or any(type(row[key]) is not bool for key in flags & row.keys())):
            raise ValueError(f"Проход {index}. Проверьте профиль, участок и плотность опор.")
        for key in dimensions.keys() & row.keys():
            value = row[key]
            lo, hi = dimensions[key]
            if value is None and key in ("baseHeight", "headWidth"):
                continue
            if type(value) not in (int, float) or not lo <= value <= hi:
                raise ValueError(f"Проход {index}. Проверьте угол и размеры опор.")
        if row["diameter"] > row.get("pillarDiameter", pillar):
            raise ValueError(f"Проход {index}. Диаметр контакта не должен превышать диаметр стойки.")
        if row.get("supportStyle") == "tree" and row.get("headWidth") is not None and row["headWidth"] <= .01:
            raise ValueError(f"Проход {index}. Для дерева длина наконечника должна быть больше 0,01 мм.")
    return [row.copy() for row in passes]


def write_stl(path, xyz, faces):
    with path.open("xb") as stream:
        stream.write(bytes(80) + struct.pack("<I", len(faces)))
        for start in range(0, len(faces), 32768):
            tri = xyz[faces[start:start + 32768]]
            facet = np.zeros(len(tri), dtype=FACET)
            facet["vertices"] = tri
            facet["normal"] = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            stream.write(facet.tobytes())


def valid_contact_override(extra):
    if not extra:
        return True
    if len(extra) not in (1, 5, 6) or any(type(n) not in (int, float) for n in extra):
        return False
    tip = extra[0]
    if not (.1 <= tip <= 2 or len(extra) >= 5 and tip == 0):
        return False
    if len(extra) == 1:
        return True
    shape, diameter, depth, count = extra[1:5]
    if len(extra) == 6:
        stem = extra[5]
        if stem != 0 and not max(.1, tip) <= stem <= 15:
            return False
        if shape == diameter == depth == count == 0:
            return True
    return shape in (1, 2, 3) and .1 <= diameter <= 5 and 0 <= depth <= 5 and count in range(1, 9)


def contact_positions(xyz, faces, contacts):
    if not isinstance(contacts, list) or not contacts:
        raise ValueError("Поставьте хотя бы одну точку опоры на модели.")
    result = []
    for point in contacts:
        face, u, v, *override = point
        if not valid_contact_override(override):
            raise ValueError("Проверьте размеры верхнего контакта, нижнего контакта и ствола стойки.")
        if (type(face) is not int or not 0 <= face < len(faces) or
                not (0 <= u <= 1 and 0 <= v <= 1 and u + v <= 1.000001)):
            raise ValueError("Точка опоры не принадлежит выбранной грани.")
        a, b, c = xyz[faces[face]]
        position = a.astype(float) * (1 - u - v) + b.astype(float) * u + c.astype(float) * v
        result.append(np.append(position, override) if override else position)
    return result


def surface_marks(xyz, faces, contacts):
    """Recover barycentrics against the original STL winding, including flipped shells."""
    if not contacts:
        return []
    import trimesh
    indices, positions = zip(*(row[:2] for row in contacts))
    triangles = xyz[faces[np.asarray(indices)]].astype(float)
    positions = np.asarray(positions)
    with np.errstate(divide="ignore", invalid="ignore"):
        weights = trimesh.triangles.points_to_barycentric(triangles, positions, method="cross")
    # An island minimum can be a vertex on a degenerate triangle.
    bad = ~np.isfinite(weights).all(axis=1)
    if bad.any():
        corners = np.linalg.norm(triangles[bad] - positions[bad, None], axis=2).argmin(axis=1)
        weights[bad] = np.eye(3)[corners]
    weights = weights.clip(0, 1)
    weights /= weights.sum(axis=1, keepdims=True)
    return [[face, float(u), float(v), *row[2:]] for face, (_, u, v), row in zip(indices, weights, contacts)]


def valid_drain_direction(values):
    return (len(values) == 3 and all(type(x) in (float, int) and abs(x) <= 1e12 for x in values)
            and any(values))


def checked_drain_geometry(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("Проверьте форму дренажного отверстия.")
    sides, rotation = value.get("sides", 20), value.get("rotation", 0)
    tip, through = value.get("tip_diameter"), value.get("through", False)
    limit_depth = value.get("limit_depth", False)
    if (type(sides) is not int or not 3 <= sides <= 64
            or type(rotation) not in (int, float) or not -360 <= rotation <= 360
            or tip is not None and (type(tip) not in (int, float) or not .2 <= tip <= 20)
            or type(through) is not bool or type(limit_depth) is not bool):
        raise ValueError("Проверьте форму дренажного отверстия.")
    return dict(sides=sides, rotation=rotation, tip_diameter=tip, through=through, limit_depth=limit_depth)


def drain_data(xyz, faces, holes, part_faces=None, geometry=None):
    # Face ranges preserve the original mesh and its saved face IDs.
    counts = tuple(part_faces) if part_faces is not None else (len(faces),)
    if any(type(n) is not int or n <= 0 for n in counts) or sum(counts) != len(faces):
        raise ValueError("Некорректные границы деталей.")
    ends = []
    for count in counts:
        ends.append((ends[-1] if ends else 0) + count)
    signs = {}
    result = []
    shape = checked_drain_geometry(geometry)
    for point in holes:
        face, u, v, *direction = point
        if (type(face) is not int or not 0 <= face < len(faces) or
                not (0 <= u <= 1 and 0 <= v <= 1 and u + v <= 1.000001)):
            raise ValueError("Точка дренажа не принадлежит выбранной грани.")
        part = bisect_right(ends, face)
        if part not in signs:
            first = ends[part - 1] if part else 0
            # Bound temporary storage and use a local origin for stable sums.
            origin = xyz[faces[first, 0]].astype(np.float64)
            volume = 0.0
            for start in range(first, ends[part], 32768):
                tri = xyz[faces[start:min(start + 32768, ends[part])]].astype(np.float64)
                tri -= origin
                volume += float(np.einsum("ij,ij->i", tri[:, 0],
                                          np.cross(tri[:, 1], tri[:, 2])).sum())
            signs[part] = -1 if volume > 0 else 1
        triangle = xyz[faces[face]].astype(float)
        a, b, c = triangle
        p = a * (1 - u - v) + b * u + c * v
        normal = np.cross(b - a, c - a)
        length = float(np.linalg.norm(normal))
        if length < 1e-9:
            raise ValueError("Не удалось определить нормаль для дренажа.")
        inward = signs[part]
        drain = {"point": p.tolist(), "normal": (normal * (inward / length)).tolist()}
        if direction:
            if not valid_drain_direction(direction):
                raise ValueError("Некорректное направление дренажа.")
            axis = np.asarray(direction) @ direction_basis(triangle)
            axis /= np.linalg.norm(axis)
            cosine = float(np.dot(axis, drain["normal"]))
            if not .01 <= cosine <= 1.000001:
                raise ValueError("Для дренажа по виду поверните модель внешней стороной к камере.")
            drain.update(normal=axis.tolist(), slope=float(np.sqrt(max(0, 1-cosine*cosine)) / cosine))
        if len(counts) > 1:
            drain["part"] = part
        result.append(drain | shape)
    return result


def fitted_drain_cutter(cutter, clearance, diameter, mark):
    """Inset every profile edge by the requested clearance, in the plane of its section."""
    import manifold3d as mf

    if clearance == 0:
        return cutter
    if mark is None:
        mark = {"normal": [0., 0., -1.]}
    axis = np.asarray(mark["normal"], dtype=float)
    axis /= np.linalg.norm(axis)
    sides = mark.get("sides", 20)
    tip = mark.get("tip_diameter")
    if sides == 20 and tip in (None, diameter):
        if not 0 < clearance < diameter/2:
            raise ValueError("Зазор пробки должен быть меньше радиуса сливного отверстия.")
        linear = np.eye(3) - (2*clearance/diameter)*(np.eye(3)-np.outer(axis, axis))
        center = np.asarray(cutter.bounding_box()).reshape(2, 3).mean(axis=0)
        return cutter.transform(np.column_stack((linear, center-linear @ center)))
    mesh = cutter.to_mesh64()
    points = mesh.vert_properties[:, :3].copy()
    # End caps can be asymmetric around the world AABB when a polygon is rotated.
    # Recover each exact cap's centre from its equal-radius ring.
    axial = points @ axis
    inset = clearance if sides == 20 else clearance / np.cos(np.pi/sides)
    radii = diameter/2, (tip or diameter)/2
    if not 0 < inset < min(radii):
        raise ValueError("Посадочный зазор слишком велик для формы отверстия.")
    for cap, radius in zip((axial.min(), axial.max()), radii, strict=True):
        ring = np.abs(axial-cap) < 1e-5
        center = points[ring].mean(axis=0)
        points[ring] -= (points[ring]-center) * (inset/radius)
    fitted = mf.Mesh64(np.ascontiguousarray(points), np.array(mesh.tri_verts, dtype=np.uint64, copy=True, order="C"))
    return mf.Manifold(fitted)


def drilled_preview(xyz, faces, counts, vertices, triangles, layout, *, plug=False, clearance=0., diameter=None, axis=None, mark=None):
    """Subtract the slicer's cavity and drain solids from their owning parts."""
    import manifold3d as mf

    if mark is None and axis is not None:
        mark = {"normal": axis}

    def compact(points, indices):
        used, local = np.unique(indices, return_inverse=True)
        return points[used], local.reshape(-1, 3)

    def solid(points, indices):
        points, indices = compact(points, indices)
        mesh = mf.Mesh64(np.ascontiguousarray(points, dtype=np.float64),
                         np.ascontiguousarray(indices, dtype=np.uint64))
        mesh.merge()
        body = mf.Manifold(mesh)
        if body.volume() < 0:
            mesh = mf.Mesh64(points.astype(np.float64), np.ascontiguousarray(indices[:, ::-1], dtype=np.uint64))
            mesh.merge()
            body = mf.Manifold(mesh)
        return body

    cutters = [[] for _ in counts]
    offset = sum(layout["shells"])
    for owner, count in layout["cutters"]:
        cutter = solid(vertices, triangles[offset:offset+count, ::-1])
        owners = range(len(counts)) if owner is None else (owner,)
        for i in owners:
            cutters[i].append(cutter)
        offset += count

    chunks, indices, replaced, failed = [], [], [], []
    first = shell_first = vertex_count = face_count = 0
    for i, (count, shell_count) in enumerate(zip(counts, layout["shells"], strict=True)):
        shell = triangles[shell_first:shell_first+shell_count]
        surface = None
        if cutters[i]:
            solids = [solid(xyz, faces[first:first+count]), *cutters[i]]
            if plug:
                material = solids[0] - solid(vertices, shell[:, ::-1]) if shell_count else solids[0]
                body = material ^ fitted_drain_cutter(cutters[i][0], clearance, diameter, mark)
                if body.status() != mf.Error.NoError or body.is_empty() or body.volume() <= 0:
                    raise ValueError("Не удалось извлечь пробку. Проверьте отверстие и сетку модели.")
                mesh = body.to_mesh64()
                return mesh.vert_properties[:, :3], mesh.tri_verts
            if shell_count:
                solids.append(solid(vertices, shell[:, ::-1]))
            body = mf.Manifold.batch_boolean(solids, mf.OpType.Subtract)
            if body.status() == mf.Error.NoError:
                mesh = body.to_mesh64()
                surface = (mesh.vert_properties[:, :3], mesh.tri_verts)
                replaced.append([first, first+count, face_count, face_count+len(mesh.tri_verts)])
            else:
                failed.append(i+1)
        points, local = surface if surface is not None else compact(vertices, shell)
        chunks.append(points)
        indices.append(local.astype("<u4") + vertex_count)
        vertex_count += len(points)
        face_count += len(local)
        first += count
        shell_first += shell_count
    return np.concatenate(chunks).astype("<f4", copy=False), np.concatenate(indices), replaced, failed


MACHINES = json.loads(Path(__file__).with_name("printers.json").read_text(encoding="utf-8"))
# The chooser and the active printer inspector display the same codec variant.
for machine in MACHINES.values():
    extension = machine.get("format", "ctb")
    machine["needs_ctb_key"] = bool(machine.get("dual_format") or
                                    (extension == "ctb" and not machine.get("ctb_version")))
    if machine.get("dual_format"):
        machine["format_label"] = "GOO / CTB v4"
    elif extension == "ctb":
        version = machine.get("ctb_version")
        machine["format_label"] = f"CTB v{version}" if version else "Encrypted CTB v4"
    else:
        machine["format_label"] = {"fdg": "FDG v2", "goo": "GOO V3.0", "gktwo.ctb": "GKtwo CTB v4"}.get(extension, extension.upper())
MODELS = tuple(MACHINES)
DEFAULTS = {
    "printers": [{"name": {"mars5-ultra": "Мой Mars 5 Ultra", "saturn4-ultra12k": "Saturn 4 Ultra 12K"}.get(key, m["name"]),
                  "model": key, "ip": "192.168.1.77" if key == "mars5-ultra" else "",
                  "rest": m["before"][1], "bottom_rest": m["before"][0]} for key, m in MACHINES.items()],
    "resins": [{"name": "Conjure Standard", "model": MODELS[0], "layer": .05, "normal": 2.5, "bottom": 45, "bottom_layers": 6, "transition_layers": 6}],
}


def read_profiles():
    path = STATE / "profiles.json"
    if not path.exists():
        return json.loads(json.dumps(DEFAULTS))
    with path.open(encoding="utf-8") as src:
        db = json.load(src)
    present = {row["model"] for row in db["printers"]}
    names = {row["name"] for row in db["printers"]}
    for default in DEFAULTS["printers"]:
        if default["model"] in present:
            continue
        name = default["name"]
        while name in names:
            name += " ·"
        db["printers"].append({**default, "name": name})
        names.add(name)
    return db


XY_COMPENSATION = ("outer_compensation", "hole_compensation", "bottom_outer_compensation", "bottom_hole_compensation")


def output_format(model, requested=None):
    machine = MACHINES[model]
    default = machine.get("format", "ctb")
    if requested is None or requested == default:
        return default
    if machine.get("dual_format") and requested == "ctb":
        return requested
    raise ValueError("Этот принтер не поддерживает выбранный формат.")


def checked_profile(kind, data):
    name = data["name"].strip()
    if (not 1 <= len(name) <= 80 or not name.isprintable() or chr(92) in name or
            (kind == "printers" and data.get("model") not in MODELS)):
        raise ValueError("Проверьте имя профиля и модель принтера.")
    result = {"name": name}
    if kind == "printers":
        result["model"] = data["model"]
        fmt = output_format(data["model"], data.get("outputFormat"))
        if MACHINES[data["model"]].get("dual_format"):
            result["outputFormat"] = fmt
        result["ip"] = str(IPv4Address(data["ip"])) if data["ip"] else ""
        if data.get("screenGain") is not None:
            result["screenGain"] = checked_screen_gain(data["screenGain"])
        limits = {"rest": (0,120), "bottom_rest": (0,120)}
    elif kind == "resins":
        limits = {"layer": (.01,.2), "normal": (1,120), "bottom": (1,300),
                  "bottom_layers": (1,100), "transition_layers": (0,100)}
        for key in XY_COMPENSATION:
            if data.get(key) is not None:
                limits[key] = (-5, 5)
    else:
        raise ValueError("Неизвестный тип профиля.")
    for k, (low, high) in limits.items():
        v = float(data[k])
        if not low <= v <= high or (k.endswith("_layers") and not v.is_integer()):
            raise ValueError("Недопустимое значение параметра: " + k)
        result[k] = int(v) if k.endswith("_layers") else v
    return result


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / (uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as dest:
            json.dump(value, dest, ensure_ascii=False, indent=2)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)



def contact_file(name, xyz, faces):
    digest = hashlib.sha256(name.encode())
    digest.update(struct.pack("<QQ", len(xyz), len(faces)))
    digest.update(memoryview(xyz).cast("B"))
    digest.update(memoryview(faces).cast("B"))
    return STATE / ".support-points" / (digest.hexdigest() + ".json")


def choose_printer(name):
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / ".profiles.lock").open("a") as lock:
        lock_exclusive(lock)
        db = read_profiles()
        selected = next((p for p in db["printers"] if p["name"] == name), None)
        if selected is None:
            raise ValueError("Профиль принтера не найден.")
        db["selected_printers"] = name
        atomic_json(STATE / "profiles.json", db)
        return selected["model"]


def save_profile(kind, data):
    profile = checked_profile(kind, data)
    if kind == "resins":  # profiles.json uses the original per-machine format.
        if data.get("model") not in MODELS:
            raise ValueError("Неизвестный принтер.")
        profile["model"] = data["model"]
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / ".profiles.lock").open("a") as lock:
        lock_exclusive(lock)
        db = read_profiles()
        db[kind] = [p for p in db[kind] if not (p["name"] == profile["name"] and
                    (kind == "printers" or p["model"] == profile["model"]))]
        db[kind].append(profile)
        db["selected_" + kind] = profile["name"]
        atomic_json(STATE / "profiles.json", db)
    return db


@contextmanager
def job_directory():
    STATE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STATE) as directory:
        yield Path(directory)


class JobCancelled(Exception):
    pass


def check_cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise JobCancelled("Подготовка партии отменена.")


CTB_KEY_ENV = "LIQUID_SLICER_CTB_KEY_FILE"


def ctb_key_path(model):
    # Local-only references: never put paths or key bytes in projects or profiles.
    if not MACHINES.get(model, {}).get("needs_ctb_key"):
        return None
    try:
        value = json.loads((STATE / "ctb-keys" / (model + ".json")).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return None
    return value if isinstance(value, str) and value else None


def valid_key_file(path):
    try:
        return bool(path and Path(path).is_file() and Path(path).stat().st_size == 32 and os.access(path, os.R_OK))
    except (OSError, ValueError):
        return False


def set_ctb_key(model, path):
    if not MACHINES.get(model, {}).get("needs_ctb_key"):
        raise ValueError("Для этого принтера ключ CTB не требуется.")
    directory = STATE / "ctb-keys"
    ref = directory / (model + ".json")
    if path is None:
        ref.unlink(missing_ok=True)
        return
    if not valid_key_file(path):
        raise ValueError("Выберите доступный двоичный файл ключа CTB размером ровно 32 байта.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_json(ref, str(Path(path).absolute()))


def ctb_key_status(model):
    saved = ctb_key_path(model)
    path = saved or os.environ.get(CTB_KEY_ENV)
    return dict(model=model, saved=bool(saved), available=valid_key_file(path), configured=bool(path))


def engine_env(model):
    # Each worker receives its own model's path, including parallel queue jobs.
    path = ctb_key_path(model)
    return {**os.environ, CTB_KEY_ENV: path} if path else None


def run_job(args, report, *, cancel=None):
    check_cancelled(cancel)
    command = [APP / ENGINE_NAME, *map(str, args)]
    model = command[command.index("--printer") + 1] if "--printer" in command else None
    with subprocess.Popen(command, env=engine_env(model), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as proc:
        finished = threading.Event()

        def stop_engine():
            while not finished.wait(.1):
                if cancel.is_set():
                    try:
                        proc.terminate()
                        if not finished.wait(2):
                            proc.kill()
                    except ProcessLookupError:
                        pass
                    return

        if cancel is not None:
            threading.Thread(target=stop_engine, daemon=True).start()
        try:
            tail = []
            for line in proc.stdout:
                if text := line.strip():
                    report(text)
                    tail = (tail + [text])[-4:]
            code = proc.wait()
            if code:
                check_cancelled(cancel)
                raise RuntimeError("\n".join(tail) or "Обработка задания прервана.")
            return tail[-1] if tail else "Готово"
        finally:
            finished.set()


class ResinEditor:
    instance_id = None
    busy = False
    result = None
    scene = None
    support_mesh = None
    drain_mesh = None
    plate_offset = (0.0, 0.0)

    @staticmethod
    def read_support_mesh(path):
        import trimesh

        mesh = trimesh.load_mesh(path, file_type="stl", process=False)
        # STL facets arrive in file order. Vertex welding rewrites each index in
        # place, preserving face rows for both the drain and support view reports.
        mesh.merge_vertices()
        return np.ascontiguousarray(mesh.vertices, dtype="<f4"), np.ascontiguousarray(mesh.faces, dtype="<u4")

    def prepare_drain_part(self, xyz, faces, marks, owner, shells, wall, quality, diameter, depth, spacing, auto_drain, *, plug=False, clearance=0., close=0., blocks=None):
        with job_directory() as tmp:
            path = tmp / "drains.json"
            path.write_text(json.dumps(marks))
            args = ["prepare-drains", tmp, "--drains", path, "--drain-diameter", diameter,
                    "--drain-depth", depth]
            blocks = blocks or []
            key = (wall, quality, close, blocks)
            cached = shells.get(owner)
            through = any(mark.get("through") for mark in marks)
            if through or wall and (spacing or cached is None or cached[0] != key):
                source = tmp / "part.stl"
                write_stl(source, xyz, faces)
                args.extend(["--model", source, "--hollow", wall, "--hollow-quality", quality])
                args.extend(cavity_args(close, blocks))
            if spacing:
                args.extend(["--cavity-supports", "--cavity-spacing", spacing])
                if auto_drain:
                    args.append("--auto-drain")
            sizes = json.loads(run_job(args, lambda _: None))
            lattice = self.read_support_mesh(tmp / "lattice.stl") if spacing else None
            if not sizes:
                return None, lattice
            vertices, triangles = self.read_support_mesh(tmp / "cutters.stl")
            shell_faces = 0
            if wall:
                if (tmp / "shell.stl").exists():
                    shells[owner] = (key, self.read_support_mesh(tmp / "shell.stl"))
                inner_vertices, inner_faces = shells[owner][1]
                shell_faces = len(inner_faces)
                triangles = np.concatenate((inner_faces, triangles + len(inner_vertices)))
                vertices = np.concatenate((inner_vertices, vertices))
        layout = {"shells": [shell_faces], "cutters": [(0, n) for n in sizes]}
        if plug:
            return drilled_preview(xyz, faces, [len(faces)], vertices, triangles, layout, plug=True,
                                   clearance=clearance, diameter=diameter, mark=marks[0])
        v, f, _, failed = drilled_preview(xyz, faces, [len(faces)], vertices, triangles, layout)
        if failed:
            raise ValueError(f"Не удалось построить дренаж детали {owner+1}. Проверьте её сетку.")
        return (v, f), lattice

    def prepare_drains(self, message):
        scene = self.scene
        reply = {"drainRevision": message["revision"], "scene": message["token"]}
        if not scene or scene[0] != message["token"]:
            self.post_message(reply)
            return
        counts = tuple(len(p.faces) for p in self.parts)
        walls = [p.settings.get("hollow", message["wall"]) for p in self.parts]
        parts = self.parts
        spacings = [p.settings.get("cavitySpacing", message.get("spacing")) for p in self.parts]
        if getattr(self, "_drain_scene", None) != scene[0]:
            self._drain_scene, self._drain_shells = scene[0], {}
        shells = self._drain_shells

        def work():
            try:
                xyz, faces = scene[2:4]
                diameter, depth, quality = (float(message[k]) for k in ("diameter", "depth", "quality"))
                close = float(message.get("close", 0))
                marks = drain_data(xyz, faces, message["marks"], counts, message.get("drainGeometry"))
                groups = {}
                for mark in marks:
                    groups.setdefault(mark.get("part", 0), []).append(mark)
                vertices, triangles, drilled = [], [], []
                rods, rod_indices, lattice_parts = [], [], []
                first = nv = nf = rod_vertices = 0
                for owner, count in enumerate(counts):
                    end = first + count
                    wall = float(walls[owner])
                    spacing = spacings[owner] if wall else None
                    if owner in groups or spacing:
                        if not (wall == 0 or .1 <= wall <= 20) or not 0 <= quality <= 1:
                            raise ValueError("Проверьте толщину и качество полости.")
                        # The native invocation receives one part, in the same coordinate frame as the plate.
                        local_marks = [{**mark, "part": 0} for mark in groups.get(owner, [])]
                        surface, lattice = self.prepare_drain_part(
                            xyz, faces[first:end], local_marks, owner, shells, wall, quality, diameter, depth,
                            spacing, message.get("autoDrain", False), close=close,
                            blocks=placed_cavity_blocks(parts[owner], parts[owner].settings.get("cavityBlocks", [])))
                        if surface is not None:
                            v, f = surface
                            vertices.append(v)
                            triangles.append(f + nv)
                            drilled.append([first, end, nf, nf + len(f)])
                            nv += len(v)
                            nf += len(f)
                        if lattice is not None and len(lattice[1]):
                            v, f = lattice
                            rods.append(v)
                            rod_indices.append(f + rod_vertices)
                            rod_vertices += len(v)
                            lattice_parts.append([first, end])
                    first = end
                token = uuid4().hex
                if vertices or rods:
                    # Each of the two meshes keeps local indices for the renderer.
                    v = np.concatenate(vertices + rods)
                    f = np.concatenate(triangles + rod_indices)
                    self.drain_mesh = (token, v, f)
                    reply.update(token=token, vertices=v.nbytes, faces=f.nbytes)
                else:
                    reply.update(vertices=0, faces=0)
                reply.update(drilledParts=drilled, cavityVertices=nv, cavityFaces=nf, latticeParts=lattice_parts)
            except Exception as error:
                reply["error"] = str(error)
            self.post_message(reply)

        threading.Thread(target=work, daemon=True).start()

    def send_chunk(self, message, buffers):
        stream = message["stream"]
        raw = memoryview(buffers[("vertices", "faces").index(stream)]).cast("B")
        offset = int(message["offset"])
        if not 0 <= offset < len(raw):
            raise ValueError("Некорректное смещение сетки.")
        self.post_message({"chunk": base64.b64encode(raw[offset:offset+384*1024]).decode("ascii"),
                           "offset": offset, "stream": stream, "token": message["token"]})

    def slice_data(self, message, name, xyz, faces, part_faces, part_settings):
        return message, name, xyz, faces, part_faces, part_settings, self.plate_offset, getattr(self, "parts", []), True

    def slice_work(self, cmd, message, name, xyz, faces, part_faces, part_settings, offset, source_parts, geometry, *, export=None, batch_mesh=None, cancel=None, raft_floor=None):
        device = checked_profile("printers", message["device"])
        calibrations = {part.get("calibration") for part in part_settings}
        if cmd == "slice" and calibrations - {None}:
            if len(calibrations) != 1:
                raise ValueError("Разместите калибровочные образцы отдельно от остальных моделей.")
            message = {**message, "mode": "none",
                       "drains": [], "autoDrain": False, "cavitySupports": False, "layerRules": [],
                       "resin": {**message["resin"], **dict.fromkeys(XY_COMPENSATION, 0),
                                 "shrinkage": 0, "hollow": 0}}
        resin = checked_profile("resins", message["resin"])
        smooth_edges = message["resin"].get("smoothEdges", 0)
        if type(smooth_edges) not in (int, float) or smooth_edges not in (0, 1):
            raise ValueError("Проверьте настройку сглаживания контуров.")
        gamma = float(message["resin"].get("gammaCorrection", 1))
        if not 0 <= gamma <= 1:
            raise ValueError("Гамма сглаживания должна быть от 0 до 1.")
        raster = message["resin"]
        blur = raster.get("aaBlur", int(smooth_edges))
        low, high = raster.get("aaMin", 0), raster.get("aaMax", 255)
        shrinkage = raster.get("shrinkage", 0)
        time_calibration = raster.get("timeCalibration", 0)
        if (any(type(v) is not int for v in (blur, low, high)) or not 0 <= blur <= 8
                or not 0 <= low <= high <= 255 or not 0 <= shrinkage <= 20
                or not -300 <= time_calibration <= 300):
            raise ValueError("Проверьте границы полутонов, размытие, усадку и поправку времени.")
        native_parts = []
        for i, settings in enumerate(part_settings):
            row = settings.copy()
            if row.get("cavityBlocks"):
                row["cavityBlocks"] = placed_cavity_blocks(source_parts[i], row["cavityBlocks"])
            row.pop("calibration", None)
            row.pop("cavityBlockFrame", None)
            assigned = row.pop("doseProfile", None)
            if assigned and cmd == "slice":
                if output_format(device["model"], device.get("outputFormat")) not in ("ctb", "gktwo.ctb"):
                    raise ValueError("Профили дозы моделей доступны для CTB-принтеров.")
                row["dose"] = assigned
            native_parts.append(row)
        hollow = float(message["resin"].get("hollow") or 0)
        hollow_quality = float(message["resin"].get("hollowQuality", .5))
        close_args = cavity_args(float(message["resin"].get("cavityClose", 0)), [])
        if not (hollow == 0 or .1 <= hollow <= 20) or not 0 <= hollow_quality <= 1:
            raise ValueError("Проверьте толщину и качество полости.")
        drains = message.get("drains") or []
        drain_diameter = float(message.get("drainDiameter") or 2)
        drain_depth = float(message.get("drainDepth") or 6)
        if not .2 <= drain_diameter <= 20 or not .1 <= drain_depth <= 50:
            raise ValueError("Проверьте диаметр и глубину дренажа.")
        measuring_raft = raft_floor is not None
        walls = [0 if measuring_raft else s.get("hollow", hollow) for s in part_settings]
        auto_drain = bool(message.get("autoDrain")) and any(walls)
        profile_spacing = message.get("cavitySpacing", 4) if message.get("cavitySupports") else 0
        cavity_supports = any(wall and s.get("cavitySpacing", profile_spacing)
                              for wall, s in zip(walls, part_settings))
        use_drains = cmd == "slice" or cavity_supports or export is not None
        if use_drains and drains:
            drain_points = drain_data(xyz, faces, drains, part_faces, message.get("drainGeometry"))
            for drain in drain_points:
                wall = walls[drain.get("part", 0)]
                if (not drain.get("through") or drain.get("limit_depth")) and drain_depth <= wall:
                    raise ValueError("Глубина дренажа должна быть больше толщины стенки.")
        else:
            drain_points = []
        printer = device["model"]
        mode = message["mode"]
        if mode not in ("auto", "manual", "none"):
            raise ValueError("Неизвестный режим поддержек.")
        passes = checked_support_passes(message.get("supportPasses", []),
                                        float(message.get("pillarDiameter", 1))) if mode == "auto" else []
        points = contact_positions(xyz, faces, message["points"]) if mode == "manual" else []
        if mode == "manual" and not len(points):
            raise ValueError("Добавьте ручные точки на модели для печати или выберите другой режим опор.")
        ends = np.cumsum(part_faces)

        def part_tip(mark):
            return part_settings[bisect_right(ends, mark[0])].get("diameter")

        links, branch_marks = [], []
        straight = message.get("supportStyle", "pillar") == "pillar"
        if mode == "manual":
            from support_links import checked_links, engine_links
            checked = checked_links(message.get("supportLinks", []), len(faces), message["points"])
            links = engine_links(checked,
                                 message["points"], lambda mark: contact_positions(xyz, faces, [mark])[0].tolist(),
                                 part_tip)
            if links and not straight:
                raise ValueError("Ручные связи доступны для прямых стоек.")
        if points and any("diameter" in s for s in part_settings):
            for i, mark in enumerate(message["points"]):
                tip = part_tip(mark)
                if tip is not None and len(points[i]) == 3:
                    points[i] = np.append(points[i], tip)
                elif tip is not None and len(points[i]) >= 8 and points[i][3] == 0:
                    points[i][3] = tip
        diameter = float(message.get("diameter", .6 if mode == "manual" else .4))
        if mode != "none" and not .1 <= diameter <= 2:
            raise ValueError("Диаметр контакта должен быть от 0,1 до 2 мм.")
        if geometry and links:
            branch_tip = min(diameter, float(message.get("pillarDiameter", 1)) * .5)
            branch_marks = [
                [*raw["source"], link.get("contact_diameter", branch_tip)]
                for raw, link in zip(checked, links)
                if link["kind"] == "branch"
            ]
        stem = re.sub(r"[^\w-]+", "-", name).strip("-")[:48] or "Model"
        extension = output_format(printer, device.get("outputFormat"))
        output = OUTPUT / f"{stem}_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:6]}.{extension}"
        offset_x, offset_y = offset
        if export is not None:
            local_center = (xyz[:, :2].min(axis=0) + xyz[:, :2].max(axis=0)) / 2
            offset_x += float(local_center[0])
            offset_y += float(local_center[1])
        mesh_path = output.with_suffix("." + batch_mesh) if batch_mesh else None

        def save_prepared(destination, extension, separate, floor, support_path, cavity_path, drain_map):
            from model_export import save
            import trimesh

            shift = [*offset, -floor]
            outer_faces, outer_vertices = faces, xyz
            if any(walls) or drain_points:
                cavity_vertices, cavity_faces = self.read_support_mesh(cavity_path)
                if drain_points or auto_drain:
                    cavity_vertices, cavity_faces, replaced, failed = drilled_preview(
                        xyz, faces, part_faces, cavity_vertices, cavity_faces, json.loads(drain_map.read_text()))
                    if failed:
                        raise ValueError("Не удалось построить сетку дренажных отверстий для экспорта.")
                    keep = np.ones(len(faces), dtype=bool)
                    for first, end, *_ in replaced:
                        keep[first:end] = False
                    outer_faces = faces[keep]
                outer_faces = np.concatenate((outer_faces, cavity_faces + len(xyz)))
                outer_vertices = np.concatenate((xyz, cavity_vertices))
            model = trimesh.Trimesh(outer_vertices + shift, outer_faces, process=False)
            support = None
            if mode != "none" or cavity_supports:
                vertices, triangles = self.read_support_mesh(support_path)
                if len(triangles):
                    support = trimesh.Trimesh(vertices + shift, triangles, process=False)
            if export is not None and support is None:
                raise ValueError("Для выбранных моделей не построены опоры.")
            check_cancelled(cancel)
            return save(destination, extension, model, support, separate)

        def work(report):
            check_cancelled(cancel)
            mesh_result = {}
            stage = tempfile.TemporaryDirectory(prefix=".batch-", dir=output.parent) if cancel is not None and cmd == "slice" else nullcontext()
            with job_directory() as tmp, stage as staging:
                engine_output = Path(staging)/output.name if staging else output
                source = tmp / "model.stl"
                support_path = tmp / "supports.stl"
                support_view_path = tmp / "support-view.json"
                cavity_path = tmp / "cavities.stl"
                drain_map = tmp / "drain-preview.json"
                write_stl(source, xyz, faces)
                if measuring_raft:
                    raft_report = tmp / "raft-layout.json"
                    args = ["preview", source, tmp, "--floor-z", raft_floor, "--raft-report", raft_report]
                elif export is not None:
                    args = ["preview", source, tmp, "--floor-z", export["floor"]]
                    if any(walls) or drain_points:
                        args.extend(["--cavity-mesh", cavity_path])
                        if drain_points or auto_drain:
                            args.extend(["--drain-preview", drain_map])
                elif cmd == "preview":
                    if mode == "none" and not cavity_supports:
                        raise ValueError("Выберите автоматические или ручные поддержки.")
                    args = ["preview", source, tmp]
                else:
                    rules = checked_layer_rules(message.get("layerRules", []))
                    island_report = tmp / "islands.json"
                    args = ["slice", source, engine_output, "--gamma-correction", gamma, "--island-report", island_report]
                    motion = message.get("motion")
                    if motion is not None:
                        args.extend(["--motion", json.dumps(checked_motion(motion, printer))])
                    if message.get("adaptiveLift") is not None:
                        args.extend(["--adaptive-lift", json.dumps(checked_adaptive_lift(message["adaptiveLift"], printer, motion))])
                    if device.get("screenGain") is not None:
                        screen = tmp / "screen-gain.json"
                        screen.write_text(json.dumps(device["screenGain"]), encoding="utf-8")
                        args.extend(["--screen-gain", screen])
                    if rules:
                        args.extend(["--layer-rules", json.dumps(rules)])
                    if (any(walls) or drain_points) and (geometry or mesh_path):
                        args.extend(["--cavity-mesh", cavity_path])
                        if drain_points or auto_drain:
                            args.extend(["--drain-preview", drain_map])
                    if (geometry or mesh_path) and (mode != "none" or cavity_supports):
                        args.extend(["--support-mesh", support_path])
                    for key in XY_COMPENSATION:
                        if key in resin:
                            args.extend(["--" + key.replace("_", "-"), resin[key]])
                if cmd == "slice":
                    args.extend(["--aa-blur", blur, "--aa-min", low, "--aa-max", high,
                                 "--shrinkage", shrinkage, "--time-calibration", time_calibration])
                if geometry and not measuring_raft and export is None and (mode != "none" or cavity_supports):
                    args.extend(["--support-view-report", support_view_path])
                if len(part_faces) > 1:
                    args.extend(["--part-faces", ",".join(map(str, part_faces))])
                if message.get("_raftUnits") and mode != "none" and message.get("raftStyle", "none") != "none":
                    units, contact_units = message["_raftUnits"]
                    args.extend(["--raft-units", ",".join(map(str, units))])
                    if contact_units and mode == "manual":
                        args.extend(["--raft-contact-units", ",".join(map(str, contact_units))])
                    if message.get("_raftOverlap"):
                        args.append("--allow-raft-overlap")
                if any(native_parts):
                    settings_path = tmp / "part-settings.json"
                    settings_path.write_text(json.dumps(native_parts), encoding="utf-8")
                    args.extend(["--part-settings", settings_path])
                args.extend(["--printer", printer, "--material-name", resin["name"]])
                for k in ("layer","normal","bottom","bottom_layers","transition_layers"):
                    args.extend(["--" + k.replace("_", "-"), resin[k]])
                args.extend(["--rest",device["rest"],"--bottom-rest",device["bottom_rest"]])
                if any(walls):
                    args.extend(["--hollow", hollow, "--hollow-quality", hollow_quality, *close_args])
                if drain_points:
                    drains_path = tmp / "drains.json"
                    drains_path.write_text(json.dumps(drain_points))
                    args.extend(["--drains", drains_path, "--drain-depth", drain_depth])
                if auto_drain and use_drains:
                    args.append("--auto-drain")
                if drain_points or (auto_drain and use_drains):
                    args.extend(["--drain-diameter", drain_diameter])
                if offset_x or offset_y:
                    args.extend(["--offset-x", offset_x, "--offset-y", offset_y])
                if mode != "none":
                    args.extend(["--supports", "--pillar-diameter", message.get("pillarDiameter", 1),
                                 "--contact-diameter", diameter])
                    for key, option in [("supportClearance", "--support-clearance"),
                                        ("maxTipOffset", "--max-tip-offset")]:
                        value = message.get(key)
                        if value is not None:
                            if type(value) not in (int, float) or not 0 <= value <= 30:
                                raise ValueError(f"Параметр {key} должен быть от 0 до 30 мм.")
                            args.extend([option, value])
                    if mode == "auto":
                        args.extend(["--support-density", message.get("supportDensity", 100)])
                        if geometry:
                            args.extend(["--contact-report", tmp / "auto-contacts.json"])
                        if passes:
                            passes_path = tmp / "support-passes.json"
                            passes_path.write_text(json.dumps(passes), encoding="utf-8")
                            args.extend(["--support-passes", passes_path])
                if profile_spacing and cavity_supports:
                    args.extend(["--cavity-supports", "--cavity-spacing", profile_spacing])
                if message.get("buildPlateOnly"):
                    args.append("--build-plate-only")
                if message.get("bracing") and mode != "none":
                    args.append("--bracing")
                if mode != "none":
                    for key, option in [("braceDiameter", "brace-diameter"), ("braceStartHeight", "brace-start-height"),
                                        ("braceXyInterval", "brace-xy-interval"), ("braceZInterval", "brace-z-interval")]:
                        if message.get(key) is not None:
                            args.extend(["--" + option, message[key]])
                if message.get("hollowStems") and mode != "none":
                    args.append("--hollow-stems")
                    for key, option in [("stemMinDiameter", "stem-min-diameter"), ("stemWall", "stem-wall"),
                                        ("stemDrainSize", "stem-drain-size")]:
                        if message.get(key) is not None:
                            args.extend(["--" + option, message[key]])
                for key, option in [("baseHeight","base-height"), ("headWidth","head-width"), ("firstLayer","first-layer"), ("elevation","elevation"),("penetration","penetration"),
                                    ("baseDiameter","base-diameter"),("supportStyle","support-style"),("raftStyle","raft-style"),
                                    ("raftThickness","raft-thickness"),("raftMargin","raft-margin"),("raftSlope","raft-slope"),("raftArea","raft-area"),
                                    ("gridOpening","grid-opening"),
                                    ("gridSpacing","grid-spacing"),("materialDensity","material-density"),
                                    ("bottleVolume","bottle-volume"),("bottleCost","bottle-cost")]:
                    if key in message:
                        args.extend(["--" + option, message[key]])
                lower_shape = message.get("profileLowerContactShape", 0)
                if mode != "none" and straight and lower_shape:
                    shapes = {1: "cylinder", 2: "cone", 3: "ball"}
                    if lower_shape not in shapes:
                        raise ValueError("Неверная форма нижнего контакта.")
                    args.extend(["--lower-contact-shape", shapes[lower_shape]])
                    for key, option in [("profileLowerContactDiameter", "lower-contact-diameter"),
                                        ("profileLowerContactDepth", "lower-contact-depth"),
                                        ("profileLowerContactCount", "lower-contact-count")]:
                        if key in message:
                            args.extend(["--" + option, message[key]])
                if mode == "manual":
                    contacts = Path(tmp) / "contacts.json"
                    contacts.write_text(json.dumps([p.tolist() for p in points]))
                    args.extend(["--contacts", contacts])
                    if links:
                        links_path = tmp / "support-links.json"
                        links_path.write_text(json.dumps(links))
                        args.extend(["--support-links", links_path])
                    if geometry:
                        args.extend(["--contact-report", tmp / "manual-contacts.json"])
                        if straight:
                            args.extend(["--support-stem-report", tmp / "support-stems.json"])
                if export is not None:
                    if mode != "none" or any(walls) or drain_points:
                        run_job(args, report, **({"cancel": cancel} if cancel is not None else {}))
                    return save_prepared(export["destination"], export["format"], export["separate"],
                                         export["floor"], support_path, cavity_path, drain_map)
                text = run_job(args, report, **({"cancel": cancel} if cancel is not None else {}))
                if measuring_raft:
                    layouts = json.loads(raft_report.read_text(encoding="utf-8"))
                    return [tuple(tuple(point[k]+offset[k] for k in (0, 1)) for point in bounds) for bounds in layouts]
                if staging:
                    os.link(engine_output, output)
                if mesh_path:
                    try:
                        check_cancelled(cancel)
                        floor = float(xyz[:, 2].min())
                        if mode != "none":
                            floor -= float(message.get("elevation", 7))
                        paths = save_prepared(mesh_path, batch_mesh, False, floor, support_path, cavity_path, drain_map)
                        mesh_result["_batchMeshes"] = [str(path) for path in paths]
                    except JobCancelled:
                        pass  # The print file was already published by the engine.
                    except Exception as exc:
                        mesh_result["_batchMeshError"] = str(exc)
                # Both surfaces use local indices within one chunked transfer.
                meshes = []
                mesh_view = {}
                if geometry and mode == "manual" and straight:
                    mesh_view["supportStems"] = json.loads((tmp / "support-stems.json").read_text())
                if geometry and cmd == "slice" and any(walls):
                    vertices, triangles = self.read_support_mesh(cavity_path)
                    if drain_points or auto_drain:
                        vertices, triangles, replaced, failed = drilled_preview(
                            xyz, faces, part_faces, vertices, triangles, json.loads(drain_map.read_text()))
                        mesh_view["drilledParts"] = replaced
                        if failed:
                            numbers = ", ".join(map(str, failed))
                            text += f" · Дренажи видны только во вкладке «Слои принтера» для деталей {numbers}"
                    meshes.append((vertices, triangles))
                    mesh_view.update(cavityVertices=len(vertices), cavityFaces=len(triangles))
                if geometry and (mode != "none" or cavity_supports):
                    vertices, triangles = self.read_support_mesh(support_path)
                    if len(triangles):
                        meshes.append((vertices, triangles))
                        mesh_view["supportMesh"] = True
                        if support_view_path.is_file():
                            mesh_view.update(json.loads(support_view_path.read_text(encoding="utf-8")))
                view_parts = message.get("_viewParts")
                if view_parts:
                    from build_plate import ranges, remap_contacts
                    shift = message["_viewShift"]
                    meshes = [(v + shift, f) for v, f in meshes]
                    old, new = view_parts
                    indexed = {p.id: first for p, first, _ in ranges(new)}
                    old_start = {first: indexed[p.id] - first for p, first, _ in ranges(old)}
                    for row in mesh_view.get("drilledParts", []):
                        offset_faces = old_start[row[0]]
                        row[0] += offset_faces
                        row[1] += offset_faces
                    if "supportStems" in mesh_view:
                        shifted = [(np.asarray(stem) + shift).tolist() if stem is not None else None
                                   for stem in mesh_view["supportStems"]]
                        by_mark = {tuple(mark): stem for mark, stem in zip(message["points"], shifted)}
                        mesh_view["supportStems"] = [
                            by_mark.get(tuple(mark[0])) if mark else None
                            for mark in (remap_contacts(new, old, [p]) for p in message["_viewPoints"])
                        ]
                if meshes:
                    vertices, triangles = meshes[0]
                    if len(meshes) == 2:
                        vertices = np.concatenate((vertices, meshes[1][0]))
                        triangles = np.concatenate((triangles, meshes[1][1]))
                    token = uuid4().hex
                    self.support_mesh = (token, vertices, triangles)
                    mesh_view.update(token=token, scene=message["token"],
                                     vertices=vertices.nbytes, faces=triangles.nbytes)
                auto_marks = (surface_marks(xyz, faces, json.loads((tmp / "auto-contacts.json").read_text()))
                              if geometry and mode == "auto" else [])
                if view_parts and auto_marks:
                    auto_marks = remap_contacts(*view_parts, auto_marks)
                if branch_marks:
                    # The engine fails the job if any requested manual link cannot be built.
                    mesh_view["supportBranchMarks"] = remap_contacts(*view_parts, branch_marks) if view_parts else branch_marks
                if geometry and mode == "manual":
                    path = tmp / "manual-contacts.json"
                    if path.exists():
                        marks = [message["points"][row[0]] for row in json.loads(path.read_text())]
                        mesh_view["manualMarks"] = remap_contacts(*view_parts, marks) if view_parts else marks
                if cmd == "preview":
                    return {"scene": message.get("token"), "autoMarks": auto_marks, **mesh_view,
                            **({} if meshes else {"text": "Движок не построил опор для этой модели и выбранных точек."})}
                islands = json.loads(island_report.read_text(encoding="utf-8"))
            if message.get("batchProject"):
                import project_file
                project_path = output.with_suffix(".liquid")
                try:
                    if "_batchPlates" in message:
                        plates, active = message["_batchPlates"]
                        project_file.save_plates(project_path, plates, active, message["batchProject"])
                    else:
                        project_file.save(project_path, source_parts, {**message, "settings": message["batchProject"]})
                    text += f" · Проект: {project_path.name}"
                except (OSError, ValueError) as exc:
                    text += f" · Нарезка сохранена. Ошибка сохранения проекта: {exc}"
            spec = MACHINES[printer]
            floor = float(xyz[:, 2].min()) - (float(message.get("elevation", 7)) if mode != "none" else 0)
            view_shift_z = float(message["_viewShift"][2]) if "_viewShift" in message else 0
            return {**mesh_view, **mesh_result, "text": text, "islandReport": islands, "autoMarks": auto_marks,
                    "layerGeometry": {"pixels": spec["pixels"], "bed": spec["bed"][:2],
                                      "mirror": spec["mirror"],
                                      "floorZ": floor + view_shift_z,
                                      "sourceFloorZ": floor, "nominalScale": 1 - shrinkage / 100,
                                      "timedMotion": bool(spec.get("lift")),
                                      "timeCalibration": time_calibration,
                                      "material": {"density_g_ml": message.get("materialDensity"),
                                                   "bottle_ml": message.get("bottleVolume"),
                                                   "bottle_cost": message.get("bottleCost")}}}
        return work, output, printer

    def on_message(self, message):
        if self.busy:
            return
        try:
            cmd = message["cmd"]
            if cmd == "models":
                models = self.list_models()
                self.post_message({"models": models})
                return
            if cmd == "profiles":
                self.post_message({"profiles": read_profiles(), "machines": MACHINES})
                return
            if cmd == "save":
                db = save_profile(message["kind"], message["data"])
                self.post_message({"profiles": db, "saved": message["kind"], "text": "Профиль сохранён."})
                return
            if cmd == "model":
                model = message["model"]
                name, xyz, faces, path = self.read_instance(model)
                if (self.scene and self.scene[0] == message.get("token") and
                        self.instance_id == model and self.scene[4] == path):
                    self.post_message({"unchanged": model})
                    return
                self.result = self.support_mesh = None
                token = uuid4().hex
                saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
                self.scene = (token, name, xyz, faces, path)
                self.instance_id = model
                self.post_message({"mesh": True, "model": message["model"], "token": token,
                               "vertices": xyz.nbytes, "faces": faces.nbytes,
                               "saved_points": saved, "size": (xyz.max(axis=0)-xyz.min(axis=0)).tolist()})
                return
            if cmd == "chunk":
                token = message["token"]
                if self.scene and token == self.scene[0]:
                    buffers = self.scene[2:4]
                elif self.support_mesh and token == self.support_mesh[0]:
                    buffers = self.support_mesh[1:]
                else:
                    return
                self.send_chunk(message, buffers)
                return
            if cmd == "save_points":
                if not self.scene or message["token"] != self.scene[0]:
                    raise ValueError("Модель изменилась. Откройте панель заново.")
                _, _, xyz, faces, path = self.scene
                points = message["points"]
                if points:
                    contact_positions(xyz, faces, points)
                diameter = float(message["diameter"])
                if not .1 <= diameter <= 2:
                    raise ValueError("Проверьте диаметр контакта.")
                atomic_json(path, {"points": points, "diameter": diameter})
                self.post_message({"text": "Точки сохранены для этой модели."})
                return
            if cmd in ("slice", "preview"):
                if cmd == "slice":
                    self.result = None
                self.support_mesh = None
                if not self.scene or self.scene[0] != message["token"]:
                    raise ValueError("Обновите модель в редакторе.")
                _, name, xyz, faces, path = self.scene
                if self.read_instance(self.instance_id)[3] != path:
                    raise ValueError("Геометрия на столе изменилась. Выберите модель ещё раз.")
                # Capture boundaries alongside the geometry before starting the worker.
                part_faces = tuple(len(p.faces) for p in self.parts) if getattr(self, "parts", None) else (len(faces),)
                part_settings = [p.settings for p in self.parts] if getattr(self, "parts", None) else [{}]
                data = self.slice_data(message, name, xyz, faces, part_faces, part_settings)
                run, output, printer = self.slice_work(cmd, *data)

                def work(report):
                    result = run(report)
                    if cmd == "slice":
                        self.result_material = message["resin"]["name"]
                        self.result_target = message["device"].get("ip", "") if message["device"].get("screenGain") else None
                        self.result = (output, printer)
                    return result
            elif message["cmd"] == "upload" and self.result:
                output, printer = self.result
                ip = str(IPv4Address(message["ip"]))
                def work(report):
                    return run_job(["upload", output, ip, "--printer", printer], report)
            else:
                raise ValueError("Сначала нарежьте модель.")
            self.busy = True
            def worker():
                def report(text):
                    self.post_message({"text": text})
                try:
                    text = work(report)
                except Exception as exc:
                    text = str(exc)
                finally:
                    self.busy = False
                payload = text if isinstance(text, dict) else {"text": text}
                self.post_message({**payload, "job": cmd, "done": True, "ready": self.result is not None})
            threading.Thread(target=worker, daemon=True).start()
        except Exception as exc:
            self.busy = False
            self.post_message({"text": str(exc), "job": message.get("cmd"), "done": True, "ready": message.get("cmd") == "upload" and self.result is not None})