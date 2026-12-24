"""Portable Liquid Slicer projects. Mesh buffers retain triangle order for surface marks."""
from bisect import bisect_right
import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import numpy as np

from build_plate import Part, checked_part_settings
import resin_editor
import sla_profiles
from support_links import checked_links
from virtual_plates import Plate, offset_marks, plate_name, remap_marks


MAX_BYTES = 512 * 1024**2
MAX_MANIFEST = 16 * 1024**2


def settings(snapshot):
    printer = resin_editor.checked_profile("printers", {**snapshot["printer"], "ip": ""})
    result = {"printer": printer}
    for kind in ("prints", "resins"):
        row = snapshot[kind]
        result[kind] = sla_profiles.profile(kind, printer["model"], row["name"], row)
    return result


def selected_plate(plate, selection):
    ids = set(selection)
    parts = [p for p in plate.parts if p.id in ids]
    if not parts:
        raise ValueError("Выберите модели для сохранения.")
    return Plate(plate.name, parts, marks=remap_marks(plate.parts, parts, plate.marks), raft_overlap=plate.raft_overlap)


def append_plates(existing, incoming, group_numbers):
    """Load into separate beds, preserving relative placement and local face numbering."""
    names = {plate.name for plate in existing}
    groups, instances, imported = {}, {}, []
    for plate in incoming:
        name, n = plate.name, 1
        while name in names:
            n += 1
            suffix = f" ({n})"
            name = plate.name[:100-len(suffix)] + suffix
        names.add(name)
        parts = []
        for p in plate.parts:
            if p.group is not None and p.group not in groups:
                groups[p.group] = next(group_numbers)
            if p.instance not in instances:
                instances[p.instance] = uuid4().hex
            parts.append(replace(p, group=groups.get(p.group), instance=instances[p.instance]))
        imported.append(Plate(name, parts, [parts[0].id] if parts else [], plate.marks, plate.locked, raft_overlap=plate.raft_overlap))
    return [*existing, *imported]


def save_plates(path, plates, active, config):
    parts, points, drains, links, rows = [], [], [], [], []
    offset = 0
    for plate in plates:
        point_rows, drain_rows, link_rows = plate.marks
        face_count = sum(len(p.faces) for p in plate.parts)
        local_links = checked_links(link_rows, face_count, point_rows)
        a, b, c = offset_marks((point_rows, drain_rows, local_links), offset)
        points.extend(a)
        drains.extend(b)
        links.extend(c)
        parts.extend(plate.parts)
        offset += face_count
        row = dict(name=plate.name, locked=plate.locked, end=len(parts))
        if plate.raft_overlap is not None:
            row["raftOverlap"] = plate.raft_overlap
        rows.append(row)
    save(path, parts, dict(settings=config, points=points, drains=drains, supportLinks=links),
         plate_data=dict(plates=rows, activePlate=active))


def _has_exterior_rim(steps):
    return any(reference.get("exterior", False)
               for step in steps for reference in step.get("edges", [step.get("edge", {})]))


def _has_face_plane(steps):
    return any(step.get("plane") == "face" or step.get("operation") == "tangentPlane" for step in steps)


def _has_plane_attachment(steps):
    return any(step.get("operation") == "tangentPlane" and "attachment" in step for step in steps)


