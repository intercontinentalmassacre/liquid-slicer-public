"""Position a cutter at two perpendicular distances in the build plate's XY plane."""
import numpy as np


def center_from_edges(base, cutter, refs, offsets):
    if (not isinstance(refs, list) or len(refs) != 2 or not isinstance(offsets, (list, tuple, np.ndarray))
            or len(offsets) != 2):
        raise ValueError("Укажите два ребра и два отступа.")
    distances = np.asarray(offsets, dtype=float)
    if distances.shape != (2,) or not np.isfinite(distances).all() or (distances < 0).any():
        raise ValueError("Отступы должны быть конечными неотрицательными числами.")
    # Solve relative to the base centre to avoid subtracting large world coordinates.
    current = np.asarray(cutter.xy) - base.xy
    normals, levels = [], []
    for ref, distance in zip(refs, distances):
        if (not isinstance(ref, list) or len(ref) != 2 or any(type(v) is not int for v in ref)
                or not 0 <= ref[0] < len(base.faces) or not 0 <= ref[1] < 3):
            raise ValueError("Ребро изменилось. Выберите его ещё раз.")
        face, edge = ref
        a, b = base.xyz[base.faces[face, [edge, (edge+1) % 3]], :2].astype(float)
        dx, dy = b-a
        length = np.hypot(dx, dy)
        if length < 1e-7:
            raise ValueError("Выберите ребро, которое видно как линию в проекции XY.")
        normal = np.array([-dy, dx]) / length
        # The current centre chooses which of the two offset lines to use.
        # At zero distance prefer the side towards the base centre.
        side = normal @ (current-a)
        if abs(side) < 1e-6:
            side = normal @ -a
        if side < 0:
            normal = -normal
        normals.append(normal)
        levels.append(normal @ a + distance)
    if abs(np.linalg.det(normals)) < 1e-5:
        raise ValueError("Для двух отступов нужны непараллельные рёбра в проекции XY.")
    center = np.linalg.solve(normals, levels) + base.xy
    if not np.isfinite(center).all():
        raise ValueError("Проверьте выбранные рёбра и отступы.")
    return tuple(map(float, center))
