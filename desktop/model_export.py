"""Write placed models and printable supports in millimetres."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

import trimesh

from model_3mf import CORE


def write_3mf(stream, objects):
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '''
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
</Types>'''.strip())
        archive.writestr("_rels/.rels", '''
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="model" Target="/3D/3dmodel.model" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>'''.strip())
        with archive.open("3D/3dmodel.model", "w") as model:
            def emit(text):
                model.write(text.encode("utf-8"))

            emit(f'<model xmlns="{CORE}" unit="millimeter"><resources>')
            for i, (name, mesh) in enumerate(objects, 1):
                emit(f'<object id="{i}" name="{name}" type="model"><mesh><vertices>')
                for start in range(0, len(mesh.vertices), 4096):
                    emit("".join(f'<vertex x="{x:.9g}" y="{y:.9g}" z="{z:.9g}"/>'
                                 for x, y, z in mesh.vertices[start:start+4096]))
                emit("</vertices><triangles>")
                for start in range(0, len(mesh.faces), 4096):
                    emit("".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>'
                                 for a, b, c in mesh.faces[start:start+4096]))
                emit("</triangles></mesh></object>")
            emit("</resources><build>")
            for i in range(1, len(objects)+1):
                emit(f'<item objectid="{i}"/>')
            emit("</build></model>")


def write_objects(stream, objects, extension):
    if extension == "stl":
        mesh = trimesh.util.concatenate([mesh for _, mesh in objects])
        stream.write(trimesh.exchange.stl.export_stl(mesh))
    elif extension == "obj":
        scene = trimesh.Scene({name: mesh for name, mesh in objects})
        data = trimesh.exchange.obj.export_obj(scene, include_color=False, include_texture=False, digits=9)
        stream.write(data.encode("utf-8"))
    elif extension == "3mf":
        write_3mf(stream, objects)
    else:
        raise ValueError("Выберите формат STL, OBJ или 3MF.")


def save(destination, extension, models, supports=None, separate=False):
    destination = Path(destination)
    if not destination.suffix:
        destination = destination.with_suffix("." + extension)
        if destination.exists():
            raise FileExistsError(f"Файл уже существует. Выберите его для замены. {destination.name}")
    elif destination.suffix.lower() != "." + extension:
        raise ValueError(f"Укажите имя с расширением .{extension}.")
    objects = [("Models", models)]
    support_path = None
    if supports is not None and len(supports.faces):
        if separate:
            support_path = destination.with_name(destination.stem + "-supports" + destination.suffix)
        else:
            objects.append(("Supports", supports))
    elif separate:
        raise ValueError("Для выбранных моделей не построены опоры.")

    jobs = [(destination, objects)]
    if support_path is not None:
        if support_path.exists():
            raise FileExistsError(f"Файл опор уже существует. Выберите другое имя для экспорта. {support_path.name}")
        jobs.append((support_path, [("Supports", supports)]))
    temporary = []
    published_support = False
    try:
        for path, meshes in jobs:
            with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                temporary.append(Path(stream.name))
                write_objects(stream, meshes, extension)
        if support_path is not None:
            os.link(temporary[1], support_path)
            published_support = True
        os.replace(temporary[0], destination)
    except Exception:
        if published_support:
            support_path.unlink(missing_ok=True)
        raise
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)
    return [path for path, _ in jobs]
