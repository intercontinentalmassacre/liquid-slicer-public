"""Persistent geometric references to straight edges and circular rims."""

import math

import numpy as np
import trimesh

from edge_finish import CLOSED_SHELL, INVALID_EDGE, MAX_EDGE_PICKS, MAX_MODEL_FACES, _adjacency, _circular_rim


VERSION = 1
NORMAL_EPS = 1e-8
REFERENCE_ERROR = "Сохранённая ссылка на ребро повреждена."
EDGE_NOT_FOUND = ("Ребро построения исчезло или определено неоднозначно. "
                  "Измените параметры предыдущей операции или удалите обработку этой кромки.")


def _integer(value):
    return isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))


def _number(value):
    if type(value) not in (int, float) or not -1e9 <= value <= 1e9:
        raise ValueError(REFERENCE_ERROR)
    return float(value)


def _vector(value):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(REFERENCE_ERROR)
    return [_number(item) for item in value]


def _unit(value):
    vector = _vector(value)
    length = math.hypot(*vector)
    if abs(length - 1) > 1e-6:
        raise ValueError(REFERENCE_ERROR)
    return vector


def _side(value):
    if type(value) is not int or value not in (-1, 0, 1):
        raise ValueError(REFERENCE_ERROR)
    return value


def checked_edge_reference(value):
    """Validate persisted JSON and return its canonical, JSON-safe form."""
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != VERSION:
        raise ValueError(REFERENCE_ERROR)
    shells = value.get("shells")
    if type(shells) is not int or not 1 <= shells <= MAX_MODEL_FACES:
        raise ValueError(REFERENCE_ERROR)
    kind = value.get("kind")
    if kind == "line":
        normals, ends = value.get("normals"), value.get("ends")
        if not isinstance(normals, (list, tuple)) or len(normals) != 2 or not isinstance(ends, (list, tuple)) or len(ends) != 2:
            raise ValueError(REFERENCE_ERROR)
        normals = sorted(_unit(normal) for normal in normals)
        if abs(np.dot(*normals)) >= 1 - NORMAL_EPS:
            raise ValueError(REFERENCE_ERROR)
        endpoints = []
        for end in ends:
            if not isinstance(end, dict) or not isinstance(end.get("sides"), (list, tuple)) or len(end["sides"]) != 3:
                raise ValueError(REFERENCE_ERROR)
            endpoints.append(dict(point=_vector(end.get("point")), sides=[_side(side) for side in end["sides"]]))
        endpoints.sort(key=lambda end: end["point"])
        span = np.asarray(endpoints[1]["point"]) - endpoints[0]["point"]
        length = np.linalg.norm(span)
        if not length or np.max(np.abs(normals @ (span / length))) > 1e-6:
            raise ValueError(REFERENCE_ERROR)
        return dict(version=VERSION, kind=kind, shells=shells, normals=normals, ends=endpoints)
    if kind == "circle":
        normal = _unit(value.get("normal"))
        center = _vector(value.get("center"))
        radial = _unit(value.get("radial"))
        side = _side(value.get("side"))
        position = _number(value.get("position"))
        if abs(np.dot(normal, radial)) > 1e-6 or abs(np.dot(normal, center)) > 1e-6:
            raise ValueError(REFERENCE_ERROR)
        exterior = value.get("exterior", False)
        if type(exterior) is not bool:
            raise ValueError(REFERENCE_ERROR)
        reference = dict(version=VERSION, kind=kind, shells=shells, normal=normal, center=center,
                         radial=radial, side=side, position=position)
        if exterior:
            reference["exterior"] = True
        return reference
    raise ValueError(REFERENCE_ERROR)


def _same_reference(left, right):
    if left["kind"] != right["kind"] or left["shells"] != right["shells"]:
        return False
    if left["kind"] == "circle":
        return (left.get("exterior", False) == right.get("exterior", False)
                and np.dot(left["normal"], right["normal"]) >= 1 - NORMAL_EPS
                and np.linalg.norm(np.subtract(left["center"], right["center"])) <= 1e-6
                and abs(left["position"] - right["position"]) <= 1e-6)
    if not any(all(np.dot(a, b) >= 1 - NORMAL_EPS for a, b in zip(left["normals"], order))
               for order in (right["normals"], right["normals"][::-1])):
        return False
    return any(all(np.linalg.norm(np.subtract(a["point"], b["point"])) <= 1e-6 for a, b in zip(left["ends"], order))
               for order in (right["ends"], right["ends"][::-1]))


