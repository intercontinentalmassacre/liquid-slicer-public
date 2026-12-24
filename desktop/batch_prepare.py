"""Apply the batch's geometry steps before handing its new plate to the usual slicer."""
from dataclasses import replace

import numpy as np
from trimesh.transformations import euler_from_matrix, euler_matrix

from auto_orientation import orient_part, orient_selection
from build_plate import arrange, check_layout, transform_group


def batch_rotation(parts, angles):
    if any(angle is not None and (type(angle) not in (int, float) or not -360 <= angle <= 360)
           for angle in angles):
        raise ValueError("Укажите углы от −360 до 360°.")
    groups = {}
    for part in parts:
        groups.setdefault(part.group if part.group is not None else part.id, []).append(part)
    rotated = {}
    for members in groups.values():
        anchor = members[0]
        target = tuple(current if value is None else value for value, current in zip(angles, anchor.angles))
        if all(abs((new-old+180) % 360-180) < 1e-9 for new, old in zip(target, anchor.angles)):
            changed = members
        elif len(members) == 1:
            changed = [anchor.transform(target, anchor.scale, anchor.xy)]
        else:
            current = euler_matrix(*np.radians(anchor.angles))
            desired = euler_matrix(*np.radians(target))
            # Rotate every member around the group pivot with one rigid transform.
            delta = np.degrees(euler_from_matrix(desired @ current.T))
            changed = transform_group(members, (0, 0), delta, 100)
            changed[0] = replace(changed[0], angles=target)
        rotated.update((part.id, part) for part in changed)
    return [rotated[part.id] for part in parts]


def prepare_parts(parts, bed, options, *, allow_overflow=False):
    if not parts:
        raise ValueError("Добавьте модели на стол.")
    scale = options.get("batchScale")
    if scale is not None and (type(scale) not in (int, float) or not .01 <= scale <= 10000):
        raise ValueError("Проверьте масштаб партии.")
    if scale is not None:
        groups = {}
        for part in parts:
            groups.setdefault(part.group if part.group is not None else part.id, []).append(part)
        scaled = {}
        for members in groups.values():
            # An absolute target makes a retry apply the same dimensions.
            factor = scale / members[0].scale[0]
            if np.isclose(factor, 1., rtol=1e-10, atol=0.):
                changed = members
            elif len(members) == 1:
                part, = members
                changed = [part.transform(part.angles, np.asarray(part.scale) * factor, part.xy)]
            else:
                changed = transform_group(members, (0, 0), (0, 0, 0), (100 * factor,) * 3)
            scaled.update((p.id, p) for p in changed)
        parts = [scaled[p.id] for p in parts]
    if options.get("batchOrient"):
        # With layout enabled, score each free model at the centre before packing.
        if options.get("batchArrange"):
            parts = [replace(orient_part(replace(p, xy=(0.,0.)), [], bed), xy=p.xy)
                     if p.group is None else p for p in parts]
        else:
            parts = orient_selection(parts, [p.id for p in parts if p.group is None], bed)
    angles = [options.get(f"batchAngle{axis}") for axis in "XYZ"]
    if any(angle is not None for angle in angles):
        parts = batch_rotation(parts, angles)
    if allow_overflow and options.get("batchArrange"):
        return parts
    if options.get("batchArrange"):
        parts = arrange(parts, bed, options=options if options.get("batchAngleZ") is None else {**options, "layoutRotate": 0})
    check_layout([p for p in parts if p.print_enabled], bed)
    return parts
