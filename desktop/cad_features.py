"""Rebuild a part from extruded profiles in a fixed construction frame."""

import math
import numpy as np

from solid_engine import boolean_mesh, check_cancelled, polygon_mesh, primitive_mesh, validate_curved_profile, run_mesh
import json


MAX_FEATURES = 64
LIMIT = 10_000
MAX_POLYGON_POINTS = 256
MAX_POLYGON_CONTOURS = 32
MAX_PROFILE_POINTS = 1024
MAX_CONSTRAINTS = 4 * MAX_PROFILE_POINTS
CONSTRAINT_TOLERANCE = 1e-7
ROUNDING = 8 * np.finfo(float).eps
FLOAT_MAX = float(np.finfo(float).max)
# Columns are the U, V, and normal axes of each construction plane.
PLANES = {
    "XY": np.eye(3),
    "XZ": np.array([[1., 0., 0.], [0., 0., -1.], [0., 1., 0.]]),
    "YZ": np.array([[0., 0., 1.], [1., 0., 0.], [0., 1., 0.]]),
}
OPERATIONS = ("union", "difference", "intersection")
EDGE_OPERATIONS = ("chamfer", "fillet")
LINEAR_PATTERN = "linearPattern"
CIRCULAR_PATTERN = "circularPattern"
PATTERN_OPERATIONS = (LINEAR_PATTERN, CIRCULAR_PATTERN)
WRAP_OPERATIONS = ("wrapEmboss", "wrapCut")
MAX_PATTERN_COUNT = 128


def _number(feature, key, label, *, positive=False, nonzero=False):
    value = feature.get(key)
    if (type(value) not in (int, float) or not -LIMIT <= value <= LIMIT
            or (positive and value <= 0) or (nonzero and value == 0)):
        interval = "больше нуля и не больше 10 000 мм" if positive else "от −10 000 до 10 000 мм"
        if nonzero:
            interval += ", кроме нуля"
        raise ValueError(f"{label} — {interval}.")
    return float(value)


def _orientation(a, b, point):
    ab, ap = b - a, point - a
    left = ab[..., 0] * ap[..., 1]
    right = ab[..., 1] * ap[..., 0]
    cross = left - right
    tolerance = ROUNDING * (np.abs(left) + np.abs(right))
    return (cross > tolerance).astype(np.int8) - (cross < -tolerance)


def _intersecting_sides(a, b, c, d):
    boxes_overlap = np.all(np.maximum(np.minimum(a, b), np.minimum(c, d)) <=
                           np.minimum(np.maximum(a, b), np.maximum(c, d)), axis=-1)
    return boxes_overlap & (_orientation(a, b, c) * _orientation(a, b, d) <= 0) & (
        _orientation(c, d, a) * _orientation(c, d, b) <= 0)


def _check_simple_ring(points):
    """Check that the supplied vertices trace a simple closed contour."""
    if len(set(map(tuple, points))) != len(points):
        raise ValueError("Точки контура не должны повторяться, в том числе при замыкании.")
    while True:
        before, after = np.roll(points, 1, axis=0), np.roll(points, -1, axis=0)
        straight = _orientation(before, points, after) == 0
        if not straight.any():
            break
        forward = np.einsum("ij,ij->i", points - before, after - points)
        if np.any(forward[straight] <= 0):
            raise ValueError("Смежные стороны контура не должны накладываться или разворачиваться назад.")
        points = points[~straight]
        if len(points) < 3:
            raise ValueError("Контур должен охватывать ненулевую площадь.")

    next_points = np.roll(points, -1, axis=0)
    i, j = np.triu_indices(len(points), 2)
    other = (i != 0) | (j != len(points) - 1)
    i, j = i[other], j[other]
    if np.any(_intersecting_sides(points[i], next_points[i], points[j], next_points[j])):
        raise ValueError("Несмежные стороны контура не должны пересекаться или касаться.")

    shifted = points - points[0]
    following = np.roll(shifted, -1, axis=0)
    left = shifted[:, 0] * following[:, 1]
    right = shifted[:, 1] * following[:, 0]
    area = math.fsum(left - right)
    if abs(area) <= ROUNDING * math.fsum(np.abs(left) + np.abs(right)):
        raise ValueError("Контур должен охватывать ненулевую площадь.")
    return points


def _point(pair):
    if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not all(
            type(coordinate) in (int, float) and -LIMIT <= coordinate <= LIMIT for coordinate in pair):
        raise ValueError("Координаты каждой точки должны быть числами от −10 000 до 10 000 мм.")
    return [float(coordinate) for coordinate in pair]


def _checked_polygon_points(value, *, check_geometry=True):
    if not isinstance(value, (list, tuple)) or not 3 <= len(value) <= MAX_POLYGON_POINTS:
        raise ValueError(f"Контур должен содержать от 3 до {MAX_POLYGON_POINTS} точек.")
    points = [_point(pair) for pair in value]
    return points, _check_simple_ring(np.asarray(points)) if check_geometry else None


def _checked_polygon_contours(value, *, check_geometry=True):
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= MAX_POLYGON_CONTOURS:
        raise ValueError(f"Эскиз должен содержать от 1 до {MAX_POLYGON_CONTOURS} контуров.")
    if not all(isinstance(ring, (list, tuple)) for ring in value):
        raise ValueError("Передайте список контуров эскиза.")
    if sum(map(len, value)) > MAX_PROFILE_POINTS:
        raise ValueError(f"Эскиз должен содержать не более {MAX_PROFILE_POINTS} точек.")
    contours, sides = [], []
    for value_ring in value:
        points, ring = _checked_polygon_points(value_ring, check_geometry=check_geometry)
        contours.append(points)
        if ring is None:
            continue
        ends = np.roll(ring, -1, axis=0)
        for other, other_ends in sides:
            if np.any(_intersecting_sides(ring[:, None, :], ends[:, None, :],
                                          other[None, :, :], other_ends[None, :, :])):
                raise ValueError("Контуры эскиза не должны пересекаться или касаться.")
        sides.append((ring, ends))
    return contours