def save(path, parts, message, *, plate_data=None):
    rows = [dict(name=p.name, instance=p.instance, group=p.group, angles=p.angles, scale=p.scale,
                 xy=p.xy, bottom=p.bottom, mirrored=p.mirrored) for p in parts]
    version = 2 if any(len(p) >= 4 for p in message["points"]) else 1
    config = settings(message["settings"])
    if any(config["resins"].get(key) for key in resin_editor.XY_COMPENSATION):
        version = 3
    for part, row in zip(parts, rows):
        if part.cutter:
            row["cutter"] = True
        if part.settings:
            row["settings"] = checked_part_settings(part.settings)
            version = max(version, 5 if "cavitySpacing" in part.settings else 4)
    if any(len(mark) == 6 for mark in message["drains"]):
        version = 6
    if config["prints"]["supportPasses"]:
        version = 7
    if config["prints"]["layerRules"]:
        version = max(version, 8)
    links = message.get("supportLinks", [])
    if plate_data is None:
        links = checked_links(links, sum(len(p.faces) for p in parts), message["points"])
    extra = {"supportLinks": links} if links else {}
    if plate_data is not None or any(p.hidden or not p.print_enabled for p in parts):
        version = 10
        extra.update(plate_data or dict(plates=[dict(name="Стол 1", locked=False, end=len(parts))], activePlate=0))
        for part, row in zip(parts, rows):
            row.update(hidden=part.hidden, printEnabled=part.print_enabled)
    if any(len(mark) == 8 for mark in message["points"]):
        version = 11
    prints = config["prints"]
    if (any("doseProfile" in p.settings for p in parts) or prints["modelDoseProfiles"]
            or prints["aaMin"] != 0 or prints["aaMax"] != 255
            or prints["aaBlur"] != prints["smoothEdges"] or prints["shrinkage"] or prints["timeCalibration"]):
        version = 12
    if any(len(mark) == 9 for mark in message["points"]):
        version = 13
    from cad_features import EDGE_OPERATIONS, WRAP_OPERATIONS
    for part, row in zip(parts, rows):
        if part.history:
            row["features"] = part.history.steps
            row["featureTip"] = part.history.tip
            version = max(version, 15 if part.history.source is not None or any(
                step.get("operation") in EDGE_OPERATIONS or step.get("operation") == "mesh" for step in part.history.steps) else 14)
            if any("edges" in step for step in part.history.steps):
                version = max(version, 16)
            if any(step.get("shape") == "polygon" for step in part.history.steps):
                version = max(version, 18 if any("contours" in step for step in part.history.steps) else 17)
            if any("curves" in step for step in part.history.steps):
                version = max(version, 19)
            if any(step.get("constraints") for step in part.history.steps):
                version = max(version, 20)
            if any(step["operation"] == "linearPattern" for step in part.history.steps):
                version = max(version, 21)
            if any(step["operation"] == "circularPattern" for step in part.history.steps):
                version = max(version, 22)
            if any(c.get("kind") == "angle" for step in part.history.steps for c in step.get("constraints", ())):
                version = max(version, 23)
            if any(c.get("kind") == "pointDistance" for step in part.history.steps for c in step.get("constraints", ())):
                version = max(version, 24)
            if _has_exterior_rim(part.history.steps):
                version = max(version, 25)
            if any(step.get("extent", "blind") != "blind" for step in part.history.steps):
                version = max(version, 26)
            if any(step["operation"] in WRAP_OPERATIONS for step in part.history.steps):
                version = max(version, 29)
            elif _has_plane_attachment(part.history.steps):
                version = max(version, 28)
            elif _has_face_plane(part.history.steps):
                version = max(version, 27)
            if part.history.source is not None:
                row["sourceMesh"] = True
    manifest = json.dumps(dict(version=max(version, 9) if links else version, parts=rows, settings=config,
                               points=message["points"], drains=message["drains"], **extra),
                          ensure_ascii=False, allow_nan=False).encode()
    mesh_size = sum(p.original.size * 8 + p.faces.size * 4 +
                    (p.history.source[0].size * 8 + p.history.source[1].size * 4
                     if p.history and p.history.source is not None else 0) for p in parts)
    if len(manifest) > MAX_MANIFEST or len(manifest) + mesh_size > MAX_BYTES:
        raise ValueError("Проект превышает допустимый размер.")
    temp = NamedTemporaryFile(dir=Path(path).parent, delete=False)
    try:
        with temp, ZipFile(temp, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
            archive.writestr("project.json", manifest)
            for i, part in enumerate(parts):
                archive.writestr(f"{i}.vertices", np.asarray(part.original, dtype="<f8").tobytes())
                archive.writestr(f"{i}.faces", np.asarray(part.faces, dtype="<u4").tobytes())
                if part.history and part.history.source is not None:
                    vertices, faces = part.history.source
                    for name, array, dtype in ((f"{i}.source.vertices", vertices, "<f8"),
                                               (f"{i}.source.faces", faces, "<u4")):
                        data = np.ascontiguousarray(array, dtype=dtype)
                        with archive.open(name, "w") as stream:
                            stream.write(memoryview(data).cast("B"))
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def load(path, *, with_plates=False):
    try:
        with ZipFile(path) as archive:
            if (archive.getinfo("project.json").file_size > MAX_MANIFEST or
                    sum(entry.file_size for entry in archive.infolist()) > MAX_BYTES):
                raise ValueError("Проект превышает допустимый размер.")
            data = json.loads(archive.read("project.json"))
            if data["version"] not in range(1, 30):
                raise ValueError("Эта версия формата проекта не поддерживается.")
            config = settings(data["settings"])
            rows = data["parts"]
            if not isinstance(rows, list):
                raise ValueError("Повреждён список деталей проекта.")
            expected = {"project.json"}
            for i, row in enumerate(rows):
                if not isinstance(row, dict) or type(row.get("sourceMesh", False)) is not bool:
                    raise ValueError("Повреждён список деталей проекта.")
                expected.update((f"{i}.vertices", f"{i}.faces"))
                if row.get("sourceMesh"):
                    if data["version"] < 15 or "features" not in row:
                        raise ValueError("Версия проекта не поддерживает исходную сетку.")
                    expected.update((f"{i}.source.vertices", f"{i}.source.faces"))
            names = archive.namelist()
            if len(names) != len(expected) or set(names) != expected:
                raise ValueError("Повреждён список деталей проекта.")
            parts = []
            for i, row in enumerate(rows):
                vertices = np.frombuffer(archive.read(f"{i}.vertices"), "<f8").reshape(-1, 3)
                faces = np.frombuffer(archive.read(f"{i}.faces"), "<u4").reshape(-1, 3)
                if not len(vertices) or not np.isfinite(vertices).all() or not len(faces) or faces.max() >= len(vertices):
                    raise ValueError("Повреждена сетка детали.")
                mirror, group = row["mirrored"], row["group"]
                if (not isinstance(row["name"], str) or not isinstance(row["instance"], str) or
                        not np.isfinite(float(row["bottom"])) or len(mirror) != 3 or
                        not all(type(v) is bool for v in mirror) or
                        group is not None and (type(group) is not int or group < 1)):
                    raise ValueError("Повреждены свойства детали.")
                part = Part.load(row["name"], vertices, faces).transform(row["angles"], row["scale"], row["xy"])
                if not np.isfinite(part.xyz).all():
                    raise ValueError("Проверьте размеры детали.")
                hidden, enabled = row.get("hidden", False), row.get("printEnabled", True)
                cutter = row.get("cutter", False)
                if any(type(value) is not bool for value in (hidden, enabled, cutter)):
                    raise ValueError("Повреждены параметры видимости или печати.")
                if "features" in row:
                    if data["version"] < 14:
                        raise ValueError("Версия проекта не поддерживает историю построения.")
                    from cad_features import EDGE_OPERATIONS, WRAP_OPERATIONS, checked_features
                    steps = checked_features(row["features"])
                    if data["version"] < 29 and any(step["operation"] in WRAP_OPERATIONS for step in steps):
                        raise ValueError("Версия проекта не поддерживает обёртку профиля на цилиндре.")
                    if data["version"] < 28 and _has_plane_attachment(steps):
                        raise ValueError("Версия проекта не поддерживает привязанные касательные плоскости.")
                    if data["version"] < 27 and _has_face_plane(steps):
                        raise ValueError("Версия проекта не поддерживает плоскости граней и касательные плоскости.")
                    if data["version"] < 26 and any(step.get("extent", "blind") != "blind" for step in steps):
                        raise ValueError("Версия проекта не поддерживает новые режимы глубины выдавливания.")
                    if data["version"] < 25 and _has_exterior_rim(steps):
                        raise ValueError("Версия проекта не поддерживает наружные круговые кромки.")
                    if data["version"] < 24 and any(
                            c["kind"] == "pointDistance" for step in steps for c in step.get("constraints", ())):
                        raise ValueError("Версия проекта не поддерживает расстояния между точками эскиза.")
                    if data["version"] < 23 and any(
                            c["kind"] == "angle" for step in steps for c in step.get("constraints", ())):
                        raise ValueError("Версия проекта не поддерживает угловые ограничения эскиза.")
                    if data["version"] < 22 and any(step["operation"] == "circularPattern" for step in steps):
                        raise ValueError("Версия проекта не поддерживает круговые массивы.")
                    if data["version"] < 21 and any(step["operation"] == "linearPattern" for step in steps):
                        raise ValueError("Версия проекта не поддерживает линейные массивы.")
                    if data["version"] < 20 and any(step.get("constraints") for step in steps):
                        raise ValueError("Версия проекта не поддерживает ограничения эскиза.")
                    if data["version"] < 19 and any("curves" in step for step in steps):
                        raise ValueError("Версия проекта не поддерживает окружности и дуги в контуре.")
                    if data["version"] < 18 and any("contours" in step for step in steps):
                        raise ValueError("Версия проекта не поддерживает многоконтурные эскизы.")
                    if data["version"] < 17 and any(step.get("shape") == "polygon" for step in steps):
                        raise ValueError("Версия проекта не поддерживает контурные эскизы.")
                    if data["version"] < 16 and any("edges" in step for step in steps):
                        raise ValueError("Версия проекта не поддерживает наборы рёбер.")
                    if data["version"] < 15 and any(step.get("operation") in (*EDGE_OPERATIONS, "mesh") for step in steps):
                        raise ValueError("Версия проекта не поддерживает историю сетки и рёбер.")
                    source = None
                    if row.get("sourceMesh"):
                        source = (np.frombuffer(archive.read(f"{i}.source.vertices"), "<f8").reshape(-1, 3),
                                  np.frombuffer(archive.read(f"{i}.source.faces"), "<u4").reshape(-1, 3))
                    part = part.with_features(steps, row.get("featureTip"), source)
                parts.append(replace(part, group=group, instance=row["instance"], mirrored=tuple(mirror),
                                     hidden=hidden, print_enabled=enabled and not cutter, cutter=cutter,
                                     bottom=float(row["bottom"]), settings=checked_part_settings(row.get("settings", {}))))
            total = sum(len(p.faces) for p in parts)
            for key in ("points", "drains"):
                marks = data[key]
                if not isinstance(marks, list) or any(
                    type(face) is not int or not 0 <= face < total or not (0 <= u <= 1 and 0 <= v <= 1 and u+v <= 1.000001)
                    or (extra and (
                        (not resin_editor.valid_contact_override(extra) or
                         (len(extra) == 5 and data["version"] < 11) or
                         (len(extra) == 6 and data["version"] < 13)) if key == "points" else
                        (data["version"] < 6 or not resin_editor.valid_drain_direction(extra))
                    ))
                    for face, u, v, *extra in marks
                ):
                    raise ValueError("Повреждена разметка опор или дренажа.")
            marks = (data["points"], data["drains"])
            if "plates" in data or data["version"] == 10:
                marks += (data.get("supportLinks", []),)
                plates, active = read_plates(data, parts, marks)
            else:
                if data["version"] == 9 or "supportLinks" in data:
                    marks += (checked_links(data.get("supportLinks", []), total, data["points"]),)
                plates, active = [Plate("Стол 1", parts, marks=(*marks, []) if len(marks) == 2 else marks)], 0
            return (plates, active, config) if with_plates else (parts, config, marks)
    except (BadZipFile, KeyError, TypeError, AttributeError, IndexError, UnicodeError, OverflowError) as exc:
        raise ValueError("Не удалось прочитать проект Liquid Slicer.") from exc


def read_plates(data, parts, marks):
    rows, active = data["plates"], data["activePlate"]
    if not isinstance(rows, list) or type(active) is not int or not 0 <= active < len(rows):
        raise ValueError("Повреждён список столов проекта.")
    plates, start, bounds = [], 0, [0]
    for row in rows:
        end, locked = row["end"], row["locked"]
        if type(end) is not int or not start <= end <= len(parts) or type(locked) is not bool:
            raise ValueError("Повреждены свойства стола проекта.")
        overlap = row.get("raftOverlap")
        if overlap is not None and type(overlap) is not bool:
            raise ValueError("Повреждены настройки раскладки стола.")
        members = parts[start:end]
        plates.append(Plate(plate_name(row["name"]), members, locked=locked, raft_overlap=overlap))
        bounds.append(bounds[-1] + sum(len(p.faces) for p in members))
        start = end
    if start != len(parts):
        raise ValueError("Состав столов проекта повреждён.")

    points, drains, links = marks
    for slot, values in enumerate((points, drains)):
        for face, *extra in values:
            index = bisect_right(bounds, face) - 1
            plates[index].marks[slot].append([face - bounds[index], *extra])
    if not isinstance(links, list):
        raise ValueError("Повреждены ручные связи проекта.")
    for link in links:
        owner = []
        for key in ("source", "target"):
            face = link[key][0]
            if type(face) is not int or not 0 <= face < bounds[-1]:
                raise ValueError("Повреждены ручные связи проекта.")
            owner.append(bisect_right(bounds, face) - 1)
        if owner[0] != owner[1]:
            raise ValueError("Ручная связь должна находиться на одном столе.")
        _, _, local = offset_marks(([], [], [link]), -bounds[owner[0]])
        plates[owner[0]].marks[2].extend(local)
    for i, plate in enumerate(plates):
        points, _, links = plate.marks
        checked_links(links, bounds[i+1] - bounds[i], points)
    return plates, active