def checked_edge_set(feature):
    """Validate either a legacy edge or a list of distinct saved references."""
    if not isinstance(feature, dict) or ("edge" in feature) == ("edges" in feature):
        raise ValueError(REFERENCE_ERROR)
    values = feature["edges"] if "edges" in feature else [feature["edge"]]
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= MAX_EDGE_PICKS:
        raise ValueError(REFERENCE_ERROR)
    references = []
    for value in values:
        reference = checked_edge_reference(value)
        if any(_same_reference(reference, other) for other in references):
            raise ValueError(REFERENCE_ERROR)
        references.append(reference)
    return references


class _Topology:
    def __init__(self, vertices, faces):
        vertices, faces = np.asarray(vertices, dtype=float), np.asarray(faces)
        if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices) or not np.isfinite(vertices).all()
                or faces.ndim != 2 or faces.shape[1] != 3 or not 1 <= len(faces) <= MAX_MODEL_FACES
                or faces.dtype.kind not in "iu" or faces.min() < 0 or faces.max() >= len(vertices)):
            raise ValueError(EDGE_NOT_FOUND)
        self.mesh = mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.edges = mesh.face_adjacency_edges
        self.faces = mesh.face_adjacency
        self.normals = mesh.face_normals[self.faces]
        self.points = mesh.vertices[self.edges]
        self.bounds = mesh.bounds
        self.tolerance = max(1e-7, float(mesh.extents.max()) * 1e-9)
        self.components, self.shells = self._components()
        self.shell_meshes = {}
        self.creases = abs(np.einsum("ij,ij->i", self.normals[:, 0], self.normals[:, 1])) < 1 - NORMAL_EPS

    def _components(self):
        adjacency = _adjacency(self.mesh)
        labels = np.full(len(adjacency), -1, dtype=np.intp)
        count = 0
        for start in range(len(adjacency)):
            if labels[start] >= 0:
                continue
            labels[start] = count
            pending = [start]
            while pending:
                for adjacent in adjacency[pending.pop()]:
                    if labels[adjacent] < 0:
                        labels[adjacent] = count
                        pending.append(adjacent)
            count += 1
        return labels, count

    def index(self, face, edge):
        if not _integer(face) or not _integer(edge) or not 0 <= face < len(self.mesh.faces) or not 0 <= edge < 3:
            raise ValueError(INVALID_EDGE)
        pair = np.sort(self.mesh.faces[face, [edge, (edge + 1) % 3]])
        matches = np.flatnonzero(self.creases & np.all(self.edges == pair, axis=1))
        if len(matches) != 1:
            raise ValueError(INVALID_EDGE)
        return int(matches[0])

    def pick(self, index, face=None):
        face = int(self.faces[index, 0]) if face is None else int(face)
        triangle = self.mesh.faces[face]
        edge = next(i for i in range(3) if np.array_equal(
            np.sort(triangle[[i, (i+1) % 3]]), self.edges[index]))
        return face, edge

    def lines(self, normals):
        n1, n2 = normals
        a, b = self.normals[:, 0], self.normals[:, 1]
        pairs = ((a @ n1 >= 1 - NORMAL_EPS) & (b @ n2 >= 1 - NORMAL_EPS)
                 | (a @ n2 >= 1 - NORMAL_EPS) & (b @ n1 >= 1 - NORMAL_EPS))
        return np.flatnonzero(self.creases & pairs)

    def chains(self, candidate_indices):
        at_vertex = {}
        for edge in candidate_indices:
            for vertex in self.edges[edge]:
                at_vertex.setdefault(vertex, []).append(edge)
        pending = set(candidate_indices)
        while pending:
            seed = pending.pop()
            a, b = self.points[seed]
            direction = b - a
            length = np.linalg.norm(direction)
            if length <= self.tolerance:
                continue
            direction /= length
            chain, stack = [seed], [seed]
            while stack:
                for vertex in self.edges[stack.pop()]:
                    for next_edge in at_vertex[vertex]:
                        if next_edge in pending and np.all(
                                np.linalg.norm(np.cross(self.points[next_edge] - a, direction), axis=1) <= self.tolerance):
                            pending.remove(next_edge)
                            chain.append(next_edge)
                            stack.append(next_edge)
            points = self.points[chain].reshape(-1, 3)
            projection = (points - a) @ direction
            yield chain, points[[projection.argmin(), projection.argmax()]]

    def _plane_side(self, position, bounds):
        low, high = bounds
        if high - low <= 2 * self.tolerance:
            return 0
        if abs(position - low) <= self.tolerance:
            return -1
        return 1 if abs(position - high) <= self.tolerance else 0

    def end(self, point):
        return dict(point=point.tolist(), sides=[self._plane_side(point[i], self.bounds[:, i]) for i in range(3)])

    def rim(self, index, face):
        shell, local_face = self.shell(face)
        a, b = self.points[index]
        return _circular_rim(shell, local_face, a, b, self.tolerance)

    def shell(self, face):
        if self.shells == 1:
            return self.mesh, face
        component = self.components[face]
        if component not in self.shell_meshes:
            indices = np.flatnonzero(self.components == component)
            shell = trimesh.Trimesh(self.mesh.vertices, self.mesh.faces[indices], process=False)
            shell.remove_unreferenced_vertices()
            self.shell_meshes[component] = shell, indices
        shell, indices = self.shell_meshes[component]
        return shell, int(np.searchsorted(indices, face))

    def cap_position(self, normal, origin):
        heights = self.mesh.vertices @ normal
        position = float(np.dot(origin, normal))
        return position, self._plane_side(position, (heights.min(), heights.max()))


