"""Tip changes rebuild only a prefix and preserve the complete editable history."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
import numpy as np
import trimesh
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from build_plate import Part
from cad_features import build_features
from feature_editor import construction_origin, edit_extrusion, remove_feature, set_feature_tip
from tests.test_cad_features import circular_pattern, feature, linear_pattern


class FeatureTipTests(unittest.TestCase):
    def setUp(self):
        self.steps=[feature(), feature(operation='union',u=8,width=10),
                    feature(operation='difference',u=2,width=2,height=2,offset=-1,depth=8)]
        v,f=build_features(self.steps)
        self.part=replace(Part.load('Test',v,f),xy=(12.,-8.),bottom=3.).with_features(self.steps)
        self.part=self.part.transform((20,30,40),(120,80,140),self.part.xy).mirror(1)

    def set_tip(self,part,tip):
        return set_feature_tip([part],[part],dict(part=part.id,tip=tip))[0][0]

    def test_tangent_plane_history_references_follow_edits(self):
        base = self.set_tip(self.part, 0)
        frame = dict(origin=[0., 0., 6.], x=[1., 0., 0.], normal=[0., 0., 1.])
        datum = dict(operation="tangentPlane", frame=frame)
        with_plane = edit_extrusion([base], [base], dict(part=base.id, feature=datum))[0][0]
        sketch = feature(plane="face", frame=frame, planeFeature=1, operation="union", width=2, height=2, depth=2)
        body = edit_extrusion([with_plane], [with_plane], dict(part=base.id, feature=sketch))[0][0]
        with self.assertRaisesRegex(ValueError, "используется"):
            remove_feature([body], [body], dict(part=body.id, index=1))
        moved = dict(frame, origin=[1., 0., 6.])
        changed = edit_extrusion([body], [body], dict(part=body.id, index=1,
                                 feature=dict(operation="tangentPlane", frame=moved)))[0][0]
        self.assertEqual(changed.history.steps[2]["frame"], moved)
        early = self.set_tip(changed, 0)
        inserted = edit_extrusion([early], [early], dict(part=body.id, feature=datum))[0][0]
        self.assertEqual(inserted.history.steps[3]["planeFeature"], 2)
        removed = remove_feature([inserted], [inserted], dict(part=body.id, index=1))[0][0]
        self.assertEqual(removed.history.steps[2]["planeFeature"], 1)

    def test_attached_cylinder_and_sketch_references_survive_history_insert_remove(self):
        def append(part, step):
            return edit_extrusion([part], [part], dict(part=part.id, feature=step))[0][0]

        plate = self.set_tip(self.part, 0)
        boss = append(plate, feature(operation="union", shape="circle", width=8, offset=4, depth=10))
        frame = dict(origin=[4., 0., 10.], x=[0., 0., 1.], normal=[1., 0., 0.])
        datum = append(boss, dict(operation="tangentPlane", frame=frame))
        self.assertEqual(datum.history.steps[2]["attachment"]["cylinderFeature"], 1)
        cut = append(datum, feature(plane="face", frame=frame, planeFeature=2, operation="difference",
                                    width=2, height=2, depth=-2))
        with self.assertRaisesRegex(ValueError, "касательной плоскостью"):
            remove_feature([cut], [cut], dict(part=cut.id, index=1))

        earlier = self.set_tip(cut, 0)
        inserted = append(earlier, dict(operation="tangentPlane", frame=frame))
        self.assertNotIn("attachment", inserted.history.steps[1])
        self.assertEqual(inserted.history.steps[3]["attachment"]["cylinderFeature"], 2)
        self.assertEqual(inserted.history.steps[4]["planeFeature"], 3)
        restored = remove_feature([inserted], [inserted], dict(part=inserted.id, index=1))[0][0]
        self.assertEqual(restored.history.steps[2]["attachment"]["cylinderFeature"], 1)
        self.assertEqual(restored.history.steps[3]["planeFeature"], 2)
        self.assertEqual(cut.history.steps[2]["attachment"]["cylinderFeature"], 1)

    def test_imported_mesh_gets_rebuildable_history(self):
        imported = replace(self.part, history=None)
        anchor = construction_origin(imported)
        cut = feature(operation="difference", width=2, height=2, offset=-1, depth=8)
        edited = edit_extrusion([imported], [imported], dict(part=imported.id, feature=cut))[0][0]
        self.assertEqual(edited.history.steps[0], {"operation": "mesh"})
        self.assertEqual(edited.history.tip, 1)
        np.testing.assert_allclose(construction_origin(edited), anchor, atol=1e-6)
        restored = self.set_tip(edited, 0)
        np.testing.assert_allclose(restored.original, imported.original)
        rebuilt = self.set_tip(restored, 1)
        np.testing.assert_allclose(rebuilt.original, edited.original)

    def test_round_trip_prefix_and_origin_with_pose_and_mirror(self):
        original=self.part
        anchor=construction_origin(original)
        early=self.set_tip(original,0)
        self.assertEqual(early.history.tip,0)
        self.assertEqual(len(early.history.steps),3)
        np.testing.assert_allclose(construction_origin(early),anchor,atol=1e-6)
        full=self.set_tip(early,2)
        self.assertEqual(full.history.tip,2)
        np.testing.assert_allclose(construction_origin(full),anchor,atol=1e-6)
        np.testing.assert_allclose(full.original,original.original,atol=1e-10)
        np.testing.assert_array_equal(full.faces,original.faces)
        self.assertEqual(original.history.tip,2)

    def test_direct_mesh_edit_does_not_replay_stale_sketches(self):
        source = self.part
        renamed = replace(source, name="Кронштейн")
        self.assertIs(renamed.history, source.history)
        rewritten = replace(renamed, faces=renamed.faces.copy())
        self.assertIsNone(rewritten.history)
        self.assertEqual(len(source.history.steps), 3)

    def test_insert_after_early_tip_keeps_later_steps(self):
        early=self.set_tip(self.part,0)
        added=feature(operation='union',u=-8,width=8)
        result=edit_extrusion([early],[early],dict(part=early.id,index=None,feature=added))[0][0]
        self.assertEqual(result.history.tip,1)
        self.assertEqual(len(result.history.steps),4)
        self.assertEqual(result.history.steps[2:],early.history.steps[1:])
        self.assertEqual(self.set_tip(result,3).history.tip,3)

    def test_remove_before_and_after_tip_preserves_remaining_steps(self):
        part = self.part
        removed = remove_feature([part], [part], dict(part=part.id,index=1))[0][0]
        self.assertEqual(removed.history.tip,1)
        self.assertEqual(removed.history.steps,(part.history.steps[0],part.history.steps[2]))
        self.assertEqual(removed.history.steps[-1]["operation"],"difference")
        edited = edit_extrusion([removed],[removed],dict(part=removed.id,index=1,
            feature=dict(removed.history.steps[1],width=3)))[0][0]
        self.assertEqual(edited.history.steps[1]["width"],3)
        early = self.set_tip(part,0)
        removed = remove_feature([early], [early], dict(part=early.id,index=2))[0][0]
        self.assertEqual(removed.history.tip,0)
        self.assertEqual(removed.history.steps,early.history.steps[:2])
        np.testing.assert_array_equal(removed.original,early.original)
        for index in (0,-1,3,None,True):
            with self.subTest(index=index), self.assertRaises(ValueError):
                remove_feature([part],[part],dict(part=part.id,index=index))

    def test_linear_pattern_edit_and_source_remapping_across_inactive_history(self):
        original = self.part
        pattern = linear_pattern(sourceFeature=2, count=2)
        patterned = edit_extrusion([original], [original], dict(part=original.id, feature=pattern))[0][0]
        self.assertEqual(patterned.history.steps[3], pattern)
        large_pattern = dict(pattern, count=3)
        changed = edit_extrusion([patterned], [patterned],
                                 dict(part=patterned.id, index=3, feature=large_pattern))[0][0]
        volume = lambda part: trimesh.Trimesh(part.original, part.faces, process=False).volume
        self.assertLess(volume(changed), volume(patterned))
        wider_hole = dict(changed.history.steps[2], width=3)
        widened = edit_extrusion([changed], [changed],
                                 dict(part=changed.id, index=2, feature=wider_hole))[0][0]
        self.assertLess(volume(widened), volume(changed))
        early = self.set_tip(changed, 0)
        with self.assertRaisesRegex(ValueError, "используется массивом"):
            remove_feature([early], [early], dict(part=early.id, index=2))
        with self.assertRaisesRegex(ValueError, "предыдущую операцию вычитания"):
            edit_extrusion([early], [early], dict(part=early.id, index=2, feature=dict(wider_hole, operation="union")))
        # Insert before the source and verify the dormant pattern still replays the same cut.
        added = feature(operation="union", u=-8., width=8.)
        inserted = edit_extrusion([early], [early], dict(part=early.id, feature=added))[0][0]
        self.assertEqual(inserted.history.steps[4]["sourceFeature"], 3)
        self.assertEqual(self.set_tip(inserted, 4).history.tip, 4)
        restored = remove_feature([inserted], [inserted], dict(part=inserted.id, index=1))[0][0]
        self.assertEqual(restored.history.steps, changed.history.steps)

    def test_circular_pattern_replays_source_edits_and_remaps_inactive_history(self):
        original = self.part
        pattern = circular_pattern(sourceFeature=2, count=2)
        patterned = edit_extrusion([original], [original], dict(part=original.id, feature=pattern))[0][0]
        self.assertEqual(patterned.history.steps[3], pattern)
        updated = dict(pattern, count=4)
        edited = edit_extrusion([patterned], [patterned], dict(part=patterned.id, index=3, feature=updated))[0][0]
        widened = dict(edited.history.steps[2], width=3.)
        changed = edit_extrusion([edited], [edited], dict(part=edited.id, index=2, feature=widened))[0][0]
        volume = lambda part: abs(trimesh.Trimesh(part.original, part.faces, process=False).volume)
        self.assertLess(volume(edited), volume(patterned))
        self.assertLess(volume(changed), volume(edited))

        early = self.set_tip(changed, 0)
        with self.assertRaisesRegex(ValueError, "используется массивом"):
            remove_feature([early], [early], dict(part=early.id, index=2))
        added = feature(operation="union", u=-8., width=8.)
        inserted = edit_extrusion([early], [early], dict(part=early.id, feature=added))[0][0]
        self.assertEqual(inserted.history.steps[4]["sourceFeature"], 3)
        restored = remove_feature([inserted], [inserted], dict(part=inserted.id, index=1))[0][0]
        self.assertEqual(restored.history.steps, changed.history.steps)

    def test_remove_failure_leaves_source_untouched(self):
        # Removing the bridge makes the subsequent intersection empty.
        steps = [feature(width=10),feature(operation="union",u=9,width=10),
                 feature(operation="intersection",u=9,width=4,height=4)]
        vertices,faces=build_features(steps)
        part=Part.load("bridge",vertices,faces).with_features(steps)
        with self.assertRaises(ValueError):
            remove_feature([part],[part],dict(part=part.id,index=1))
        self.assertEqual(part.history.tip,2)
        self.assertEqual(len(part.history.steps),3)

    def test_invalid_tip_is_rejected_without_mutating_source(self):
        for tip in (-1,3,None,True,1.0):
            with self.subTest(tip=tip), self.assertRaises(ValueError):
                self.set_tip(self.part,tip)
        self.assertEqual(self.part.history.tip,2)

if __name__=='__main__': unittest.main()
