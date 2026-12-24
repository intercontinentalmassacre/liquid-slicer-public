"""Binary mesh exchange with the native solid modelling commands."""
from concurrent.futures import CancelledError
from functools import lru_cache
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryFile

import numpy as np

from platform_files import ENGINE_NAME


HEADER = struct.Struct("<II")
APP = Path(__file__).resolve().parent


def engine_path():
    installed = APP / ENGINE_NAME
    if installed.is_file():
        return installed
    target = APP.parent / "target"
    builds = [target / profile / ENGINE_NAME for profile in ("debug", "release")]
    available = [path for path in builds if path.is_file()]
    if available:
        return max(available, key=lambda path: path.stat().st_mtime_ns)
    raise ValueError("Движок Liquid Slicer не найден. Соберите его командой cargo build.")


def check_cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise CancelledError("Операция с моделью отменена.")


def write_mesh(stream, vertices, faces):
    stream.write(HEADER.pack(len(vertices), len(faces)))
    np.asarray(vertices, dtype="<f8").tofile(stream)
    np.asarray(faces, dtype="<u4").tofile(stream)


def read_mesh(stream):
    byte_count = stream.seek(0, 2)
    stream.seek(0)
    header = stream.read(HEADER.size)
    error = "Движок вернул некорректную сетку."
    if len(header) != HEADER.size:
        raise ValueError(error)
    vertex_count, face_count = HEADER.unpack(header)
    if byte_count != HEADER.size + vertex_count*24 + face_count*12:
        raise ValueError(error)
    vertices = np.fromfile(stream, "<f8", vertex_count*3).reshape(-1, 3)
    faces = np.fromfile(stream, "<u4", face_count*3).reshape(-1, 3)
    if vertex_count == face_count == 0:
        return vertices, faces
    if not face_count or int(faces.max()) >= vertex_count or not np.isfinite(vertices).all():
        raise ValueError(error)
    return vertices, faces


def run_mesh(command, meshes=(), *, cancel=None, input_data=None):
    check_cancelled(cancel)
    # File-backed streams keep large mesh buffers out of subprocess.communicate.
    with (TemporaryFile(buffering=0) as source, TemporaryFile(buffering=0) as result,
          TemporaryFile(buffering=0) as errors):
        if input_data is not None:
            source.write(input_data)
        for vertices, faces in meshes:
            check_cancelled(cancel)
            write_mesh(source, vertices, faces)
        source.seek(0)
        check_cancelled(cancel)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with subprocess.Popen([engine_path(), *command], stdin=source, stdout=result, stderr=errors,
                              creationflags=creationflags) as child:
            while True:
                try:
                    code = child.wait(timeout=.1)
                    break
                except subprocess.TimeoutExpired:
                    if cancel is not None and cancel.is_set():
                        child.kill()
                        check_cancelled(cancel)
        check_cancelled(cancel)
        if code:
            errors.seek(0)
            raise ValueError(errors.read().decode("utf-8", errors="replace").strip()
                             or "Движок завершил операцию с ошибкой.")
        return read_mesh(result)


def primitive_mesh(kind, dimensions, *, cancel=None):
    vertices, faces = run_mesh(["solid-primitive", kind, *map(str, dimensions)], cancel=cancel)
    if not len(vertices):
        raise ValueError("Движок вернул пустой примитив.")
    return vertices, faces


def polygon_mesh(offset, depth, profile, *, cancel=None):
    encoded = json.dumps(profile, separators=(",", ":"), allow_nan=False).encode("ascii")
    return run_mesh(["solid-polygon", str(offset), str(depth)], cancel=cancel, input_data=encoded)


@lru_cache(maxsize=128)
def _validate_curved_profile(encoded):
    run_mesh(["solid-polygon", "--validate", "0", "1"], input_data=encoded)


def validate_curved_profile(curves):
    encoded = json.dumps({"curves": curves}, separators=(",", ":"), allow_nan=False).encode("ascii")
    _validate_curved_profile(encoded)


def boolean_mesh(operation, meshes, *, cancel=None):
    return run_mesh(["solid-boolean", operation], meshes, cancel=cancel)
