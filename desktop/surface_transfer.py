"""Transfer barycentric marks between related surfaces in plate coordinates."""
from dataclasses import replace

import numpy as np
import trimesh

from build_plate import Part, direction_basis, ranges, remap_contacts, world_vertices


def triangles(part):
    return world_vertices(part)[part.faces]


class SurfaceTransfer:
    def __init__(self, part, distance=1., *, indexed=False):
        self.faces = triangles(part)
        self.low = self.faces.min(axis=1)
        self.high = self.faces.max(axis=1)
        self.normals = np.cross(self.faces[:, 1]-self.faces[:, 0], self.faces[:, 2]-self.faces[:, 0])
        lengths = np.linalg.norm(self.normals, axis=1)
        np.divide(self.normals, lengths[:, None], out=self.normals, where=lengths[:, None] > 0)
        self.distance = distance
        self.index = self._build_index(np.flatnonzero(lengths)) if indexed and np.any(lengths) else None

    def _build_index(self, ids):
        low, high = self.low[ids].min(axis=0), self.high[ids].max(axis=0)
        if len(ids) <= 32:
            return low, high, ids, ()
        axis = int(np.argmax(high-low))
        positions = self.low[ids, axis] + self.high[ids, axis]
        mid = len(ids)//2
        order = ids[np.argpartition(positions, mid)]
        return low, high, None, (self._build_index(order[:mid]), self._build_index(order[mid:]))

    def _candidates(self, point):
        if self.index is None:
            return np.arange(len(self.faces))
        low, high = point-self.distance, point+self.distance
        chunks, stack = [], [self.index]
        while stack:
            a, b, ids, children = stack.pop()
            if np.any(a > high) or np.any(b < low):
                continue
            if ids is None:
                stack.extend(children)
            else:
                chunks.append(ids)
        return np.concatenate(chunks) if chunks else np.empty(0, dtype=int)

    def closest(self, point, normal, *, unambiguous=False):
        candidates = self._candidates(point)
        near = candidates[np.all((self.low[candidates] <= point+self.distance) &
                                  (self.high[candidates] >= point-self.distance), axis=1)]
        alignment = np.einsum("ij,j->i", self.normals[near], normal)
        near = near[(np.abs(alignment) if unambiguous else alignment) >= np.sqrt(.5)]
        if not len(near):
            return None
        faces = self.faces[near]
        closest = trimesh.triangles.closest_point(faces, np.broadcast_to(point, (len(faces), 3)))
        delta = closest-point
        distances = np.einsum("ij,ij->i", delta, delta)
        best = int(np.argmin(distances))
        if distances[best] > self.distance**2:
            return None
        if unambiguous:
            # Adjacent coplanar triangles may share the same projection on their seam.
            tied = distances <= min(self.distance**2, distances[best] + (self.distance/4)**2)
            if (np.any(np.linalg.norm(closest[tied] - closest[best], axis=1) > self.distance/4)
                    or np.any(self.normals[near[tied]] @ self.normals[near[best]] < 1-1e-6)):
                return None
        index = near[best]
        weights = trimesh.triangles.points_to_barycentric(self.faces[index:index+1], closest[best:best+1])[0]
        weights = np.clip(weights, 0., 1.)
        weights /= weights.sum()
        return int(index), weights

    def transfer(self, source, mark, transform=lambda p: p, vector=lambda v: v, *, unambiguous=False):
        _, u, v, *extra = mark
        try:
            basis = direction_basis(source)
        except ValueError:
            return None
        normal = basis[2]/np.linalg.norm(basis[2])
        target = self.closest(transform(np.array([1-u-v, u, v]) @ source), vector(normal),
                              unambiguous=unambiguous)
        if target is None:
            return None
        index, weights = target
        if len(extra) == 3:
            direction = vector(np.asarray(extra) @ basis)
            extra = np.linalg.solve(direction_basis(self.faces[index]).T, direction).tolist()
        return [index, float(weights[1]), float(weights[2]), *extra]


