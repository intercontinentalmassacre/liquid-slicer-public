"""Finish picked mesh edges using the desktop CAD runtime."""

from pathlib import Path
import json
import math
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic

import numpy as np
import trimesh

from solid_engine import check_cancelled, read_mesh, write_mesh


MAX_MODEL_FACES = 250_000
MAX_SHELL_FACES = 12_000
MAX_EDGE_PICKS = 64
TIME_LIMIT = 20
INVALID_EDGE = "Выберите геометрическое ребро между двумя гранями."
CLOSED_SHELL = "Для обработки ребра нужна замкнутая ориентированная оболочка. Попробуйте «Починить»."
NONCIRCULAR_RIM = ("В текущем масштабе обод не образует круглого цилиндрического отверстия или наружной кромки. "
                   "Установите одинаковый масштаб по осям в плоскости кромки.")


def edge_finish_plate(parts, base, face_index, edge_index, operation, size, points, drains, links=(), *, cancel=None,
                      picks=None):
    """Replace the edited part only after the CAD worker returns a valid mesh."""
    from build_plate import construction_mesh, mesh_history_base
    from cad_features import checked_features
    from edge_reference import capture_edge_set, resolve_edge_set
    from feature_editor import insert_feature, place_history

    check_cancelled(cancel)
    if picks is None:
        picked = [(face_index, edge_index)]
    else:
        if not isinstance(picks, list) or not 1 <= len(picks) <= MAX_EDGE_PICKS or any(
                not isinstance(pick, dict) for pick in picks):
            raise ValueError(INVALID_EDGE)
        picked = [(pick.get("face"), pick.get("edge")) for pick in picks]
    _check_picks(picked, len(base.faces))
    if operation not in ("chamfer", "fillet") or type(size) not in (int, float) or not math.isfinite(size) or size <= 0:
        raise ValueError("Укажите положительный размер фаски или радиус скругления в мм.")
    if len(base.faces) > MAX_MODEL_FACES:
        raise ValueError("В модели слишком много граней для обработки ребра. Упростите сетку.")
    if base.history is None:
        base = mesh_history_base(base)
        vertices, faces = base.history.source
    else:
        vertices, faces = construction_mesh(base)
    if sum(base.mirrored) % 2:
        picked = [(face, 2 - edge) for face, edge in picked]
    references = capture_edge_set(vertices, faces, picked)
    feature = dict(operation=operation, size=size, scale=list(base.scale))
    if len(references) == 1:
        feature["edge"] = references[0]
    else:
        feature["edges"] = references
    tip = base.history.tip + 1
    steps = checked_features(insert_feature(base.history.steps, tip, feature))
    mesh = finish_construction_edges(vertices, faces, resolve_edge_set(vertices, faces, references), steps[tip], cancel)
    return place_history(parts, base, steps, tip, mesh,
                         dict(points=points, drains=drains, supportLinks=links), cancel)


def finish_construction_edge(vertices, faces, face, edge, feature, cancel):
    return finish_construction_edges(vertices, faces, [(face, edge)], feature, cancel)


def _check_picks(picks, face_count):
    if not isinstance(picks, (list, tuple)) or not 1 <= len(picks) <= MAX_EDGE_PICKS:
        raise ValueError(INVALID_EDGE)
    for pick in picks:
        if not isinstance(pick, (list, tuple)) or len(pick) != 2:
            raise ValueError(INVALID_EDGE)
        face, edge = pick
        if type(face) is not int or not 0 <= face < face_count or type(edge) is not int or not 0 <= edge < 3:
            raise ValueError(INVALID_EDGE)


def finish_construction_edges(vertices, faces, picks, feature, cancel):
    from edge_reference import checked_edge_set

    if len(faces) > MAX_MODEL_FACES:
        raise ValueError("В модели слишком много граней для обработки ребра. Упростите сетку.")
    _check_picks(picks, len(faces))
    expected = [ref["kind"] for ref in checked_edge_set(feature)]
    if len(expected) != len(picks):
        raise ValueError(INVALID_EDGE)
    # Retain the millimetres used when the edge was picked on a scaled part.
    scale = np.asarray(feature["scale"]) / 100
    coords = vertices * scale
    center = (coords.min(axis=0) + coords.max(axis=0)) / 2
    edited, triangles = _run_worker(coords - center, faces, picks, feature["operation"], feature["size"], cancel,
                                    expected)
    check_cancelled(cancel)
    return (edited + center) / scale, triangles


