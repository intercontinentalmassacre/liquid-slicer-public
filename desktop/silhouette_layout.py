"""Bottom-left packing of projected triangles, including holes and concave outlines."""
from dataclasses import replace

import manifold3d as mf
import numpy as np


def projection(part):
    # Both sides of an open mesh cast a shadow, independent of winding.
    body = mf.Manifold(mf.Mesh64(np.ascontiguousarray(part.xyz, dtype=np.float64),
                                np.ascontiguousarray(part.faces, dtype=np.uint64)))
    if body.status() == mf.Error.NoError and body.volume() > 0:
        return body.project().translate(part.xy)
    pieces = []
    for start in range(0, len(part.faces), 8192):
        triangles = part.xyz[part.faces[start:start + 8192], :2].astype(float)
        u, v = triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
        area = u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]
        triangles[area < 0] = triangles[area < 0, ::-1]
        pieces.append(mf.CrossSection(triangles[area != 0]))
    return mf.CrossSection.batch_boolean(pieces, mf.OpType.Add).translate(part.xy)


def landmarks(shape):
    # Bound placement trials on curved and highly tessellated outlines.
    contours = shape.simplify(.02).to_polygons()
    points = np.concatenate(contours or shape.to_polygons())
    if len(points) > 32:
        points = points[np.linspace(0, len(points)-1, 32, dtype=int)]
    x0, y0, x1, y1 = shape.bounds()
    return [np.unique(np.r_[axis, lo, hi]) for axis, lo, hi in
            zip(points.T, [x0, y0], [x1, y1])]


def pack(outlines, bed, align, gap, overlap, fixed=()):
    placed = []
    occupied = mf.CrossSection()
    fixed_axes = [set(), set()]

    def occupy(shape, axes, xy):
        nonlocal occupied
        occupied = occupied + (shape.offset(gap, join_type=mf.JoinType.Miter) if gap else shape)
        for landmarks_on_bed, axis, delta in zip(fixed_axes, axes, xy):
            landmarks_on_bed.update(axis + delta)

    def collision_shape(shadow, raft):
        return shadow if overlap or raft is None else shadow + raft

    for _, shadow, raft in fixed:
        shape = collision_shape(shadow, raft)
        occupy(shape, landmarks(shape), (0., 0.))
    for choices in outlines:
        best = None
        for footprint, shadow, raft in choices:
            collision = collision_shape(shadow, raft)
            if collision.is_empty():
                continue
            axes = landmarks(collision)
            bounds = footprint.full
            translations = []
            preferred = []
            for axis in (0, 1):
                low = -bed[axis]/2 - bounds[0][axis]
                high = bed[axis]/2 - bounds[1][axis]
                if low > high + 1e-6:
                    break
                values = {low, high}
                values.update(x - v + sign * gap for x in fixed_axes[axis] for v in axes[axis]
                              for sign in (-1, 1) if low <= x - v + sign * gap <= high)
                ordered = sorted(values)
                if len(ordered) > 96:
                    # Keep trials bounded for plates containing many smooth outlines.
                    ordered = [ordered[i] for i in np.linspace(0, len(ordered)-1, 96, dtype=int)]
                target = low + (high-low)*align[axis]
                preferred.append(target)
                if fixed:
                    ordered = sorted(set(ordered) | {target}, key=lambda v: (abs(v-target), v))
                translations.append(ordered)
            if len(translations) < 2:
                continue
            for dy in translations[1]:
                row = abs(dy-preferred[1]) if fixed else dy + bounds[1][1]
                if best and row > best[0][0]:
                    break
                for dx in translations[0]:
                    col = abs(dx-preferred[0]) if fixed else dx + bounds[1][0]
                    score = (row, col)
                    if best and score >= best[0]:
                        break
                    pos = (dx, dy)
                    moved = collision.translate(pos)
                    if not occupied.is_empty() and (occupied ^ moved).area() > 1e-8:
                        continue
                    best = score, footprint, moved, pos, axes
                    break
        if best is None:
            return None
        _, footprint, moved, pos, axes = best
        occupy(moved, axes, pos)
        placed.append((footprint, pos))
    shift = 0.
    if not fixed:
        low = np.min([np.array(p.full[0]) + d for p, d in placed], axis=0)
        high = np.max([np.array(p.full[1]) + d for p, d in placed], axis=0)
        span = np.asarray(bed[:2])
        shift = -span/2 - low + (span - high + low)*align
    return {member.id: replace(member, xy=tuple(np.asarray(member.xy)+d+shift))
            for p, d in placed for member in p.members}


def rectangle(bounds):
    lo, hi = np.asarray(bounds)
    return mf.CrossSection.square(hi-lo).translate(lo)


def arrange_shapes(variants, bed, align, options, *, fixed=()):
    gap, overlap = options["layoutGap"], options["layoutRaftOverlap"]

    def outline(p):
        if options["layoutShape"]:
            shadow = mf.CrossSection.batch_boolean(
                [projection(m) for m in p.members if m.print_enabled], mf.OpType.Add)
            raft = None
            if p.raft is not None:
                raft = rectangle(p.raft)
            if not shadow.is_empty() or not fixed:
                return p, shadow, raft
        half = np.asarray(p.size)/2
        bounds = (np.asarray(p.center)-half, np.asarray(p.center)+half) if overlap else p.full
        return p, rectangle(bounds), None

    rows = [[outline(p) for p in choices] for choices in variants]
    obstacles = [outline(p) for p in fixed]
    if any(shadow.is_empty() for _, shadow, _ in obstacles):
        return None
    if any(shadow.is_empty() for row in rows for _, shadow, _ in row):
        return None
    # Place large envelopes first so an insert can enter an existing hole or recess.
    rows.sort(key=lambda row: -np.prod(np.subtract(row[0][0].full[1], row[0][0].full[0])))
    positions = pack(rows, bed, align, gap, overlap, obstacles)
    if positions is None:
        alternative = sorted(rows, key=lambda row: -row[0][1].area())
        if any(r is not s for r, s in zip(rows, alternative)):
            positions = pack(alternative, bed, align, gap, overlap, obstacles)
    if positions is None and obstacles:
        # A centred first unit can split a free strip into two unusable pockets.
        for edge in ((0., 0.), (1., 1.), (0., 1.), (1., 0.)):
            if tuple(align) != edge:
                positions = pack(rows, bed, edge, gap, overlap, obstacles)
                if positions is not None:
                    break
    return positions
