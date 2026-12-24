"""Fuse or engrave font outlines into a selected model surface."""
import sys

import cairo
import manifold3d as mf
import numpy as np

from build_plate import ranges
from mesh_boolean import solid, replace_solid, origin


NO_FIT = "Надпись не помещается на выбранной площадке. Уменьшите текст или глубину либо выберите другую грань."
TEXT_STYLES = {
    "regular": (cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL),
    "bold": (cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD),
    "italic": (cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL),
    "bold_italic": (cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD),
}


def text_outline(text, height, style="bold", align="center"):
    if not isinstance(style, str) or style not in TEXT_STYLES:
        raise ValueError("Выберите стиль текста.")
    if align not in ("left", "center", "right"):
        raise ValueError("Выберите выравнивание текста.")
    slant, weight = TEXT_STYLES[style]
    context = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
    family = "Sans"
    if sys.platform == "win32":
        # Tahoma has upright faces only. Arial supplies both italic weights.
        family = "Arial" if slant == cairo.FONT_SLANT_ITALIC else "Tahoma"
    context.select_font_face(family, slant, weight)
    context.set_font_size(100)
    context.set_tolerance(.04)
    font = context.get_scaled_font()
    if any(g.index == 0 for g in font.text_to_glyphs(0, 0, text, False)):
        raise ValueError("В шрифте нет одного из символов. Измените текст.")
    context.text_path(text)
    left, top, right, bottom = context.path_extents()
    if bottom <= top or right <= left:
        raise ValueError("Введите текст с видимыми символами.")
    scale = height / (bottom-top)
    center = np.array([(left+right)/2, (top+bottom)/2])
    contours = []
    contour = []
    for kind, coords in context.copy_path_flat():
        if kind == cairo.PATH_MOVE_TO:
            # Win32 Cairo may end a closed glyph contour with a line to its start.
            if len(contour) >= 3 and contour[0] == contour[-1]:
                contours.append((np.asarray(contour[:-1])-center) * [scale, -scale])
            contour = [coords]
        elif kind == cairo.PATH_LINE_TO:
            contour.append(coords)
        elif kind == cairo.PATH_CLOSE_PATH:
            if len(contour) >= 3:
                contours.append((np.asarray(contour)-center) * [scale, -scale])
            contour = []
    if len(contour) >= 3 and contour[0] == contour[-1]:
        contours.append((np.asarray(contour[:-1])-center) * [scale, -scale])
    outline = mf.CrossSection(contours, mf.FillRule.NonZero)
    if align == "center" or outline.is_empty():
        return outline
    ink_left, _, ink_right, _ = outline.bounds()
    return outline.translate((-(ink_left if align == "left" else ink_right), 0))


def surface_stamp(part, face, basis, shape):
    vertices = (part.xyz.astype(float) - basis[:, 3]) @ basis[:, :3]
    triangles = vertices[part.faces, :2]
    low, high = np.array(shape.bounds()).reshape(2, 2)
    # Include the pick in the search box when all of the ink lies on one side.
    low, high = np.minimum(low, 0), np.maximum(high, 0)
    a, b = (triangles[:, i] - triangles[:, 0] for i in (1, 2))
    twice_area = a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0]
    # Follow the outward-facing sheet at the pick. A fold past the tangent
    # cannot be represented by a single depth in these lettering coordinates.
    candidates = np.flatnonzero((twice_area > 1e-12)
                                & (triangles.max(axis=1) >= low).all(axis=1)
                                & (triangles.min(axis=1) <= high).all(axis=1))
    if len(candidates) > 100_000:
        raise ValueError("На площадке слишком много треугольников. Уменьшите размер надписи.")
    edges = {}
    for i, (a, b, c) in zip(candidates.tolist(), part.faces[candidates].tolist()):
        edges.update({(a, b): i, (b, c): i, (c, a): i})
    patch = {face}
    pending = [face]
    while pending:
        a, b, c = part.faces[pending.pop()].tolist()
        for edge in ((b, a), (c, b), (a, c)):
            other = edges.get(edge)
            if other is not None and other not in patch:
                pending.append(other)
                patch.add(other)
    selected = sorted(patch)
    footprint = mf.CrossSection(list(triangles[selected]), mf.FillRule.Positive)
    if (twice_area[selected].sum()/2 - footprint.area() > max(1e-8, footprint.area()*1e-8)
            or (shape - footprint).area() > max(1e-8, shape.area()*1e-8)):
        raise ValueError(NO_FIT)
    ids, faces = np.unique(part.faces[selected], return_inverse=True)
    faces = faces.reshape(-1, 3).astype(np.uint64)
    outline = [(a, b) for (a, b), i in edges.items() if i in patch and edges.get((b, a)) not in patch]
    a, b = np.searchsorted(ids, outline).T.astype(np.uint64)
    count = len(ids)
    shell_faces = np.concatenate((faces[:, ::-1], faces+count,
                                  np.column_stack((a,b,b+count)), np.column_stack((a,b+count,a+count))))
    points = vertices[ids]
    # The longest checked offset beyond the surface is at most 10.05 mm.
    prism = shape.extrude(np.ptp(points[:, 2])+22).translate((0, 0, points[:, 2].min()-11))

    def stamp(lower, upper):
        coords = np.concatenate((points+[0, 0, lower], points+[0, 0, upper]))
        shell = mf.Manifold(mf.Mesh64(coords, shell_faces))
        tool = shell ^ prism
        if tool.status() != mf.Error.NoError or tool.is_empty():
            raise ValueError(NO_FIT)
        return tool.transform(basis)

    return stamp