def _run_worker(coords, faces, picks, operation, size, cancel, expected):
    with (TemporaryFile() as source, TemporaryFile() as output, TemporaryFile() as errors):
        write_mesh(source, coords, faces)
        source.seek(0)
        check_cancelled(cancel)
        script = Path(__file__).resolve()
        command = [sys.executable, script]
        if sys.platform == "win32":
            cad = Path(sys.executable).parent.parent / "cad" / "python.exe"
            if cad.is_file():
                # Embedded CPython ignores the script directory in its isolated path.
                command = [cad, "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); "
                           "from edge_finish import _main; _main()", script.parent]
        command.extend((json.dumps(picks, separators=(",", ":")), operation, str(size), json.dumps(expected)))
        timeout = monotonic() + TIME_LIMIT
        with subprocess.Popen(command, stdin=source, stdout=output, stderr=errors,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as worker:
            try:
                while worker.poll() is None:
                    check_cancelled(cancel)
                    remaining = timeout - monotonic()
                    if remaining <= 0:
                        raise ValueError("Обработка ребра заняла слишком много времени. Упростите сетку.")
                    try:
                        worker.wait(timeout=min(.1, remaining))
                    except subprocess.TimeoutExpired:
                        pass
                check_cancelled(cancel)
            finally:
                if worker.poll() is None:
                    worker.kill()
            if worker.returncode:
                errors.seek(0)
                message = errors.read(4096).decode("utf-8", errors="replace").strip()
                raise ValueError(message or "Не удалось обработать ребро. Попробуйте меньший размер.")
        return read_mesh(output)


def _adjacency(mesh):
    adjacency = [[] for _ in mesh.faces]
    for a, b in mesh.face_adjacency:
        adjacency[a].append(b)
        adjacency[b].append(a)
    return adjacency


def _shell_faces(adjacency, start, limit):
    shell, stack = {start}, [start]
    while stack:
        for index in adjacency[stack.pop()]:
            if index not in shell:
                shell.add(index)
                stack.append(index)
                if len(shell) > limit:
                    raise ValueError("В оболочке слишком много граней для обработки ребра. Упростите сетку.")
    return np.array(sorted(shell), dtype=np.intp)


def _cad_solid(mesh, tolerance):
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon,
                                   BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing)
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepLib import BRepLib
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt

    vertices = [gp_Pnt(*point) for point in mesh.vertices]
    sewing = BRepBuilderAPI_Sewing(tolerance)
    for a, b, c in mesh.faces:
        wire = BRepBuilderAPI_MakePolygon(vertices[a], vertices[b], vertices[c], True).Wire()
        sewing.Add(BRepBuilderAPI_MakeFace(wire).Face())
    sewing.Perform()
    shell = sewing.SewedShape()
    if shell.IsNull() or shell.ShapeType() != TopAbs_SHELL or sewing.NbFreeEdges() or sewing.NbMultipleEdges():
        raise ValueError(CLOSED_SHELL)
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell(shell)).Solid()
    if not BRepLib.OrientClosedSolid_s(solid) or not BRepCheck_Analyzer(solid).IsValid():
        raise ValueError(CLOSED_SHELL)
    unify = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
    unify.SetLinearTolerance(tolerance)
    unify.Build()
    return unify.Shape()


def _find_edge(solid, a, b, tolerance):
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp, TopExp_Explorer
    from OCP.TopoDS import TopoDS

    edges = TopExp_Explorer(solid, TopAbs_EDGE)
    match = None
    while edges.More():
        edge = TopoDS.Edge(edges.Current())
        edges.Next()
        if BRep_Tool.Degenerated_s(edge) or BRepAdaptor_Curve(edge).GetType() != GeomAbs_Line:
            continue
        p = np.array(BRep_Tool.Pnt_s(TopExp.FirstVertex_s(edge)).Coord())
        q = np.array(BRep_Tool.Pnt_s(TopExp.LastVertex_s(edge)).Coord())
        direction = q - p
        length = np.linalg.norm(direction)
        if length <= tolerance:
            continue
        unit = direction / length
        offsets = np.array([a - p, b - p])
        projections = offsets @ unit
        if not (np.all(projections >= -tolerance) and np.all(projections <= length + tolerance)):
            continue
        if np.any(np.linalg.norm(offsets - projections[:, None] * unit, axis=1) > tolerance):
            continue
        if match is not None and not match.IsSame(edge):
            raise ValueError(INVALID_EDGE)
        match = edge
    if match is None:
        raise ValueError(INVALID_EDGE)
    return match


