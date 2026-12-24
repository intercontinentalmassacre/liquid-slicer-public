"""Mesh placement in millimetres, relative to the centre of the resin printer's bed."""
from dataclasses import dataclass, field, replace
import json
from pathlib import Path
import sys
from uuid import uuid4

import numpy as np
import trimesh

GAP = 8.0

PART_LIMITS = {"brightness": (1, 100), "hollow": (0, 20), "cavitySpacing": (0, 30), "density": (1, 10000), "diameter": (.1, 2)}


def dose_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80 or not value.strip().isprintable():
        raise ValueError("Введите название профиля дозы длиной от 1 до 80 символов.")
    return value.strip()


def checked_model_dose(row):
    required = {"name", "bottom", "normal"}
    limits = {"bottomExposure": (1, 300), "normalExposure": (1, 120), "gamma": (0, 1)}
    if (not isinstance(row, dict) or not required <= row.keys() <= required | limits.keys()
            or any(type(row[k]) is not int or not 1 <= row[k] <= 100 for k in ("bottom", "normal"))):
        raise ValueError("Укажите яркость нижних и обычных слоёв от 1 до 100 %.")
    for key, (low, high) in limits.items():
        value = row.get(key)
        if value is not None and (type(value) not in (int, float) or not low <= value <= high):
            raise ValueError("Проверьте экспозицию и гамму профиля дозы CTB.")
    return {"name": dose_name(row["name"]), **{key: value for key, value in row.items()
                                              if key != "name" and value is not None}}


def checked_cavity_blocks(rows):
    if not isinstance(rows, list) or len(rows) > 32:
        raise ValueError("Для модели можно задать до 32 сплошных блоков.")
    for row in rows:
        if (not isinstance(row, list) or len(row) != 6
                or any(type(v) not in (int, float) or not (0 if i < 3 else .1) <= v <= 1000
                       for i, v in enumerate(row))):
            raise ValueError("Проверьте координаты и размеры сплошных блоков.")
    return [row.copy() for row in rows]


def cavity_args(close, blocks):
    if not 0 <= close <= 20:
        raise ValueError("Порог закрытия полостей должен быть от 0 до 20 мм.")
    args = ["--cavity-close", close] if close else []
    if blocks:
        args += ["--cavity-blocks", json.dumps(blocks)]
    return args


def checked_part_settings(values):
    if not isinstance(values, dict) or values.keys() - (PART_LIMITS.keys() | {"doseProfile", "calibration", "cavityBlocks", "cavityBlockFrame"}):
        raise ValueError("Неизвестные параметры модели.")
    values = values.copy()
    for key, value in values.items():
        if key == "calibration":
            if value not in ("exposure", "fit"):
                raise ValueError("Неизвестный вид калибровочной модели.")
            continue
        if key == "doseProfile":
            values[key] = checked_model_dose(value)
            continue
        if key == "cavityBlocks":
            values[key] = checked_cavity_blocks(value)
            continue
        if key == "cavityBlockFrame":
            frame = np.asarray(value, dtype=float)
            if frame.shape != (4, 3) or not np.isfinite(frame).all() or abs(np.linalg.det(frame[1:])) < 1e-12:
                raise ValueError("Повреждена система координат сплошных блоков.")
            values[key] = frame.tolist()
            continue
        lo, hi = PART_LIMITS[key]
        if (type(value) not in (int, float) or not lo <= value <= hi
                or key in ("density", "brightness") and type(value) is not int
                or key == "hollow" and 0 < value < .1
                or key == "cavitySpacing" and 0 < value < 1):
            raise ValueError("Проверьте параметры нарезки выбранной модели.")
    return values
# OpenCASCADE linear deflection is in the transferred shape's millimetres;
# angular deflection is in radians. Empty default options preserve the old loader.
STEP_DETAILS = {
    "default": ("Обычная — как прежде (0,01 мм; 0,5 рад)", {}),
    "draft": ("Черновая — быстрее (0,1 мм; 0,8 рад)", {"tol_linear": .1, "tol_angular": .8, "tol_relative": False}),
    "fine": ("Точная — плавные кривые (0,005 мм; 0,25 рад)", {"tol_linear": .005, "tol_angular": .25, "tol_relative": False}),
    "ultra": ("Очень точная — больше треугольников (0,001 мм; 0,1 рад)", {"tol_linear": .001, "tol_angular": .1, "tol_relative": False}),
}


def axis_scales(scale):
    values = np.asarray(scale, dtype=float)
    if values.ndim == 0:
        values = np.repeat(values, 3)
    if values.shape != (3,) or not np.all((values >= .01) & (values <= 10000)):
        raise ValueError("Масштаб по каждой оси должен быть от 0,01 до 10 000 %.")
    return tuple(values.tolist())


def orient(vertices, angles, scale):
    angles = np.asarray(angles, dtype=float)
    if angles.shape != (3,) or not np.isfinite(angles).all():
        raise ValueError("Проверьте углы поворота и масштаб.")
    matrix = trimesh.transformations.euler_matrix(*np.radians(angles))[:3, :3]
    xyz = (vertices * (np.asarray(axis_scales(scale)) / 100)) @ matrix.T
    xyz -= (xyz.max(axis=0) + xyz.min(axis=0)) / 2
    return np.ascontiguousarray(xyz, dtype="<f4")


@dataclass(frozen=True, eq=False)
class FeatureHistory:
    steps: tuple
    vertices: np.ndarray
    faces: np.ndarray
    tip: int
    source: tuple | None = None


