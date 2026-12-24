"""Solid operations in plate coordinates with surviving surface marks."""
from dataclasses import replace
from uuid import uuid4

import numpy as np
import trimesh

from build_plate import place_primitive, ranges, world_vertices
from solid_engine import boolean_mesh
from surface_transfer import SurfaceTransfer, triangles
from support_links import anchor_key, map_links


OPERATIONS = ("union", "difference", "intersection")


def origin(part):
    return np.array([*part.xy, part.bottom + part.size[2]/2])


def solid(part, frame):
    import manifold3d as mf

    vertices = np.ascontiguousarray(world_vertices(part) - frame)
    faces = np.ascontiguousarray(part.faces, dtype=np.uint64)
    body = mf.Manifold(mf.Mesh64(vertices, faces))
    if body.status() != mf.Error.NoError or body.volume() <= 0:
        raise ValueError(f"Для модели «{part.name}» нужна замкнутая сетка. Попробуйте «Починить».")
    return body


def edited_part(base, frame, coords, faces):
    low, high = coords.min(axis=0), coords.max(axis=0)
    center = frame + (low+high)/2
    rotation = trimesh.transformations.euler_matrix(*np.radians(base.angles))[:3, :3]
    original = (coords @ rotation) / (np.asarray(base.scale)/100)
    prototype = replace(base, original=original, base_size=tuple(np.ptp(original, axis=0)),
                        instance=uuid4().hex, faces=np.ascontiguousarray(faces, dtype="<u4"),
                        bottom=float(frame[2]+low[2]))
    return prototype.transform(base.angles, base.scale, center[:2])


def transfer_marks(parts, result, edited, consumed, points, drains, links):
    starts = {p.id: first for p, first, _ in ranges(result)}
    groups = ([], [])
    link_anchors = [link[key] for link in links for key in ("source", "target")]
    anchor_map = {}
    transfer = None
    for p, first, end in ranges(parts):
        contacts, drains_here, anchors = ([m for m in old if first <= m[0] < end]
                                         for old in (points, drains, link_anchors))
        if not (contacts or drains_here or anchors):
            continue
        if p.id in consumed:
            if transfer is None:
                # Match the edited float32 mesh within its rounding tolerance.
                transfer = SurfaceTransfer(edited, distance=max(5e-6, max(edited.size)*2e-7))
            triangles_here = triangles(p)

            def move(mark):
                moved = transfer.transfer(triangles_here[mark[0]-first], mark)
                if moved is not None:
                    moved[0] += starts[edited.id]
                return moved
        else:
            def move(mark):
                return [mark[0]-first+starts[p.id], *mark[1:]]

        for target, local in zip(groups, (contacts, drains_here)):
            target.extend(moved for mark in local if (moved := move(mark)) is not None)
        anchor_map.update((anchor_key(anchor), move(anchor)) for anchor in anchors)
    return *groups, map_links(links, lambda mark: anchor_map.get(anchor_key(mark)))


def replace_solid(parts, base, frame, body, consumed, points, drains, links=(), *, consume_group=False):
    import manifold3d as mf

    if body.status() != mf.Error.NoError or body.is_empty() or body.volume() <= 0:
        raise ValueError("Операция не даёт объёмной детали. Проверьте пересечение моделей.")
    mesh = body.to_mesh64()
    return replace_mesh(parts, base, frame, (mesh.vert_properties[:, :3], mesh.tri_verts),
                        consumed, points, drains, links, consume_group=consume_group)


def replace_mesh(parts, base, frame, mesh, consumed, points, drains, links, *, consume_group=False):
    vertices, faces = mesh
    if not len(vertices) or not len(faces):
        raise ValueError("Операция не даёт объёмной детали. Проверьте пересечение моделей.")
    edited = edited_part(base, frame, vertices, faces)
    if consume_group:
        edited = replace(edited, group=None)
    result = [edited if p.id == base.id else p for p in parts if p.id == base.id or p.id not in consumed]
    marks = transfer_marks(parts, result, edited, consumed, points, drains, links)
    return result, [edited.id], marks


def boolean_plate(parts, selection, operation, base_id, points, drains, links=(), *, cancel=None):
    ids = {p.id for p in selection}
    if len(ids) < 2 or operation not in OPERATIONS or base_id not in ids:
        raise ValueError("Выберите хотя бы две модели, операцию и основную модель.")
    base = next(p for p in selection if p.id == base_id)
    ordered = [base, *(p for p in selection if p.id != base_id)]
    frame = origin(base)
    mesh = boolean_mesh(operation, ((p.xyz + (origin(p) - frame), p.faces) for p in ordered), cancel=cancel)
    return replace_mesh(parts, base, frame, mesh, ids, points, drains, links, consume_group=True)


def primitive_boolean(parts, base, primitive, operation, points, drains, links=(), *, cancel=None):
    frame = origin(base)
    placed = place_primitive(primitive, base)
    meshes = ((p.xyz + (origin(p) - frame), p.faces) for p in (base, placed))
    mesh = boolean_mesh(operation, meshes, cancel=cancel)
    return replace_mesh(parts, base, frame, mesh, {base.id}, points, drains, links)