def _round_rim(mesh, a, b, tolerance):
    """Identify a round rim along the cap of a straight cylindrical wall."""
    incident_a = np.any(np.linalg.norm(mesh.triangles - a, axis=2) <= tolerance, axis=1)
    incident_b = np.any(np.linalg.norm(mesh.triangles - b, axis=2) <= tolerance, axis=1)
    starts = np.flatnonzero(incident_a & incident_b)
    if len(starts) != 2:
        return None
    for start in starts:
        rim = _circular_rim(mesh, start, a, b, tolerance)
        if rim is not None:
            return rim
    return None


def _circular_rim(mesh, start, a, b, tolerance):
    normal = mesh.face_normals[start]
    coplanar = (mesh.face_normals @ normal >= 1 - 1e-10)
    coplanar &= np.all(np.abs((mesh.triangles - a) @ normal) <= tolerance, axis=1)
    if coplanar.sum() < 8:
        return None
    cap, stack = {int(start)}, [int(start)]
    adjacency = _adjacency(mesh)
    while stack:
        for face in adjacency[stack.pop()]:
            if coplanar[face] and face not in cap:
                cap.add(face)
                stack.append(face)

    occurrence = {}
    for face, vertices in enumerate(mesh.faces):
        for i in range(3):
            p, q = map(int, vertices[[i, (i + 1) % 3]])
            key = min(p, q), max(p, q)
            occurrence.setdefault(key, []).append((p, q, int(vertices[(i + 2) % 3]), face))
    boundary = {}
    for edges in occurrence.values():
        if len(edges) != 2:
            return None
        inside, outside = sorted(edges, key=lambda edge: edge[3] not in cap)
        if inside[3] in cap and outside[3] not in cap:
            if inside[0] in boundary:
                return None
            boundary[inside[0]] = (inside[1], outside[2])
    vertices = mesh.vertices
    picked = [i for i, (j, _) in boundary.items()
              if max(np.linalg.norm(vertices[i] - a), np.linalg.norm(vertices[j] - b)) <= tolerance
              or max(np.linalg.norm(vertices[i] - b), np.linalg.norm(vertices[j] - a)) <= tolerance]
    if len(picked) != 1:
        return None
    ring, start = [], picked[0]
    vertex = start
    while vertex in boundary:
        ring.append(vertex)
        vertex = boundary[vertex][0]
        if vertex == start:
            break
        if len(ring) > len(boundary):
            return None
    if vertex != start or not 12 <= len(ring) <= 1024:
        return None
    points = vertices[ring]
    center = points.mean(axis=0)
    radial = points - center
    # Cap orientation distinguishes an outer rim from a hole.
    following = np.roll(radial, -1, axis=0)
    radius = np.linalg.norm(radial, axis=1)
    path = np.linalg.norm(radial - following, axis=1)
    side = float(path.mean())
    cross = np.cross(radial, following) @ normal
    exterior = bool(cross.sum() > 0)
    winding = 1 if exterior else -1
    if (radius.min() <= tolerance or side <= tolerance
            or np.ptp(radius) > 4 * tolerance or np.ptp(path) > 4 * tolerance
            or np.any(winding * cross <= 0)
            or not math.isclose(np.arctan2(cross, np.einsum("ij,ij->i", radial, following)).sum(), winding * 2 * math.pi)):
        return None
    height = math.inf
    for p in ring:
        q, opposite = boundary[p]
        direction = vertices[opposite] - vertices[p]
        depth = -float(direction @ normal)
        projected = vertices[opposite] + depth * normal
        if depth <= tolerance or min(np.linalg.norm(projected - vertices[p]),
                                     np.linalg.norm(projected - vertices[q])) > 4 * tolerance:
            return None
        height = min(height, depth)
    apothem = math.sqrt(max(0., float(radius.mean()) ** 2 - (side / 2) ** 2))
    if apothem <= tolerance:
        return None
    area = abs(float(cross.sum() / 2))
    ring_indices = set(ring)
    other_edges = [(i, j) for i, (j, _) in boundary.items() if i not in ring_indices]
    if exterior:
        clearance = (float(np.linalg.norm(vertices[np.asarray(other_edges)] - center, axis=2).max())
                     if other_edges else 0.)
    elif other_edges:
        p, q = vertices[np.asarray(other_edges)].transpose(1, 0, 2) - center
        d = q - p
        fraction = np.clip(-np.einsum("ij,ij->i", p, d) / np.einsum("ij,ij->i", d, d), 0, 1)
        clearance = float(np.linalg.norm(p + fraction[:, None] * d, axis=1).min())
    else:
        clearance = math.inf
    return center, radial, normal, apothem, area, height, clearance, exterior


