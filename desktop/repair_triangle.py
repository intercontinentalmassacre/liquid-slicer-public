"""Build and validate a single oriented triangle from two open mesh edges."""
from dataclasses import replace
from uuid import uuid4

import numpy as np

from build_plate import ranges
from support_links import map_links


EPS = 1e-8


def edge_key(a, b):
    return min(a, b), max(a, b)


def simple_fan(rows, vertex):
    """The triangles at a vertex form a single chain or cycle around it."""
    links = {}
    for row in rows:
        if vertex in row:
            opposite = [v for v in row if v != vertex]
            if len(opposite) != 2 or opposite[0] == opposite[1]:
                return False
            a, b = opposite
            if b in links.get(a, ()):
                return False
            links.setdefault(a, set()).add(b)
            links.setdefault(b, set()).add(a)
    if not links or any(len(neighbors) > 2 for neighbors in links.values()):
        return False
    pending = [next(iter(links))]
    seen = set(pending)
    while pending:
        other = links[pending.pop()] - seen
        seen.update(other)
        pending.extend(other)
    return len(seen) == len(links)


def triangle_normal(triangle):
    u, v = triangle[1:] - triangle[0]
    return np.cross(u, v)


def degenerate(triangle):
    u, v = triangle[1:] - triangle[0]
    size = np.linalg.norm(u) * np.linalg.norm(v)
    return np.linalg.norm(np.cross(u, v)) <= EPS * size


def touches(a, b):
    """Separating axes for a triangle against a triangle or segment."""
    ae, be = np.roll(a, -1, axis=0)-a, np.roll(b, -1, axis=0)-b
    bn = triangle_normal(b)
    axes = [bn[None], np.cross(ae[:, None], be).reshape(-1, 3), np.cross(bn, be)]
    if len(a) == 3:
        an = triangle_normal(a)
        axes.extend((an[None], np.cross(an, ae)))
    axes = np.vstack(axes)
    length = np.linalg.norm(axes, axis=1)
    axes = axes[length > 0] / length[length > 0, None]
    ax, bx = a @ axes.T, b @ axes.T
    return bool(np.all(ax.max(axis=0) >= bx.min(axis=0)-EPS)
                and np.all(bx.max(axis=0) >= ax.min(axis=0)-EPS))


def clashes(ids, patch, face, other):
    shared = set(ids) & set(face)
    if len(shared) == 2:
        a, b = sorted(shared)
        start = patch[ids.index(a)]
        axis = patch[ids.index(b)] - start
        p = patch[next(i for i, v in enumerate(ids) if v not in shared)]
        q = other[next(i for i, v in enumerate(face) if v not in shared)]
        pa, qa = np.cross(axis, p-start), np.cross(axis, q-start)
        # A shared edge is safe unless the two faces occupy the same half-plane.
        return np.dot(pa, qa) >= (1-EPS) * np.linalg.norm(pa) * np.linalg.norm(qa)
    if len(shared) == 1:
        patch_edge = patch[[v not in shared for v in ids]]
        other_edge = other[[v not in shared for v in face]]
        return touches(patch_edge, other) or touches(other_edge, patch)
    return bool(shared) or touches(patch, other)


def check_intersections(part, ids):
    vertices = part.original.astype(np.float64, copy=False)
    patch = vertices[ids]
    if degenerate(patch):
        raise ValueError("Эти рёбра образуют вырожденный треугольник.")
    origin = patch[0]
    scale = np.linalg.norm(patch-origin, axis=1).max()
    low, high = patch.min(axis=0)-EPS*scale, patch.max(axis=0)+EPS*scale
    patch = (patch-origin) / scale
    for start in range(0, len(part.faces), 16384):
        rows = part.faces[start:start+16384]
        triangles = vertices[rows]
        close = ((triangles.max(axis=1) >= low) & (triangles.min(axis=1) <= high)).all(axis=1)
        for face, old in zip(rows[close].tolist(), (triangles[close]-origin)/scale):
            if degenerate(old) or clashes(ids, patch, face, old):
                raise ValueError("Треугольник пересекает сетку модели или касается её вне общего края и вершин.")


def triangle_for_edges(part, choices):
    if (not isinstance(choices, list) or len(choices) != 2
            or any(not isinstance(edge, list) or len(edge) != 2
                   or any(type(v) is not int or not 0 <= v < len(part.original) for v in edge)
                   or edge[0] == edge[1] for edge in choices)):
        raise ValueError("Выберите два открытых ребра модели.")
    first, second = (edge_key(*edge) for edge in choices)
    vertices = set(first) | set(second)
    if len(vertices) != 3:
        raise ValueError("Выберите два разных ребра с общей вершиной.")
    relevant = part.faces[np.isin(part.faces, list(vertices)).any(axis=1)].tolist()
    if any(set(row) == vertices for row in relevant):
        raise ValueError("Такая грань уже есть в сетке.")

    sides = {edge_key(a, b): [] for a in vertices for b in vertices if a < b}
    for a, b, c in relevant:
        for u, v in ((a, b), (b, c), (c, a)):
            uses = sides.get(edge_key(u, v))
            if uses is not None:
                uses.append((u, v))
    if len(sides[first]) != 1 or len(sides[second]) != 1:
        raise ValueError("Оба выбранных ребра должны быть открытыми.")
    if any(len(uses) > 1 for uses in sides.values()) or not all(simple_fan(relevant, v) for v in vertices):
        raise ValueError("У выбранных вершин неоднозначное соединение граней.")

    a, b = sides[first][0]
    c, = vertices - {a, b}
    triangle = [b, a, c]
    for u, v in ((a, c), (c, b)):
        uses = sides[edge_key(u, v)]
        if uses and uses[0] != (v, u):
            raise ValueError("Направления прилегающих граней не согласованы.")
    check_intersections(part, triangle)
    return triangle


def append_triangle(parts, part, triangle, points, drains, links):
    _, _, end = next(row for row in ranges(parts) if row[0].id == part.id)
    faces = np.vstack((part.faces, np.asarray(triangle, dtype="<u4")))
    fixed = replace(part, faces=faces, instance=uuid4().hex)

    def relocate(mark):
        face, *anchor = mark
        return [face + int(face >= end), *anchor]

    result = [fixed if item.id == part.id else item for item in parts]
    return result, ([relocate(mark) for mark in points], [relocate(mark) for mark in drains],
                    map_links(links, relocate))