def _checked_polygon_curves(value, *, validate_geometry):
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= MAX_POLYGON_CONTOURS:
        raise ValueError(f"Эскиз должен содержать от 1 до {MAX_POLYGON_CONTOURS} контуров.")
    curves, total = [], 0
    for curve in value:
        kind = curve.get("kind") if isinstance(curve, dict) else None
        if kind == "circle":
            curves.append(dict(kind=kind, center=_point(curve.get("center")),
                               radius=_number(curve, "radius", "Радиус окружности", positive=True)))
            total += 2
        elif kind == "path":
            points, bulges = curve.get("points"), curve.get("bulges")
            if not isinstance(points, (list, tuple)) or not 2 <= len(points) <= MAX_POLYGON_POINTS:
                raise ValueError(f"Контур с дугами должен содержать от 2 до {MAX_POLYGON_POINTS} точек.")
            if (not isinstance(bulges, (list, tuple)) or len(bulges) != len(points)
                    or not all(type(value) in (int, float) and abs(value) <= FLOAT_MAX for value in bulges)):
                raise ValueError("Каждая сторона контура должна иметь конечный коэффициент дуги.")
            curves.append(dict(kind=kind, points=[_point(pair) for pair in points], bulges=list(map(float, bulges))))
            total += len(points)
        else:
            raise ValueError("Выберите ломаный контур или окружность.")
    if total > MAX_PROFILE_POINTS:
        raise ValueError(f"Эскиз должен содержать не более {MAX_PROFILE_POINTS} точек.")
    if validate_geometry:
        validate_curved_profile(curves)
    return curves


def _constraint_rings(profile):
    if "curves" in profile:
        return [([curve["center"]], None) if curve["kind"] == "circle"
                else (curve["points"], curve["bulges"]) for curve in profile["curves"]]
    return [(points, [0.] * len(points)) for points in profile.get("contours", [profile.get("points")])]


def _angle_geometry(rings, first, second):
    def edge(ref):
        contour, vertex = ref
        if type(contour) is not int or not 0 <= contour < len(rings):
            return None
        points, bulges = rings[contour]
        if (type(vertex) is not int or not 0 <= vertex < len(points) or bulges is None or bulges[vertex] != 0):
            return None
        end = (vertex + 1) % len(points)
        if points[vertex] == points[end]:
            return None
        return ref, (contour, end)

    one, two = edge(first), edge(second)
    if one is None or two is None or set(one) == set(two):
        return None
    common = set(one) & set(two)
    if common:
        if one[1] in common:
            one = one[::-1]
        if two[1] in common:
            two = two[::-1]
    a, b, c, d = (rings[contour][0][vertex] for contour, vertex in (*one, *two))
    u, v = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
    cross = u[0] * v[1] - u[1] * v[0]
    dot = u[0] * v[0] + u[1] * v[1]
    return one, two, math.degrees(math.atan2(abs(cross), dot)), -1 if cross < 0 else 1


def _rotate_angle_endpoint(rings, components, first, second, degrees):
    a, b, c, d = (rings[contour][0][vertex] for contour, vertex in (*first, *second))
    u, v = b[0] - a[0], b[1] - a[1]
    length = math.hypot(u, v)
    radians = math.radians(degrees)
    cos, sin = math.cos(radians), math.sin(radians)
    direction = ((u * cos - v * sin) / length, (u * sin + v * cos) / length)
    groups = [axis.get(second[1], ((second[1],), False)) for axis in components]
    protected = (*first, second[0])
    free = [not fixed and not any(ref in group for ref in protected) for group, fixed in groups]
    required = None
    for axis, coordinate in enumerate(direction):
        if free[axis]:
            continue
        delta = d[axis] - c[axis]
        if abs(coordinate) <= 1e-12:
            if abs(delta) > CONSTRAINT_TOLERANCE:
                return False
        else:
            candidate = delta / coordinate
            if candidate <= 0 or (required is not None and abs(delta - required * coordinate) > CONSTRAINT_TOLERANCE):
                return False
            required = candidate

    size = math.hypot(d[0] - c[0], d[1] - c[1]) if required is None else required
    changes = [c[axis] + size * coordinate - d[axis] if free[axis] else 0.
               for axis, coordinate in enumerate(direction)]
    dx, dy = (d[axis] + change - c[axis] for axis, change in enumerate(changes))
    residual = math.atan2(direction[0] * dy - direction[1] * dx, direction[0] * dx + direction[1] * dy)
    if abs(math.degrees(residual)) > CONSTRAINT_TOLERANCE:
        return False
    for axis, (group, _) in enumerate(groups):
        if any(abs(rings[c][0][v][axis] + changes[axis]) > LIMIT for c, v in group):
            return False
    for axis, (group, _) in enumerate(groups):
        for contour, vertex in group:
            rings[contour][0][vertex][axis] += changes[axis]
    return True


