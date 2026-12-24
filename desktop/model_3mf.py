"""Geometry-only 3MF Core reader; never applies project or printer settings."""
from pathlib import PurePosixPath
from io import BytesIO
import posixpath
from zipfile import ZipFile, BadZipFile
import xml.etree.ElementTree as ET

import numpy as np
import trimesh

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
UNITS = {"micron": .001, "millimeter": 1., "centimeter": 10., "inch": 25.4,
         "foot": 304.8, "meter": 1000.}
PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
LIMIT = 256 * 1024 * 1024
FACE_LIMIT = 5_000_000
REFERENCE_LIMIT = 100_000


def load_geometry(source):
    """Flatten Core/Production geometry in mm; resolve only package-local references."""
    try:
        with ZipFile(source) as archive:
            return _load_geometry(archive)
    except (BadZipFile, KeyError, ET.ParseError, OSError) as exc:
        raise ValueError("Не удалось импортировать 3MF: повреждённый архив или XML модели.") from exc


def _load_geometry(archive):
    def fail(reason):
        raise ValueError("Не удалось импортировать 3MF: " + reason)

    def transform(value):
        if value is None:
            return np.eye(4)
        try:
            values = np.array([float(v) for v in value.split()])
        except ValueError:
            fail("некорректная матрица преобразования.")
        if len(values) != 12 or not np.isfinite(values).all():
            fail("некорректная матрица преобразования.")
        matrix = np.eye(4)
        matrix[:3, :] = values.reshape(4, 3).T
        if abs(np.linalg.det(matrix[:3, :3])) < 1e-14:
            fail("вырожденное преобразование.")
        return matrix

    documents, namespaces, object_tables, flattened = {}, {}, {}, {}
    total_xml = 0
    references = 0

    def xml(path):
        nonlocal total_xml
        if path in documents:
            return documents[path]
        info = archive.getinfo(path)
        total_xml += info.file_size
        if total_xml > LIMIT:
            fail("слишком большой пакет используемых XML-моделей (предел 256 МиБ).")
        data = archive.read(info)
        declaration = data.replace(b"\x00", b"").upper()
        if b"<!DOCTYPE" in declaration or b"<!ENTITY" in declaration:
            fail("XML с DTD или сущностями не поддерживается.")
        # One XML pass; only root namespace bindings define requiredextensions.
        parser = ET.iterparse(BytesIO(data), events=("start-ns", "start"))
        bindings = {}
        root_seen = False
        for event, value in parser:
            if event == "start-ns" and not root_seen:
                bindings[value[0]] = value[1]
            elif event == "start" and not root_seen:
                namespaces[path] = bindings.copy()
                root_seen = True
        documents[path] = parser.root
        return parser.root

    relations = xml("_rels/.rels")
    targets = [r.get("Target", "") for r in relations
               if r.get("Type", "").endswith("/3dmodel") and r.get("TargetMode") != "External"]
    if len(targets) != 1:
        fail("не найден единственный основной файл модели.")
    path = PurePosixPath(targets[0].lstrip("/"))
    if ".." in path.parts or "\\" in str(path):
        fail("некорректный путь модели.")
    model_path = str(path)
    root = xml(model_path)
    ns = {"c": CORE}
    unit = root.get("unit", "millimeter")
    if unit not in UNITS:
        fail("неподдерживаемая единица измерения: " + unit)

    def model_objects(path):
        if path in object_tables:
            return object_tables[path]
        model = xml(path)
        if model.tag != f"{{{CORE}}}model":
            fail("неподдерживаемая версия 3MF Core.")
        required = model.get("requiredextensions", "").split()
        if any(namespaces[path].get(prefix) != PRODUCTION for prefix in required):
            fail("обязательное расширение 3MF не поддерживается; экспортируйте Core 3MF или STL.")
        if model.get("unit", "millimeter") != unit:
            fail("разные единицы измерения в связанных файлах 3MF не поддерживаются.")
        resources = model.find("c:resources", ns)
        if resources is None:
            fail("нет ресурсов модели.")
        objects = {}
        for obj in resources.findall("c:object", ns):
            identifier = obj.get("id")
            if not identifier or identifier in objects:
                fail("повторяющийся или отсутствующий ID объекта.")
            objects[identifier] = obj
        object_tables[path] = objects
        return objects

    model_objects(model_path)
    build = root.find("c:build", ns)
    if build is None:
        fail("нет списка build.")

    def reference(element, path):
        target = element.get(f"{{{PRODUCTION}}}path")
        if target is None:
            return path
        if ":" in target or "\\" in target or not target:
            fail("внешний путь компонента не поддерживается.")
        resolved = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(posixpath.dirname(path), target))
        if resolved.startswith("../") or resolved in ("..", "."):
            fail("путь компонента выходит за пределы пакета.")
        return resolved

    def visit(path, identifier, trail):
        nonlocal references
        references += 1
        if references > REFERENCE_LIMIT:
            fail("слишком много ссылок на компоненты (предел 100 000).")
        key = (path, identifier)
        if key in trail or len(trail) > 64:
            fail("цикл или слишком глубокая иерархия компонентов.")
        if key in flattened:
            return flattened[key]
        objects = model_objects(path)
        if identifier not in objects:
            fail("ссылка на неизвестный объект.")
        obj = objects[identifier]
        if obj.get("type", "model") != "model":
            fail("build ссылается на объект, не являющийся моделью.")
        mesh = obj.find("c:mesh", ns)
        components = obj.find("c:components", ns)
        if (mesh is None) == (components is None):
            fail("объект должен содержать сетку или компоненты.")
        if components is not None:
            leaves, count = [], 0
            for component in components:
                if component.tag != f"{{{CORE}}}component":
                    fail("расширенные компоненты 3MF не поддерживаются.")
                pose = transform(component.get("transform"))
                children, child_count = visit(reference(component, path), component.get("objectid"), trail + [key])
                count += child_count
                if count > FACE_LIMIT:
                    fail("слишком много треугольников (предел 5 миллионов).")
                if len(leaves) + len(children) > REFERENCE_LIMIT:
                    fail("слишком много экземпляров геометрии (предел 100 000).")
                leaves.extend((geometry, pose @ local) for geometry, local in children)
            if not leaves:
                fail("объект содержит пустой список компонентов.")
            result = (leaves, count)
        else:
            try:
                vertices = np.array([[float(v.attrib[k]) for k in ("x", "y", "z")]
                                     for v in mesh.find("c:vertices", ns)], dtype=float)
                faces = np.array([[int(t.attrib[k]) for k in ("v1", "v2", "v3")]
                                  for t in mesh.find("c:triangles", ns)], dtype=np.int64)
            except (KeyError, TypeError, ValueError):
                fail("некорректные вершины или треугольники.")
            if (vertices.ndim != 2 or vertices.shape[1] != 3 or faces.ndim != 2 or faces.shape[1] != 3 or
                    not len(faces) or not np.isfinite(vertices).all() or faces.min() < 0 or faces.max() >= len(vertices)):
                fail("некорректная треугольная сетка.")
            if len(faces) > FACE_LIMIT:
                fail("слишком много треугольников (предел 5 миллионов).")
            result = ([(trimesh.Trimesh(vertices, faces, process=False), np.eye(4))], len(faces))
        flattened[key] = result
        return result

    geometries, face_count = [], 0
    for item in build:
        if item.tag != f"{{{CORE}}}item":
            fail("расширенные build items 3MF не поддерживаются.")
        # Optional extension attributes (UUIDs, names and other metadata) do not
        # alter Core geometry; requiredextensions is validated per used document.
        if item.get("printable", "1") in ("0", "false"):
            continue
        pose = transform(item.get("transform"))
        leaves, count = visit(reference(item, model_path), item.get("objectid"), [])
        face_count += count
        if face_count > FACE_LIMIT:
            fail("слишком много треугольников (предел 5 миллионов).")
        if len(geometries) + len(leaves) > REFERENCE_LIMIT:
            fail("слишком много экземпляров геометрии (предел 100 000).")
        for original, local in leaves:
            geometry = original.copy()
            geometry.apply_transform(pose @ local)
            geometry.apply_scale(UNITS[unit])
            if not np.isfinite(geometry.vertices).all():
                fail("преобразование привело к некорректным координатам.")
            geometries.append(geometry)
    if not geometries:
        fail("в build нет печатаемой геометрии.")
    return trimesh.util.concatenate(geometries)
