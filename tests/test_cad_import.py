import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import rhino3dm as rhino
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import read_model


class CadImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_iges_transfers_dimensions_and_orientation(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.IGESControl import IGESControl_Writer
        path = self.folder / "Деталь.IGS"
        writer = IGESControl_Writer("INCH", 1)
        writer.AddShape(BRepPrimAPI_MakeBox(7, 12, 19).Shape())
        self.assertTrue(writer.Write(str(path)))
        mesh = trimesh.Trimesh(*read_model(path))
        np.testing.assert_allclose(mesh.extents, [7, 12, 19], atol=.001)
        self.assertTrue(mesh.is_volume)

    def test_rhino_blocks_preserve_holes_units_and_positions_without_cached_mesh(self):
        doc = rhino.File3dm()
        doc.Settings.ModelUnitSystem = rhino.UnitSystem.Centimeters
        pipe = rhino.Extrusion.CreatePipeExtrusion(rhino.Cylinder(rhino.Circle(3), 7), 1.5, True, True)
        index = doc.InstanceDefinitions.Add("Кольцо", "", "", "", rhino.Point3d(0, 0, 0),
                                            (pipe,), (rhino.ObjectAttributes(),))
        key = doc.InstanceDefinitions.FindIndex(index).Id
        for x in (4, 15):
            doc.Objects.AddInstanceObject(rhino.InstanceReference(key, rhino.Transform.Translation(x, 0, 0)))
        path = self.folder / "Блоки.3DM"
        self.assertTrue(doc.Write(str(path), 8))
        mesh = trimesh.Trimesh(*read_model(path))
        self.assertTrue(mesh.is_volume)
        np.testing.assert_allclose(mesh.extents, [170, 60, 70], atol=.1)
        self.assertAlmostEqual(mesh.volume / (2 * np.pi * (30**2 - 15**2) * 70), 1., places=3)

    def test_empty_rhino_file_reports_missing_surfaces(self):
        doc = rhino.File3dm()
        doc.Objects.AddPoint(0, 0, 0)
        path = self.folder / "Оси.3dm"
        self.assertTrue(doc.Write(str(path), 8))
        with self.assertRaisesRegex(ValueError, "поверхност"):
            read_model(path)
