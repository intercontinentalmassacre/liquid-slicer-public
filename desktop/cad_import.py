"""Tessellate IGES and Rhino geometry, preserving units and assembly placement."""
import math
from pathlib import Path
import sys

import numpy as np
import trimesh

from model_3mf import FACE_LIMIT, REFERENCE_LIMIT


def tessellate(shape, linear, angular):
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    BRepMesh_IncrementalMesh(shape, linear, False, angular, False)
    faces = TopExp_Explorer(shape, TopAbs_FACE)
    pieces, triangle_count = [], 0
    while faces.More():
        face = TopoDS.Face(faces.Current())
        location = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, location)
        if tri is None or not tri.NbTriangles():
            raise ValueError("Не удалось построить сетку поверхности CAD.")
        triangle_count += tri.NbTriangles()
        if triangle_count > FACE_LIMIT:
            raise ValueError("В модели больше пяти миллионов треугольников. Выберите меньшую детализацию CAD.")
        coords = [tri.Node(i).Transformed(location.Transformation()).Coord() for i in range(1, tri.NbNodes()+1)]
        idx = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles()+1)]) - 1
        if face.Orientation() == TopAbs_REVERSED:
            idx = idx[:, ::-1]
        pieces.append(trimesh.Trimesh(coords, idx, process=False))
        faces.Next()
    if not pieces:
        raise ValueError("В файле CAD нет поверхностей для печати.")
    return trimesh.util.concatenate(pieces)


def iges(path, linear, angular):
    from OCP.IGESControl import IGESControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    reader = IGESControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError("Не удалось прочитать поверхности IGES.")
    return tessellate(reader.OneShape(), linear, angular)


def knots(values):
    from OCP.collections import Array1_double, Array1_int
    # OpenNURBS omits one entry at each end of the full knot vector.
    full = [values.SuperfluousKnot(True), *values, values.SuperfluousKnot(False)]
    unique, counts = np.unique(full, return_counts=True)
    out, mult = Array1_double(1, len(unique)), Array1_int(1, len(unique))
    for i, (val, count) in enumerate(zip(unique, counts), 1):
        out.SetValue(i, val)
        mult.SetValue(i, int(count))
    return out, mult


def pole(point):
    from OCP.gp import gp_Pnt
    return gp_Pnt(point.X / point.W, point.Y / point.W, point.Z / point.W)


def surface_shape(brep, face):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.Geom import Geom_BSplineCurve, Geom_BSplineSurface
    from OCP.ShapeFix import ShapeFix_Face, ShapeFix_Edge
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.collections import Array1_double, Array1_gp_Pnt, Array2_double, Array2_gp_Pnt

    s = face.ToNurbsSurface()
    nu, nv = s.Points.CountU, s.Points.CountV
    points, weights = Array2_gp_Pnt(1, nu, 1, nv), Array2_double(1, nu, 1, nv)
    for u in range(nu):
        for v in range(nv):
            cp = s.Points.GetControlPoint(u, v)
            points.SetValue(u+1, v+1, pole(cp))
            weights.SetValue(u+1, v+1, cp.W)
    uk, um = knots(s.KnotsU)
    vk, vm = knots(s.KnotsV)
    geom = Geom_BSplineSurface(points, weights, uk, vk, um, vm, s.Degree(0), s.Degree(1))
    if face.DuplicateFace(False).IsSurface:
        built = BRepBuilderAPI_MakeFace(geom, 1e-7)
    else:
        wires = []
        for loop in face.Loops:
            wire = BRepBuilderAPI_MakeWire()
            for trim in loop.Trims:
                if trim.EdgeIndex < 0:
                    continue
                curve = brep.Edges[trim.EdgeIndex].ToNurbsCurve()
                poles = Array1_gp_Pnt(1, len(curve.Points))
                ws = Array1_double(1, len(curve.Points))
                for i, pt in enumerate(curve.Points, 1):
                    poles.SetValue(i, pole(pt))
                    ws.SetValue(i, pt.W)
                k, m = knots(curve.Knots)
                edge = BRepBuilderAPI_MakeEdge(Geom_BSplineCurve(poles, ws, k, m, curve.Degree)).Edge()
                ShapeFix_Edge().FixAddPCurve(edge, geom, TopLoc_Location(), False)
                if trim.IsReversed:
                    edge = TopoDS.Edge(edge.Reversed())
                wire.Add(edge)
                if not wire.IsDone():
                    raise ValueError("Не удалось соединить границы поверхности 3DM.")
            wires.append((loop.LoopType.name, wire.Wire()))
        outer = next((wire for kind, wire in wires if kind == 'Outer'), None)
        if outer is None:
            raise ValueError("Отсутствует внешняя граница поверхности 3DM.")
        built = BRepBuilderAPI_MakeFace(geom, outer, True)
        for kind, wire in wires:
            if kind == 'Inner':
                built.Add(wire)
    fixer = ShapeFix_Face(built.Face())
    fixer.Perform()
    shape = fixer.Face()
    return shape.Reversed() if face.OrientationIsReversed else shape


