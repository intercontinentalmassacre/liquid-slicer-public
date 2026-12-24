"""Bake a repeating height map into a closed, indexed printing mesh."""
from heapq import heappop, heappush

import numpy as np
import trimesh

from build_plate import direction_basis

FACE_BUDGET = 650_000


def load_heightmap(path):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    with open(path, "rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError("Выберите PNG-карту высот.")
    width, height = (int.from_bytes(header[i:i+4], "big") for i in (16, 20))
    if not (1 <= width <= 4096 and 1 <= height <= 4096 and width*height <= 8_000_000):
        raise ValueError("PNG-карта высот превышает допустимый размер.")
    image = GdkPixbuf.Pixbuf.new_from_file(str(path))
    stride, channels = image.get_rowstride(), image.get_n_channels()
    pixels = image.get_pixels()
    rgb = np.ndarray((height, width, channels), dtype=np.uint8, buffer=pixels, strides=(stride, channels, 1))
    grayscale = (rgb[:, :, :3] @ [0.2126, .7152, .0722]) / 255
    return grayscale * (rgb[:, :, 3] / 255) if channels == 4 else grayscale


def sample(u, v, pattern, image):
    if pattern == "knurl":
        return abs(np.sin(np.pi*(u+v))*np.sin(np.pi*(u-v))) ** 1.4
    if pattern == "waves":
        return .5 + .5*np.cos(2*np.pi*(u+.25*np.sin(2*np.pi*v)))
    if pattern == "hex":
        # Staggered rows of regular hexagonal Voronoi cells.
        y = v*np.sqrt(3)
        p = np.column_stack((u, y))
        step = np.array([1., np.sqrt(3)])
        a = (p+step*.5) % step-step*.5
        b = p % step-step*.5
        q = np.where((np.linalg.norm(a, axis=1) < np.linalg.norm(b, axis=1))[:, None], a, b)
        x, y = np.abs(q).T
        return np.clip((np.maximum(x, x*.5+y*np.sqrt(3)/2)-.30)/.20, 0, 1)
    height, width = image.shape
    x, y = u % 1 * width, v % 1 * height
    i, j = x.astype(int), y.astype(int)
    a, b = x-i, y-j
    i, j = i%width, j%height
    return ((1-a)*image[j, i] + a*image[j, (i+1)%width])*(1-b) + (
        (1-a)*image[(j+1)%height, i] + a*image[(j+1)%height, (i+1)%width])*b


def patch_distance(vertices, faces, center, normal, normals, candidates, radius):
    # Restrict the walk to the clicked surface, so a nearby back wall stays smooth.
    directed = trimesh.geometry.faces_to_edges(faces)
    directed = np.vstack((directed, directed[:, ::-1]))
    near = (np.linalg.norm(vertices-center, axis=1) < radius) & ((normals @ normal) > .05)
    directed = directed[near[directed].all(axis=1)]
    directed = np.unique(directed, axis=0)
    endpoints = np.searchsorted(directed[:, 0], np.arange(len(vertices)+1))
    lengths = np.linalg.norm(vertices[directed[:, 0]]-vertices[directed[:, 1]], axis=1)
    distances = np.full(len(vertices), np.inf)
    seed = candidates[np.argmin(np.linalg.norm(vertices[candidates].mean(axis=1)-center, axis=1))]
    heap = []
    for vertex in seed:
        if near[vertex]:
            distances[vertex] = np.linalg.norm(vertices[vertex]-center)
            heappush(heap, (distances[vertex], vertex))
    while heap:
        distance, vertex = heappop(heap)
        if distance != distances[vertex]:
            continue
        for i in range(endpoints[vertex], endpoints[vertex+1]):
            target = directed[i, 1]
            cost = distance+lengths[i]
            if cost < radius and cost < distances[target]:
                distances[target] = cost
                heappush(heap, (cost, target))
    return distances


def bake_texture(vertices, faces, spec, marks, image=None):
    pattern = spec["pattern"]
    depth, pitch = (float(spec[key]) for key in ("depth", "pitch"))
    if (pattern not in ("knurl", "hex", "waves", "png") or (pattern == "png" and image is None)
            or not 0.01 <= depth <= 3 or not .3 <= pitch <= 50 or depth > pitch*.4):
        raise ValueError("Проверьте глубину и размер повтора. Глубина — не больше 40% повтора.")
    vertices = np.array(vertices, dtype=float)
    faces = np.asarray(faces, dtype=np.uint32)
    spot = spec.get("spot")
    if spot is not None:
        face, u, v = spot
        radius = float(spec["radius"])
        if type(face) is not int or not 0 <= face < len(faces) or not (0 <= u and 0 <= v and u+v <= 1.000001) or not 0.5 <= radius <= 200:
            raise ValueError("Выберите участок на поверхности и укажите его радиус.")
        tri = vertices[faces[face]]
        center = np.array([1-u-v, u, v]) @ tri
        normal = direction_basis(tri)[2]
        normal /= np.linalg.norm(normal)
    model = trimesh.Trimesh(vertices, faces, process=False)
    if not model.is_volume:
        raise ValueError("Для нанесения рельефа нужна замкнутая модель. Воспользуйтесь ремонтом сетки.")
    max_edge = model.edges_unique_length.max()
    levels = max(0, int(np.ceil(np.log2(max_edge/(pitch/8)))))
    if len(faces)*4**levels > FACE_BUDGET:
        raise ValueError("Слишком много треугольников для выбранного повтора. Увеличьте размер повтора.")
    original = vertices[faces]
    for _ in range(levels):
        vertices, faces = trimesh.remesh.subdivide(vertices, faces)
    triangles = vertices[faces]
    area_normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
    normals = np.zeros_like(vertices)
    for corner in faces.T:
        np.add.at(normals, corner, area_normals)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    weights = normals**6
    weights /= np.maximum(weights.sum(axis=1, keepdims=True), 1e-12)
    coords = vertices / pitch
    relief = sum(weights[:, i]*sample(coords[:, (i+1)%3], coords[:, (i+2)%3], pattern, image)
                 for i in range(3))
    descendants = 4**levels
    if spot is not None:
        candidates = faces[face*descendants:(face+1)*descendants]
        distances = patch_distance(vertices, faces, center, normal, normals, candidates, radius)
        edge = np.clip((radius-distances)/max(radius*.2, pitch*.3), 0, 1)
        relief *= edge**2*(3-2*edge)
    displaced = vertices + normals * (depth*relief[:, None])
    layout = []
    for group in marks:
        located = []
        for face, u, v, *extra in group:
            point = np.array([1-u-v, u, v]) @ original[face]
            first = face*descendants
            candidates = vertices[faces[first:first+descendants]]
            bary = trimesh.triangles.points_to_barycentric(candidates, np.broadcast_to(point, (descendants, 3)))
            winner = np.argmax(bary.min(axis=1))
            w = np.clip(bary[winner], 0, 1)
            w /= w.sum()
            index = first + int(winner)
            if len(extra) == 3:
                axis = extra @ direction_basis(original[face])
                extra = np.linalg.solve(direction_basis(displaced[faces[index]]).T, axis).tolist()
            located.append([index, float(w[1]), float(w[2]), *extra])
        layout.append(located)
    return displaced, np.asarray(faces, dtype="<u4"), layout