def replacement(part, name, vertices, faces):
    new = Part.load(name, vertices, faces)
    for axis, mirrored in enumerate(part.mirrored):
        if mirrored:
            new = new.mirror(axis)
    return replace(new.transform(part.angles, part.scale, part.xy), id=part.id, group=part.group,
                   bottom=part.bottom, settings=part.settings, hidden=part.hidden, print_enabled=part.print_enabled, cutter=part.cutter)


def replacement_marks(parts, updated, old, new, sources):
    first, end = next((a, b) for part, a, b in ranges(parts) if part.id == old.id)
    source_faces = triangles(old)
    transfer = None

    def map_anchor(mark):
        nonlocal transfer
        if first <= mark[0] < end:
            if transfer is None:
                transfer = SurfaceTransfer(new)
            moved = transfer.transfer(source_faces[mark[0]-first], mark)
            return [first+moved[0], *moved[1:]] if moved is not None else None
        remaining = remap_contacts(parts, updated, [mark])
        return remaining[0] if remaining else None

    results, counts = [], []
    for source in sources:
        kept, moved, missing = [], 0, 0
        for mark in source:
            mapped = map_anchor(mark)
            if mapped is not None:
                kept.append(mapped)
            if first <= mark[0] < end:
                moved += mapped is not None
                missing += mapped is None
        results.append(kept)
        counts.append((moved, missing))
    return results, counts, map_anchor


def symmetry_planes(part):
    """Test candidate reflection planes against the actual transformed surface."""
    source = triangles(part)
    centers = source.mean(axis=1)
    crosses = np.cross(source[:, 1]-source[:, 0], source[:, 2]-source[:, 0])
    areas = np.linalg.norm(crosses, axis=1)
    if not len(areas) or not areas.sum():
        return []
    center = np.average(centers, weights=areas, axis=0)
    extent = float(np.linalg.norm(part.size))
    transfer = SurfaceTransfer(part, distance=max(.005, extent*.0008), indexed=True)
    local = trimesh.transformations.euler_matrix(*np.radians(part.angles))[:3, :3].T
    # Surface-weighted moments are independent of triangulation density.
    centered = source - center
    sums = centered.sum(axis=1)
    covariance = (np.einsum("i,ijk,ijl->kl", areas, centered, centered) +
                  np.einsum("i,ij,ik->jk", areas, sums, sums))
    _, principal = np.linalg.eigh(covariance)
    candidates = [*local, *principal.T, *np.eye(3)]
    for axes in (local, principal.T):
        for a in range(3):
            for b in range(a):
                candidates.extend(((axes[a]+axes[b])/np.sqrt(2), (axes[a]-axes[b])/np.sqrt(2)))
    # Include prominent planar faces and bisectors between their normals.
    directions = transfer.normals.copy()
    pivot = np.argmax(np.abs(directions), axis=1)
    directions *= np.where(directions[np.arange(len(source)), pivot] < 0, -1, 1)[:, None]
    _, bins = np.unique(np.rint(directions*16).astype(np.int8), axis=0, return_inverse=True)
    bins = bins.reshape(-1)
    totals = np.bincount(bins, weights=areas)
    dominant = []
    for i in np.argsort(totals)[-8:][::-1]:
        if not totals[i]:
            continue
        normal = np.average(directions[bins == i], axis=0, weights=areas[bins == i])
        dominant.append(normal/np.linalg.norm(normal))
    candidates.extend(dominant)
    for i, a in enumerate(dominant):
        for b in dominant[:i]:
            for vector in (a+b, a-b):
                length = np.linalg.norm(vector)
                if length > .1:
                    candidates.append(vector/length)

    samples = np.unique(np.searchsorted(np.cumsum(areas), areas.sum()*(np.arange(72)+.5)/72))
    # Surface extrema catch asymmetric details that occupy a small area.
    corners = source.reshape(-1, 3)
    extremes = [np.argmax(corners @ axis)//3
                for axis in [*local, *(-local), *principal.T, *(-principal.T)]]
    samples = np.unique(np.r_[samples, extremes])
    positions = np.concatenate([centers[samples], source[samples, 0]*.65 + centers[samples]*.35])
    normals = np.tile(transfer.normals[samples], (2, 1))
    planes, tested = [], []
    for normal in candidates:
        normal = normal * (1 if normal[np.argmax(np.abs(normal))] >= 0 else -1)
        if any(abs(normal @ prior) > .99999 for prior in tested):
            continue
        tested.append(normal)
        offset = float(center @ normal)
        reflected = positions - 2 * ((positions @ normal - offset)[:, None]) * normal
        reflected_normals = normals - 2 * ((normals @ normal)[:, None]) * normal
        if all(transfer.closest(p, n) is not None for p, n in zip(reflected, reflected_normals) if np.any(n)):
            planes.append({"normal": normal.tolist(), "offset": offset})
    return planes


