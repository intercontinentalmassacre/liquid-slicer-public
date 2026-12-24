"""Portable, UTF-8 JSON files for an individual Liquid Slicer model."""

import argparse
import json
import math
import os
from pathlib import Path
import sys
import tempfile

import numpy as np

from build_plate import Part, construction_mesh
from cad_features import (EDGE_OPERATIONS, MAX_CONSTRAINTS, MAX_FEATURES, MAX_POLYGON_CONTOURS,
                          MAX_POLYGON_POINTS, WRAP_OPERATIONS, build_features, checked_features)
from edge_reference import MAX_EDGE_PICKS


MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_MESH_VERTICES = 500_000
MAX_MESH_TRIANGLES = 1_000_000
MAX_MESH_COORDINATE = 1e9
FORMAT = "liquidmodel"
VERSION = 1
_HEADER = {"format", "version", "units", "name", "features"}
_PROFILE_KEYS = {"operation", "shape", "plane", "offset"}
_PROFILE_OPTIONAL_KEYS = {"extent", "depth", "reverseDepth", "frame", "planeFeature"}


def _keys(value, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError("Ожидался объект JSON.")
    missing = required - value.keys()
    if missing:
        raise ValueError(f"Отсутствует поле {min(missing)}.")
    unexpected = value.keys() - (required | set(optional))
    if unexpected:
        raise ValueError(f"Неизвестное поле {min(unexpected)[:80]}.")


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Поле {key[:80]} указано несколько раз.")
        result[key] = value
    return result


def _reject_constant(token):
    raise ValueError(f"Недопустимое число {token}.")


def _number(value):
    if isinstance(value, np.generic):
        value = value.item()
    if (type(value) not in (int, float)
            or not -sys.float_info.max <= value <= sys.float_info.max):
        raise ValueError("Ожидалось конечное число.")
    return float(value)


def _triplet(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{label} должно содержать три значения.")
    return value


def _point(value):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("Точка пути должна содержать две координаты.")
    return [_number(axis) for axis in value]


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError("Укажите название модели длиной от 1 до 512 символов.")
    # JSON escape sequences can introduce lone surrogate code points.
    value.encode("utf-8")
    return value


def _transform(value):
    _keys(value, set(), {"rotationDegrees", "scalePercent", "mirrored"})
    angles = tuple(_number(axis) for axis in _triplet(value.get("rotationDegrees", [0, 0, 0]), "Поворот"))
    scale = tuple(_number(axis) for axis in _triplet(value.get("scalePercent", [100, 100, 100]), "Масштаб"))
    if not all(.01 <= axis <= 10_000 for axis in scale):
        raise ValueError("Масштаб по каждой оси должен быть от 0,01 до 10 000 %.")
    mirrored = tuple(_triplet(value.get("mirrored", [False, False, False]), "Отражение"))
    if not all(type(axis) is bool for axis in mirrored):
        raise ValueError("Отражение должно содержать три логических значения.")
    return angles, scale, mirrored


def _read_curve(curve):
    if isinstance(curve, dict) and curve.get("kind") == "circle":
        _keys(curve, {"kind", "center", "radius"})
        return dict(kind="circle", center=_point(curve["center"]), radius=_number(curve["radius"]))
    _keys(curve, {"kind", "start", "segments"})
    if curve["kind"] != "path":
        raise ValueError("Неизвестный тип контура.")
    segments = curve["segments"]
    if not isinstance(segments, list) or not 2 <= len(segments) <= MAX_POLYGON_POINTS:
        raise ValueError(f"Путь должен содержать от 2 до {MAX_POLYGON_POINTS} сегментов.")
    points, bulges = [_point(curve["start"])], []
    for segment in segments:
        if isinstance(segment, dict) and "lineTo" in segment:
            _keys(segment, {"lineTo"})
            points.append(_point(segment["lineTo"]))
            bulges.append(0.)
        else:
            _keys(segment, {"arcTo", "sweepDegrees"})
            points.append(_point(segment["arcTo"]))
            sweep = _number(segment["sweepDegrees"])
            if not -360. < sweep < 360. or sweep == 0.:
                raise ValueError("Угол дуги должен быть ненулевым и меньше 360° по модулю.")
            # A semicircle's bulge is exactly ±1, including after a file round trip.
            bulge = sweep / 180. if abs(sweep) == 180. else math.tan(math.radians(sweep) / 4.)
            if bulge == 0.:
                raise ValueError("Угол дуги слишком мал для заданной точности.")
            bulges.append(bulge)
    if points[-1] != points[0]:
        raise ValueError("Последний сегмент пути должен замкнуть его в начальной точке.")
    return dict(kind="path", points=points[:-1], bulges=bulges)


def _write_curve(curve):
    if curve["kind"] == "circle":
        return curve
    points = curve["points"]
    segments = []
    for end, bulge in zip([*points[1:], points[0]], curve["bulges"]):
        if bulge:
            segments.append(dict(arcTo=end, sweepDegrees=math.degrees(4. * math.atan(bulge))))
        else:
            segments.append(dict(lineTo=end))
    return dict(kind="path", start=points[0], segments=segments)


def _check_edge_keys(reference):
    common = {"version", "kind", "shells"}
    if isinstance(reference, dict) and reference.get("kind") == "circle":
        _keys(reference, common | {"normal", "center", "radial", "side", "position"}, {"exterior"})
        return
    _keys(reference, common | {"normals", "ends"})
    ends = reference["ends"]
    if not isinstance(ends, list) or len(ends) != 2:
        raise ValueError("Ожидался список концов ребра.")
    for end in ends:
        _keys(end, {"point", "sides"})


def _read_feature(value):
    if not isinstance(value, dict):
        raise ValueError("Повреждена операция модели.")
    operation, shape = value.get("operation"), value.get("shape")
    profile_keys, profile_optional = _PROFILE_KEYS, _PROFILE_OPTIONAL_KEYS
    if operation in WRAP_OPERATIONS:
        profile_keys = _PROFILE_KEYS | {"depth", "frame", "planeFeature"}
        profile_optional = set()
    if operation == "mesh":
        _keys(value, {"operation"})
    elif operation == "tangentPlane":
        _keys(value, {"operation", "frame"}, {"attachment"})
        if "attachment" in value:
            _keys(value["attachment"], {"cylinderFeature", "angleDegrees", "axialFraction", "normalSign", "axisSign"})
    elif operation == "linearPattern":
        _keys(value, {"operation", "sourceFeature", "direction", "spacing", "count"})
    elif operation == "circularPattern":
        _keys(value, {"operation", "sourceFeature", "axisOrigin", "axisDirection", "angleDegrees", "count"})
    elif operation in EDGE_OPERATIONS:
        key = "edges" if "edges" in value else "edge"
        _keys(value, {"operation", "size", "scale", key})
        references = value["edges"] if key == "edges" else [value["edge"]]
        if not isinstance(references, list) or not 1 <= len(references) <= MAX_EDGE_PICKS:
            raise ValueError("Ожидался список рёбер.")
        for reference in references:
            _check_edge_keys(reference)
    elif shape == "polygon":
        variants = [key for key in ("points", "contours", "curves") if key in value]
        if len(variants) != 1:
            raise ValueError("Опишите эскиз точками, контурами или кривыми.")
        key = variants[0]
        _keys(value, profile_keys | {key}, profile_optional | {"constraints"})
        constraints = value.get("constraints", [])
        if not isinstance(constraints, list) or len(constraints) > MAX_CONSTRAINTS:
            raise ValueError("Ожидался список ограничений.")
        for constraint in constraints:
            required = {"kind", "contour", "vertex"}
            kind = constraint.get("kind") if isinstance(constraint, dict) else None
            if kind in ("fixed", "distanceU", "distanceV", "angle", "pointDistance"):
                required.add("value")
            if kind in ("angle", "pointDistance"):
                required.update({"otherContour", "otherVertex"})
            if kind == "angle":
                required.add("side")
            _keys(constraint, required)
        if key == "curves":
            if not isinstance(value[key], list) or not 1 <= len(value[key]) <= MAX_POLYGON_CONTOURS:
                raise ValueError("Ожидался список кривых.")
            value = dict(value, curves=[_read_curve(curve) for curve in value["curves"]])
    elif shape in ("circle", "rectangle"):
        required = profile_keys | {"u", "v", "width"}
        if shape == "rectangle":
            required.add("height")
        _keys(value, required, profile_optional | {"height"})
        if "height" in value:
            _number(value["height"])
    else:
        raise ValueError("Неизвестная операция модели.")
    if "frame" in value:
        _keys(value["frame"], {"origin", "x", "normal"})
    return value


def _read_mesh(value):
    _keys(value, {"vertices", "triangles"})
    vertices, triangles = value["vertices"], value["triangles"]
    if not isinstance(vertices, list) or not 3 <= len(vertices) <= MAX_MESH_VERTICES:
        raise ValueError(f"Сетка должна содержать от 3 до {MAX_MESH_VERTICES} вершин.")
    if not isinstance(triangles, list) or not 1 <= len(triangles) <= MAX_MESH_TRIANGLES:
        raise ValueError(f"Сетка должна содержать от 1 до {MAX_MESH_TRIANGLES} треугольников.")
    coords = np.empty((len(vertices), 3), dtype="<f8")
    for index, row in enumerate(vertices):
        coords[index] = [_number(axis) for axis in _triplet(row, "Вершина")]
    if np.any(np.abs(coords) > MAX_MESH_COORDINATE):
        raise ValueError("Координата вершины сетки превышает допустимый диапазон.")
    faces = np.empty((len(triangles), 3), dtype="<u4")
    for index, triangle in enumerate(triangles):
        triplet = _triplet(triangle, "Треугольник")
        if not all(type(vertex) is int and 0 <= vertex < len(vertices) for vertex in triplet):
            raise ValueError("Треугольник ссылается на отсутствующую вершину сетки.")
        faces[index] = triplet
    return coords, faces


def _write_mesh(source):
    vertices, faces = source
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not 3 <= len(vertices) <= MAX_MESH_VERTICES
            or faces.ndim != 2 or faces.shape[1] != 3 or not 1 <= len(faces) <= MAX_MESH_TRIANGLES):
        raise ValueError("Размер исходной сетки превышает допустимые пределы или сетка пуста.")
    if (vertices.dtype.kind not in "iuf" or not np.isfinite(vertices).all()
            or np.any(vertices < -MAX_MESH_COORDINATE) or np.any(vertices > MAX_MESH_COORDINATE)):
        raise ValueError("Координаты исходной сетки выходят за допустимые пределы.")
    if faces.dtype.kind not in "iu" or faces.min() < 0 or faces.max() >= len(vertices):
        raise ValueError("Треугольник ссылается на отсутствующую вершину сетки.")
    return dict(vertices=vertices.tolist(), triangles=faces.tolist())


def _dump_document(document, stream):
    mesh = document.get("mesh")
    if mesh is None:
        json.dump(document, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")
        return
    fields = {key: value for key, value in document.items() if key != "mesh"}
    header = json.dumps(fields, ensure_ascii=False, allow_nan=False, indent=2)
    stream.write(header[:-2] + ',\n  "mesh": {\n')
    for name in ("vertices", "triangles"):
        stream.write(f'    "{name}": [\n')
        for index, row in enumerate(mesh[name]):
            if index:
                stream.write(",\n")
            stream.write("      " + json.dumps(row, allow_nan=False))
        stream.write("\n    ],\n" if name == "vertices" else "\n    ]\n")
    stream.write("  }\n}\n")


def save(path, part):
    """Atomically save a single model without plate placement or print settings."""
    path = Path(path)
    name = _name(part.name)
    if part.history is None:
        steps, tip, source = [{"operation": "mesh"}], 0, construction_mesh(part)
    else:
        steps = checked_features(part.history.steps)
        tip, source = part.history.tip, part.history.source
    features = [dict(step, curves=[_write_curve(curve) for curve in step["curves"]]) if "curves" in step
                else step for step in steps]
    angles, scale, mirrored = _transform(dict(
        rotationDegrees=list(part.angles), scalePercent=list(part.scale), mirrored=list(part.mirrored)))
    document = dict(format=FORMAT, version=VERSION, units="mm", name=name, features=features)
    if tip + 1 < len(features):
        document["activeFeatureCount"] = tip + 1
    if tuple(angles) != (0., 0., 0.) or tuple(scale) != (100., 100., 100.) or any(mirrored):
        document["transform"] = dict(rotationDegrees=angles, scalePercent=scale, mirrored=mirrored)
    if source is not None:
        document["mesh"] = _write_mesh(source)

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=".liquidmodel-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            _dump_document(document, stream)
            stream.flush()
            if os.fstat(stream.fileno()).st_size > MAX_FILE_BYTES:
                raise ValueError("Файл модели превышает 64 МиБ.")
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load(path):
    """Read, validate and replay the active prefix of one model."""
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("Файл модели превышает 64 МиБ.")
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
        _keys(document, _HEADER, {"$schema", "activeFeatureCount", "mesh", "transform"})
        if "$schema" in document and not isinstance(document["$schema"], str):
            raise ValueError("Поле $schema должно содержать адрес схемы в виде строки.")
        if document["format"] != FORMAT or document["units"] != "mm":
            raise ValueError("Ожидался формат liquidmodel в миллиметрах.")
        if type(document["version"]) is not int or document["version"] != VERSION:
            raise ValueError("Неподдерживаемая версия файла модели.")
        name = _name(document["name"])
        entries = document["features"]
        if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FEATURES:
            raise ValueError(f"В модели должно быть от 1 до {MAX_FEATURES} операций.")
        steps = checked_features([_read_feature(entry) for entry in entries], solve_constraints=True)
        count = document.get("activeFeatureCount", len(steps))
        if type(count) is not int or not 1 <= count <= len(steps):
            raise ValueError("Некорректное число активных операций модели.")
        angles, scale, mirrored = _transform(document.get("transform", {}))
        needs_mesh = steps[0]["operation"] == "mesh"
        if needs_mesh != ("mesh" in document):
            raise ValueError("Исходная сетка нужна только для первой операции mesh.")
        source = _read_mesh(document["mesh"]) if needs_mesh else None
        vertices, faces = build_features(steps[:count], source=source)
        part = Part.load(name, vertices, faces)
        for axis, reflect in enumerate(mirrored):
            if reflect:
                part = part.mirror(axis)
        return part.transform(angles, scale, (0., 0.)).with_features(steps, count - 1, source)
    except (UnicodeError, RecursionError, OverflowError) as exc:
        raise ValueError("Повреждён текстовый файл модели.") from exc


def _main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Проверка текстовой модели Liquid Slicer.")
    parser.add_argument("command", choices=["check"])
    parser.add_argument("filename", type=Path)
    arguments = parser.parse_args()
    try:
        part = load(arguments.filename)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Ошибка модели: {exc}\n")
    print(f"{part.name}: {part.history.tip + 1} из {len(part.history.steps)} операций; "
          f"{len(part.original)} вершин, {len(part.faces)} треугольников.")


if __name__ == "__main__":
    _main()
