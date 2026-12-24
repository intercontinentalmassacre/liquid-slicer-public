"""Build permanent resin cavities using the same shell and cutters as slicing."""
import json
import math

import manifold3d as mf
import numpy as np
import trimesh

import resin_editor as resin
from build_plate import cavity_args


def solid(vertices, faces, source_id=None):
    attributes = {} if source_id is None else dict(
        run_index=np.array([0, 3*len(faces)], dtype=np.uint64),
        run_original_id=np.array([source_id], dtype=np.uint32),
        face_id=np.arange(len(faces), dtype=np.uint64),
    )
    faces = np.asarray(faces, dtype=np.uint64)
    vertices = np.require(vertices, dtype=np.float64, requirements=["C", "W"])
    geometry = trimesh.Trimesh(vertices, faces, process=False)
    if geometry.volume < 0:
        faces = faces[:, ::-1]
    return mf.Manifold(mf.Mesh64(vertices, np.ascontiguousarray(faces), **attributes))


def cellular_infill(bounds, pitch, wall, hexagonal, web=None, gate_start=0.,
                    gate_diameter=1.5, gate_spacing=4.):
    x0, y0, z0, x1, y1, z1 = bounds
    radius = pitch / math.sqrt(3.)
    web = min(.65, wall*.55, pitch*.2) if web is None else float(web)
    if not .05 <= web < pitch:
        raise ValueError("Толщина перегородки должна быть меньше шага заполнения.")
    width = (pitch-web) / (math.sqrt(3) if hexagonal else 1.)
    if not .2 <= gate_diameter <= min(width, 20.):
        raise ValueError("Диаметр прохода должен помещаться в перегородку. Уменьшите диаметр или увеличьте шаг ячеек.")
    if not gate_diameter < gate_spacing <= 1000:
        raise ValueError("Шаг проходов по Z должен превышать диаметр.")
    if not 0 <= gate_start <= 1000 or gate_start + gate_diameter > z1-z0:
        raise ValueError("Первый проход должен помещаться по высоте полости.")
    if hexagonal:
        sides = np.column_stack((np.cos(np.arange(6)*np.pi/3), np.sin(np.arange(6)*np.pi/3)))
        outer = mf.CrossSection([sides*(radius+web/math.sqrt(3))])
        inner = mf.CrossSection([sides*(radius-web/math.sqrt(3))])
        angles, step = (30, 90, 150), 1.5*radius
    else:
        outer = mf.CrossSection.square((pitch+web,)*2, True)
        inner = mf.CrossSection.square((pitch-web,)*2, True)
        angles, step = (0, 90), pitch
    ring = outer-inner
    columns, rows = math.ceil((x1-x0)/step)+3, math.ceil((y1-y0)/pitch)+3
    levels = math.floor((z1-z0-gate_start-gate_diameter)/gate_spacing)+1
    if columns*rows > 2200 or columns*rows*levels*len(angles) > 25000:
        raise ValueError("Слишком много ячеек или проходов. Увеличьте шаг заполнения или проходов.")
    centers = [(x0+i*step, y0+(j+.5*(i%2)*hexagonal)*pitch)
               for i in range(-1, columns-1) for j in range(-1, rows-1)]
    rings = mf.CrossSection.batch_boolean([ring.translate(p) for p in centers], mf.OpType.Add)
    walls = rings.extrude(z1-z0+2*web).translate((0, 0, z0-web))

    r = gate_diameter/2
    blank = mf.Manifold.cylinder(web+min(web, (pitch-web)*.2), r, circular_segments=20, center=True)
    openings = []
    for angle in angles:
        direction = math.radians(angle)
        dx, dy = pitch/2*math.cos(direction), pitch/2*math.sin(direction)
        cutter = blank.rotate((0, 90, angle))
        for x, y in centers:
            for level in range(levels):
                z = z0+gate_start+r+level*gate_spacing
                if x0-r <= x+dx <= x1+r and y0-r <= y+dy <= y1+r:
                    openings.append(cutter.translate((x+dx, y+dy, z)))
    return mf.Manifold.batch_boolean([walls, *openings], mf.OpType.Subtract)


