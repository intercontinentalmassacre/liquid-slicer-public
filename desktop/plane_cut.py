"""Plane cuts and assembly connectors. Dimensions are in millimetres."""
from dataclasses import replace

import manifold3d as mf
import numpy as np
import trimesh

from build_plate import Part, direction_basis, place_pasted, ranges, remap_contacts


def cut_frame(tilt, azimuth):
    tilt, azimuth = np.radians([tilt, azimuth])
    c, s = np.cos(tilt), np.sin(tilt)
    a, b = np.cos(azimuth), np.sin(azimuth)
    return np.array([[a*c, -b, a*s], [b*c, a, b*s], [-s, 0, c]])


def cut_mesh(part, spec):
    tilt, azimuth, z = (float(spec[k]) for k in ('tilt', 'azimuth', 'offset'))
    if not np.isfinite([tilt, azimuth, z]).all():
        raise ValueError("Проверьте положение плоскости.")
    basis = cut_frame(tilt, azimuth)
    solid = mf.Manifold(mf.Mesh64(np.ascontiguousarray(part.xyz @ basis),
                                  np.ascontiguousarray(part.faces, dtype=np.uint64)))
    if solid.status() != mf.Error.NoError or solid.volume() <= 0:
        raise ValueError("Для разреза нужна замкнутая сетка. Проверьте модель инструментом «Починить».")
    upper, lower = solid.split_by_plane((0., 0., 1.), z)
    if any(p.is_empty() for p in (upper, lower)) or solid.slice(z).is_empty():
        raise ValueError("Сместите плоскость внутрь модели.")
    kind = spec.get('connector', 'none')
    pins = []
    if kind not in ('none', 'plug', 'dowel', 'pockets'):
        raise ValueError("Неизвестный тип закладной.")
    if kind != 'none':
        profile = spec.get('profile', 'round')
        sides = {'round': 64, 'square': 4, 'hex': 6}.get(profile) if isinstance(profile, str) else None
        if sides is None:
            raise ValueError("Неизвестный профиль закладной.")
        facet_angle = np.pi / sides
        normals = np.column_stack((np.cos((2*np.arange(sides)+1)*facet_angle),
                                   np.sin((2*np.arange(sides)+1)*facet_angle)))
        # A polygon's nominal radius is its apothem, so clearance is measured at each flat.
        radius_scale = 1 if profile == 'round' else 1/np.cos(facet_angle)
        markers = spec.get('pins')
        if markers is None:
            markers = [dict(center=center, diameter=spec.get('diameter'), depth=spec.get('depth'))
                       for center in spec.get('centers', [])]
        if not markers:
            raise ValueError("Щёлкните на сечении, чтобы поставить закладную.")
        clearance = float(spec['clearance'])
        if not np.isfinite(clearance) or clearance < 0:
            raise ValueError("Проверьте размеры и зазор закладной.")
        centers = np.asarray([m['center'] for m in markers], dtype=float)
        if centers.shape != (len(markers), 2) or not np.isfinite(centers).all():
            raise ValueError("Проверьте точки закладных.")
        dimensions = np.asarray([[m['diameter'], m['depth']] for m in markers], dtype=float)
        if dimensions.shape != (len(markers), 2) or not np.isfinite(dimensions).all() or np.any(dimensions <= 0):
            raise ValueError("Проверьте диаметр и глубину закладных.")
        socket_radii = dimensions[:, 0] / 2 + clearance
        for i, (x, y) in enumerate(centers):
            diameter, depth = dimensions[i]
            radius = diameter / 2
            outer = socket_radii[i]
            delta = centers[:i] - [x, y]
            separation = (np.linalg.norm(delta, axis=1) if profile == 'round'
                          else np.max(np.abs(delta @ normals.T), axis=1))
            if np.any(separation <= outer + socket_radii[:i]):
                raise ValueError("Гнёзда закладных пересекаются.")
            # Orca's loose dowel spans both halves. A plug extends from one half
            # into the other. The clearance here is radial and also allows end play.
            length = depth + clearance
            anchor = min(depth, radius) * .25
            below = anchor if kind == 'plug' else length
            def prism(r, low, high):
                return mf.Manifold.cylinder(high-low, r*radius_scale, circular_segments=sides).translate((x, y, z+low))
            # Check the complete socket including a tiny material margin around it.
            guard = prism(outer+1e-4, -below-1e-4, length+1e-4)
            if not (guard - solid).is_empty():
                raise ValueError(f"Закладная № {i+1} выходит за стенку. Переместите её или уменьшите размер.")
            socket = prism(outer, -below, length)
            upper = upper - socket
            if kind == 'plug':
                lower = lower + prism(radius, -anchor, depth)
            else:
                lower = lower - socket
                if kind == 'dowel':
                    pins.append((f"Штифт {i+1}", prism(radius, -depth, depth)))
    pieces = []
    origin = np.array([*part.xy, part.bottom + part.size[2]/2])
    for name, body in [('A', lower), ('B', upper), *pins]:
        if body.status() != mf.Error.NoError or body.is_empty():
            raise ValueError("Не удалось построить замкнутые части разреза.")
        mesh = body.to_mesh64()
        vertices = np.asarray(mesh.vert_properties[:, :3] @ basis.T)
        lo, hi = vertices.min(axis=0), vertices.max(axis=0)
        center = origin + (lo+hi)/2
        new = Part.load(f"{part.name} · {name}", vertices, np.ascontiguousarray(mesh.tri_verts, dtype='<u4'))
        pieces.append(replace(new, xy=tuple(center[:2]), bottom=float(origin[2]+lo[2]), settings=part.settings,
                              hidden=part.hidden, print_enabled=part.print_enabled, cutter=part.cutter))
    return pieces