@dataclass
class Part:
    id: str
    name: str
    original: np.ndarray
    faces: np.ndarray
    xyz: np.ndarray
    size: tuple
    base_size: tuple
    angles: tuple = (0, 0, 0)
    scale: tuple = (100, 100, 100)
    xy: tuple = (0, 0)
    mirrored: tuple = (False, False, False)
    bottom: float = 0.
    group: int | None = None
    instance: str = field(default_factory=lambda: uuid4().hex)
    settings: dict = field(default_factory=dict)
    hidden: bool = False
    print_enabled: bool = True
    cutter: bool = False
    history: FeatureHistory | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        # A direct mesh edit replaces these immutable buffers. Its result has
        # its own topology and must not be regenerated from the old sketches.
        history = self.history
        if history and (self.original is not history.vertices or self.faces is not history.faces):
            self.history = None

    def with_features(self, steps, tip=None, source=None):
        steps = tuple(steps)
        tip = len(steps) - 1 if tip is None else tip
        if type(tip) is not int or not 0 <= tip < len(steps):
            raise ValueError("Укажите существующую операцию истории.")
        mesh_step = isinstance(steps[0], dict) and steps[0].get("operation") == "mesh"
        if mesh_step != (source is not None):
            raise ValueError("Для исходной сетки нужны её вершины и грани.")
        if source is not None:
            if not isinstance(source, (tuple, list)) or len(source) != 2:
                raise ValueError("Повреждена исходная сетка.")
            vertices, faces = source
            if (not isinstance(vertices, np.ndarray) or not isinstance(faces, np.ndarray)
                    or vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices)
                    or not np.issubdtype(vertices.dtype, np.number) or not np.isrealobj(vertices)
                    or not np.isfinite(vertices).all()
                    or faces.ndim != 2 or faces.shape[1] != 3 or not len(faces)
                    or not np.issubdtype(faces.dtype, np.integer)
                    or faces.min() < 0 or faces.max() >= len(vertices)):
                raise ValueError("Повреждена исходная сетка.")
            source = (vertices, faces)
        return replace(self, history=FeatureHistory(steps, self.original, self.faces, tip, source))

    @classmethod
    def load(cls, name, vertices, faces):
        xyz = orient(vertices, (0, 0, 0), (100, 100, 100))
        size = tuple(np.ptp(xyz, axis=0).tolist())
        return cls(uuid4().hex, name, vertices, faces, xyz, size, base_size=size)

    def transform(self, angles, scale, xy):
        if len(xy) != 2 or not np.isfinite(xy).all():
            raise ValueError("Проверьте координаты X и Y.")
        scale = axis_scales(scale)
        xyz = orient(self.original, angles, scale)
        return replace(self, xyz=xyz, angles=tuple(angles), scale=scale, xy=tuple(xy),
                       size=tuple(np.ptp(xyz, axis=0).tolist()))

    def mirror(self, axis):
        if type(axis) is not int or axis not in (0, 1, 2):
            raise ValueError("Выберите ось зеркального отражения X, Y или Z.")
        # Reflect before positive scale and rotation; keep face IDs and outward normals.
        original = self.original.copy()
        original[:, axis] *= -1
        mirrored = list(self.mirrored)
        mirrored[axis] = not mirrored[axis]
        part = replace(self, original=original, faces=self.faces[:, [0, 2, 1]].copy(),
                       mirrored=tuple(mirrored))
        if self.history:
            part = part.with_features(self.history.steps, self.history.tip, self.history.source)
        return part.transform(self.angles, self.scale, self.xy)

    def place_on_face(self, normal):
        return self.align_normal(normal, (0., 0., -1.))

    def face_normal(self, face):
        if type(face) is not int or not 0 <= face < len(self.faces):
            raise ValueError("Выберите грань модели.")
        triangle = self.original[self.faces[face]] * np.asarray(self.scale)
        normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
        length = np.linalg.norm(normal)
        if not np.isfinite(length) or length == 0:
            raise ValueError("Выберите грань с ненулевой площадью.")
        rotation = trimesh.transformations.euler_matrix(*np.radians(self.angles))[:3, :3]
        return rotation @ (normal / length)

    def align_normal(self, normal, direction):
        n = np.asarray(normal, dtype=float)
        if n.shape != (3,) or not np.isfinite(n).all() or not np.isclose(np.linalg.norm(n), 1):
            raise ValueError("Некорректная нормаль площадки.")
        axis = np.cross(n, direction)
        sine = np.linalg.norm(axis)
        cosine = np.dot(n, direction)
        if sine < 1e-10 and cosine > 0:
            return self
        if sine < 1e-10:
            # At 180° choose a stable in-plane axis to avoid arbitrary twist.
            basis = np.eye(3)[0 if abs(n[0]) < .9 else 1]
            axis = basis - np.dot(basis, n) * n
        tilt = trimesh.transformations.rotation_matrix(np.arctan2(sine, cosine), axis)
        rotation = trimesh.transformations.euler_matrix(*np.radians(self.angles))
        angles = np.degrees(trimesh.transformations.euler_from_matrix(tilt @ rotation))
        return self.transform(angles, self.scale, self.xy)



def construction_mesh(part):
    """Return the unmirrored construction-frame mesh without changing its pose."""
    vertices, faces = part.original, part.faces
    if any(part.mirrored):
        vertices = vertices * np.where(part.mirrored, -1., 1.)
        if sum(part.mirrored) % 2:
            faces = np.ascontiguousarray(faces[:, [0, 2, 1]])
    return vertices, faces


def mesh_history_base(part):
    """Record an existing mesh in its unmirrored construction frame."""
    return part.with_features([{"operation": "mesh"}], 0, construction_mesh(part))


def transform_group(parts, translation, angles, scale):
    """Transform the selected meshes around one plate-space pivot and seat the group once."""
    translation = np.asarray(translation, dtype=float)
    angles = np.asarray(angles, dtype=float)
    if (len(parts) < 2 or translation.shape != (2,) or angles.shape != (3,) or
            not np.isfinite(translation).all() or not np.isfinite(angles).all()):
        raise ValueError("Некорректное преобразование группы.")
    return _transform_selection(parts, translation, angles, np.asarray(axis_scales(scale))/100)


def _selection_bounds(centers, sizes):
    return (centers-sizes/2).min(axis=0), (centers+sizes/2).max(axis=0)