def bake_cavity(vertices, faces, spec, drains, read_mesh, *, save_plug=None):
    clearance = float(spec.get("plugClearance", 0)) if save_plug is not None else 0.
    if not math.isfinite(clearance) or clearance < 0:
        raise ValueError("Укажите неотрицательный посадочный зазор.")

    def remove_opening(body, cutter, label, fitted=None):
        if save_plug is None:
            return body - cutter
        piece, remaining = body.split(cutter)
        if piece.status() != mf.Error.NoError:
            raise ValueError("Не удалось получить вырезанную часть для пробки.")
        # Coincident cuts can leave a zero-thickness numerical remnant.
        if not piece.is_empty() and piece.volume() > piece.surface_area() * piece.get_tolerance():
            if fitted is not None:
                piece = piece ^ fitted
                if (piece.status() != mf.Error.NoError or piece.is_empty()
                        or piece.volume() <= piece.surface_area() * piece.get_tolerance()):
                    raise ValueError(f"Слишком большой посадочный зазор: {label}.")
            mesh = piece.to_mesh64()
            save_plug(label, mesh.vert_properties[:, :3].copy(), mesh.tri_verts.astype("<u4"))
        return remaining

    mode = spec["mode"]
    wall, quality, pitch = (float(spec[k]) for k in ("wall", "quality", "pitch"))
    diameter, depth = (float(spec[k]) for k in ("diameter", "depth"))
    if mode not in ("closed", "open", "lattice", "grid", "honeycomb", "outer") or not (
            .1 <= wall <= 20 and 0 <= quality <= 1 and 1 <= pitch <= 30
            and .2 <= diameter <= 20 and .1 <= depth <= 50):
        raise ValueError("Проверьте параметры полости и диаметр дренажа.")
    source_id = mf.Manifold.reserve_ids(1)
    outer = solid(vertices, faces, source_id)
    if outer.status() != mf.Error.NoError or outer.is_empty():
        raise ValueError("Для полости нужна замкнутая модель. Воспользуйтесь ремонтом сетки.")
    with resin.job_directory() as tmp:
        source, marks = tmp/"model.stl", tmp/"drains.json"
        resin.write_stl(source, vertices, faces)
        marks.write_text(json.dumps(drains))
        args = ["prepare-drains", tmp, "--model", source, "--drains", marks, "--hollow", wall,
                "--hollow-quality", quality, "--drain-diameter", diameter, "--drain-depth", depth]
        args += cavity_args(float(spec.get("close", 0)), spec.get("blocks", []))
        if spec.get("auto") and mode not in ("open", "outer"):
            args += ["--auto-drain"]
        if mode == "lattice":
            args += ["--cavity-supports", "--cavity-spacing", pitch]
        sizes = json.loads(resin.run_job(args, lambda _: None))
        shell = read_mesh(tmp/"shell.stl")
        cavity = solid(*shell) if len(shell[1]) else mf.Manifold()
        if cavity.status() != mf.Error.NoError:
            raise ValueError("Не удалось построить полость. Проверьте сетку.")
        if cavity.is_empty() and (mode in ("open", "outer") or not (spec.get("close") or spec.get("blocks"))):
            raise ValueError("Полость пуста. Уменьшите толщину стенки или порог закрытия, проверьте сплошные блоки.")
        if spec.get("main") and mode != "outer" and not cavity.is_empty():
            cavity = max(cavity.decompose(), key=lambda chamber: chamber.volume())
        body = cavity if mode == "outer" else outer-cavity
        if mode == "open":
            floor = outer.bounding_box()[2]
            x0, y0, z0, x1, y1, z1 = cavity.bounding_box()
            level = min(z0+wall*.7, (z0+z1)/2)
            outline = cavity.slice(level)
            if outline.is_empty():
                raise ValueError("Не удалось определить площадку открытого дна.")
            start = floor-max(wall, .1)
            opening = outline.extrude(level+.05-start).translate((0, 0, start))
            fitted = None
            if clearance:
                inset = outline.offset(-clearance)
                if inset.is_empty():
                    raise ValueError("Посадочный зазор слишком велик для крышки дна.")
                fitted = inset.extrude(level+.05-start).translate((0, 0, start))
            body = remove_opening(body, opening, "крышка дна", fitted)
        if mode == "lattice" and not cavity.is_empty():
            lattice = solid(*read_mesh(tmp/"lattice.stl"))
            if lattice.status() != mf.Error.NoError or lattice.is_empty():
                raise ValueError("Решётка не помещается внутри полости.")
            body = body + lattice
        if mode in ("grid", "honeycomb") and not cavity.is_empty():
            fill = cellular_infill(cavity.bounding_box(), pitch, wall, mode == "honeycomb",
                                   spec.get("cellWeb"), float(spec.get("cellGateStart", 0)),
                                   float(spec.get("cellGateDiameter", 1.5)), float(spec.get("cellGateSpacing", 4)))
            overlap = min(wall*.16, .2)
            center = np.asarray(cavity.bounding_box()).reshape(2, 3).mean(axis=0)
            size = np.ptp(np.asarray(cavity.bounding_box()).reshape(2, 3), axis=0)
            interior = cavity.translate(-center).scale(1+2*overlap/np.maximum(size, 1e-9)).translate(center)
            body = body + (fill ^ interior ^ outer)
        if sizes:
            extra_v, extra_f = read_mesh(tmp/"cutters.stl")
            offset, cutters = 0, []
            for index, count in enumerate(sizes):
                cutter = solid(extra_v, extra_f[offset:offset+count])
                if not spec.get("main") or index < len(drains) or not (cutter ^ cavity).is_empty():
                    if save_plug is not None and mode != "outer":
                        mark = drains[index] if index < len(drains) else None
                        fitted = resin.fitted_drain_cutter(cutter, clearance, diameter, mark) if clearance else None
                        body = remove_opening(body, cutter, f"пробка {index+1}", fitted)
                    else:
                        cutters.append(cutter)
                offset += count
            if cutters:
                body = mf.Manifold.batch_boolean([body, *cutters], mf.OpType.Subtract)
    if body.status() != mf.Error.NoError or body.is_empty() or body.num_tri() > 650_000:
        raise ValueError("Не удалось запечь полость. Проверьте модель или уменьшите качество полости.")
    mesh = body.to_mesh64()
    owners = np.full(len(mesh.tri_verts), -1)
    for i, owner in enumerate(mesh.run_original_id):
        if owner == source_id:
            start, stop = np.asarray(mesh.run_index[i:i+2])//3
            owners[start:stop] = mesh.face_id[start:stop]
    return mesh.vert_properties[:, :3].copy(), mesh.tri_verts.astype("<u4"), owners