def _adjust_point_distance(rings, components, first, second, value):
    def coordinate(ref, axis):
        return rings[ref[0]][0][ref[1]][axis]

    def bounds(group, axis):
        return (max(-LIMIT - coordinate(ref, axis) for ref in group),
                min(LIMIT - coordinate(ref, axis) for ref in group))

    axes = []
    for axis, groups in enumerate(components):
        start, start_fixed = groups.get(first, ((first,), False))
        end, end_fixed = groups.get(second, ((second,), False))
        shared = start is end
        start_bounds = (0., 0.) if shared or start_fixed else bounds(start, axis)
        end_bounds = (0., 0.) if shared or end_fixed else bounds(end, axis)
        free = start_bounds[0] != start_bounds[1] or end_bounds[0] != end_bounds[1]
        delta = coordinate(second, axis) - coordinate(first, axis)
        axes.append((start, end, start_bounds, end_bounds, free, delta))

    locked = math.hypot(*(delta for _, _, _, _, free, delta in axes if not free))
    free_length = math.hypot(*(delta for _, _, _, _, free, delta in axes if free))
    if locked > value or not any(axis[4] for axis in axes):
        return False
    length = math.sqrt((value - locked) * (value + locked))

    def try_direction(direction):
        moves = []
        for axis, (_, _, start_bounds, end_bounds, free, delta) in enumerate(axes):
            change = direction[axis] * length - delta if free else 0.
            low = max(start_bounds[0], end_bounds[0] - change)
            high = min(start_bounds[1], end_bounds[1] - change)
            if low > high:
                return False
            start_move = max(low, min(0., high))
            moves.append((start_move, start_move + change))
        for axis, ((start, end, *_), shifts) in enumerate(zip(axes, moves)):
            for group, shift in zip((start, end), shifts):
                for contour, vertex in group:
                    rings[contour][0][vertex][axis] += shift
        return True

    if free_length and try_direction([delta / free_length if free else 0.
                                     for _, _, _, _, free, delta in axes]):
        return True
    return any(free and try_direction((sign, 0.) if axis == 0 else (0., sign))
               for axis, (_, _, _, _, free, _) in enumerate(axes) for sign in (1., -1.))


def _adjust_fixed_center_distances(rings, components, ref, links):
    def point(vertex):
        return rings[vertex[0]][0][vertex[1]]

    first, r = links[0]
    a, moving = point(first), point(ref)
    second = next(((center, value) for center, value in links if point(center) != a), None)
    if second is None:
        return False
    center, s = second
    b = point(center)
    groups = [axis.get(ref, ((ref,), False)) for axis in components]
    if all(fixed for _, fixed in groups):
        return False

    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if not length or length > r + s + CONSTRAINT_TOLERANCE or length < abs(r - s) - CONSTRAINT_TOLERANCE:
        return False
    u, v = dx / length, dy / length
    along = (length * length + (r - s) * (r + s)) / (2 * length)
    height = math.sqrt(max(0., (r - along) * (r + along)))
    sign = -1 if (moving[1] - a[1]) * u - (moving[0] - a[0]) * v < 0 else 1
    for side in (sign, -sign):
        target = (a[0] + u * along - v * height * side, a[1] + v * along + u * height * side)
        if any(fixed and abs(target[axis] - moving[axis]) > CONSTRAINT_TOLERANCE
               for axis, (_, fixed) in enumerate(groups)):
            continue
        shifts = [0. if fixed else target[axis] - moving[axis]
                  for axis, (_, fixed) in enumerate(groups)]
        if any(abs(math.hypot(*(moving[axis] + shifts[axis] - point(center)[axis] for axis in range(2)))
                   - value) > CONSTRAINT_TOLERANCE for center, value in links):
            continue
        if any(abs(point(vertex)[axis] + shifts[axis]) > LIMIT
               for axis, (group, _) in enumerate(groups) for vertex in group):
            continue
        for axis, (group, _) in enumerate(groups):
            for vertex in group:
                point(vertex)[axis] += shifts[axis]
        return True
    return False


def _check_nonlinear_constraints(rings, angles, distances, components, *, solve):
    if not (angles or distances):
        return

    def geometry(angle):
        first = angle["contour"], angle["vertex"]
        second = angle["otherContour"], angle["otherVertex"]
        return _angle_geometry(rings, first, second)

    def agrees(shape, angle):
        return (shape is not None and shape[3] == angle["side"]
                and abs(shape[2] - angle["value"]) <= CONSTRAINT_TOLERANCE)

    def distance_agrees(first, second, value):
        a, b = (rings[contour][0][vertex] for contour, vertex in (first, second))
        return abs(math.hypot(b[0] - a[0], b[1] - a[1]) - value) <= CONSTRAINT_TOLERANCE

    if not solve:
        for index, first, second, value in distances:
            if not distance_agrees(first, second, value):
                raise ValueError(f"Геометрия эскиза не удовлетворяет ограничению {index}.")
        for index, angle in angles:
            if not agrees(geometry(angle), angle):
                raise ValueError(f"Геометрия эскиза не удовлетворяет ограничению {index}.")
        return

    conflict = "Не удалось согласовать угловое ограничение с другими связями эскиза."
    fixed_links = {}
    for _, first, second, value in distances:
        for moving, center in ((first, second), (second, first)):
            if all(axis.get(center, ((), False))[1] for axis in components):
                fixed_links.setdefault(moving, []).append((center, value))
    for _ in range(64 if distances else 8):
        changed = False
        for _, angle in angles:
            shape = geometry(angle)
            if shape is None:
                raise ValueError("Для угла нужны две разные прямые стороны ненулевой длины.")
            if agrees(shape, angle):
                continue
            first, second, _, _ = shape
            degrees = angle["side"] * angle["value"]
            if (_rotate_angle_endpoint(rings, components, first, second, degrees)
                    or _rotate_angle_endpoint(rings, components, second, first, -degrees)):
                changed = True
        for moving, links in fixed_links.items():
            if (len(links) >= 2 and any(not distance_agrees(moving, center, value) for center, value in links)
                    and _adjust_fixed_center_distances(rings, components, moving, links)):
                changed = True
        for _, first, second, value in distances:
            if not distance_agrees(first, second, value) and _adjust_point_distance(rings, components, first, second, value):
                changed = True
        distances_agree = all(distance_agrees(first, second, value) for _, first, second, value in distances)
        if distances_agree and all(agrees(geometry(angle), angle) for _, angle in angles):
            return
        if not changed:
            break
    if not distances_agree:
        raise ValueError("Не удалось согласовать расстояние между точками с другими связями эскиза.")
    raise ValueError(conflict)


