"""Geometry-based build direction for resin printing at the current plate position."""
from itertools import product

import numpy as np
from trimesh.transformations import euler_from_matrix, euler_matrix, rotation_matrix

from build_plate import separated_along_part_axes


def _directions(normals, covariance):
    # A regular sphere samples oblique builds; principal axes and common face
    # normals add precise alignments for parts with a natural base.
    for xyz in product((-1., 0., 1.), repeat=3):
        length = np.linalg.norm(xyz)
        if length:
            yield np.asarray(xyz) / length
    golden_angle = np.pi * (3 - np.sqrt(5))
    for i in range(40):
        z = 1 - (2*i + 1) / 40
        radius = np.sqrt(1 - z*z)
        yield np.array([radius*np.cos(i*golden_angle), radius*np.sin(i*golden_angle), z])
    for axis in np.linalg.eigh(covariance)[1].T:
        yield axis
        yield -axis
    buckets, counts = np.unique(np.rint(normals * 8), return_counts=True, axis=0)
    for i in np.argsort(-counts, kind="stable")[:8]:
        near = normals[np.all(np.rint(normals * 8) == buckets[i], axis=1)]
        direction = near.mean(axis=0)
        yield -direction / np.linalg.norm(direction)


def _score(direction, triangles, normals, center, seated):
    heights = np.einsum("tvc,c->tv", triangles, direction)
    low = heights.min(axis=1)
    z0 = low.min()
    low -= z0
    high = heights.max(axis=1) - z0
    span = high.max()
    if span <= 1e-8:
        return np.inf
    projected = np.maximum(0, -np.einsum("tc,c->t", normals, direction))
    bed_contact = seated & (high < .025)
    # Downward triangles with steep slopes demand fewer supports. Real bed
    # contact carries load directly, but still contributes to peel force.
    overhang = np.mean(projected * np.clip((projected - .55) / .45, 0, 1) * ~bed_contact)

    # Estimate the largest simultaneous downward projected area. Spread sloped
    # triangles across their height so a broad horizontal ledge is more costly.
    bins = 24
    first = np.minimum((low / span * bins).astype(int), bins - 1)
    last = np.minimum((high / span * bins).astype(int), bins - 1)
    share = projected / (last - first + 1)
    edges = np.bincount(first, share, minlength=bins+1) - np.bincount(last+1, share, minlength=bins+1)
    peel = np.cumsum(edges).max() / len(projected)

    # Prefer early support under the centre of the part, rather than an
    # isolated tip with the rest of the part cantilevered off to one side.
    early = heights.mean(axis=1) - z0
    weights = projected * np.maximum(0, 1 - early / (.22 * span))
    base = weights.sum()
    stability = .25
    if base > 0:
        lever = np.average(triangles.mean(axis=1), weights=weights, axis=0) - center
        lever -= np.dot(lever, direction) * direction
        stability = np.linalg.norm(lever) / (span + np.linalg.norm(lever)) * .25
        stability += .12 * max(0, 1 - base / (.05 * len(weights)))
    return overhang + .9 * peel + .4 * stability


def _tilt(current, direction):
    up = np.array([0., 0., 1.])
    normal = current[:3, :3] @ direction
    axis = np.cross(normal, up)
    sine = np.linalg.norm(axis)
    cosine = normal[2]
    if sine < 1e-10 and cosine > 0:
        return current
    if sine < 1e-10:
        axis = [1., 0., 0.]
    return rotation_matrix(np.arctan2(sine, cosine), axis) @ current


def _fits(part, neighbors, limits):
    if np.any(np.asarray(part.size) > limits + .0001):
        return False
    for other in neighbors:
        if min(part.bottom+part.size[2], other.bottom+other.size[2]) - max(part.bottom, other.bottom) <= .0001:
            continue
        if all(2*abs(other.xy[k]-part.xy[k]) < part.size[k]+other.size[k]-.0001 for k in (0, 1)):
            if not separated_along_part_axes(part, other):
                return False
    return True


def orient_part(part, neighbors, bed):
    """Return a better printable pose, or the same part if its pose wins."""
    vertices = np.asarray(part.original, dtype=float) * (np.asarray(part.scale) / 100)
    vertices -= (vertices.max(axis=0) + vertices.min(axis=0)) / 2
    faces = vertices[part.faces]
    normals = np.cross(faces[:, 1]-faces[:, 0], faces[:, 2]-faces[:, 0])
    area = np.linalg.norm(normals, axis=1)
    if not np.isfinite(area).all() or area.sum() <= 0:
        raise ValueError(f"У модели «{part.name}» нет поверхности для расчёта ориентации.")

    # Systematic area-weighted samples keep expensive pose scoring bounded and
    # prevent tiny triangles in dense regions from outvoting a large surface.
    count = min(12000, max(3000, len(area)))
    cumulative = np.cumsum(area)
    indices = np.searchsorted(cumulative, (np.arange(count) + .5) * (cumulative[-1] / count))
    triangles = faces[indices]
    sample_normals = normals[indices] / area[indices, None]
    del faces, normals
    center = triangles.mean(axis=(0, 1))
    points = triangles.reshape(-1, 3)
    covariance = np.cov(points, rowvar=False)
    current = euler_matrix(*np.radians(part.angles))
    up = current[2, :3]
    limits = np.asarray(bed) - [2*abs(part.xy[0]), 2*abs(part.xy[1]), part.bottom]
    seated = part.bottom <= .025
    baseline = _score(up, triangles, sample_normals, center, seated)
    poses = [(baseline - .0005, up)]
    for direction in _directions(sample_normals, covariance):
        poses.append((_score(direction, triangles, sample_normals, center, seated), direction))
    for _, direction in sorted(poses, key=lambda pose: pose[0]):
        rotation = _tilt(current, direction)
        for yaw in (0, 90, -90, 180, 45, -45, 135, -135):
            pose = rotation if yaw == 0 else rotation_matrix(np.radians(yaw), [0., 0., 1.]) @ rotation
            # Sampled extents give a cheap lower bound before the full mesh and
            # collision tests. A sample can reject a pose but cannot accept it.
            extents = np.ptp(np.einsum("vc,ic->vi", points, pose[:3, :3]), axis=0)
            if np.any(extents > limits + .0001):
                continue
            candidate = part if pose is current else part.transform(
                np.degrees(euler_from_matrix(pose)), part.scale, part.xy)
            if _fits(candidate, neighbors, limits):
                return candidate
    raise ValueError(f"Для модели «{part.name}» нет подходящего поворота на текущем месте. Переместите её и повторите расчёт.")


def orient_selection(parts, selected, bed):
    selected = set(selected)
    if any(p.group is not None for p in parts if p.id in selected):
        raise ValueError("Для автоориентации разгруппируйте выбранные модели.")
    result = parts.copy()
    for i, part in enumerate(parts):
        if part.id in selected:
            result[i] = orient_part(part, result[:i] + result[i+1:], bed)
    return result