def _transform_selection(parts, translation, angles, factors):
    if np.all(factors == 1) and not np.any(angles):
        return [replace(p, xy=tuple(p.xy + translation)) for p in parts]
    centers = np.array([[*p.xy, p.bottom + p.size[2]/2] for p in parts])
    low, high = _selection_bounds(centers, np.array([p.size for p in parts]))
    pivot = (low + high)/2
    rotation = trimesh.transformations.euler_matrix(*np.radians(angles))
    matrix = rotation[:3, :3] * factors
    transformed = []
    for p, center in zip(parts, centers):
        # World-axis stretching can shear a previously rotated mesh. Keep the residual
        # in its local geometry so later single-part rotations and scales remain editable.
        basis = trimesh.transformations.euler_matrix(*np.radians(p.angles))
        local = basis[:3, :3].T @ np.diag(factors) @ basis[:3, :3]
        stretch = np.linalg.norm(local, axis=0)
        scales = np.asarray(p.scale)*stretch
        scales = np.where(np.isclose(scales, .01, rtol=1e-10), .01, scales)
        scales = np.where(np.isclose(scales, 10000, rtol=1e-10), 10000, scales)
        axis_scales(scales)
        if not np.allclose(local, np.diag(stretch), rtol=1e-12, atol=1e-14):
            stretch_local = local * np.asarray(p.scale) / scales[:, None]
            original = p.original @ stretch_local.T
            settings = p.settings
            if settings.get("cavityBlocks"):
                frame, signs = cavity_block_frame(p)
                source_stretch = signs[:, None] * stretch_local * signs
                settings = {**settings, "cavityBlockFrame": (frame @ source_stretch.T).tolist()}
            p = replace(p, original=original, base_size=tuple(np.ptp(original, axis=0)), settings=settings)
        new_angles = (np.degrees(trimesh.transformations.euler_from_matrix(rotation @ basis))
                      if np.any(angles) else p.angles)
        world = (p.xyz + (center-pivot)) @ matrix.T + pivot
        lower, upper = world.min(axis=0), world.max(axis=0)
        middle = (lower+upper)/2
        transformed.append(replace(p, xyz=np.ascontiguousarray(world-middle, dtype="<f4"),
                                   size=tuple(upper-lower), angles=tuple(new_angles),
                                   scale=tuple(scales), xy=tuple(middle[:2]+translation), bottom=lower[2]))
    lowest = min(p.bottom for p in transformed)
    return [replace(p, bottom=float(low[2] + (p.bottom-lowest))) for p in transformed]


def selected_members(parts, ids):
    ids = set(ids)
    groups = {p.group for p in parts if p.id in ids and p.group is not None}
    return [p for p in parts if p.id in ids or p.group in groups]


def resize_selection(parts, ids, dimensions):
    """Set the selected world-axis bounds, retaining the XY centre and lowest Z."""
    if (not isinstance(ids, (list, tuple)) or not ids or any(not isinstance(i, str) for i in ids)
            or len(set(ids)) != len(ids) or not set(ids) <= {p.id for p in parts}):
        raise ValueError("Выделение изменилось. Снова выберите модели.")
    if (not isinstance(dimensions, (list, tuple)) or len(dimensions) != 3
            or any(type(value) not in (int, float) for value in dimensions)):
        raise ValueError("Введите три размера в миллиметрах.")
    try:
        target = np.asarray(dimensions, dtype=float)
    except OverflowError as exc:
        raise ValueError("Введите конечные неотрицательные размеры в миллиметрах.") from exc
    if not np.isfinite(target).all() or (target < 0).any():
        raise ValueError("Введите конечные неотрицательные размеры в миллиметрах.")
    chosen = selected_members(parts, ids)
    centers = np.array([[*p.xy, p.bottom + p.size[2]/2] for p in chosen])
    sizes = np.array([p.size for p in chosen])
    if not np.isfinite(centers).all() or not np.isfinite(sizes).all() or (sizes < 0).any():
        raise ValueError("Некорректные размеры или положение модели.")
    low, high = _selection_bounds(centers, sizes)
    span = high-low
    if not np.isfinite(span).all():
        raise ValueError("Некорректные размеры или положение модели.")
    # A right-angle rotation may leave an infinitesimal span on a flat axis.
    flat = span <= 8*np.spacing(max(1., span.max()))
    if np.any(flat != (target == 0)):
        raise ValueError("Нулевой размер допустим только по уже плоской оси выделения.")
    # Plate coordinates are stored as float32. Suppress round-off-only history entries.
    if np.allclose(target, span, rtol=2e-7, atol=1e-8):
        return parts
    with np.errstate(over="ignore", invalid="ignore"):
        factors = np.divide(target, span, out=np.ones(3), where=~flat)
        moved = _transform_selection(chosen, np.zeros(2), np.zeros(3), factors)
    if any(not np.isfinite(p.xyz).all() for p in moved):
        raise ValueError("Получены недопустимые координаты модели.")
    changed = {p.id: p for p in moved}
    return [changed.get(p.id, p) for p in parts]


def position_hole(parts, ids, command):
    """Move only a cutter's XY centre using fixed references on a model on this plate."""
    by_id = {p.id: p for p in parts}
    cutter_id, base_id = command.get("cutter"), command.get("base")
    if not isinstance(cutter_id, str) or not isinstance(base_id, str):
        raise ValueError("Выберите заготовку отверстия и модель-основу.")
    cutter, base = by_id.get(cutter_id), by_id.get(base_id)
    if cutter is None or base is None or not cutter.cutter or base.cutter:
        raise ValueError("Выберите заготовку отверстия и модель-основу на текущем столе.")
    if (not isinstance(ids, (list, tuple)) or any(not isinstance(i, str) for i in ids)
            or len(ids) != len(set(ids)) or set(ids) not in ({cutter_id}, {cutter_id, base_id})):
        raise ValueError("Выберите заготовку отверстия отдельно или вместе с моделью-основой.")
    offsets = command.get("offsets")
    message = "Введите два конечных неотрицательных отступа в миллиметрах."
    if (not isinstance(offsets, (list, tuple)) or len(offsets) != 2 or
            any(type(value) not in (int, float) for value in offsets)):
        raise ValueError(message)
    try:
        offsets = np.asarray(offsets, dtype=float)
    except OverflowError as exc:
        raise ValueError(message) from exc
    if not np.isfinite(offsets).all() or (offsets < 0).any():
        raise ValueError(message)
    if "refs" in command:
        if "sides" in command:
            raise ValueError("Выберите один способ отсчёта отступов.")
        from hole_edges import center_from_edges
        xy = center_from_edges(base, cutter, command["refs"], offsets)
    else:
        sides = command.get("sides")
        if (not isinstance(sides, (list, tuple)) or len(sides) != 2 or
                any(side not in ("min", "max") for side in sides)):
            raise ValueError("Выберите границу отсчёта по каждой оси.")
        half = np.asarray(base.size[:2])/2
        inward = np.where(np.asarray(sides) == "min", 1., -1.)
        xy = np.asarray(base.xy) + inward * (offsets-half)
    if not np.isfinite(xy).all() or (np.abs(xy) > np.finfo(np.float32).max/2).any():
        raise ValueError("Отступы дают недопустимое положение заготовки.")
    if np.allclose(xy, cutter.xy, rtol=0., atol=1e-8):
        return parts
    return [replace(p, xy=tuple(xy)) if p.id == cutter_id else p for p in parts]


