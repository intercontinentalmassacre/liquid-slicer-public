"""Verify CAD import and portable project persistence in a Windows interpreter.

Usage: python.exe smoke.py <desktop application directory> <CAD fixture directory>
The fixture directory must have one each of STEP, IGES and 3DM.
Use the editor's runtime/bin/python.exe to exercise the CAD subprocess bridge.
"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np


def main(app, fixtures):
    sys.path.insert(0, str(app))
    from build_plate import CAD_FORMATS, Part, read_model
    import project_file

    paths = sorted(path for path in fixtures.iterdir() if path.suffix.casefold() in CAD_FORMATS)
    assert len(paths) == 3
    assert {path.suffix.casefold() for path in paths} == {".step", ".iges", ".3dm"}
    parts = []
    for path in paths:
        xyz, faces = read_model(path)
        assert xyz.shape[1] == faces.shape[1] == 3
        assert np.isfinite(xyz).all() and len(faces) > 0
        assert np.all(np.ptp(xyz, axis=0) > 0)
        parts.append(Part.load(path.name, xyz, faces).transform((12, 27, 45), (115, 93, 120), (13, 6)))
        print(f"{path.suffix}: {len(xyz)} vertices, {len(faces)} triangles")

    with TemporaryDirectory(prefix="liquid-native-project-") as directory:
        path = Path(directory) / "Проект с пробелами.liquid"
        settings = dict(printer=dict(name="Mars", model="mars5-ultra", rest=1, bottom_rest=2),
                        prints=dict(name="Print"), resins=dict(name="Resin"))
        project_file.save(path, parts, dict(settings=settings, points=[], drains=[]))
        restored, settings, marks = project_file.load(path)
        assert settings["printer"]["model"] == "mars5-ultra"
        assert not any(marks)
        for before, after in zip(parts, restored, strict=True):
            for field in ("name", "angles", "scale", "xy"):
                assert getattr(before, field) == getattr(after, field), field
            for field in ("original", "xyz", "faces"):
                np.testing.assert_array_equal(getattr(before, field), getattr(after, field))
        print("Reopened all CAD meshes, printer and transforms from the .liquid project")


if __name__ == "__main__":
    main(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
