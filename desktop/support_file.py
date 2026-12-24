"""Share editable support anchors against the recipient's copy of a mesh."""
import hashlib
import json
import math
from dataclasses import replace

import numpy as np

import sla_profiles
from build_plate import ranges
from resin_editor import atomic_json, valid_contact_override
from support_links import checked_links, live_links, remap_links
from virtual_plates import offset_marks, remap_marks


def unmirror(part):
    for axis, reflected in enumerate(part.mirrored):
        if reflected:
            part = part.mirror(axis)
    return part


def mesh_id(part):
    part = unmirror(part)
    digest = hashlib.sha256()
    digest.update(np.ascontiguousarray(part.original, dtype="<f8").tobytes())
    digest.update(np.ascontiguousarray(part.faces, dtype="<u4").tobytes())
    return digest.hexdigest()


SHAPE_KEYS = """supportStyle bracing braceDiameter braceStartHeight braceXyInterval braceZInterval
    hollowStems stemMinDiameter stemWall stemDrainSize raftStyle raftThickness raftMargin raftSlope
    raftArea gridOpening gridSpacing pillarDiameter diameter penetration headWidth elevation
    baseDiameter baseHeight buildPlateOnly supportClearance maxTipOffset
    profileLowerContactShape profileLowerContactDiameter
    profileLowerContactDepth profileLowerContactCount""".split()


def shape_parameters(values, model):
    if not isinstance(values, dict):
        raise ValueError("Повреждены настройки опор.")
    shape = {k: values[k] for k in SHAPE_KEYS if k in values}
    result = sla_profiles.profile("prints", model, "Опоры модели", shape)
    return {k: result[k] for k in SHAPE_KEYS}


def save(path, parts, part, points, links, *, shape=None, model=None):
    local, _, connections = remap_marks(parts, [part], (points, [], links))
    if not local:
        raise ValueError("На выбранной модели нет контактов. Расставьте или рассчитайте опоры.")
    version = 2 if any(len(mark) == 9 for mark in local) else 1
    data = dict(version=version, model=part.name, mesh=mesh_id(part), angles=part.angles, scale=part.scale,
                mirrored=part.mirrored, bottom=part.bottom, points=local,
                links=checked_links(connections, len(part.faces), local))
    if shape is not None:
        data["shape"] = shape_parameters(shape, model)
    atomic_json(path, data)


def load(path, parts, part, marks, *, model=None):
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("Файл опор слишком большой.")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or data.get("version") not in (1, 2):
        raise ValueError("Неизвестный формат файла опор.")
    if data.get("mesh") != mesh_id(part):
        raise ValueError("Геометрия или порядок граней отличаются. Выберите исходную модель такой же версии.")
    angles, scale, mirror = (data[k] for k in ("angles", "scale", "mirrored"))
    if (not all(isinstance(v, list) and len(v) == 3 for v in (angles, scale, mirror))
            or not all(type(v) in (int, float) and math.isfinite(v) for v in angles + scale)
            or not all(type(v) is bool for v in mirror)
            or type(data["bottom"]) not in (int, float) or not 0 <= data["bottom"] <= 10000):
        raise ValueError("Повреждено положение модели в файле опор.")
    local = data["points"]
    if (not isinstance(local, list) or not local or any(
            not isinstance(m, list) or len(m) not in (3, 4, 8, 9)
            or len(m) == 9 and data["version"] < 2
            or type(m[0]) is not int or not 0 <= m[0] < len(part.faces)
            or any(type(v) not in (float, int) or not 0 <= v <= 1 for v in m[1:3])
            or sum(m[1:3]) > 1.000001 or (m[3:] and not valid_contact_override(m[3:])) for m in local)):
        raise ValueError("Повреждены контакты в файле опор.")
    links = checked_links(data["links"], len(part.faces), local)
    target = part
    for axis, reflected in enumerate(mirror):
        if reflected != target.mirrored[axis]:
            target = target.mirror(axis)
    target = replace(target.transform(angles, scale, part.xy), bottom=data["bottom"])
    result = [target if p.id == part.id else p for p in parts]
    _, first, end = next(row for row in ranges(parts) if row[0].id == part.id)
    added, _, added_links = offset_marks((local, [], links), first)
    kept, drains, _ = remap_marks(parts, result, marks)
    points = [p for p in kept if not first <= p[0] < end] + added
    old_links = [link for link in marks[2] if
                 not all(first <= link[key][0] < end for key in ("source", "target"))]
    connections = live_links(remap_links(parts, result, old_links), points) + added_links
    shape = shape_parameters(data["shape"], model) if model and "shape" in data else None
    return result, shape, (points, drains, checked_links(connections, sum(len(p.faces) for p in parts), points))