def _constraint_coordinates(graph, fixed, rings, axis, *, solve):
    # Keep the first coordinate in each component unless a fixed point anchors it.
    offsets, components = {}, {}
    for root in graph:
        if root in offsets:
            continue
        offsets[root] = 0.
        pending = [root]
        fixed_origin = None
        for source in pending:
            if source in fixed:
                value, index = fixed[source]
                origin = value - offsets[source]
                if fixed_origin is not None and abs(fixed_origin - origin) > CONSTRAINT_TOLERANCE:
                    raise ValueError(f"Ограничение {index} противоречит другим ограничениям эскиза.")
                fixed_origin = origin
            for target, delta, index in graph[source]:
                expected = offsets[source] + delta
                if target not in offsets:
                    offsets[target] = expected
                    pending.append(target)
                elif abs(offsets[target] - expected) > CONSTRAINT_TOLERANCE:
                    raise ValueError(f"Ограничение {index} противоречит другим ограничениям эскиза.")
        if solve:
            contour, vertex = root
            origin = rings[contour][0][vertex][axis] if fixed_origin is None else fixed_origin
            component = (pending, fixed_origin is not None)
            for contour, vertex in pending:
                components[contour, vertex] = component
                coordinate = origin + offsets[contour, vertex]
                if not -LIMIT <= coordinate <= LIMIT:
                    raise ValueError("Ограничения выводят контур за пределы координат эскиза.")
                rings[contour][0][vertex][axis] = coordinate
    return components


def _checked_constraints(value, profile, *, solve=False):
    if not isinstance(value, (list, tuple)) or len(value) > MAX_CONSTRAINTS:
        raise ValueError(f"Передайте список из не более {MAX_CONSTRAINTS} ограничений.")
    if not value:
        return []
    rings = _constraint_rings(profile)
    graph, fixed = [{}, {}], [{}, {}]
    measurements, angles, distances, result, seen = [], [], [], [], set()
    axes = {"horizontal": 1, "vertical": 0, "distanceU": 0, "distanceV": 1}
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Неверное описание ограничения {index}.")
        kind, contour, vertex = (item.get(key) for key in ("kind", "contour", "vertex"))
        if not isinstance(kind, str) or (kind not in ("fixed", "angle", "pointDistance") and kind not in axes):
            raise ValueError(f"Неизвестный тип ограничения {index}.")
        if type(contour) is not int or not 0 <= contour < len(rings):
            raise ValueError(f"Контур для ограничения {index} не найден.")
        points, bulges = rings[contour]
        if type(vertex) is not int or not 0 <= vertex < len(points):
            raise ValueError(f"Вершина для ограничения {index} не найдена.")
        current = (contour, vertex)
        key = (kind, contour, vertex)
        if kind == "pointDistance":
            other = item.get("otherContour"), item.get("otherVertex")
            c, v = other
            if (other == current or type(c) is not int or not 0 <= c < len(rings)
                    or type(v) is not int or not 0 <= v < len(rings[c][0])):
                raise ValueError(f"Для ограничения {index} укажите две разные точки эскиза.")
            distance = item.get("value")
            if type(distance) not in (int, float) or not 0 < distance <= 2 * LIMIT * math.sqrt(2):
                raise ValueError(f"Для ограничения {index} укажите допустимое положительное расстояние между точками.")
            key = (kind, *sorted((current, other)))
        if kind == "angle":
            other = item.get("otherContour"), item.get("otherVertex")
            side, degrees = item.get("side"), item.get("value")
            if _angle_geometry(rings, (contour, vertex), other) is None:
                raise ValueError(f"Для ограничения {index} нужны две разные прямые стороны ненулевой длины.")
            if type(side) is not int or side not in (-1, 1) or type(degrees) not in (int, float) or not 0 < degrees < 180:
                raise ValueError(f"Для ограничения {index} укажите угол больше 0° и меньше 180° и сторону ±1.")
            key = (kind, *sorted(((contour, vertex), other)))
        if key in seen:
            raise ValueError(f"Ограничение {index} повторяется.")
        seen.add(key)
        checked = dict(kind=kind, contour=contour, vertex=vertex)
        if kind == "pointDistance":
            checked.update(otherContour=other[0], otherVertex=other[1], value=float(distance))
            distances.append((index, current, other, float(distance)))
            result.append(checked)
            continue
        if kind == "angle":
            checked.update(otherContour=other[0], otherVertex=other[1], side=side, value=float(degrees))
            angles.append((index, checked))
            result.append(checked)
            continue
        if kind == "fixed":
            coordinates = _point(item.get("value"))
            checked["value"] = coordinates
            equations = [(axis, None, current, expected, points[vertex][axis])
                         for axis, expected in enumerate(coordinates)]
        else:
            if bulges is None or bulges[vertex] != 0:
                raise ValueError(f"Ограничение {index} требует прямого отрезка.")
            axis = axes[kind]
            following = (vertex + 1) % len(points)
            distance = 0.
            if kind in ("distanceU", "distanceV"):
                distance = item.get("value")
                if type(distance) not in (int, float) or not -2 * LIMIT <= distance <= 2 * LIMIT:
                    raise ValueError(f"Расстояние для ограничения {index} должно быть от −20 000 до 20 000 мм.")
                distance = float(distance)
                checked["value"] = distance
            elif "value" in item:
                raise ValueError(f"Для ограничения {index} не требуется числовое значение.")
            actual = points[following][axis] - points[vertex][axis]
            equations = [(axis, current, (contour, following), distance, actual)]
        for axis, start, end, expected, actual in equations:
            if start is None:
                graph[axis].setdefault(end, [])
                fixed[axis][end] = (expected, index)
            else:
                graph[axis].setdefault(start, []).append((end, expected, index))
                graph[axis].setdefault(end, []).append((start, -expected, index))
            measurements.append((index, actual, expected))
        result.append(checked)
    components = [_constraint_coordinates(coordinate_graph, fixed[axis], rings, axis, solve=solve)
                  for axis, coordinate_graph in enumerate(graph)]
    if not solve:
        for index, actual, expected in measurements:
            if abs(actual - expected) > CONSTRAINT_TOLERANCE:
                raise ValueError(f"Геометрия эскиза не удовлетворяет ограничению {index}.")
    _check_nonlinear_constraints(rings, angles, distances, components, solve=solve)
    return result


