"""Export must preserve the models and supports in a common coordinate system."""
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from model_3mf import load_geometry
from model_export import save


class ModelExportTests(unittest.TestCase):
    def test_roundtrip_combined_and_separate_in_all_formats(self):
        model = trimesh.creation.box(extents=(4, 6, 8))
        model.apply_translation((12, -4, 7))
        supports = trimesh.creation.box(extents=(2, 2, 3))
        supports.apply_translation((12, -4, 1.5))
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ("stl", "obj", "3mf"):
                for separate in (True, False):
                    with self.subTest(fmt=fmt, separate=separate):
                        target = Path(tmp) / f"{'separate' if separate else 'combined'}.{fmt}"
                        files = save(target, fmt, model, supports, separate)
                        self.assertEqual(len(files), 2 if separate else 1)
                        meshes = [load_geometry(path) if fmt == "3mf"
                                  else trimesh.load_mesh(path, process=False) for path in files]
                        geometry = [(mesh.vertices, mesh.faces) for mesh in meshes]
                        vertices = np.concatenate([v for v, _ in geometry])
                        np.testing.assert_allclose(vertices.min(axis=0), [10, -7, 0])
                        np.testing.assert_allclose(vertices.max(axis=0), [14, -1, 11])
                        self.assertEqual(sum(len(f) for _, f in geometry), len(model.faces)+len(supports.faces))
                        if separate:
                            np.testing.assert_allclose(geometry[0][0].min(axis=0), [10, -7, 3])
                            np.testing.assert_allclose(geometry[1][0].max(axis=0), [13, -3, 3])

    def test_existing_supports_are_preserved(self):
        cube = trimesh.creation.box()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "existing.stl"
            paths = save(target, "stl", cube, cube, True)
            previous = [path.read_bytes() for path in paths]
            with self.assertRaises(FileExistsError):
                save(target, "stl", cube, cube, True)
            self.assertEqual([path.read_bytes() for path in paths], previous)
