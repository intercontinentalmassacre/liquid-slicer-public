"""An imported mesh remains a recoverable, unmirrored construction base."""
from dataclasses import replace
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from build_plate import construction_mesh, mesh_history_base, primitive
import project_file
from tests.test_project_file import ProjectFileTests


class MeshHistoryTests(unittest.TestCase):
    def test_base_unmirrors_and_shares_unmirrored_storage(self):
        part=primitive('cube',[3,4,5])
        base=mesh_history_base(part)
        self.assertIs(base.history.source[0],part.original)
        self.assertIs(base.history.source[1],part.faces)
        for mirrored in (part.mirror(0),part.mirror(0).mirror(1)):
            vertices,faces=construction_mesh(mirrored)
            np.testing.assert_array_equal(vertices,part.original)
            np.testing.assert_array_equal(faces,part.faces)
            base=mesh_history_base(mirrored)
            self.assertEqual(base.history.steps,({'operation':'mesh'},))
            np.testing.assert_array_equal(base.history.source[0],part.original)
            np.testing.assert_array_equal(base.history.source[1],part.faces)
            again=base.mirror(2)
            self.assertIs(again.history.source[0],base.history.source[0])
            self.assertIs(again.history.source[1],base.history.source[1])
            self.assertEqual(again.history.tip,0)

    def test_project_source_roundtrip_and_integrity(self):
        fixture=ProjectFileTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        part=mesh_history_base(fixture.parts[0].mirror(1))
        duplicate=replace(part,id='copy',xy=(20,0))
        project_file.save(fixture.path,[part,duplicate],{**fixture.message,'points':[],'drains':[]})
        with ZipFile(fixture.path) as archive:
            data=json.loads(archive.read('project.json'))
            files={name:archive.read(name) for name in archive.namelist()}
        self.assertEqual(data['version'],15)
        self.assertTrue(data['parts'][0]['sourceMesh'])
        self.assertIn('0.source.vertices',files)
        self.assertIn('0.source.faces',files)
        loaded,_,_=project_file.load(fixture.path)
        for got in loaded:
            np.testing.assert_array_equal(got.history.source[0],part.history.source[0])
            np.testing.assert_array_equal(got.history.source[1],part.history.source[1])
            self.assertEqual(got.history.tip,0)
        files['0.source.faces']=np.array([[99999,0,1]],dtype='<u4').tobytes()
        with ZipFile(fixture.path,'w',compression=ZIP_DEFLATED) as archive:
            for name,contents in files.items():archive.writestr(name,contents)
        with self.assertRaises(ValueError):
            project_file.load(fixture.path)

    def test_edge_step_uses_version_15_even_with_sketch_base(self):
        from edge_reference import capture_edge
        from tests.test_cad_features import feature
        fixture=ProjectFileTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        part=fixture.parts[0]
        ref=None
        for face in range(len(part.faces)):
            for edge in range(3):
                try:
                    ref=capture_edge(part.original,part.faces,face,edge)
                    break
                except ValueError:
                    continue
            if ref is not None:
                break
        self.assertIsNotNone(ref)
        steps=[feature(),dict(operation="chamfer",size=.1,scale=[100,100,100],edge=ref)]
        part=part.with_features(steps,1)
        project_file.save(fixture.path,[part],{**fixture.message,'points':[],'drains':[]})
        with ZipFile(fixture.path) as archive:
            data=json.loads(archive.read('project.json'))
            self.assertEqual(data['version'],15)
            self.assertNotIn('0.source.vertices',archive.namelist())
        loaded,_,_=project_file.load(fixture.path)
        self.assertEqual(loaded[0].history.steps[1]['operation'],'chamfer')
        self.assertIsNone(loaded[0].history.source)

    def test_source_validation(self):
        part=primitive('cube',[1,1,1])
        invalid=[(np.array([[np.nan,0,0]]),np.array([[0,0,0]])),
                 (np.zeros((1,3)),np.array([[0,0,-1]])),
                 (np.zeros((1,3)),np.array([[0,0,1]])),
                 (np.zeros((1,3)),np.array([[0.,0.,0.]]))]
        for source in invalid:
            with self.subTest(source=source),self.assertRaises(ValueError):
                part.with_features([{'operation':'mesh'}],0,source)

if __name__=='__main__': unittest.main()