def _rim_cutter(center, radial, normal, apothem, area, height, clearance, exterior, size, operation, tolerance):
    factor = 1 - size / apothem if exterior else 1 + size / apothem
    rim_limit = factor * (apothem if exterior else np.linalg.norm(radial[0]))
    fits_cap = rim_limit > clearance + tolerance if exterior else rim_limit < clearance - tolerance
    if size >= height - tolerance or not fits_cap:
        edge = "круглой кромке" if exterior else "ободе отверстия"
        raise ValueError(f"Размер не помещается на {edge}. Попробуйте меньший размер.")
    if operation == "chamfer":
        depths, offsets = [0., size], [size, 0.]
    else:
        theta = np.linspace(0, np.pi / 2, 33)
        depths, offsets = size * (1 - np.cos(theta)), size * (1 - np.sin(theta))
    factors = 1 + (-1 if exterior else 1) * np.asarray(offsets) / apothem
    expected = area * abs(np.sum(np.diff(depths) * (
        (factors[:-1] ** 2 + factors[:-1] * factors[1:] + factors[1:] ** 2) / 3 - 1)))
    # Extend the cutter above the cap so their horizontal faces do not coincide.
    depths = np.r_[-max(20 * tolerance, min(size, .1)), depths]
    factors = np.r_[factors[0], factors]
    if exterior:
        # The closed annular tool removes the part outside the retained profile.
        outer = 1 + max(20 * tolerance, min(size, .1)) / apothem
        depths = np.r_[depths, depths[-1], depths[0]]
        factors = np.r_[factors, outer, outer]
    rings = center + factors[:, None, None] * radial - depths[:, None, None] * normal
    sections, count = rings.shape[:2]
    result_faces = []
    for layer in range(sections if exterior else sections - 1):
        for i in range(count):
            a, b = layer * count + i, layer * count + (i + 1) % count
            following = ((layer + 1) % sections) * count
            c, d = following + i, following + (i + 1) % count
            result_faces.extend([(a, b, d), (a, d, c)])
    if not exterior:
        end = (sections - 1) * count
        for i in range(1, count - 1):
            result_faces.extend([(0, i + 1, i), (end, end + i, end + i + 1)])
    cutter = trimesh.Trimesh(rings.reshape(-1, 3), result_faces, process=False)
    if cutter.volume < 0:
        cutter.invert()
    return cutter, expected


def _cut_rims(mesh, rims, size, operation, tolerance):
    import manifold3d as mf

    tools = [_rim_cutter(*rim, size, operation, tolerance) for rim in rims]
    expected = sum(volume for _, volume in tools)
    original = _manifold(mesh)
    result = mf.Manifold.batch_boolean([original, *(_manifold(cutter) for cutter, _ in tools)], mf.OpType.Subtract)
    if (result.status() != mf.Error.NoError or result.is_empty()
            or abs(original.volume() - result.volume() - expected) > max(expected * 1e-5, tolerance ** 3)):
        raise ValueError("Не удалось обработать весь круговой обод. Попробуйте меньший размер.")
    result_mesh = result.to_mesh64()
    return trimesh.Trimesh(result_mesh.vert_properties[:, :3], result_mesh.tri_verts, process=False)