def _checked_pattern_direction(direction):
    if (not isinstance(direction, (list, tuple)) or len(direction) != 3 or
            not all(type(v) in (int, float) and -FLOAT_MAX <= v <= FLOAT_MAX for v in direction) or
            not any(direction)):
        raise ValueError("Задайте ненулевое направление массива.")
    return list(map(float, direction))


def _checked_pattern(feature, prior):
    source = feature.get("sourceFeature")
    if type(source) is not int or not 0 <= source < len(prior) or prior[source]["operation"] != "difference":
        raise ValueError("Для массива выберите предыдущую операцию вычитания.")
    count = feature.get("count")
    if type(count) is not int or not 2 <= count <= MAX_PATTERN_COUNT:
        raise ValueError(f"Количество элементов массива должно быть целым числом от 2 до {MAX_PATTERN_COUNT}.")
    operation = feature["operation"]
    if operation == LINEAR_PATTERN:
        return dict(operation=operation, sourceFeature=source, count=count,
                    direction=_checked_pattern_direction(feature.get("direction")),
                    spacing=_number(feature, "spacing", "Шаг массива", positive=True))
    origin = feature.get("axisOrigin")
    if (not isinstance(origin, (list, tuple)) or len(origin) != 3 or
            not all(type(v) in (int, float) and -LIMIT <= v <= LIMIT for v in origin)):
        raise ValueError("Координаты точки оси должны быть числами от −10 000 до 10 000 мм.")
    angle = feature.get("angleDegrees")
    if type(angle) not in (int, float) or not -360. <= angle <= 360. or not angle:
        raise ValueError("Задайте ненулевой угол массива от −360° до 360°.")
    return dict(operation=operation, sourceFeature=source, count=count, axisOrigin=list(map(float, origin)),
                axisDirection=_checked_pattern_direction(feature.get("axisDirection")), angleDegrees=float(angle))


def _checked_frame(value):
    if not isinstance(value, dict) or set(value) != {"origin", "x", "normal"}:
        raise ValueError("Укажите систему координат грани.")
    vectors = []
    for key in ("origin", "x", "normal"):
        vector = value.get(key)
        if (not isinstance(vector, (list, tuple)) or len(vector) != 3 or
                not all(type(v) in (int, float) and math.isfinite(v) for v in vector)):
            raise ValueError("Координаты системы грани должны быть конечными числами.")
        vectors.append(np.asarray(vector, dtype=float))
    origin, x, normal = vectors
    if (abs(np.linalg.norm(x) - 1.) > 1e-6 or abs(np.linalg.norm(normal) - 1.) > 1e-6
            or abs(np.dot(x, normal)) > 1e-6):
        raise ValueError("Оси системы грани должны быть единичными и перпендикулярными.")
    return dict(origin=origin.tolist(), x=x.tolist(), normal=normal.tolist())


def _feature_frame(feature):
    if feature["plane"] != "face":
        return np.zeros(3), PLANES[feature["plane"]]
    frame = feature["frame"]
    x, normal = np.asarray(frame["x"]), np.asarray(frame["normal"])
    return np.asarray(frame["origin"]), np.column_stack((x, np.cross(normal, x), normal))


def _finite_ends(feature):
    offset, depth = feature["offset"], feature["depth"]
    extent = feature.get("extent", "blind")
    if extent == "symmetric":
        return offset - depth / 2, offset + depth / 2
    if extent == "twoSided":
        return offset - feature["reverseDepth"], offset + depth
    return offset, offset + depth


def _cylinder_geometry(feature):
    if (feature.get("shape") != "circle" or feature.get("operation") not in ("new", *OPERATIONS)
            or feature.get("extent") == "throughAll"):
        raise ValueError("Источник привязки должен быть цилиндрическим выдавливанием с конечной глубиной.")
    origin, axes = _feature_frame(feature)
    center = origin + axes[:, 0] * feature["u"] + axes[:, 1] * feature["v"]
    return center, axes, feature["width"] / 2, _finite_ends(feature)


def _attachment_frame(source, attachment):
    center, axes, radius, (start, end) = _cylinder_geometry(source)
    angle = math.radians(attachment["angleDegrees"])
    radial = axes[:, 0] * math.cos(angle) + axes[:, 1] * math.sin(angle)
    origin = center + radius * radial + axes[:, 2] * (start + (end - start) * attachment["axialFraction"])
    return dict(origin=origin.tolist(), x=(axes[:, 2] * attachment["axisSign"]).tolist(),
                normal=(radial * attachment["normalSign"]).tolist())


def attach_tangent_plane(steps, feature):
    """Attach a newly picked tangent frame only when exactly one cylinder matches it."""
    if feature.get("operation") != "tangentPlane" or "attachment" in feature:
        return feature
    try:
        frame = _checked_frame(feature.get("frame"))
        previous = checked_features(steps, validate_geometry=False)
    except ValueError:
        return feature
    matches = []
    for index, source in enumerate(previous):
        try:
            center, axes, radius, (start, end) = _cylinder_geometry(source)
        except (ValueError, KeyError):
            continue
        delta = np.asarray(frame["origin"]) - center
        axial = float(delta @ axes[:, 2])
        radial = delta - axial * axes[:, 2]
        distance = np.linalg.norm(radial)
        tolerance = 1e-6 * max(1., radius, abs(start), abs(end))
        fraction = (axial - start) / (end - start)
        if abs(distance - radius) > tolerance or not -1e-6 <= fraction <= 1 + 1e-6 or distance == 0:
            continue
        radial /= distance
        normal_dot = float(np.dot(frame["normal"], radial))
        axis_dot = float(np.dot(frame["x"], axes[:, 2]))
        if abs(abs(normal_dot) - 1) > 1e-6 or abs(abs(axis_dot) - 1) > 1e-6:
            continue
        matches.append(dict(cylinderFeature=index,
                            angleDegrees=math.degrees(math.atan2(radial @ axes[:, 1], radial @ axes[:, 0])),
                            axialFraction=max(0., min(1., fraction)),
                            normalSign=1 if normal_dot > 0 else -1, axisSign=1 if axis_dot > 0 else -1))
    return dict(feature, attachment=matches[0]) if len(matches) == 1 else feature