def placement_tool(parts, ids, command, bed, direction=None):
    """Transform one selection as a unit, preserving IDs, face order and other parts.

    Coordinates are millimetres about the bed centre, independently of mesh origin.
    Fit reserves 1 mm at each XY edge and 1 mm above the selection, seated at Z=0.
    """
    chosen = selected_members(parts, ids)
    if not chosen:
        raise ValueError("Выберите модели на столе.")
    centers = np.array([[*p.xy, p.bottom + p.size[2]/2] for p in chosen], dtype=float)
    sizes = np.array([p.size for p in chosen], dtype=float)
    if not np.isfinite(centers).all() or not np.isfinite(sizes).all() or (sizes < 0).any():
        raise ValueError("Некорректные размеры или положение модели.")
    low, high = _selection_bounds(centers, sizes)
    pivot, span = (low+high)/2, high-low
    factor = 1.
    if command == "center_selection":
        translation = np.array([-pivot[0], -pivot[1], 0.])
    elif command == "drop_selection":
        translation = np.array([0., 0., -low[2]])
    elif command == "fit_selection":
        bed = np.asarray(bed, dtype=float)
        if bed.shape != (3,) or not np.isfinite(bed).all() or np.any(bed <= [2, 2, 1]):
            raise ValueError("Область печати слишком мала для запаса 1 мм.")
        nonzero = span > 0
        if not nonzero.any():
            raise ValueError("Модель не имеет ненулевых размеров.")
        scales = np.array([axis_scales(p.scale) for p in chosen])
        factor = min(float(np.min((bed-[2, 2, 1])[nonzero]/span[nonzero])),
                     float(np.min(10000/scales)))
        if factor < float(np.max(.01/scales)) - 1e-12:
            raise ValueError("Вписать выделение нельзя: достигнут нижний предел масштаба 0,01 %.")
        translation = np.array([-pivot[0], -pivot[1], -pivot[2]+span[2]*factor/2])
    elif command == "convert_units":
        if direction not in ("inch_to_mm", "mm_to_inch"):
            raise ValueError("Выберите направление пересчёта единиц.")
        factor = 25.4 if direction == "inch_to_mm" else 1/25.4
        # Keep the selection's XY centre and lowest Z, scaling relative offsets too.
        translation = np.array([0., 0., low[2]+span[2]*factor/2-pivot[2]])
    else:
        raise ValueError("Неизвестное изменение моделей.")
    moved = {}
    for p, center in zip(chosen, centers):
        if factor == 1:
            moved[p.id] = replace(p, xy=tuple(np.asarray(p.xy)+translation[:2]),
                                  bottom=float(p.bottom+translation[2]))
            continue
        scale = np.asarray(p.scale)*factor
        scale = np.where(np.isclose(scale, .01, rtol=1e-12), .01, scale)
        scale = np.where(np.isclose(scale, 10000, rtol=1e-12), 10000, scale)
        axis_scales(scale)  # Validate the entire selection before returning any edit.
        middle = (center-pivot)*factor+pivot+translation
        xyz = np.ascontiguousarray(p.xyz*factor, dtype="<f4")
        size = tuple(np.ptp(xyz, axis=0).tolist())
        if not np.isfinite(xyz).all() or not np.isfinite(middle).all():
            raise ValueError("Получены недопустимые координаты модели.")
        moved[p.id] = replace(p, xyz=xyz, size=size, scale=tuple(scale),
                              xy=tuple(middle[:2]), bottom=float(middle[2]-size[2]/2))
    return [moved.get(p.id, p) for p in parts]


@dataclass
class Footprint:
    members: list
    center: tuple
    size: tuple
    full: tuple
    raft: tuple | None = None


class ArrangementError(ValueError):
    pass


LAYOUT_DEFAULTS = {
    "layoutX": "center", "layoutY": "center", "layoutRotate": 0, "layoutRaftOverlap": 0,
    "layoutShape": 0, "layoutGap": GAP, "layoutScope": "all",
}


def layout_options(options):
    result = {key: options.get(key, value) for key, value in LAYOUT_DEFAULTS.items()}
    if any(result[key] not in ("min", "center", "max") for key in ("layoutX", "layoutY")):
        raise ValueError("Проверьте выравнивание по X и Y.")
    if result["layoutScope"] not in ("all", "selected"):
        raise ValueError("Выберите область раскладки.")
    if any(result[key] not in (0, 1) for key in ("layoutRotate", "layoutRaftOverlap", "layoutShape")):
        raise ValueError("Проверьте настройки раскладки.")
    if type(result["layoutGap"]) not in (int, float) or not 0 <= result["layoutGap"] <= 100:
        raise ValueError("Укажите зазор между деталями от 0 до 100 мм.")
    return result


def rotate_layout_unit(members, angle):
    if angle == 0:
        return members
    if len(members) == 1:
        part, = members
        return [part.transform((*part.angles[:2], (part.angles[2] + angle) % 360), part.scale, part.xy)]
    return transform_group(members, (0, 0), (0, 0, angle), 100)