def rhino_mesh(geometry):
    geometry.Faces.ConvertQuadsToTriangles()
    vertices = [(p.X, p.Y, p.Z) for p in geometry.Vertices]
    faces = [face[:3] for face in geometry.Faces]
    return trimesh.Trimesh(vertices, faces, process=False)


def rhino_geometry(g, linear, angular, tolerance):
    import rhino3dm as r
    if isinstance(g, r.Mesh):
        return rhino_mesh(g.Duplicate())
    if isinstance(g, r.SubD):
        subd = g.Duplicate()
        levels = 1 + sum(angular <= threshold for threshold in (.5, .25, .1))
        if 2 * subd.FaceCount * 4**levels > FACE_LIMIT:
            raise ValueError("Слишком много граней SubD. Выберите меньшую детализацию CAD.")
        if not subd.Subdivide(levels):
            raise ValueError("Не удалось подразделить поверхность Rhino SubD.")
        return rhino_mesh(r.Mesh.CreateFromSubDControlNet(subd, False))
    if isinstance(g, r.Extrusion):
        cached = g.GetMesh(r.MeshType.Render)
        if cached and len(cached.Faces):
            return rhino_mesh(cached.Duplicate())
        brep = g.ToBrep(True)
    elif isinstance(g, r.Brep):
        brep = g
    elif isinstance(g, r.Surface):
        brep = r.Brep.CreateFromSurface(g)
    else:
        return None  # Annotations, construction curves and points have no printable surface.
    cached = [face.GetMesh(r.MeshType.Render) for face in brep.Faces]
    if cached and all(mesh and len(mesh.Faces) for mesh in cached):
        return trimesh.util.concatenate([rhino_mesh(mesh.Duplicate()) for mesh in cached])

    # Share edges before tessellating so curved seams get matching vertices.
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    sewing = BRepBuilderAPI_Sewing(max(1e-7, min(linear, tolerance)))
    for face in brep.Faces:
        sewing.Add(surface_shape(brep, face))
    sewing.Perform()
    mesh = tessellate(sewing.SewedShape(), linear, angular)
    mesh.merge_vertices()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    return mesh


def rhino(path, linear, angular):
    try:
        import rhino3dm as r
    except ImportError as exc:
        if sys.platform == "win32":
            raise ValueError("Не удалось загрузить библиотеку 3DM. Проверьте комплект программы "
                             "и наличие Microsoft Visual C++ Redistributable (x64).") from exc
        raise
    doc = r.File3dm.Read(str(path))
    if doc is None:
        raise ValueError("Не удалось открыть файл 3DM.")
    units = doc.Settings.ModelUnitSystem
    if units in (r.UnitSystem.Unset, r.UnitSystem.CustomUnits):
        raise ValueError("Укажите стандартные единицы длины в документе Rhino.")
    scale = 1. if units.name == 'None' else r.UnitSystem.UnitScale(units, r.UnitSystem.Millimeters)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("Не удалось определить единицы длины 3DM.")
    pieces, definitions = [], {}
    triangle_count = references = 0

    def add(obj, transform, visiting):
        nonlocal triangle_count, references
        references += 1
        if references > REFERENCE_LIMIT:
            raise ValueError("Слишком много объектов и ссылок на блоки в 3DM.")
        g = obj.Geometry
        if isinstance(g, r.InstanceReference):
            key = g.ParentIdefId
            definition = doc.InstanceDefinitions.FindId(key)
            if not definition or key in visiting or len(visiting) >= 64:
                raise ValueError("Недоступно или зациклено определение блока 3DM.")
            matrix = np.array(g.Xform.ToFloatArray(True)).reshape(4, 4)
            for item_id in definition.GetObjectIds():
                item = doc.Objects.FindId(item_id)
                if item is None:
                    raise ValueError("Отсутствует объект блока 3DM.")
                add(item, transform @ matrix, visiting | {key})
            return
        object_id = obj.Attributes.Id
        if visiting and object_id in definitions:
            mesh = definitions[object_id]
        else:
            mesh = rhino_geometry(g, linear/scale, angular, doc.Settings.ModelAbsoluteTolerance)
            if visiting:
                definitions[object_id] = mesh
        if mesh is not None:
            triangle_count += len(mesh.faces)
            if triangle_count > FACE_LIMIT:
                raise ValueError("В сборке 3DM больше пяти миллионов треугольников.")
            if visiting:
                mesh = mesh.copy()
                mesh.apply_transform(transform)
            pieces.append(mesh)

    for obj in doc.Objects:
        if not obj.Attributes.IsInstanceDefinitionObject and obj.Attributes.ActiveSpace == r.ActiveSpace.ModelSpace:
            add(obj, np.eye(4), set())
    if not pieces:
        raise ValueError("В 3DM нет поверхностей модели для печати.")
    mesh = trimesh.util.concatenate(pieces)
    mesh.apply_scale(scale)
    return mesh


def read(path, detail):
    linear = detail.get("tol_linear", .01)
    angular = detail.get("tol_angular", .5)
    try:
        return (rhino if Path(path).suffix.lower() == '.3dm' else iges)(path, linear, angular)
    except RuntimeError as exc:
        raise ValueError("Не удалось построить сетку CAD: " + str(exc)) from exc