def _checked_attachment(value, checked):
    keys = {"cylinderFeature", "angleDegrees", "axialFraction", "normalSign", "axisSign"}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("Повреждена привязка касательной плоскости.")
    ref, angle, fraction = (value[k] for k in ("cylinderFeature", "angleDegrees", "axialFraction"))
    if (type(ref) is not int or not 0 <= ref < len(checked)
            or type(angle) not in (int, float) or not -180 <= angle <= 180
            or type(fraction) not in (int, float) or not 0 <= fraction <= 1
            or type(value["normalSign"]) is not int or value["normalSign"] not in (-1, 1)
            or type(value["axisSign"]) is not int or value["axisSign"] not in (-1, 1)):
        raise ValueError("Повреждена привязка касательной плоскости.")
    _cylinder_geometry(checked[ref])
    return dict(cylinderFeature=ref, angleDegrees=float(angle), axialFraction=float(fraction),
                normalSign=value["normalSign"], axisSign=value["axisSign"])


def checked_features(sequence, *, validate_geometry=True, solve_constraints=False):
    if not isinstance(sequence, (list, tuple)) or not 1 <= len(sequence) <= MAX_FEATURES:
        raise ValueError(f"Построение должно содержать от 1 до {MAX_FEATURES} операций.")
    checked = []
    for index, feature in enumerate(sequence, start=1):
        try:
            if not isinstance(feature, dict):
                raise ValueError("Ожидались параметры построения.")
            plane, shape, operation = (feature.get(key) for key in ("plane", "shape", "operation"))
            if "attachment" in feature and operation != "tangentPlane":
                raise ValueError("Привязка к цилиндру доступна только для касательной плоскости.")
            if operation in ("mesh", *PATTERN_OPERATIONS, *EDGE_OPERATIONS) and (
                    "extent" in feature or "reverseDepth" in feature):
                raise ValueError("Режим глубины доступен только для выдавливания.")
            if "constraints" in feature and (shape != "polygon" or operation in ("mesh", *PATTERN_OPERATIONS, *EDGE_OPERATIONS)):
                raise ValueError("Ограничения доступны только в контурном эскизе.")
            if operation == "mesh" and index == 1:
                checked.append({"operation": "mesh"})
                continue
            if operation == "tangentPlane":
                if index == 1:
                    raise ValueError("Для касательной плоскости нужно основание.")
                frame = _checked_frame(feature.get("frame"))
                datum = dict(operation=operation, frame=frame)
                if "attachment" in feature:
                    attachment = _checked_attachment(feature["attachment"], checked)
                    datum.update(attachment=attachment, frame=_attachment_frame(checked[attachment["cylinderFeature"]], attachment))
                checked.append(datum)
                continue
            if operation in PATTERN_OPERATIONS:
                checked.append(_checked_pattern(feature, checked))
                continue
            if operation in EDGE_OPERATIONS:
                from edge_reference import checked_edge_set

                if index == 1:
                    raise ValueError("Для обработки ребра нужно основание.")
                scale = feature.get("scale")
                if (not isinstance(scale, (list, tuple)) or len(scale) != 3 or
                        not all(type(v) in (float, int) and .01 <= v <= 10000 for v in scale)):
                    raise ValueError("Повреждён масштаб обработки ребра.")
                refs = checked_edge_set(feature)
                targets = {"edge": refs[0]} if len(refs) == 1 else {"edges": refs}
                checked.append(dict(operation=operation, size=_number(feature, "size", "Размер", positive=True),
                                    scale=list(scale), **targets))
                continue
            if not isinstance(plane, str) or plane not in (*PLANES, "face"):
                raise ValueError("Выберите плоскость XY, XZ или YZ.")
            if "planeFeature" in feature:
                ref = feature["planeFeature"]
                if (plane != "face" or type(ref) is not int or not 0 <= ref < len(checked)
                        or checked[ref]["operation"] != "tangentPlane"):
                    raise ValueError("Выберите предыдущую касательную плоскость.")
            if plane != "face" and "frame" in feature:
                raise ValueError("Система координат грани доступна только для плоскости грани.")
            if plane == "face" and index == 1:
                raise ValueError("Для эскиза на грани нужно существующее тело.")
            if shape not in ("rectangle", "circle", "polygon"):
                raise ValueError("Выберите прямоугольник, круг или многоугольник.")
            if index == 1 and operation != "new":
                raise ValueError("Первая операция должна создавать тело.")
            if index > 1 and operation not in (*OPERATIONS, *WRAP_OPERATIONS):
                raise ValueError("Выберите объединение, вычитание или пересечение.")
            if operation in WRAP_OPERATIONS:
                if (plane != "face" or "planeFeature" not in feature or "extent" in feature
                        or "reverseDepth" in feature or feature.get("offset") != 0):
                    raise ValueError("Для обёртки нужна привязанная касательная плоскость, нулевое смещение и обычная глубина.")
                if "attachment" not in checked[feature["planeFeature"]]:
                    raise ValueError("Касательная плоскость не привязана к цилиндру.")
            extent = feature.get("extent", "blind")
            if extent not in ("blind", "symmetric", "twoSided", "throughAll"):
                raise ValueError("Выберите допустимый режим глубины.")
            if extent == "throughAll" and operation != "difference":
                raise ValueError("Сквозное выдавливание доступно только для вычитания.")
            if extent == "throughAll" and "depth" in feature:
                raise ValueError("Для сквозного выдавливания глубина не задаётся.")
            if extent != "twoSided" and "reverseDepth" in feature:
                raise ValueError("Обратная глубина доступна только для двух сторон.")
            profile = dict(plane=plane, shape=shape, operation=operation,
                           offset=_number(feature, "offset", "Смещение плоскости"))
            if plane == "face":
                profile["frame"] = _checked_frame(feature.get("frame"))
                if "planeFeature" in feature:
                    profile["planeFeature"] = feature["planeFeature"]
                    profile["frame"] = dict(checked[feature["planeFeature"]]["frame"])
            if "extent" in feature:
                profile["extent"] = extent
            if extent != "throughAll":
                profile["depth"] = _number(feature, "depth", "Глубина", positive=extent != "blind" or operation in WRAP_OPERATIONS, nonzero=True)
            if extent == "twoSided":
                profile["reverseDepth"] = _number(feature, "reverseDepth", "Обратная глубина", positive=True)
            if shape == "polygon":
                solve = solve_constraints and bool(feature.get("constraints"))
                if "curves" in feature:
                    if "points" in feature or "contours" in feature:
                        raise ValueError("Передайте только одно описание контуров эскиза.")
                    profile["curves"] = _checked_polygon_curves(feature["curves"], validate_geometry=validate_geometry and not solve)
                elif "contours" in feature:
                    if "points" in feature:
                        raise ValueError("Эскиз должен содержать либо точки, либо список контуров.")
                    profile["contours"] = _checked_polygon_contours(feature["contours"], check_geometry=not solve)
                else:
                    profile["points"], _ = _checked_polygon_points(feature.get("points"), check_geometry=not solve)
                constraints = _checked_constraints(feature.get("constraints", []), profile, solve=solve)
                if solve:
                    if "curves" in profile:
                        if validate_geometry:
                            validate_curved_profile(profile["curves"])
                    elif "contours" in profile:
                        _checked_polygon_contours(profile["contours"])
                    else:
                        _check_simple_ring(np.asarray(profile["points"]))
                if constraints:
                    profile["constraints"] = constraints
            else:
                width = _number(feature, "width", "Ширина или диаметр", positive=True)
                profile.update(u=_number(feature, "u", "Координата U"), v=_number(feature, "v", "Координата V"),
                               width=width, height=width if shape == "circle" else _number(
                                   feature, "height", "Высота профиля", positive=True))
            checked.append(profile)
        except ValueError as exc:
            raise ValueError(f"Операция {index}. {exc}") from exc
    return checked


