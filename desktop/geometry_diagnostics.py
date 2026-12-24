"""Plate collisions, enclosed resin cavities, and face-level editing."""
from dataclasses import replace
import json
from uuid import uuid4

import numpy as np

from build_plate import cavity_args, placed_cavity_blocks, ranges, shell_faces, world_vertices
from support_links import map_links

EPS = 1e-6
MAX_EDGES = 1200


def solid(vertices, faces, *, outward=True):
    import manifold3d as mf

    used, local = np.unique(faces, return_inverse=True)
    points = np.ascontiguousarray(vertices[used], dtype=np.float64)
    indices = np.ascontiguousarray(local.reshape(-1, 3), dtype=np.uint64)
    mesh = mf.Mesh64(points, indices)
    mesh.merge()
    body = mf.Manifold(mesh)
    if outward and body.volume() < 0:
        mesh = mf.Mesh64(points, np.ascontiguousarray(indices[:, ::-1]))
        mesh.merge()
        body = mf.Manifold(mesh)
    return body if body.status() == mf.Error.NoError else None


def thin_walls(parts, xyz, faces, threshold, visible):
    """Measure sampled material thickness along inward normals of the source mesh."""
    issues, unchecked = [], []
    eps = 1e-5
    # The centroid and three interior points catch variation across a large face
    # while keeping rays away from ambiguous edges and vertices.
    barycentric = np.array([[1/3]*3, [.7, .15, .15], [.15, .7, .15], [.15, .15, .7]])
    for part, first, end in ranges(parts):
        if part.id not in visible:
            continue
        indices = faces[first:end]
        body = solid(xyz, indices)
        if body is None or body.is_empty() or body.volume() <= 0:
            unchecked.append(part.name)
            continue
        triangles = xyz[indices].astype(float)
        normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        # Imported closed surfaces may have globally reversed winding.
        centered = triangles - triangles[0, 0]
        signed = np.einsum("ij,ij->", centered[:, 0], np.cross(centered[:, 1], centered[:, 2]))
        normals = np.sign(signed) * normals / np.maximum(lengths[:, None], eps**2)
        for index in np.flatnonzero(lengths > eps**2):
            n = normals[index]
            hits = []
            for p in barycentric @ triangles[index]:
                ray = body.ray_cast(p - eps*n, p - threshold*n)
                if not ray or np.dot(ray[0].normal, n) > -.5:
                    continue
                thickness = np.linalg.norm(p - ray[0].position)
                if eps < thickness < threshold - eps:
                    hits.append(float(thickness))
            if hits:
                issues.append([first + int(index), min(hits)])
    return issues, unchecked


