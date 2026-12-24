"""Neutral procedural geometry and hand-authored 3MF packages."""
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from dataclasses import replace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import Part, primitive, merge_objects, read_model, world_vertices
from model_3mf import CORE, PRODUCTION

MESH = '<object id="1"><mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="1"/></vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object>'


def document(resources, build='', unit='millimeter', attrs=''):
    return f'<model xmlns="{CORE}" xmlns:p="{PRODUCTION}" unit="{unit}" {attrs}><resources>{resources}</resources><build>{build}</build></model>'


class PlateFormats(unittest.TestCase):
    def read(self, contents):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'neutral.3mf'
            with ZipFile(path, 'w') as archive:
                archive.writestr('_rels/.rels', '<Relationships><Relationship Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" Target="/3D/3dmodel.model"/></Relationships>')
                for name, data in contents.items():
                    archive.writestr(name, data)
            return read_model(path)

    def test_3mf_units_build_and_nested_transforms(self):
        assembly = '<object id="2"><components><component objectid="1" transform="1 0 0 0 1 0 0 0 1 2 0 0"/></components></object>'
        build = '<item objectid="2" transform="0 1 0 -1 0 0 0 0 1 0 3 0"/><item objectid="1" transform="1 0 0 0 1 0 0 0 1 10 0 0"/>'
        vertices, faces = self.read({'3D/3dmodel.model': document(MESH+assembly, build, 'inch')})
        self.assertEqual(len(faces), 2)
        np.testing.assert_allclose(np.ptp(vertices, axis=0), [12*25.4, 6*25.4, 25.4])
        # The first triangle's unit X edge rotates onto +Y, including nested translation.
        np.testing.assert_allclose(vertices[faces[0, 1]]-vertices[faces[0, 0]], [0, 25.4, 0])

    def test_production_components_namespaced_ids_and_paths(self):
        assembly = '<object id="1"><components><component objectid="1" p:path="Objects/part.model" transform="1 0 0 0 1 0 0 0 1 5 0 0"/><component objectid="1" p:path="/3D/Objects/other.model"/></components></object>'
        other = MESH.replace('x="1"', 'x="2"')
        vertices, faces = self.read({'3D/3dmodel.model': document(assembly, '<item objectid="1"/>', attrs='requiredextensions="p"'), '3D/Objects/part.model': document(MESH), '3D/Objects/other.model': document(other)})
        self.assertEqual(len(faces), 2)
        np.testing.assert_allclose(np.ptp(vertices, axis=0), [6, 1, 1])

    def test_reject_unsupported_extensions_cycles_missing_external_and_malformed(self):
        cases = [
            document(MESH, '<item objectid="1"/>', attrs='xmlns:x="urn:unsupported" requiredextensions="x"'),
            document('<object id="1"><components><component objectid="1"/></components></object>', '<item objectid="1"/>'),
            document(MESH, '<item objectid="2"/>'),
            document(MESH, '<item objectid="1" p:path="https://example.com/model"/>'),
            document(MESH, '<item objectid="1" transform="1 2 3"/>'),
            document(MESH.replace('v3="2"', 'v3="9"'), '<item objectid="1"/>'),
            document(MESH, '<item objectid="1"/>', unit='yard'),
            '<not-xml',
        ]
        for xml in cases:
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                self.read({'3D/3dmodel.model': xml})

    def test_lazy_package_reads_and_one_xml_pass_per_used_document(self):
        from io import BytesIO
        from unittest.mock import patch
        import model_3mf
        assembly = '<object id="1"><components><component objectid="1" p:path="Objects/part.model" xmlns:m="urn:metadata" m:label="optional"/></components></object>'
        build = '<item objectid="1" xmlns:m="urn:metadata" m:uuid="a"/><item objectid="1" transform="1 0 0 0 1 0 0 0 1 10 0 0"/>'
        with BytesIO() as data:
            with ZipFile(data, 'w') as archive:
                archive.writestr('_rels/.rels', '<Relationships><Relationship Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" Target="/3D/3dmodel.model"/></Relationships>')
                archive.writestr('3D/3dmodel.model', document(assembly, build))
                archive.writestr('3D/Objects/part.model', document(MESH))
                archive.writestr('3D/unused.model', '<malformed-unused')
            data.seek(0)
            reads = []
            original_read = ZipFile.read
            def read(archive, member, *args, **kwargs):
                reads.append(member.filename if hasattr(member, 'filename') else member)
                return original_read(archive, member, *args, **kwargs)
            with patch.object(ZipFile, 'read', read), patch.object(model_3mf.ET, 'iterparse', wraps=model_3mf.ET.iterparse) as parse, patch.object(model_3mf.trimesh, 'Trimesh', wraps=model_3mf.trimesh.Trimesh) as mesh:
                geometry = model_3mf.load_geometry(data)
                self.assertEqual(parse.call_count, 3)
                # The repeated assembly reuses parsed base geometry; copies are per instance.
                self.assertEqual(mesh.call_count, 1)
            self.assertEqual(len(geometry.faces), 2)
            self.assertEqual(reads, ['_rels/.rels', '3D/3dmodel.model', '3D/Objects/part.model'])

    def test_empty_assemblies_fail_and_references_are_bounded(self):
        from unittest.mock import patch
        import model_3mf
        with self.assertRaisesRegex(ValueError, 'пустой список'):
            self.read({'3D/3dmodel.model': document('<object id="1"><components/></object>', '<item objectid="1"/>')})
        repeated = '<item objectid="1"/>' * 4
        with patch.object(model_3mf, 'REFERENCE_LIMIT', 3), self.assertRaisesRegex(ValueError, 'слишком много'):
            self.read({'3D/3dmodel.model': document(MESH, repeated)})

    def test_mirrored_build_keeps_winding(self):
        vertices, faces = self.read({'3D/3dmodel.model': document(MESH, '<item objectid="1" transform="-1 0 0 0 1 0 0 0 1 0 0 0"/>')})
        triangle = vertices[faces[0]]
        self.assertLess(np.cross(triangle[1]-triangle[0], triangle[2]-triangle[0])[1], 0)

    def test_merge_placement_and_barycentric_marks_through_reordered_faces(self):
        left = replace(primitive('cube', [2, 3, 4]), xy=(-15, 3), bottom=7)
        middle = primitive('sphere', [2, 2, 2])
        right = replace(primitive('cylinder', [4, 6, 8]).mirror(0).transform([15, 25, 35], [90, 110, 120], [13, -7]), bottom=2)
        parts = [left, middle, right]
        counts = [len(p.faces) for p in parts]
        marks = [[0, .2, .3], [counts[0]+2, .1, .7], [sum(counts[:2])+3, .5, .2]]
        def point(parts, mark):
            face, u, v = mark
            for part in parts:
                if face < len(part.faces):
                    tri = world_vertices(part)[part.faces[face]]
                    return tri[0]*(1-u-v)+tri[1]*u+tri[2]*v
                face -= len(part.faces)
        merged, selected, (points, drains) = merge_objects(parts, {left.id, right.id}, marks, marks)
        self.assertEqual(len(merged), 2)
        self.assertEqual(selected, merged[0].id)
        self.assertEqual(points, drains)
        for before in marks:
            after = next(mark for mark in points if mark[1:] == before[1:])
            np.testing.assert_allclose(point(parts, before), point(merged, after), atol=2e-6)
        np.testing.assert_allclose(world_vertices(merged[0]), np.concatenate([world_vertices(left), world_vertices(right)]), atol=2e-6)

    def test_primitives_exact_sizes_closed_and_invalid(self):
        for kind in ('cube', 'cylinder', 'sphere', 'cone'):
            part = primitive(kind, [12, 17, 23])
            np.testing.assert_allclose(part.size, [12, 17, 23])
            import trimesh
            self.assertTrue(trimesh.Trimesh(part.xyz, part.faces, process=False).is_watertight)
        for kind, dimensions in [('unknown', [1, 2, 3]), ('cube', [0, 2, 3]), ('cube', [float('nan'), 2, 3]), ('cube', [1, 2])]:
            with self.assertRaises(ValueError):
                primitive(kind, dimensions)