def _unit_direction(values):
    direction = np.asarray(values)
    direction = direction / np.max(np.abs(direction))
    return direction / np.linalg.norm(direction)


def _pattern_copies(vertices, feature):
    count = feature["count"]
    if feature["operation"] == LINEAR_PATTERN:
        step = _unit_direction(feature["direction"]) * feature["spacing"]
        for index in range(1, count):
            yield vertices + step * index
        return

    origin = np.asarray(feature["axisOrigin"])
    axis = _unit_direction(feature["axisDirection"])
    angle = feature["angleDegrees"]
    step = math.radians(angle) / (count if abs(angle) == 360. else count - 1)
    relative = vertices - origin
    parallel = np.outer(relative @ axis, axis)
    radial = relative - parallel
    tangent = np.cross(axis, radial)
    fixed = origin + parallel
    for index in range(1, count):
        radians = step * index
        yield fixed + radial * math.cos(radians) + tangent * math.sin(radians)


def _pattern_batch(batch, faces):
    if len(batch) == 1:
        return batch[0], faces
    copies = np.concatenate(batch)
    indices = np.concatenate([faces + i * len(batch[0]) for i in range(len(batch))])
    return copies, indices


def _pattern_meshes(base, tool, feature, cancel):
    vertices, faces = tool
    yield base
    stock_low, stock_high = base[0].min(axis=0), base[0].max(axis=0)
    # Strictly separate bounds guarantee a valid multi-shell tool. Intersecting
    # or touching copies are sent as separate Boolean operands.
    batch_size = max(1, 65536 // len(faces))
    batch, bounds = [], []
    for copy in _pattern_copies(vertices, feature):
        check_cancelled(cancel)
        low, high = copy.min(axis=0), copy.max(axis=0)
        if np.any(low > stock_high) or np.any(high < stock_low):
            continue
        if len(batch) == batch_size or any(not np.any((low > top) | (high < bottom)) for bottom, top in bounds):
            yield _pattern_batch(batch, faces)
            batch, bounds = [], []
        batch.append(copy)
        bounds.append((low, high))
    if batch:
        yield _pattern_batch(batch, faces)


def _wrap_mesh(feature, checked, cancel, *, probe=False):
    datum = checked[feature["planeFeature"]]
    attachment = datum["attachment"]
    cylinder = checked[attachment["cylinderFeature"]]
    center, basis, radius, ends = _cylinder_geometry(cylinder)
    origin, axes = _feature_frame(feature)
    depth = feature["depth"]
    overlap = max(radius * .002, 1e-5)
    low, high = ((-overlap, depth) if feature["operation"] == "wrapEmboss" else (-depth, overlap))
    if probe:
        low, high = -1.2 * overlap, -.2 * overlap
    radial_sign = -1 if cylinder["operation"] == "difference" else 1
    if radius * math.cos(math.pi / 96) + min(low * radial_sign, high * radial_sign) <= 0:
        raise ValueError("Глубина обёртки достигает оси цилиндра.")
    if feature["shape"] == "polygon":
        profile = ({"curves": feature["curves"]} if "curves" in feature
                   else feature.get("contours", feature.get("points")))
        vertices, faces = polygon_mesh(0., 1., profile, cancel=cancel)
    else:
        kind = "cube" if feature["shape"] == "rectangle" else "cylinder"
        vertices, faces = primitive_mesh(kind, (1., 1., 1.), cancel=cancel)
        vertices = vertices * [feature["width"], feature["height"], 1.] + [feature["u"], feature["v"], .5]
    vertices = np.asarray(vertices, dtype=float)
    axial_origin = float((origin - center) @ basis[:, 2])
    axial = axial_origin + vertices[:, 0] * attachment["axisSign"]
    tolerance = 1e-7 * max(1., abs(ends[0]), abs(ends[1]))
    if axial.min() < min(ends) - tolerance or axial.max() > max(ends) + tolerance:
        raise ValueError("Профиль обёртки выходит за торцы цилиндра.")
    if np.ptp(vertices[:, 1]) >= 2 * math.pi * radius - 1e-8:
        raise ValueError("Профиль обёртки должен занимать меньше полного оборота цилиндра.")
    params = dict(vertices=vertices.tolist(), faces=np.asarray(faces, dtype=int).tolist(), radius=radius,
                  angle=math.radians(attachment["angleDegrees"]),
                  direction=-attachment["normalSign"] * attachment["axisSign"], low=low * radial_sign, high=high * radial_sign,
                  radial_sign=radial_sign, step_angle=max(.01, float(np.ptp(vertices[:, 1])) / radius / 128),
                  center=center.tolist(), axis=basis[:, 2].tolist(), u_axis=basis[:, 0].tolist(),
                  v_axis=basis[:, 1].tolist(), axial_origin=axial_origin, axis_sign=attachment["axisSign"])
    return run_mesh(["solid-wrap"], input_data=json.dumps(params, allow_nan=False).encode(), cancel=cancel)


def build_features(sequence, *, source=None, cancel=None):
    """Return one indexed solid in construction coordinates."""
    check_cancelled(cancel)
    result, profiles, tools = None, {}, {}
    # The extrusion command validates the geometry again in the same worker.
    features = checked_features(sequence, validate_geometry=False)
    pattern_sources = {feature["sourceFeature"] for feature in features if feature["operation"] in PATTERN_OPERATIONS}
    for index, feature in enumerate(features):
        check_cancelled(cancel)
        try:
            if feature["operation"] == "mesh":
                if source is None:
                    raise ValueError("Отсутствует исходная сетка детали.")
                result = source
                continue
            if feature["operation"] == "tangentPlane":
                continue
            if feature["operation"] in EDGE_OPERATIONS:
                from edge_finish import finish_construction_edges
                from edge_reference import resolve_edge_set

                refs = feature["edges"] if "edges" in feature else [feature["edge"]]
                picks = resolve_edge_set(*result, refs)
                result = finish_construction_edges(*result, picks, feature, cancel)
                continue
            if feature["operation"] in PATTERN_OPERATIONS:
                meshes = _pattern_meshes(result, tools[feature["sourceFeature"]], feature, cancel)
                result = boolean_mesh("difference", meshes, cancel=cancel)
                if not len(result[1]):
                    raise ValueError("Операция не даёт объёмной детали.")
                continue
            if feature["operation"] in WRAP_OPERATIONS:
                operand = _wrap_mesh(feature, features, cancel)
                probe = _wrap_mesh(feature, features, cancel, probe=True)
                contact = boolean_mesh("intersection", (result, probe), cancel=cancel)
                def volume(mesh):
                    vertices, faces = mesh
                    if not len(faces):
                        return 0.
                    triangles = vertices[faces] - vertices[0]
                    return abs(float(np.einsum("ij,ij->i", triangles[:, 0],
                                               np.cross(triangles[:, 1], triangles[:, 2])).sum())) / 6
                if volume(contact) < .9 * volume(probe):
                    raise ValueError("Поверхность цилиндра для обёртки отсутствует или повреждена.")
                kind = "union" if feature["operation"] == "wrapEmboss" else "difference"
                result = boolean_mesh(kind, (result, operand), cancel=cancel)
                if not len(result[1]):
                    raise ValueError("Операция не даёт объёмной детали.")
                continue
            extent = feature.get("extent", "blind")
            origin, axes = _feature_frame(feature)
            offset = feature["offset"]
            if extent == "throughAll":
                normal_coordinates = (result[0] - origin) @ axes[:, 2]
                low, high = float(normal_coordinates.min()), float(normal_coordinates.max())
                margin = max(1., (high - low) * .01, max(abs(low), abs(high)) * 1e-12)
                start, depth = low - margin, high - low + 2 * margin
            else:
                start, end = _finite_ends(feature)
                depth = end - start
            if feature["shape"] == "polygon":
                profile = ({"curves": feature["curves"]} if "curves" in feature
                           else feature["contours"] if "contours" in feature else feature["points"])
                if extent == "blind":
                    vertices, faces = polygon_mesh(start, depth, profile, cancel=cancel)
                else:
                    # The engine limits input offset and depth to 10,000 mm;
                    # derived extents can exceed that even for valid features.
                    vertices, faces = polygon_mesh(0., 1., profile, cancel=cancel)
                    vertices[:, 2] = vertices[:, 2] * depth + start
                    if np.ptp(vertices[:, 2]) == 0:
                        raise ValueError("Глубина слишком мала для заданных координат.")
                operand = vertices @ axes.T + origin, faces
            else:
                kind = "cube" if feature["shape"] == "rectangle" else "cylinder"
                if kind not in profiles:
                    profiles[kind] = primitive_mesh(kind, (1., 1., 1.), cancel=cancel)
                vertices, faces = profiles[kind]
                center = np.array([feature["u"], feature["v"], start + depth / 2])
                coords = vertices * [feature["width"], feature["height"], abs(depth)] + center
                if np.any(np.ptp(coords, axis=0) == 0):
                    raise ValueError("Размер профиля слишком мал для заданных координат.")
                operand = coords @ axes.T + origin, faces
            if index in pattern_sources:
                tools[index] = operand
            result = operand if result is None else boolean_mesh(feature["operation"], (result, operand), cancel=cancel)
            if not len(result[1]):
                raise ValueError("Операция не даёт объёмной детали.")
        except ValueError as exc:
            raise ValueError(f"Операция {index + 1}. {exc}") from exc
    check_cancelled(cancel)
    return result