def reflection(part, plane):
    if type(plane) is int and plane in (0, 1):
        return np.eye(3)[plane], part.xy[plane], 1.
    if isinstance(plane, dict) and plane.keys() == {"normal", "offset"}:
        normal = np.asarray(plane["normal"], dtype=float)
        offset = float(plane["offset"])
        if normal.shape == (3,) and abs(np.linalg.norm(normal)-1) < 1e-5 and np.isfinite(offset):
            return normal, offset, max(.005, float(np.linalg.norm(part.size))*.0008)
    raise ValueError("Выберите плоскость отражения.")


def mirror_marks(part, first, axis, points, links):
    from support_links import anchor_key, live_links

    normal, offset, tolerance = reflection(part, axis)
    transfer = SurfaceTransfer(part, distance=tolerance, indexed=True)
    source = transfer.faces
    end = first+len(source)

    def position(mark):
        f, u, v = mark[:3]
        return np.array([1-u-v, u, v]) @ source[f-first]

    def reflect(mark, pillar=False):
        if not first <= mark[0] < end:
            return None
        result = transfer.transfer(source[mark[0]-first], mark,
                                   lambda p: p-2*(p @ normal-offset)*normal,
                                   lambda n: n-2*(n @ normal)*normal)
        if result is not None:
            if pillar and isinstance(axis, dict) and transfer.normals[result[0], 2] > 1e-6:
                return None
            result[0] += first
        return result

    existing, mapped, added, lost = {}, {}, [], 0
    def key(mark):
        return tuple(np.rint(position(mark)*1000).astype(np.int64))
    for mark in points:
        if first <= mark[0] < end:
            existing.setdefault(key(mark), mark)
    for mark in points:
        if not first <= mark[0] < end:
            continue
        other = reflect(mark, pillar=True)
        if other is None:
            lost += 1
            continue
        found = existing.get(key(other))
        if found is None:
            added.append(other)
            found = existing[key(other)] = other
        mapped[anchor_key(mark)] = found[:3]
    result_points = points + added
    reflected_links = []
    for link in links:
        target = mapped.get(anchor_key(link["target"]))
        source_mark = (reflect(link["source"]) if link["kind"] == "branch" else
                       mapped.get(anchor_key(link["source"])))
        if source_mark is not None and target is not None:
            reflected_links.append({**link, "source": source_mark[:3], "target": target})
    mirrored = live_links(reflected_links, result_points)
    def link_key(link):
        a, b = (key(link[field]) for field in ("source", "target"))
        if link["kind"] == "branch":
            return "branch", a, b, link["targetAt"]
        return "brace", *sorted(((a, link["sourceAt"]), (b, link["targetAt"])))

    all_links = links.copy()
    seen = {link_key(link) for link in links if all(first <= link[field][0] < end for field in ("source", "target"))}
    for link in mirrored:
        if link["kind"] == "brace" and key(link["source"]) == key(link["target"]):
            continue
        signature = link_key(link)
        if signature not in seen:
            all_links.append(link)
            seen.add(signature)
    return result_points, all_links, (len(added), len(all_links)-len(links), lost)