def capture_edge(vertices, faces, face, edge):
    """Capture a picked local triangle edge in construction coordinates."""
    topology = _Topology(vertices, faces)
    return _capture_edge(topology, face, edge)[0]


def _capture_edge(topology, face, edge):
    if _integer(face) and 0 <= face < len(topology.mesh.faces) and not topology.shell(face)[0].is_volume:
        raise ValueError(CLOSED_SHELL)
    index = topology.index(face, edge)
    ref = dict(version=VERSION, shells=topology.shells)
    for cap in topology.faces[index]:
        rim = topology.rim(index, int(cap))
        if rim is not None:
            center, _, normal, apothem, _, _, _, exterior = rim
            position, side = topology.cap_position(normal, center)
            radial = topology.points[index].mean(axis=0) - center
            radial -= (radial @ normal) * normal
            reference = checked_edge_reference(dict(
                ref, kind="circle", normal=normal.tolist(), center=(center - position * normal).tolist(),
                radial=(radial / np.linalg.norm(radial)).tolist(), side=side, position=position, exterior=exterior))
            identity = ("circle", topology.components[cap], np.r_[center, apothem], normal)
            return reference, identity
    normals = topology.normals[index].tolist()
    for chain, points in topology.chains(topology.lines(normals)):
        if index in chain:
            reference = checked_edge_reference(dict(ref, kind="line", normals=normals,
                                                    ends=[topology.end(point) for point in points]))
            return reference, ("line", min(chain))
    raise ValueError(EDGE_NOT_FOUND)


def _same_edge(a, b, tolerance):
    if a[:2] != b[:2]:
        return False
    return a[0] == "line" or (np.linalg.norm(a[2] - b[2]) <= 4 * tolerance and a[3] @ b[3] >= 1 - NORMAL_EPS)


def capture_edge_set(vertices, faces, picks):
    """Capture distinct geometric edges in the order picked."""
    if not isinstance(picks, (list, tuple)) or not 1 <= len(picks) <= MAX_EDGE_PICKS:
        raise ValueError(INVALID_EDGE)
    topology = _Topology(vertices, faces)
    references, identities = [], []
    for pick in picks:
        if not isinstance(pick, (list, tuple)) or len(pick) != 2:
            raise ValueError(INVALID_EDGE)
        reference, identity = _capture_edge(topology, *pick)
        if not any(_same_edge(identity, other, topology.tolerance) for other in identities):
            references.append(reference)
            identities.append(identity)
    return references