def arrange(parts, bed, *, options=None, units=None, raft_bounds=None, fixed_units=()):
    if not parts:
        return []
    options = layout_options(options or {})
    if units is None:
        grouped = {}
        for p in parts:
            grouped.setdefault(p.group if p.group is not None else p.id, []).append(p)
        units = grouped.values()

    def footprint(members, angle, *, fixed=False):
        moved = rotate_layout_unit(members, angle)
        models = [p for p in moved if p.print_enabled]
        if not models:
            return None
        low = [min(p.xy[k] - p.size[k]/2 for p in models) for k in (0, 1)]
        high = [max(p.xy[k] + p.size[k]/2 for p in models) for k in (0, 1)]
        fits = all(high[k]-low[k] <= bed[k]+.0001 for k in (0, 1))
        raft = raft_bounds(models) if (fits or fixed) and raft_bounds is not None else None
        full = (low, high)
        if raft is not None:
            full = ([min(low[k], raft[0][k]) for k in (0, 1)],
                    [max(high[k], raft[1][k]) for k in (0, 1)])
        center = tuple((lo+hi)/2 for lo, hi in zip(low, high))
        return Footprint(moved, center, tuple(hi-lo for lo, hi in zip(low, high)), full, raft)

    variants = []
    for members in units:
        original = footprint(members, 0)
        if original is not None:
            variants.append([original])
    if not variants:
        return parts
    align = [{"min": 0., "center": .5, "max": 1.}[options[key]] for key in ("layoutX", "layoutY")]
    fixed = [p for members in fixed_units if (p := footprint(members, 0, fixed=True)) is not None]
    if fixed:
        from silhouette_layout import arrange_shapes

        if options["layoutRotate"]:
            for choices in variants:
                angles = (90, 180, 270) if options["layoutShape"] or raft_bounds else (90,)
                choices.extend(footprint(choices[0].members, angle) for angle in angles)
        positions = arrange_shapes(variants, bed, align, options, fixed=fixed)
        if positions is not None:
            return [positions.get(p.id, p) for p in parts]
        raise ArrangementError("Не удалось разместить детали с заданным зазором.")

    def shelf(choices_list, a, b, rotating):
        rows, heights = [], []
        for choices in sorted(choices_list, key=lambda choices: -choices[0].size[b]):
            candidates = [p for p in (choices if rotating else choices[:1])
                          if all(p.size[k] <= bed[k]+.0001 for k in (0, 1))
                          and all(p.full[1][k]-p.full[0][k] <= bed[k]+.0001 for k in (0, 1))]
            if not candidates:
                return None
            for i, row in enumerate(rows):
                end = row[-1][1] + row[-1][0].size[a] + options["layoutGap"]
                part = next((p for p in candidates if end+p.size[a] <= bed[a]+.0001
                             and p.size[b] <= heights[i]+.0001), None)
                if part is not None:
                    row.append((part, end))
                    break
            else:
                part = min(candidates, key=lambda p: p.size[b]) if rotating else candidates[0]
                rows.append([(part, 0)])
                heights.append(part.size[b])
        total = sum(heights) + options["layoutGap"] * (len(rows)-1)
        if total > bed[b]+.0001:
            return None

        units = []
        y = -bed[b]/2 + (bed[b]-total)*align[b]
        for row, height in zip(rows, heights):
            width = row[-1][1] + row[-1][0].size[a]
            for p, start in row:
                target = [0., 0.]
                target[a] = -bed[a]/2 + (bed[a]-width)*align[a] + start + p.size[a]/2
                target[b] = y + p.size[b]/2
                units.append((p, [target[k]-p.center[k] for k in (0, 1)]))
            y += height + options["layoutGap"]
        low = [min(p.full[0][k]+d[k] for p, d in units) for k in (0, 1)]
        high = [max(p.full[1][k]+d[k] for p, d in units) for k in (0, 1)]
        if any(high[k]-low[k] > bed[k]+.0001 for k in (0, 1)):
            return None
        # Shift the final envelope, including pad overhangs, to the requested bed edges.
        shift = [-bed[k]/2 - low[k] + (bed[k]-high[k]+low[k])*align[k] for k in (0, 1)]
        return {p.id: replace(p, xy=tuple(p.xy[k]+d[k]+shift[k] for k in (0, 1)))
                for footprint, d in units for p in footprint.members}

    def pack(choices_list, rotating):
        full = [[replace(p, center=tuple((lo+hi)/2 for lo, hi in zip(*p.full)),
                         size=tuple(hi-lo for lo, hi in zip(*p.full))) for p in choices]
                for choices in choices_list]
        # Compact packing permits overlapping raft envelopes and keeps model spacing.
        candidates = (choices_list, full) if options["layoutRaftOverlap"] and raft_bounds else (full,)
        for shapes in candidates:
            for a, b in ((0, 1), (1, 0)):
                positions = shelf(shapes, a, b, rotating)
                if positions is not None:
                    return positions
        return None

    if options["layoutShape"]:
        from silhouette_layout import arrange_shapes
        if options["layoutRotate"]:
            for choices in variants:
                choices.extend(footprint(choices[0].members, angle) for angle in (90, 180, 270))
        positions = arrange_shapes(variants, bed, align, options)
        if positions is not None:
            return [positions.get(p.id, p) for p in parts]
    positions = pack(variants, False)
    if positions is None and options["layoutRotate"]:
        if len(variants[0]) == 1:
            for choices in variants:
                choices.append(footprint(choices[0].members, 90))
        positions = pack(variants, True)
    if positions is not None:
        return [positions.get(p.id, p) for p in parts]
    raise ArrangementError("Автоматически разместить детали не удалось. Уменьшите масштаб, поверните деталь или измените координаты.")


def place_pasted(parts, copies, bed):
    """Keep the copied arrangement together and slide it into free space on the bed."""
    if not parts:
        return copies
    bounds = [(min(p.xy[k] - p.size[k]/2 for p in copies),
               max(p.xy[k] + p.size[k]/2 for p in copies)) for k in (0, 1)]
    offsets = []
    blocked = []
    for axis, (low, high) in enumerate(bounds):
        lower, upper = -bed[axis]/2 - low, bed[axis]/2 - high
        intervals = [(p.xy[axis] - p.size[axis]/2 - high,
                      p.xy[axis] + p.size[axis]/2 - low) for p in parts]
        blocked.append(intervals)
        candidates = {0, lower, upper}
        for start, end in intervals:
            candidates.update((start - GAP, end + GAP, start, end))
        offsets.append(sorted((v for v in candidates if lower <= v <= upper), key=lambda v: (abs(v), v)))
    if 0 in offsets[0] and 0 in offsets[1] and all(
        any(abs(p.xy[k] - q.xy[k]) >= (p.size[k] + q.size[k])/2 - .0001 for k in (0, 1))
        for p in copies for q in parts
    ):
        return copies
    # Only obstacles crossing this row can block the group's bounding rectangle.
    xs = sorted(offsets[0])
    for clearance in (GAP, 0):
        for dy in offsets[1]:
            intervals = sorted((left-clearance, right+clearance)
                               for (left, right), (bottom, top) in zip(*blocked)
                               if bottom-clearance < dy < top+clearance)
            x_index = 0
            free = []
            for dx in xs:
                while x_index < len(intervals) and intervals[x_index][1] <= dx:
                    x_index += 1
                if x_index == len(intervals) or dx <= intervals[x_index][0]:
                    free.append(dx)
            if free:
                dx = min(free, key=abs)
                return [replace(p, xy=(p.xy[0]+dx, p.xy[1]+dy)) for p in copies]
    raise ValueError("Не удалось подобрать место для вставки группы. Переместите детали или вставьте меньше моделей.")