def text_plate(parts, part, mark, spec, points, drains, links=()):
    if not isinstance(spec, dict):
        raise ValueError("Проверьте параметры надписи.")
    text = spec.get("text")
    values = [spec.get(k) for k in ("height", "depth", "angle")]
    if (not isinstance(text, str) or not 1 <= len(text.strip()) <= 80 or not text.isprintable()
            or any(type(value) not in (float, int) for value in values)
            or not np.isfinite(values).all()):
        raise ValueError("Введите до 80 печатных символов и проверьте размеры.")
    height, depth, angle = values
    mode = spec.get("mode")
    follow = spec.get("follow", False)
    if not (.5 <= height <= 100 and .05 <= depth <= 10 and -360 <= angle <= 360
            and mode in ("emboss", "engrave") and type(follow) is bool):
        raise ValueError("Проверьте высоту букв, глубину и поворот текста.")
    first = next(first for p, first, _ in ranges(parts) if p.id == part.id)
    if (not isinstance(mark, list) or len(mark) != 3 or type(mark[0]) is not int
            or not first <= mark[0] < first+len(part.faces)
            or any(type(x) not in (int, float) or not 0 <= x <= 1 for x in mark[1:])
            or sum(mark[1:]) > 1.000001):
        raise ValueError("Выберите место на поверхности выбранной модели.")
    face, u, v = mark
    a, b, c = part.xyz[part.faces[face-first]].astype(float)
    point = (1-u-v)*a + u*b + v*c
    n = np.cross(b-a, c-a)
    length = np.linalg.norm(n)
    if length <= 1e-10:
        raise ValueError("Выберите неповреждённую площадку модели.")
    n /= length
    # Keep the baseline horizontal on vertical walls, with a fixed XY fallback
    # on near-horizontal surfaces so re-triangulation never flips the text.
    up = [0., 0., 1.] if abs(n[2]) < .99 else [0., 1., 0.]
    x = np.cross(up, n)
    x /= np.linalg.norm(x)
    y = np.cross(n, x)
    theta = np.radians(angle)
    basis = np.column_stack((np.cos(theta)*x+np.sin(theta)*y,
                             -np.sin(theta)*x+np.cos(theta)*y, n, point))
    shape = text_outline(text.strip(), height, spec.get("style", "bold"), spec.get("align", "center"))
    if shape.is_empty():
        raise ValueError("Текст не образует объёмных контуров.")
    frame = origin(part)
    model = solid(part, frame)
    if follow:
        stamp = surface_stamp(part, face-first, basis, shape)
    else:
        def stamp(lower, upper):
            return shape.extrude(upper-lower).translate((0, 0, lower)).transform(basis)
    # Every glyph must meet a continuous supporting face. Engraving retains a
    # thin floor under the cut. Check only the glyph ink, so counters remain open.
    margin = min(.05, depth/2)
    inside = depth+margin if mode == "engrave" else margin
    under = stamp(-inside, -inside+margin/2)
    above_z = margin if mode == "engrave" else depth
    above = stamp(above_z, above_z+margin/2)
    if not (under-model).is_empty() or not (above ^ model).is_empty():
        raise ValueError(NO_FIT)
    lower, upper = (-depth, margin) if mode == "engrave" else (-margin, depth)
    lettering = stamp(lower, upper)
    if mode == "emboss" and lettering.bounding_box()[2]+frame[2] < -1e-5:
        raise ValueError("Рельеф уходит ниже стола. Выберите другую площадку или поднимите модель.")
    body = model - lettering if mode == "engrave" else model + lettering
    return replace_solid(parts, part, frame, body, {part.id}, points, drains, links)