try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None


@unittest.skipIf(desktop is None, 'GTK/WebKit desktop bindings unavailable')
class PlateFormatsHistory(unittest.TestCase):
    def test_add_rename_merge_undo_redo_marks_and_selection(self):
        from collections import deque
        from unittest.mock import MagicMock, patch
        first = primitive('cube', [2, 2, 2])
        second = replace(primitive('cylinder', [2, 2, 3]), xy=(10, 0), bottom=4)
        for cmd, selected, extra in [('add_primitive', [], dict(kind='sphere', dimensions=[3, 4, 5])), ('rename', [first.id], dict(name='Новое название')), ('merge_objects', [first.id, second.id], {})]:
            with (self.subTest(cmd=cmd), patch.object(desktop.resin, 'contact_file', return_value=Path('neutral')),
                  patch.object(desktop.GLib, 'idle_add', side_effect=lambda func, *args: func(*args)),
                  patch.object(desktop.threading, 'Thread', side_effect=lambda target, **_: MagicMock(start=target))):
                editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
                editor.parts = [first, second]
                editor.selected = first.id
                editor.printer = 'mars5-ultra'
                editor.undo_stack = deque(maxlen=20)
                editor.redo_stack = deque(maxlen=20)
                editor.closed, editor.layer_preview = False, None
                editor.model = editor.scene = editor.result = editor.support_mesh = None
                editor.post_message = MagicMock()
                marks = [[0, .2, .3], [len(first.faces)+2, .1, .6]]
                editor.edit_plate(dict(cmd=cmd, selection=selected, points=marks, drains=marks, **extra))
                changed = editor.parts
                response = editor.post_message.call_args.args[0]
                self.assertEqual(len(editor.undo_stack), 1)
                editor.edit_plate(dict(cmd='undo_plate', selection=response['selection'], points=response['carryPoints'], drains=response['carryDrains']))
                self.assertEqual([p.id for p in editor.parts], [first.id, second.id])
                self.assertEqual(editor.parts[0].name, first.name)
                restored = editor.post_message.call_args.args[0]
                self.assertEqual(restored['carryPoints'], marks)
                self.assertEqual(restored['carryDrains'], marks)
                editor.edit_plate(dict(cmd='redo_plate', selection=restored['selection'], points=marks, drains=marks))
                self.assertEqual([p.id for p in editor.parts], [p.id for p in changed])
                redo = editor.post_message.call_args.args[0]
                self.assertEqual(redo['selection'], response['selection'])
                self.assertEqual(redo['carryPoints'], response['carryPoints'])
                self.assertEqual(redo['carryDrains'], response['carryDrains'])


if __name__ == '__main__':
    unittest.main()