def separated_along_part_axes(a, b):
    # World AABBs can overlap after rotating two spaced parts as a group. Test the
    # face normals and cross-edge directions of their oriented bounding boxes.
    axes_a, axes_b = [trimesh.transformations.euler_matrix(*np.radians(p.angles))[:3, :3].T
                      for p in (a, b)]
    delta = np.array([*b.xy, b.bottom+b.size[2]/2]) - [*a.xy, a.bottom+a.size[2]/2]
    for axis in np.vstack((axes_a, axes_b, np.cross(axes_a[:, None], axes_b).reshape(-1, 3))):
        length = np.linalg.norm(axis)
        if length < 1e-8:
            continue
        axis = axis / length
        left, right = a.xyz @ axis, (b.xyz @ axis) + delta @ axis
        if left.max() <= right.min()+.0001 or right.max() <= left.min()+.0001:
            return True
    return False


class LayoutCollision(ValueError):
    def __init__(self, regions):
        self.regions = regions
        super().__init__(f"Пересекаются детали {regions[0]['name']}. Измените положение или нажмите «Расставить».")


def check_layout(parts, bed, *, frame_parts=None, fixed_ids=()):
    from geometry_diagnostics import part_collisions

    candidates = []
    for i, p in enumerate(parts):
        if p.id not in fixed_ids and (any(2*abs(p.xy[k])+p.size[k] > bed[k]+.0001 for k in (0, 1))
                or p.bottom < -.0001 or p.bottom + p.size[2] > bed[2]+.0001):
            raise ValueError("За пределами печатного объёма: " + p.name)
        for other in parts[:i]:
            if p.id in fixed_ids and other.id in fixed_ids:
                continue
            if min(p.bottom+p.size[2], other.bottom+other.size[2]) - max(p.bottom, other.bottom) <= .0001:
                continue
            if (all(2*abs(other.xy[k]-p.xy[k]) < p.size[k]+other.size[k]-.0001 for k in (0,1))
                    and not separated_along_part_axes(p, other)):
                candidates.append((other, p))
    if candidates:
        frame = parts if frame_parts is None else frame_parts
        sizes = np.asarray([p.size for p in frame])
        centers = np.asarray([[*p.xy, p.bottom+p.size[2]/2] for p in frame])
        center = ((centers-sizes/2).min(axis=0)+(centers+sizes/2).max(axis=0))/2
        collisions = list(part_collisions(candidates, center))
        if collisions:
            raise LayoutCollision(collisions)


def combined(parts):
    vertices, faces, start = [], [], 0
    for part in parts:
        vertices.append(part.xyz + np.array([*part.xy, part.bottom + part.size[2]/2], dtype="<f4"))
        faces.append(part.faces + start)
        start += len(part.xyz)
    xyz = np.concatenate(vertices)
    center = (xyz.max(axis=0) + xyz.min(axis=0))/2
    xyz -= center
    return xyz, np.concatenate(faces), center[:2].tolist()


def ranges(parts):
    start = 0
    for p in parts:
        yield p, start, start+len(p.faces)
        start += len(p.faces)


def direction_basis(triangle):
    a, b, c = np.asarray(triangle, dtype=float)
    u, v = b-a, c-a
    n = np.cross(u, v)
    area = np.linalg.norm(n)
    if not area:
        raise ValueError("Невозможно определить направление на вырожденной грани.")
    return np.array([u, v, n / np.sqrt(area)])


def remap_contacts(old, new, points):
    offsets = {p.id: start for p,start,end in ranges(new)}
    replacements = {p.id: p for p in new}
    result = []
    for p, start, end in ranges(old):
        if p.id in offsets:
            swapped = sum(p.mirrored) % 2 != sum(replacements[p.id].mirrored) % 2
            for face, u, v, *extra in points:
                if start <= face < end:
                    if swapped:
                        u, v = v, u
                        if len(extra) == 3:
                            extra[0], extra[1] = extra[1], extra[0]
                    result.append([face-start+offsets[p.id], u, v, *extra])
    return result


MODEL_FORMATS = ("stl", "obj", "3mf", "step", "stp", "iges", "igs", "3dm")
CAD_FORMATS = (".step", ".stp", ".iges", ".igs", ".3dm")


_STL_TRIANGLE = np.dtype([("normal", "<f4", 3), ("points", "<f4", (3, 3)), ("attribute", "<u2")])
_STL_BLOCK = 32768


def _read_large_binary_stl(source):
    header = source.read(84)
    count = int.from_bytes(header[80:84], "little")
    if count < _STL_BLOCK or source.seek(0, 2) != 84 + count * _STL_TRIANGLE.itemsize:
        source.seek(0)
        return None

    source.seek(84)
    faces = np.empty((count, 3), dtype="<u4")
    blocks, offset = [], 0
    for first in range(0, count, _STL_BLOCK):
        length = min(_STL_BLOCK, count - first)
        records = np.fromfile(source, dtype=_STL_TRIANGLE, count=length)
        if len(records) != length or not np.isfinite(records["points"]).all():
            raise ValueError("В файле нет пригодной для нарезки сетки.")
        points = np.ascontiguousarray(records["points"]).reshape(-1, 3)
        # STL repeats all three coordinates at every corner. Discard exact repeats
        # before allocating double-precision coordinates and tolerance keys.
        keys = points.view(np.dtype((np.void, points.strides[0]))).ravel()
        _, unique, inverse = trimesh.grouping.unique_ordered(keys, return_index=True, return_inverse=True)
        blocks.append(points[unique])
        faces[first:first + length] = inverse.reshape(-1, 3) + offset
        offset += len(unique)

    vertices = np.concatenate(blocks).astype(np.float64)
    del blocks
    # Match Trimesh.merge_vertices for STL positions, including near-equal
    # coordinates in different blocks. Face IDs and first occurrences stay stable.
    digits = trimesh.util.decimal_to_digits(trimesh.constants.tol.merge)
    keys = np.rint(vertices * 10**digits).astype(np.int64)
    unique, inverse = trimesh.grouping.unique_rows(keys, keep_order=True)
    vertices = vertices[unique]
    vertices -= (vertices.max(axis=0) + vertices.min(axis=0)) / 2
    return vertices, inverse.astype("<u4")[faces]


