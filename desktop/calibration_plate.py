"""Printable, marked calibration parts in millimetres."""
from dataclasses import replace

import numpy as np
import trimesh

from build_plate import Part, check_layout

DOSE_FACTORS = (.70, .85, 1., 1.15, 1.30)
CLEARANCES = (.05, .10, .15, .20, .30)


def turned_part(name, profile, index, xy, settings):
    mesh = trimesh.creation.revolve(profile, sections=128)
    if index:
        # Cut shallow vertical index grooves into the outside of the handling ring.
        points = mesh.vertices
        angle = np.mod(np.arctan2(points[:, 1], points[:, 0]), 2 * np.pi)
        radius = np.linalg.norm(points[:, :2], axis=1)
        grooves = np.arange(index) * .19 + .1
        depth = np.maximum(0., 1 - np.min(abs(angle[:, None] - grooves), axis=1) / .08)
        points[radius > 4.9, :2] *= (1 - .12 * depth[radius > 4.9])[:, None]
    part = Part.load(name, np.asarray(mesh.vertices), np.ascontiguousarray(mesh.faces, dtype="<u4"))
    return replace(part, xy=xy, settings={"calibration": settings, "hollow": 0.})


def calibration_parts(kind, machine, exposure, base):
    if kind == "exposure":
        if not machine.get("dual_format") and machine.get("format", "ctb") not in ("ctb", "gktwo.ctb"):
            raise ValueError("Для калибровки с несколькими дозами выберите принтер CTB.")
        if type(exposure) not in (int, float) or not 1 <= exposure * DOSE_FACTORS[0] <= exposure * DOSE_FACTORS[-1] <= 120:
            raise ValueError("Базовая экспозиция должна быть от 1,43 до 92,30 с.")
        if type(base) not in (int, float) or not 1. <= base <= 42.:
            raise ValueError("Проверьте высоту нижних и переходных слоёв.")
        parts = []
        for i, factor in enumerate(DOSE_FACTORS, 1):
            dose = round(exposure * factor, 4)
            name = f"{i} · {dose:g} с ({factor:.0%})"
            section = [(1.4, 0), (5, 0), (5, base), (3.4, base), (3.4, base + 1),
                       (2.5, base + 1), (2.5, base + 2), (1.4, base + 2), (1.4, 0)]
            part = turned_part(name, section, i, ((i - 3) * 13, 0), kind)
            part.settings["doseProfile"] = {"name": name, "bottom": 100, "normal": 100,
                                             "normalExposure": dose}
            parts.append(part)
    elif kind == "fit":
        parts = []
        for i, gap in enumerate(CLEARANCES, 1):
            radius = (4 + gap) / 2
            section = [(radius, 0), (5, 0), (5, 4), (radius, 4), (radius, 0)]
            parts.append(turned_part(f"{i} · +{gap:.2f} мм", section, i, ((i - 3) * 13, 7), kind))
        parts.append(turned_part("Штифт Ø4 мм", [(0, 0), (3.5, 0), (3.5, 2), (2, 2), (2, 8), (0, 8)],
                                 0, (0, -7), kind))
    else:
        raise ValueError("Выберите вид калибровочного стола.")
    check_layout(parts, machine["bed"])
    return parts