def _manifold(mesh, reverse=False):
    import manifold3d as mf

    faces = mesh.faces[:, ::-1] if reverse else mesh.faces
    return mf.Manifold(mf.Mesh64(np.require(mesh.vertices, dtype=np.float64, requirements=["C", "W"]),
                                 np.require(faces, dtype=np.uint64, requirements=["C", "W"])))


def _finish_mesh(vertices, faces, face, edge, operation, size):
    return _finish_mesh_edges(vertices, faces, [(face, edge)], operation, size)


def _finish_mesh_edges(vertices, faces, picks, operation, size, expected=None):
    _check_picks(picks, len(faces))
    if expected is None:
        expected = [None] * len(picks)
    if len(expected) != len(picks) or any(kind not in (None, "line", "circle") for kind in expected):
        raise ValueError(INVALID_EDGE)
    mesh = trimesh.Trimesh(vertices, faces, process=False)
    adjacency = _adjacency(mesh)
    groups, by_face = [], {}
    keep = np.ones(len(faces), dtype=bool)
    for (face, edge), kind in zip(picks, expected):
        group = by_face.get(face)
        if group is None:
            selected = _shell_faces(adjacency, face, MAX_SHELL_FACES)
            keep[selected] = False
            group = (selected, [])
            groups.append(group)
            by_face.update((index, group) for index in selected)
        a, b = vertices[faces[face, [edge, (edge + 1) % 3]]]
        group[1].append((a, b, kind))

    prepared = [_prepare_shell(vertices, faces[selected], edges, size) for selected, edges in groups]
    changes = [_finish_shell(shell, rims, straight, tolerance, operation, size)
               for shell, rims, straight, tolerance in prepared]
    unchanged = []
    if keep.any():
        # Preserve untouched indexed shells at their exact input positions.
        remainder = trimesh.Trimesh(vertices, faces[keep], process=False)
        remainder.remove_unreferenced_vertices()
        unchanged.append(remainder)
    finished = [after for _, after, _ in changes]
    for index, (before, after, tolerance) in enumerate(changes):
        bounds = np.array([np.minimum(before.bounds[0], after.bounds[0]),
                           np.maximum(before.bounds[1], after.bounds[1])])
        neighbors = [other for other in [*unchanged, *finished[:index], *finished[index+1:]]
                     if np.all(other.bounds[1] >= bounds[0] - tolerance)
                     and np.all(other.bounds[0] <= bounds[1] + tolerance)]
        if neighbors:
            _check_other_shells(before, after, _combine_meshes(neighbors), tolerance)
    result = _combine_meshes([*unchanged, *finished])
    return result.vertices, result.faces


def _combine_meshes(meshes):
    if len(meshes) == 1:
        return meshes[0]
    # Trimesh concatenate keeps the vertex sets disjoint; no positional welding.
    return trimesh.util.concatenate(meshes)


def _prepare_shell(vertices, faces, edges, size):
    shell = trimesh.Trimesh(vertices, faces, process=False)
    shell.remove_unreferenced_vertices()
    if not shell.is_volume:
        raise ValueError(CLOSED_SHELL)
    tolerance = max(1e-7, float(shell.extents.max()) * 1e-9)
    if size <= tolerance:
        raise ValueError(INVALID_EDGE)
    rims, straight = [], []
    for a, b, kind in edges:
        if np.linalg.norm(b - a) <= tolerance:
            raise ValueError(INVALID_EDGE)
        rim = None if kind == "line" else _round_rim(shell, a, b, tolerance)
        if rim is None:
            if kind == "circle":
                raise ValueError(NONCIRCULAR_RIM)
            straight.append((a, b))
        elif not any(np.linalg.norm(rim[0] - other[0]) <= 4 * tolerance and rim[2] @ other[2] >= 1 - 1e-8
                     and abs(rim[3] - other[3]) <= 4 * tolerance for other in rims):
            rims.append(rim)
    return shell, rims, straight, tolerance


def _finish_shell(shell, rims, straight, tolerance, operation, size):
    changed = _finish_cad_edges(shell, straight, tolerance, operation, size) if straight else shell
    if rims:
        changed = _cut_rims(changed, rims, size, operation, tolerance)
    if not changed.is_volume:
        raise ValueError("Не удалось построить замкнутую сетку обработанного ребра.")
    return shell, changed, tolerance