def triangle_edges(triangles):
    triangles = triangles[np.linspace(0, len(triangles)-1, min(len(triangles), MAX_EDGES//3), dtype=int)]
    return triangles[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2, 3).tolist()


def body_region(body):
    mesh = body.to_mesh64()
    low, high = np.asarray(body.bounding_box()).reshape(2, 3)
    return dict(edges=triangle_edges(mesh.vert_properties[mesh.tri_verts, :3]),
                min=low.tolist(), max=high.tolist())


def overlaps(a, b, *, coplanar):
    """Separating axes for two triangles, including in-plane axes for coplanar faces."""
    a_edges, b_edges = np.roll(a, -1, axis=0)-a, np.roll(b, -1, axis=0)-b
    an, bn = np.cross(a_edges[0], a_edges[1]), np.cross(b_edges[0], b_edges[1])
    if min(np.linalg.norm(an), np.linalg.norm(bn)) <= EPS**2:
        return False
    axes = np.vstack((an, bn, np.cross(a_edges[:, None], b_edges).reshape(-1, 3),
                      np.cross(an, a_edges), np.cross(bn, b_edges)))
    length = np.linalg.norm(axes, axis=1)
    axes = axes[length > EPS**2] / length[length > EPS**2, None]
    x, y = (a-a[0]) @ axes.T, (b-a[0]) @ axes.T
    span = np.minimum(x.max(axis=0), y.max(axis=0)) - np.maximum(x.min(axis=0), y.min(axis=0))
    if np.any(span < -EPS):
        return False
    if coplanar and np.all(np.abs(y[:, 0]) <= EPS):
        return np.all(span[1:][np.ptp(x, axis=0)[1:] > EPS] > EPS)
    # A transverse crossing has vertices on either side of both face planes.
    return (y[:, 0].min() < -EPS and y[:, 0].max() > EPS
            and x[:, 1].min() < y[0, 1]-EPS and x[:, 1].max() > y[0, 1]+EPS)


def contact_pairs(a, b, face_ids=None):
    """Use a bounding volume hierarchy to keep triangle tests local."""
    amin, amax = a.min(axis=1), a.max(axis=1)
    bmin, bmax = (amin, amax) if a is b else (b.min(axis=1), b.max(axis=1))

    def tree(ids, low, high):
        lo, hi = low[ids].min(axis=0), high[ids].max(axis=0)
        if len(ids) <= 8:
            return lo, hi, ids, ()
        axis = np.argmax(hi-lo)
        middle = len(ids)//2
        order = np.argpartition(low[ids, axis]+high[ids, axis], middle)
        return lo, hi, ids, tuple(tree(ids[i], low, high) for i in (order[:middle], order[middle:]))

    def pairs(left, right):
        lo, hi, ids, children = left
        rlo, rhi, rids, rchildren = right
        if np.any(hi < rlo-EPS) or np.any(rhi < lo-EPS):
            return
        if children and (len(ids) >= len(rids) or not rchildren):
            for child in children:
                yield from pairs(child, right)
        elif rchildren:
            for child in rchildren:
                yield from pairs(left, child)
        else:
            for i in ids:
                nearby = rids[np.all((amax[i] >= bmin[rids]-EPS) & (amin[i] <= bmax[rids]+EPS), axis=1)]
                for j in nearby:
                    if face_ids is not None:
                        if j <= i:
                            continue
                        shared = (face_ids[i, :, None] == face_ids[j]).any(axis=1).sum()
                        # Ordinary neighbours are allowed to share their seam.
                        if shared == 2:
                            continue
                    if overlaps(a[i], b[j], coplanar=face_ids is not None):
                        yield int(i), int(j)

    left = tree(np.arange(len(a)), amin, amax)
    right = left if a is b else tree(np.arange(len(b)), bmin, bmax)
    return pairs(left, right)


def part_collisions(candidates, center):
    solids = {}
    for a, b in candidates:
        for part in (a, b):
            if part.id not in solids:
                vertices = world_vertices(part)-center
                solids[part.id] = vertices, solid(vertices, part.faces)
        ap, aa = solids[a.id]
        bp, bb = solids[b.id]
        region = None
        if aa is not None and bb is not None:
            hit = aa ^ bb
            if hit.volume() > EPS**3:
                region = body_region(hit)
        else:
            at, bt = ap[a.faces], bp[b.faces]
            hit = next(contact_pairs(at, bt), None)
            if hit:
                triangles = np.asarray([at[hit[0]], bt[hit[1]]])
                region = dict(edges=triangle_edges(triangles), min=triangles.min(axis=(0, 1)).tolist(),
                              max=triangles.max(axis=(0, 1)).tolist())
        if region:
            yield dict(region, parts=[a.id, b.id], name=f'«{a.name}» и «{b.name}»')


def repair_candidates(part, first):
    triangles = part.xyz[part.faces].astype(float)
    shells = sorted(shell_faces(part), key=len, reverse=True)
    issues = []
    # Every separate shell beyond the largest is a review candidate, including intentional shells.
    issues.extend(dict(name=f"Отдельная оболочка {i}", faces=[first+f for f in shell])
                  for i, shell in enumerate(shells[1:], 2))
    intersecting = sorted({f+first for pair in contact_pairs(triangles, triangles, part.faces) for f in pair})
    if intersecting:
        issues.insert(0, dict(name="Самопересечения", faces=intersecting))
    return issues


def inspect_shells(part):
    """Keep component membership in the editor and send only dimensions and counts for the list."""
    components = sorted(shell_faces(part), key=len, reverse=True)
    rows = []
    for component in components:
        vertices = part.xyz[part.faces[component].reshape(-1)]
        rows.append(dict(size=np.ptp(vertices, axis=0).tolist(), count=len(component)))
    return components, rows


def shell_face_ids(inspection, token, part_id, request, index, first):
    if (inspection is None or inspection[:3] != (token, part_id, request)
            or type(request) is not int or type(index) is not int
            or not 0 <= index < len(inspection[3])):
        raise ValueError("Список оболочек устарел. Откройте его снова.")
    return [first + face for face in inspection[3][index]]


def edit_faces(parts, part, chosen, operation, points, drains, links):
    if (operation not in ("delete", "flip") or not isinstance(chosen, list) or not chosen
            or any(type(i) is not int for i in chosen)):
        raise ValueError("Выберите грани и действие.")
    first, end = next((first, end) for p, first, end in ranges(parts) if p.id == part.id)
    if min(chosen) < first or max(chosen) >= end:
        raise ValueError("Выбранные грани не принадлежат текущей модели.")
    affected = np.zeros(len(part.faces), dtype=bool)
    affected[np.asarray(chosen)-first] = True
    keep = ~affected if operation == "delete" else np.ones(len(affected), dtype=bool)
    if not keep.any():
        raise ValueError("Чтобы убрать модель целиком, используйте «Удалить модель».")
    faces = part.faces[keep].copy()
    if operation == "flip":
        faces[affected] = faces[affected][:, [0, 2, 1]]
    used, local = np.unique(faces, return_inverse=True)
    original, xyz = part.original[used], part.xyz[used]
    low, high = xyz.min(axis=0), xyz.max(axis=0)
    center = (low+high)/2
    updated = replace(part, original=original, xyz=xyz-center, faces=local.reshape(-1, 3).astype("<u4"),
                      size=tuple((high-low).tolist()), base_size=tuple(np.ptp(original, axis=0).tolist()),
                      xy=tuple((np.asarray(part.xy)+center[:2]).tolist()),
                      bottom=float(part.bottom+float(low[2])+part.size[2]/2),
                      instance=uuid4().hex)
    dest = keep.cumsum()-1

    def relocate(mark):
        face, u, v, *extra = mark
        if face < first:
            return list(mark)
        if face >= end:
            return [face-(len(keep)-len(faces)), u, v, *extra]
        i = face-first
        if not keep[i]:
            return None
        if operation == "flip" and affected[i]:
            u, v = v, u
            if len(extra) == 3:
                extra = [extra[1], extra[0], -extra[2]]
        return [first+int(dest[i]), u, v, *extra]

    mapped = [[mark for old in seq if (mark := relocate(old)) is not None] for seq in (points, drains)]
    result = [updated if p.id == part.id else p for p in parts]
    return result, (*mapped, map_links(links, relocate))


def enclosed_regions(parts, xyz, faces, walls, marks, quality, diameter, depth, auto, native, read_mesh, *, close=0.):
    import manifold3d as mf

    result, unknown = [], []
    for owner, (part, first, end) in enumerate(ranges(parts)):
        indices = faces[first:end]
        wall = walls[owner]
        local_marks = [{**mark, "part": 0} for mark in marks if mark.get("part", 0) == owner]
        if not wall and not local_marks and len(shell_faces(part)) < 2:
            continue
        body = solid(xyz, indices)
        if body is None:
            unknown.append(part.name)
            continue
        if wall or local_marks:
            with native.job_directory() as tmp:
                source, drains = tmp / "part.stl", tmp / "drains.json"
                native.write_stl(source, xyz, indices)
                drains.write_text(json.dumps(local_marks))
                args = ["prepare-drains", tmp, "--drains", drains, "--model", source, "--hollow", wall,
                        "--hollow-quality", quality, "--drain-diameter", diameter, "--drain-depth", depth]
                args += cavity_args(close, placed_cavity_blocks(part, part.settings.get("cavityBlocks", [])))
                if auto:
                    args.append("--auto-drain")
                sizes = json.loads(native.run_job(args, lambda _: None))
                v, f = read_mesh(tmp / "shell.stl")
                cutters = []
                if len(f):
                    cutters.append(solid(v, f))
                if sizes:
                    v, f = read_mesh(tmp / "cutters.stl")
                    for cutter in np.split(f, np.cumsum(sizes)[:-1]):
                        cutters.append(solid(v, cutter))
                if any(c is None for c in cutters):
                    unknown.append(part.name)
                    continue
                if cutters:
                    body = mf.Manifold.batch_boolean([body, *cutters], mf.OpType.Subtract)
                    if body.status() != mf.Error.NoError:
                        unknown.append(part.name)
                        continue
        shells = [(component, component.volume()) for component in body.decompose()]
        exteriors = [component for component, volume in shells if volume > 0.]
        for chamber, volume in shells:
            if volume >= -EPS**3:
                continue
            lo, hi = np.asarray(chamber.bounding_box()).reshape(2, 3)
            containers = []
            for outer in exteriors:
                start, end = np.asarray(outer.bounding_box()).reshape(2, 3)
                if np.all(start <= lo+EPS) and np.all(end >= hi-EPS):
                    containers.append(outer)
            if not containers:
                continue
            mesh = chamber.to_mesh64()
            interior = solid(mesh.vert_properties[:, :3], mesh.tri_verts)
            if interior is not None and any((outer ^ interior).volume() >= -volume*(1.-1e-6) for outer in containers):
                result.append(dict(body_region(chamber), name=part.name, part=part.id, volume=-volume))
    return result, unknown


def inspect_cavities(parts, xyz, faces, message, native, read_mesh):
    profile = message["resin"]
    quality = float(profile.get("hollowQuality", .5))
    wall = float(profile.get("hollow") or 0)
    diameter = float(message.get("drainDiameter") or 2)
    depth = float(message.get("drainDepth") or 6)
    if (not (wall == 0 or .1 <= wall <= 20) or not 0 <= quality <= 1
            or not .2 <= diameter <= 20 or not .1 <= depth <= 50):
        raise ValueError("Проверьте толщину полости и параметры дренажа.")
    counts = [len(p.faces) for p in parts]
    marks = native.drain_data(xyz, faces, message.get("drains", []), counts, message.get("drainGeometry"))
    walls = [p.settings.get("hollow", wall) for p in parts]
    return enclosed_regions(parts, xyz, faces, walls, marks, quality, diameter, depth,
                            message.get("autoDrain", False), native, read_mesh, close=float(profile.get("cavityClose", 0)))