def cut_plate(parts, part, spec, bed, points, drains):
    pieces = cut_mesh(part, spec)
    start = next(first for p, first, _ in ranges(parts) if p.id == part.id)
    index = next(i for i, p in enumerate(parts) if p.id == part.id)
    result = parts[:index] + pieces + parts[index+1:]
    marks = [remap_contacts(parts, result, old) for old in (points, drains)]
    # Surviving original surfaces keep their marks even if the cut retriangulated
    # them. Search in the original assembly coordinates, before laying pieces out.
    surfaces_needed = any(start <= m[0] < start+len(part.faces) for group in (points, drains) for m in group)
    surfaces = []
    for p, first, _ in ranges(result):
        if surfaces_needed and p.id in (pieces[0].id, pieces[1].id):
            triangles = p.original[p.faces]
            surfaces.append((first, triangles, triangles.min(axis=1), triangles.max(axis=1)))
    tol = max(1e-6, max(part.size)*1e-8)
    for old, mapped in zip((points, drains), marks):
        for face, u, v, *extra in old:
            if not start <= face < start + len(part.faces):
                continue
            source = part.xyz[part.faces[face-start]].astype(float)
            pt = np.array([1-u-v, u, v]) @ source
            for first, triangles, low, high in surfaces:
                ids = np.flatnonzero(((low-tol <= pt) & (pt <= high+tol)).all(axis=1))
                if not len(ids):
                    continue
                tris = triangles[ids]
                weights = trimesh.triangles.points_to_barycentric(tris, np.broadcast_to(pt, (len(ids), 3)))
                on_surface = np.linalg.norm(np.einsum('ij,ijk->ik', weights, tris)-pt, axis=1) <= tol
                valid = np.flatnonzero(on_surface & (weights.min(axis=1) >= -1e-8))
                if len(valid):
                    k = valid[0]
                    w = np.clip(weights[k], 0, 1)
                    w /= w.sum()
                    if len(extra) == 3:
                        direction = np.asarray(extra) @ direction_basis(source)
                        extra = np.linalg.solve(direction_basis(tris[k]).T, direction).tolist()
                    mapped.append([int(first+ids[k]), float(w[1]), float(w[2]), *extra])
                    break
    if spec.get('arrange', True):
        occupied = parts[:index] + parts[index+1:]
        placed = []
        for piece in pieces:
            try:
                item, = place_pasted(occupied + placed, [replace(piece, bottom=0.)], bed)
            except ValueError:
                raise ValueError("Недостаточно места. Отключите «Разложить на столе» или освободите стол.") from None
            placed.append(item)
        result[index:index+len(pieces)] = placed
    return result, [p.id for p in pieces], marks