def _finish_cad_edges(shell, edges, tolerance, operation, size):
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from cad_import import tessellate

    solid = _cad_solid(shell, tolerance)
    picked = []
    for a, b in edges:
        edge = _find_edge(solid, a, b, 4 * tolerance)
        if not any(edge.IsSame(other) for other in picked):
            picked.append(edge)
    builder = (BRepFilletAPI_MakeChamfer if operation == "chamfer" else BRepFilletAPI_MakeFillet)(solid)
    for edge in picked:
        builder.Add(size, edge)
    # Reject propagation across an unselected tangent edge.
    contours = [builder.Edge(i, j) for i in range(1, builder.NbContours() + 1)
                for j in range(1, builder.NbEdges(i) + 1)]
    if len(contours) != len(picked) or any(not any(edge.IsSame(other) for other in contours) for edge in picked):
        raise ValueError("Не удалось выделить указанные рёбра между гранями.")
    builder.Build()
    if not builder.IsDone():
        raise ValueError("Не удалось обработать ребро. Попробуйте меньший размер.")
    result = builder.Shape()
    solids = TopExp_Explorer(result, TopAbs_SOLID)
    if result.IsNull() or not solids.More() or not BRepCheck_Analyzer(result).IsValid():
        raise ValueError("Обработка ребра не дала замкнутый объём. Попробуйте меньший размер.")
    result = solids.Current()
    solids.Next()
    if solids.More():
        raise ValueError("Обработка ребра разделила оболочку. Попробуйте меньший размер.")
    changed = tessellate(result, min(.025, size / 50), .12)
    changed.merge_vertices(digits_vertex=max(0, math.ceil(-math.log10(tolerance)) + 1))
    changed.update_faces(changed.nondegenerate_faces(height=tolerance / 10))
    changed.remove_unreferenced_vertices()
    return changed


def _check_other_shells(before, after, remainder, tolerance):
    low, high = np.minimum(before.bounds[0], after.bounds[0]), np.maximum(before.bounds[1], after.bounds[1])
    triangles = remainder.triangles
    near = np.all(triangles.max(axis=1) >= low - tolerance, axis=1)
    near &= np.all(triangles.min(axis=1) <= high + tolerance, axis=1)
    if not near.any():
        return

    import manifold3d as mf

    def body(mesh, reverse=False):
        volume = _manifold(mesh, reverse)
        if volume.status() != mf.Error.NoError or volume.volume() <= 0:
            raise ValueError("Нельзя проверить пересечение с соседней оболочкой.")
        return volume

    original, edited = body(before), body(after)
    difference = (original - edited) + (edited - original)
    if difference.status() != mf.Error.NoError:
        raise ValueError("Нельзя проверить пересечение с соседней оболочкой.")
    adjacency = _adjacency(remainder)
    for face in np.flatnonzero(near):
        if not near[face]:
            continue
        component = _shell_faces(adjacency, int(face), MAX_SHELL_FACES)
        near[component] = False
        shell = trimesh.Trimesh(remainder.vertices, remainder.faces[component], process=False)
        shell.remove_unreferenced_vertices()
        # A cavity is stored with inward winding. Check whether the edit overlaps
        # its interior, while preserving the original winding in the output.
        overlap = difference ^ body(shell, reverse=shell.volume < 0)
        if overlap.status() != mf.Error.NoError or overlap.volume() > tolerance ** 3:
            raise ValueError("Обработка ребра пересекает соседнюю оболочку. Уменьшите размер.")


def _main():
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        # Use the same binary protocol as the solid engine, including on Windows.
        with (open(0, "rb", closefd=False) as source, open(1, "wb", closefd=False) as output):
            vertices, faces = read_mesh(source)
            picks, operation, size, expected = sys.argv[1:]
            result = _finish_mesh_edges(vertices, faces, json.loads(picks), operation, float(size),
                                        json.loads(expected))
            write_mesh(output, *result)
    except ImportError:
        sys.exit("Для фасок и скруглений требуется установленный CAD-модуль Liquid Slicer.")
    except ValueError as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("Не удалось обработать ребро. Попробуйте меньший размер.")


if __name__ == "__main__":
    _main()
