import sys
import unittest
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import primitive, place_primitive
from hole_edges import center_from_edges


class HoleEdgeOffsets(unittest.TestCase):
    def test_offsets_follow_rotated_outline(self):
        block = primitive("cube", (20, 12, 4))
        refs = []
        for axis, minimum in ((0, -10), (1, -6)):
            refs.append(next([f, i] for f, face in enumerate(block.faces) for i in range(3)
                             if np.all(block.xyz[face[[i, (i+1) % 3]], 2] == 2)
                             and np.all(block.xyz[face[[i, (i+1) % 3]], axis] == minimum)))
        base = block.transform((0, 0, 30), (100, 100, 100), (16, -2))
        tool = place_primitive(primitive("cylinder", (2, 2, 6)), base, cutter=True)
        a = np.pi/6
        expected = np.array(base.xy) + [-7*np.cos(a)+2*np.sin(a), -7*np.sin(a)-2*np.cos(a)]
        np.testing.assert_allclose(center_from_edges(base, tool, refs, [3, 4]), expected, atol=1e-6)
        with self.assertRaisesRegex(ValueError, "непараллельные"):
            center_from_edges(base, tool, [refs[0], refs[0]], [3, 4])
        with self.assertRaisesRegex(ValueError, "Ребро"):
            center_from_edges(base, tool, [refs[0], [999999, 3]], [3, 4])