def read_model(path, *, step_detail="default"):
    """Load geometry only; OBJ materials and textures do not affect resin slicing."""
    suffix = path.suffix.lower()
    if suffix[1:] not in MODEL_FORMATS:
        raise ValueError("Выберите модель STL, OBJ, 3MF, STEP, IGES или 3DM.")
    if suffix in CAD_FORMATS and step_detail not in STEP_DETAILS:
        raise ValueError("Выберите доступную детализацию CAD.")
    if suffix in CAD_FORMATS and sys.platform == "win32":
        worker = Path(sys.executable).parent.parent / "cad" / "python.exe"
        if worker.is_file() and worker.resolve() != Path(sys.executable).resolve():
            return _read_windows_cad(worker, path, step_detail)
    with path.open("rb") as source:
        if suffix in (".iges", ".igs", ".3dm"):
            import cad_import
            mesh = cad_import.read(path, STEP_DETAILS[step_detail][1])
        elif suffix == ".3mf":
            from model_3mf import load_geometry
            mesh = load_geometry(source)
        elif suffix in (".step", ".stp"):
            scene = trimesh.load_scene(source, file_type="step", process=False,
                                       **STEP_DETAILS[step_detail][1])
            mesh = scene.to_geometry()
            mesh.apply_scale(1000)
        elif suffix == ".obj":
            # No resolver: external material/texture files are unnecessary for geometry.
            scene = trimesh.load_scene(source, file_type="obj", process=False, skip_materials=True)
            mesh = scene.to_geometry()
        else:
            indexed = _read_large_binary_stl(source)
            if indexed is not None:
                return indexed
            mesh = trimesh.load_mesh(source, file_type="stl", process=False)
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
        raise ValueError("В файле нет пригодной для нарезки сетки.")
    mesh.merge_vertices()
    vertices = np.array(mesh.vertices, dtype=np.float64)
    vertices -= (vertices.max(axis=0) + vertices.min(axis=0)) / 2
    return vertices, np.ascontiguousarray(mesh.faces, dtype="<u4")