def _resolve_line(topology, reference):
    def end_matches(current, saved):
        for i, side in enumerate(saved["sides"]):
            if side:
                if current["sides"][i] != side:
                    return False
            elif abs(current["point"][i] - saved["point"][i]) > 4 * topology.tolerance:
                return False
        return True

    reference_ends = reference["ends"]
    start, end = (np.array(item["point"]) for item in reference_ends)
    span = end - start
    length = np.linalg.norm(span)
    direction = span / length
    matches, shortened = [], []
    for chain, points in topology.chains(topology.lines(reference["normals"])):
        ends = [topology.end(point) for point in points]
        middle = points.mean(axis=0)
        index = min(chain, key=lambda edge: np.linalg.norm(topology.points[edge].mean(axis=0) - middle))
        if any(all(end_matches(actual, saved) for actual, saved in zip(order, reference_ends))
               for order in (ends, ends[::-1])):
            matches.append(index)
        offsets = points - start
        if np.max(np.linalg.norm(np.cross(offsets, direction), axis=1)) <= 4 * topology.tolerance:
            low, high = sorted(offsets @ direction)
            overlap = min(length, high) - max(0, low)
            if overlap > 4 * topology.tolerance:
                # An adjacent finish can change an endpoint without moving either
                # supporting plane. Keep only a unique chain that overlaps the old edge.
                shortened.append(index)
    if not matches:
        matches = shortened
    elif any(index not in matches for index in shortened):
        raise ValueError(EDGE_NOT_FOUND)
    if len(matches) != 1:
        raise ValueError(EDGE_NOT_FOUND)
    return topology.pick(matches[0])


def _resolve_circle(topology, reference):
    normal, center, radial = (np.asarray(reference[key]) for key in ("normal", "center", "radial"))
    cap = topology.normals @ normal >= 1 - NORMAL_EPS
    perpendicular = abs(topology.normals @ normal) <= 1e-6
    edges, sides = np.nonzero(cap & perpendicular[:, ::-1])
    heights = topology.mesh.vertices @ normal
    side = reference["side"]
    position = (heights.min() if side < 0 else heights.max()) if side else reference["position"]
    exterior = reference.get("exterior", False)
    wall_sign = 1 if exterior else -1
    candidates = []
    for index, slot in zip(edges, sides):
        points = topology.points[index]
        if np.max(np.abs(points @ normal - position)) > 4 * topology.tolerance:
            continue
        radial_here = points.mean(axis=0) - position * normal - center
        length = np.linalg.norm(radial_here)
        if length <= topology.tolerance:
            continue
        direction = radial_here / length
        score = float(direction @ radial)
        if score < math.cos(.30) or wall_sign * (direction @ topology.normals[index, 1-slot]) < .95:
            continue
        candidates.append((score, int(index), int(topology.faces[index, slot])))
    if len(candidates) > 48:
        raise ValueError(EDGE_NOT_FOUND)

    matches = {}
    for score, index, face in sorted(candidates, reverse=True):
        rim = topology.rim(index, face)
        if rim is None or rim[-1] != exterior:
            continue
        actual, _, _, apothem, *_ = rim
        if np.linalg.norm(actual - (center + position * normal)) > 4 * topology.tolerance:
            continue
        component = topology.components[face]
        if not any(component == key and abs(apothem - radius) <= topology.tolerance for key, radius in matches):
            matches[(component, apothem)] = (index, face)
    if len(matches) != 1:
        raise ValueError(EDGE_NOT_FOUND)
    index, face = next(iter(matches.values()))
    return topology.pick(index, face)


def resolve_edge(vertices, faces, reference):
    """Return a local triangle edge or reject a missing or ambiguous match."""
    return _resolve_edge(_Topology(vertices, faces), reference)


def _resolve_edge(topology, reference):
    reference = checked_edge_reference(reference)
    if topology.shells != reference["shells"]:
        raise ValueError(EDGE_NOT_FOUND)
    if reference["kind"] == "circle":
        return _resolve_circle(topology, reference)
    return _resolve_line(topology, reference)


def resolve_edge_set(vertices, faces, references, *, allow_missing=False):
    """Resolve all saved edges, or expose just the remaining picks for an editor preview."""
    references = checked_edge_set({"edges": references})
    topology = _Topology(vertices, faces)
    picks, identities = [], []
    for reference in references:
        try:
            pick = _resolve_edge(topology, reference)
            _, identity = _capture_edge(topology, *pick)
            if any(_same_edge(identity, other, topology.tolerance) for other in identities):
                raise ValueError(EDGE_NOT_FOUND)
        except ValueError:
            if not allow_missing:
                raise
        else:
            picks.append(pick)
            identities.append(identity)
    return picks
