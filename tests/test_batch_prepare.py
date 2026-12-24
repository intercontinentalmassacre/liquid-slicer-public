from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import project_file
import resin_editor
from batch_prepare import prepare_parts
from build_plate import primitive


class BatchPrepare(unittest.TestCase):
    def test_scale_pack_groups_as_single_unit_and_preserve_marks_in_project(self):
        part = primitive("cube", [4, 3, 2])
        parts = [replace(part, group=1, xy=(-6., 0.)),
                 replace(primitive("cube", [4, 3, 2]), group=1, xy=(6., 0.))]
        options = dict(batchScale=150., batchArrange=1, batchOrient=1, batchProject=1)
        result = prepare_parts(parts, [100., 60., 120.], options)
        self.assertEqual([p.id for p in parts], [p.id for p in result])
        self.assertAlmostEqual(result[1].xy[0]-result[0].xy[0], 18.)
        self.assertEqual(result[1].size, (6., 4.5, 3.))
        self.assertEqual(parts[1].xy, (6., 0.))
        retry = prepare_parts(result, [100., 60., 120.], options)
        self.assertEqual([p.size for p in retry], [p.size for p in result])
        rules = [dict(kind="area", min=20, max=50, exposure=4., rest=1.)]
        cfg = dict(printer=resin_editor.DEFAULTS["printers"][0],
                   prints=dict(name="Серия", layerRules=rules, **options), resins=dict(name="Смола"))
        marks = [[0, .3, .2, .5]]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "партия.liquid"
            project_file.save(path, result, dict(points=marks, drains=[], settings=cfg))
            loaded, settings, back = project_file.load(path)
            self.assertEqual(settings["prints"]["layerRules"], rules)
            self.assertEqual(settings["prints"]["batchScale"], 150)
            self.assertEqual(back[0], marks)
            self.assertEqual(loaded[1].size, result[1].size)

    def test_fixed_xyz_rotates_group_rigidly_and_keeps_empty_axis(self):
        anchor = primitive("cube", [4, 3, 2]).transform((0, 0, 17), 100, (-8, 0))
        second = primitive("cube", [3, 5, 4]).transform((10, 5, 30), 100, (8, 0))
        parts = [replace(anchor, group=1), replace(second, group=1)]
        options = {"batchAngleX": 35, "batchAngleY": -20}
        result = prepare_parts(parts, [100, 60, 120], options)
        self.assertEqual(result[0].angles, (35, -20, 17))
        self.assertNotEqual(result[1].angles, second.angles)
        self.assertEqual([p.id for p in result], [p.id for p in parts])
        self.assertAlmostEqual(min(p.bottom for p in result), 0)
        np.testing.assert_allclose(
            np.linalg.norm(result[0].xyz[0]-result[0].xyz[1]),
            np.linalg.norm(parts[0].xyz[0]-parts[0].xyz[1]), rtol=1e-6)
        retried = prepare_parts(result, [100, 60, 120], options)
        self.assertIs(retried[0], result[0])
        self.assertIs(retried[1], result[1])

    def test_fixed_z_blocks_optional_layout_rotation(self):
        part = primitive("cube", [28, 8, 4])
        self.assertAlmostEqual(prepare_parts([part], [12, 32, 40],
                                           {"batchArrange": 1, "layoutRotate": 1})[0].angles[2], 90)
        with self.assertRaises(ValueError):
            prepare_parts([part], [12, 32, 40], {"batchArrange": 1, "layoutRotate": 1, "batchAngleZ": 0})

    def test_failed_batch_keeps_input_geometry(self):
        part = primitive("cube", [10,10,10])
        with self.assertRaises(ValueError):
            prepare_parts([part], [12,12,12], {"batchScale":200})
        self.assertEqual(part.size, (10.,10.,10.))