def _read_windows_cad(python, path, step_detail):
    """CAD wheels use the bundled official CPython ABI on Windows."""
    import subprocess
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="liquid-cad-") as directory:
        output = Path(directory) / "mesh.npz"
        result = subprocess.run(
            [python, python.with_name("worker.py"), Path(__file__).resolve().parent,
             path.resolve(), step_detail, output],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            error = result.stderr.strip()
            raise ValueError(error or f"Не удалось импортировать модель CAD (код {result.returncode}).")
        with np.load(output, allow_pickle=False) as mesh:
            return mesh["vertices"], mesh["faces"]


def cavity_block_frame(part):
    signs = np.where(part.mirrored, -1., 1.)
    saved = part.settings.get("cavityBlockFrame")
    frame = np.asarray(saved) if saved is not None else np.vstack(((part.original * signs).min(axis=0), np.eye(3)))
    return frame, signs


def placed_cavity_blocks(part, blocks):
    if not blocks:
        return []
    frame, signs = cavity_block_frame(part)
    rotation = trimesh.transformations.euler_matrix(*np.radians(part.angles))[:3, :3]
    transform = rotation * (np.asarray(part.scale) / 100)
    # The engine adds its own part minimum, so the frame survives plate recentering.
    placed_minimum = (part.original[np.unique(part.faces)] @ transform.T).min(axis=0)
    placed = (frame * signs) @ transform.T
    return [np.vstack((placed[0] + block[:3] @ placed[1:] - placed_minimum,
                       np.asarray(block[3:])[:, None] * placed[1:])).tolist() for block in blocks]


def world_vertices(part):
    return part.xyz.astype(np.float64) + [*part.xy, part.bottom + part.size[2]/2]


def export_stl(parts, destination):
    """Export placed meshes without centring or seating the selected subset."""
    if not parts:
        raise ValueError("Выберите модели для экспорта.")
    mesh = trimesh.util.concatenate([trimesh.Trimesh(world_vertices(p), p.faces, process=False) for p in parts])
    export_mesh_stl(mesh, destination)


def export_mesh_stl(mesh, destination):
    import os
    import tempfile
    from pathlib import Path
    destination = Path(destination)
    data = trimesh.exchange.stl.export_stl(mesh)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as out:
            temporary = out.name
            out.write(data)
        os.replace(temporary, destination)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def shell_faces(part):
    # Join every face incident to an edge, including edges with 3+ incident faces.
    # trimesh.face_adjacency omits nonmanifold edges and would split such shells.
    edges = np.sort(part.faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    _, edge_ids = np.unique(edges, axis=0, return_inverse=True)
    order = np.argsort(edge_ids, kind="stable")
    parents = list(range(len(part.faces)))
    ranks = [0] * len(parents)
    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index
    for previous, current in zip(order[:-1], order[1:]):
        if edge_ids[previous] != edge_ids[current]:
            continue
        a, b = root(int(previous)//3), root(int(current)//3)
        if a == b:
            continue
        if ranks[a] < ranks[b]:
            a, b = b, a
        parents[b] = a
        if ranks[a] == ranks[b]:
            ranks[a] += 1
    components = {}
    for index in range(len(parents)):
        components.setdefault(root(index), []).append(index)
    return list(components.values())


def clean_singleton_groups(parts, affected):
    counts = {}
    for part in parts:
        if part.group in affected:
            counts[part.group] = counts.get(part.group, 0) + 1
    return [replace(part, group=None) if part.group in affected and counts[part.group] == 1 else part
            for part in parts]


def split_objects(parts, chosen, points=(), drains=(), *, links=None):
    """Split shells, preserving face barycentrics and the current plate placement."""
    from support_links import map_links

    result, selected, changed_groups = [], [], set()
    total_faces = sum(len(p.faces) for p in parts)
    # A split permutes faces but preserves their count and every untouched part's offsets.
    face_map = np.arange(total_faces) if len(points) or len(drains) or links else None
    offset = 0
    changed = False
    for part in parts:
        components = shell_faces(part) if part.id in chosen else []
        if len(components) <= 1:
            result.append(part)
            if part.id in chosen:
                selected.append(part.id)
        else:
            changed = True
            if part.group is not None:
                changed_groups.add(part.group)
            world = world_vertices(part)
            next_face = offset
            for number, face_ids in enumerate(components, 1):
                face_ids = np.asarray(face_ids)
                vertex_ids, faces = np.unique(part.faces[face_ids], return_inverse=True)
                component = Part.load(f"{part.name} — {number}", part.original[vertex_ids],
                                      np.asarray(faces.reshape(-1, 3), dtype="<u4"))
                component = component.transform(part.angles, part.scale, part.xy)
                vertices = world[vertex_ids]
                low, high = vertices.min(axis=0), vertices.max(axis=0)
                component = replace(component, xy=tuple(((low+high)/2)[:2]), bottom=float(low[2]),
                                    mirrored=part.mirrored, settings=part.settings,
                                    hidden=part.hidden, print_enabled=part.print_enabled, cutter=part.cutter)
                result.append(component)
                selected.append(component.id)
                if face_map is not None:
                    face_map[offset + face_ids] = np.arange(next_face, next_face + len(face_ids))
                next_face += len(face_ids)
        offset += len(part.faces)
    result = clean_singleton_groups(result, changed_groups)

    def remap(mark):
        face, *values = mark
        return [int(face_map[face]), *values] if 0 <= face < total_faces else None

    marks = [list(filter(None, map(remap, source))) for source in (points, drains)]
    if links is not None:
        marks.append(map_links(links, remap))
    return result, selected, tuple(marks), changed


def set_instances(parts, template, number, bed, points=(), drains=(), *, links=None):
    from support_links import MAX_LINKS, map_links, remap_links

    if type(number) is not int or not 1 <= number <= 1000:
        raise ValueError("Число экземпляров должно быть целым от 1 до 1000.")
    family = [p for p in parts if p.instance == template.instance]
    if template.group is not None:
        raise ValueError("Сначала разгруппируйте выбранную модель.")
    # Remove loose copies first, preserving the selected copy and other groups
    # as long as possible. Only groups affected by deletion need normalization.
    candidates = sorted((p for p in family if p.id != template.id), key=lambda p: p.group is not None)
    removed = {p.id for p in candidates[:max(0, len(family)-number)]}
    affected = {p.group for p in family if p.id in removed and p.group is not None}
    result = clean_singleton_groups([p for p in parts if p.id not in removed], affected)
    marks = [remap_contacts(parts, result, source) for source in (points, drains)]
    copied_marks = [remap_contacts(parts, [template], source) for source in (points, drains)]
    kept_links = remap_links(parts, result, links)
    # A connection can be copied only if both endpoints belong to the template.
    copied_links = remap_links(parts, [template], links)
    copies = max(0, number-len(family))
    if copied_links and copies and len(kept_links)+copies*len(copied_links) > MAX_LINKS:
        raise ValueError(f"Число экземпляров превысит предел в {MAX_LINKS} ручных связей.")
    for _ in range(copies):
        copy = replace(template, id=uuid4().hex, group=None)
        copy = place_pasted(result, [copy], bed)[0]
        offset = sum(len(p.faces) for p in result)
        for dest, source in zip(marks, copied_marks):
            dest.extend([[face+offset, *values] for face, *values in source])
        kept_links.extend(map_links(copied_links, lambda mark: [mark[0]+offset, *mark[1:]]))
        result.append(copy)
    if links is not None:
        marks.append(kept_links)
    return result, template.id, tuple(marks)


def merge_objects(parts, chosen, points=(), drains=(), *, links=None):
    """Concatenate shells without a boolean union, preserving plate space and marks."""
    from support_links import map_links

    selected = [p for p in parts if p.id in chosen]
    if len(selected) < 2:
        raise ValueError("Выберите хотя бы две модели для объединения.")
    vertices = np.concatenate([world_vertices(p) for p in selected])
    faces, offset = [], 0
    for p in selected:
        faces.append(p.faces + offset)
        offset += len(p.xyz)
    merged = Part.load(selected[0].name + " — объединено", vertices,
                       np.ascontiguousarray(np.concatenate(faces), dtype="<u4"))
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    # A merged object inherits only overrides common to all its source objects.
    common = {k: v for k, v in selected[0].settings.items() if all(p.settings.get(k) == v for p in selected)}
    merged = replace(merged, xy=tuple(((low+high)/2)[:2]), bottom=float(low[2]), settings=common,
                     hidden=all(p.hidden for p in selected), print_enabled=any(p.print_enabled for p in selected),
                     cutter=all(p.cutter for p in selected))
    result = []
    for p in parts:
        if p.id == selected[0].id:
            result.append(merged)
        elif p.id not in chosen:
            result.append(p)
    result = clean_singleton_groups(result, {p.group for p in selected if p.group is not None})
    mapping = {p.id: start for p, start, end in ranges(result)}
    offset = mapping[merged.id]
    for p in selected:
        mapping[p.id] = offset
        offset += len(p.faces)
    offsets = [(start, end, mapping[p.id]-start) for p, start, end in ranges(parts)]

    def remap(marks):
        return [[int(face+shift), *values] for start, end, shift in offsets
                for face, *values in marks if start <= face < end]

    marks = [remap(points), remap(drains)]
    if links is not None:
        def remap_anchor(mark):
            mapped = remap([mark])
            return mapped[0] if mapped else None

        marks.append(map_links(links, remap_anchor))
    return result, merged.id, tuple(marks)


def primitive(kind, dimensions, *, cancel=None):
    """Create a neutral closed mesh with exact requested XYZ bounds in millimetres."""
    from solid_engine import primitive_mesh

    dimensions = np.asarray(dimensions, dtype=float)
    if dimensions.shape != (3,) or not np.isfinite(dimensions).all() or not np.all((dimensions >= .01) & (dimensions <= 10000)):
        raise ValueError("Размеры примитива должны быть от 0,01 до 10 000 мм.")
    names = {"cube": "Куб", "cylinder": "Цилиндр", "sphere": "Сфера", "cone": "Конус"}
    if not isinstance(kind, str) or kind not in names:
        raise ValueError("Выберите куб, цилиндр, сферу или конус.")
    vertices, faces = primitive_mesh(kind, dimensions, cancel=cancel)
    return Part.load(names[kind], vertices, faces)


def place_primitive(part, base, *, cutter=False):
    """Align to the base's world bounds, keeping the primitive above the bed."""
    bottom = max(0., base.bottom + (base.size[2] - part.size[2])/2)
    if cutter:
        return replace(part, name=f"Вырез · {part.name}", xy=base.xy, bottom=bottom,
                       print_enabled=False, cutter=True)
    return replace(part, xy=base.xy, bottom=bottom)
