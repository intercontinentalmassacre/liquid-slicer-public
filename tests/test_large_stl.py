"""Large binary STL indexing must preserve saved face and vertex identities."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
import build_plate


class BinaryStl(unittest.TestCase):
    def test_block_boundaries_preserve_trimesh_indices(self):
        mesh = trimesh.creation.box()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.stl'
            path.write_bytes(mesh.export(file_type='stl'))
            # Include signed zero, two positions in the same weld tolerance,
            # and a coincident corner shared by triangles in different blocks.
            records = np.memmap(path, dtype=build_plate._STL_TRIANGLE, offset=84, mode='r+')
            records['points'][0, 0, 0] = -0.
            records['points'][2, 0] = records['points'][0, 0]
            records['points'][2, 0, 0] = 1.e-10
            records.flush()
            reference = build_plate.read_model(path)
            with patch.object(build_plate, '_STL_BLOCK', 2):
                actual = build_plate.read_model(path)
                for a, b in zip(reference, actual):
                    self.assertEqual(a.dtype, b.dtype)
                    np.testing.assert_array_equal(a, b)
                records['points'][-1, 0, 0] = np.nan
                records.flush()
                with self.assertRaises(ValueError):
                    build_plate.read_model(path)

    def test_ascii_falls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.stl'
            path.write_text(trimesh.creation.box().export(file_type='stl_ascii'))
            _, faces = build_plate.read_model(path)
            self.assertEqual(len(faces), 12)
