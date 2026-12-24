"""Rebuild a part's feature history in a stable local coordinate system."""
from base64 import b64encode
from dataclasses import replace
from uuid import uuid4

import numpy as np
import trimesh

from build_plate import Part, mesh_history_base
from cad_features import (EDGE_OPERATIONS, PATTERN_OPERATIONS, WRAP_OPERATIONS, attach_tangent_plane,
                          build_features, checked_features)
from mesh_boolean import origin, transfer_marks
from solid_engine import check_cancelled


def construction_origin(part, *, display_only=False):
    """Construction coordinate origin in world millimetres, including the current pose."""
    matrix = trimesh.transformations.euler_matrix(*np.radians(part.angles))[:3, :3] * (np.asarray(part.scale)/100)
    if display_only:
        # The display mesh is centred. A single corresponding vertex gives its
        # translation to display precision without scanning a large imported STL.
        return origin(part) + (part.xyz[0] - matrix @ part.original[0])
    posed = part.original @ matrix.T
    return origin(part) - (posed.min(axis=0) + posed.max(axis=0)) / 2


def rebuild_history(parts, base, steps, tip, message, cancel=None):
    steps = checked_features(steps)
    if type(tip) is not int or not 0 <= tip < len(steps):
        raise ValueError("Укажите существующую операцию истории.")
    mesh = build_features(steps[:tip+1], source=base.history.source, cancel=cancel)
    return place_history(parts, base, steps, tip, mesh, message, cancel)


def place_history(parts, base, steps, tip, mesh, message, cancel):
    check_cancelled(cancel)
    vertices, faces = mesh
    matrix = trimesh.transformations.euler_matrix(*np.radians(base.angles))[:3, :3] * (np.asarray(base.scale)/100)
    anchor = construction_origin(base)
    if any(base.mirrored):
        vertices = vertices * np.where(base.mirrored, -1., 1.)
        if sum(base.mirrored) % 2:
            faces = np.ascontiguousarray(faces[:, [0, 2, 1]])
    posed = vertices @ matrix.T
    low, high = posed.min(axis=0) + anchor, posed.max(axis=0) + anchor
    edited = replace(base, original=vertices, faces=faces, instance=uuid4().hex,
                     base_size=tuple(np.ptp(vertices, axis=0)), bottom=float(low[2]))
    edited = edited.transform(base.angles, base.scale, ((low + high) / 2)[:2]).with_features(steps, tip, source=base.history.source)
    result = [edited if p.id == base.id else p for p in parts]
    marks = transfer_marks(parts, result, edited, {base.id}, message.get("points", []),
                           message.get("drains", []), message.get("supportLinks", []))
    return result, [edited.id], marks


def set_feature_tip(parts, selection, message, cancel=None):
    if len(selection) != 1 or not selection[0].history or selection[0].id != message.get("part"):
        raise ValueError("Выберите одну деталь с историей построения.")
    base = selection[0]
    return rebuild_history(parts, base, base.history.steps, message.get("tip"), message, cancel)


def _shift_references(step, first, delta):
    updated = dict(step)
    for key in ("sourceFeature", "planeFeature"):
        if key in step and step[key] >= first:
            updated[key] += delta
    attachment = step.get("attachment")
    if attachment and attachment["cylinderFeature"] >= first:
        updated["attachment"] = dict(attachment, cylinderFeature=attachment["cylinderFeature"] + delta)
    return updated


def insert_feature(steps, index, feature):
    updated = [_shift_references(step, index, 1) for step in steps]
    updated.insert(index, feature)
    return updated


def remove_feature(parts, selection, message, cancel=None):
    if len(selection) != 1 or not selection[0].history or selection[0].id != message.get("part"):
        raise ValueError("Выберите одну деталь с историей построения.")
    base = selection[0]
    index = message.get("index")
    steps = list(base.history.steps)
    if type(index) is not int or not 1 <= index < len(steps):
        raise ValueError("Выберите операцию после основания.")
    if any(step["operation"] in PATTERN_OPERATIONS and step["sourceFeature"] == index for step in steps):
        raise ValueError("Вычитание используется массивом. Сначала удалите массив или измените его источник.")
    if any(step.get("planeFeature") == index for step in steps):
        raise ValueError("Плоскость используется эскизом. Сначала удалите эскиз.")
    if any(step.get("attachment", {}).get("cylinderFeature") == index for step in steps):
        raise ValueError("Цилиндр используется касательной плоскостью.")
    steps.pop(index)
    steps = [_shift_references(step, index + 1, -1) for step in steps]
    tip = base.history.tip - int(index <= base.history.tip)
    return rebuild_history(parts, base, steps, tip, message, cancel)


def edge_feature_at(base, index):
    if (base is None or base.history is None or type(index) is not int or
            not 1 <= index < len(base.history.steps) or base.history.steps[index]["operation"] not in EDGE_OPERATIONS):
        raise ValueError("Выберите фаску или скругление в дереве построения.")
    return base.history.steps[index]


def edge_feature_input(base, index, cancel=None):
    """Provide the unmodified operand, preserving face order for subsequent picks."""
    from edge_reference import resolve_edge_set

    feature = edge_feature_at(base, index)
    mesh = build_features(base.history.steps[:index], source=base.history.source, cancel=cancel)
    refs = feature["edges"] if "edges" in feature else [feature["edge"]]
    # A step past the active tip may contain references lost in an earlier edit.
    picks = resolve_edge_set(*mesh, refs, allow_missing=True)
    vertices, faces = mesh
    scale = np.asarray(base.scale) / 100 * np.where(base.mirrored, -1., 1.)
    matrix = trimesh.transformations.euler_matrix(*np.radians(base.angles))[:3, :3] * scale
    world = vertices @ matrix.T + construction_origin(base)
    check_cancelled(cancel)
    data = dict(vertices=b64encode(np.ascontiguousarray(world, dtype="<f4")).decode("ascii"),
                faces=b64encode(np.ascontiguousarray(faces, dtype="<u4")).decode("ascii"),
                picks=[dict(face=int(f), edge=int(e)) for f, e in picks], missing=len(refs)-len(picks),
                mirrored=bool(sum(base.mirrored) % 2))
    return mesh, data


def edit_edge_feature(parts, selection, message, cancel=None, *, input_mesh=None):
    from edge_reference import MAX_EDGE_PICKS, capture_edge_set

    if len(selection) != 1 or selection[0].id != message.get("part"):
        raise ValueError("Выберите деталь с операцией обработки ребра.")
    base = selection[0]
    index = message.get("index")
    feature = edge_feature_at(base, index)
    steps = list(base.history.steps)
    updated = dict(feature, size=message.get("size"))
    if "picks" in message:
        picks = message["picks"]
        if input_mesh is None:
            raise ValueError("Исходная форма изменилась. Откройте выбор рёбер ещё раз.")
        if (not isinstance(picks, list) or not 1 <= len(picks) <= MAX_EDGE_PICKS or
                not all(isinstance(p, dict) and type(p.get("face")) is int and type(p.get("edge")) is int for p in picks)):
            raise ValueError("Укажите рёбра на исходной форме.")
        refs = capture_edge_set(*input_mesh, [(p["face"], p["edge"]) for p in picks])
        updated.pop("edge", None)
        updated.pop("edges", None)
        if len(refs) == 1:
            updated["edge"] = refs[0]
        else:
            updated["edges"] = refs
    steps[index] = updated
    return rebuild_history(parts, base, steps, max(index, base.history.tip), message, cancel)


def edit_extrusion(parts, selection, message, cancel=None):
    feature = message.get("feature")
    if not isinstance(feature, dict) or feature.get("operation") not in (
            "new", "union", "difference", "intersection", "tangentPlane", *PATTERN_OPERATIONS, *WRAP_OPERATIONS):
        raise ValueError("Задайте параметры эскиза и выдавливания.")
    index = message.get("index")
    new_part = index is None and feature.get("operation") == "new"
    if new_part:
        steps = checked_features([feature])
        vertices, faces = build_features(steps, cancel=cancel)
        check_cancelled(cancel)
        lo, hi = vertices.min(axis=0), vertices.max(axis=0)
        center = (lo + hi) / 2
        names = {p.name for p in parts}
        number = next(i for i in range(1, len(parts)+2) if f"Деталь {i}" not in names)
        part = Part.load(f"Деталь {number}", vertices, faces)
        part = replace(part, xy=tuple(center[:2]), bottom=max(0., float(lo[2]))).with_features(steps)
        return [*parts, part], [part.id], None
    if len(selection) != 1 or selection[0].id != message.get("part"):
        raise ValueError("Выберите одну деталь.")
    base = selection[0]
    if not base.history:
        if index is not None:
            raise ValueError("Операция в истории изменилась. Выберите её ещё раз.")
        if feature["operation"] not in ("union", "difference", "intersection", "tangentPlane"):
            raise ValueError("Для этой операции нужна история построения.")
        base = mesh_history_base(base)
    steps = list(base.history.steps)
    if index is None:
        tip = base.history.tip + 1
        if feature["operation"] == "tangentPlane" and "attachment" not in feature:
            feature = attach_tangent_plane(steps[:tip], feature)
            if message.get("requireCylinderAttachment") and "attachment" not in feature:
                raise ValueError("Для обёртки выберите боковую стенку цилиндра, построенного из круга.")
        steps = insert_feature(steps, tip, feature)
    elif type(index) is int and 0 <= index < len(steps):
        if steps[index]["operation"] in (*EDGE_OPERATIONS, "mesh"):
            raise ValueError("Выберите операцию выдавливания.")
        previous = steps[index]["operation"]
        if (previous == "tangentPlane") != (feature["operation"] == "tangentPlane"):
            raise ValueError("Выберите операцию того же типа.")
        operation = feature["operation"]
        if (previous in WRAP_OPERATIONS) != (operation in WRAP_OPERATIONS):
            raise ValueError("Для редактирования обёртки выберите её шаг в дереве.")
        if previous != operation and (previous in PATTERN_OPERATIONS or operation in PATTERN_OPERATIONS):
            raise ValueError("Выберите операцию того же типа.")
        steps[index] = feature
        tip = max(base.history.tip, index)
    else:
        raise ValueError("Операция в истории изменилась. Выберите её ещё раз.")
    return rebuild_history(parts, base, steps, tip, message, cancel)
