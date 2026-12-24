"""Keep the interactive mesh preview in the same frame as the committed plate."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
from build_plate import Part


@unittest.skipUnless(shutil.which("node"), "Node.js is needed to run the interactive preview")
class MouseTransform(unittest.TestCase):
    def test_face_alignment_matches_world_normals_without_moving_the_part(self):
        vertices = np.array([[0, 0, 0], [1, 4, 0], [-3, 2, 1], [1, 2, 7]], dtype=float)
        mesh = Part.load("test", vertices, np.array([[0, 1, 2], [1, 2, 3]]))
        part = mesh.mirror(0).transform((17, -29, 31), (81, 64, 152), (17, -7))
        target = mesh.transform((35, -10, 52), (120, 35, 75), (-15, 2)).face_normal(1)
        for normal in (target, -part.face_normal(0)):
            changed = part.align_normal(part.face_normal(0), normal)
            np.testing.assert_allclose(changed.face_normal(0), normal, atol=1e-10)
            self.assertEqual(changed.xy, part.xy)
            self.assertEqual(changed.bottom, part.bottom)
            self.assertEqual(changed.scale, part.scale)
            self.assertIs(changed.faces, part.faces)
        self.assertIs(part.align_normal(target, target), part)

    def test_preview_matches_commit_for_an_asymmetric_already_rotated_part(self):
        original = np.array([[0, 0, 0], [1, 4, 0], [-3, 2, 1], [1, 2, 7]], dtype=float)
        mesh = Part.load("test", original, np.array([[0, 1, 2], [1, 2, 3]]))
        part = mesh.transform((17, -29, 31), (81, 64, 152), (17, -7))
        offset = np.array([5, -3])
        floor = -9
        center = np.array([*(part.xy - offset), floor + part.size[2]/2])
        source = (ROOT / "desktop/transform.js").read_text() + """
const [original,center,part,pose] = JSON.parse(require('fs').readFileSync(0,'utf8'));
const vertices = Float32Array.from(original);
poseVertices(vertices, original, center, part, pose);
process.stdout.write(JSON.stringify(Array.from(vertices)));
"""
        for angles, scale in [(part.angles, part.scale), (part.angles, (81, 93, 152)), ((86, -67, 42), (142, 54, 119)), ((0, 0, 0), 172)]:
            pose = dict(angles=angles, scale=scale, xy=(8, 12))
            data = [(part.xyz+center).flatten().tolist(), center.tolist(),
                    dict(xy=part.xy, angles=part.angles, scale=part.scale, size=part.size), pose]
            raw = subprocess.check_output(["node", "-e", source], input=json.dumps(data), text=True)
            preview = np.array(json.loads(raw)).reshape(-1, 3)
            committed = part.transform(**pose)
            position = [*(committed.xy-offset), floor+committed.size[2]/2]
            np.testing.assert_allclose(preview, committed.xyz+position, atol=5e-6)

    def test_ring_rotations_use_plate_axes_after_previous_rotations(self):
        from trimesh.transformations import euler_matrix, rotation_matrix
        source = (ROOT / "desktop/transform.js").read_text() + (ROOT / "desktop/rotation-rings.js").read_text()
        cases = [(angles, axis, delta) for angles in [(32, 79, -41), (22, 90, 47), (12, -90, -80)]
                 for axis in range(3) for delta in [-.45, .9]]
        program = source + """
const cases=JSON.parse(require('fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(cases.map(args=>rotatePlateAxis(...args))));
"""
        raw = subprocess.check_output(["node", "-e", program], input=json.dumps(cases), text=True)
        for (angles, axis, delta), result in zip(cases, json.loads(raw)):
            expected = rotation_matrix(delta, np.eye(3)[axis]) @ euler_matrix(*np.radians(angles))
            np.testing.assert_allclose(euler_matrix(*np.radians(result)), expected, atol=1e-8)

    def test_overlapping_edge_on_rings_pick_the_front_arc(self):
        source = (ROOT / "desktop/rotation-rings.js").read_text() + """
const stub={classList:{toggle(){}},setAttribute(){},querySelector(){return this;}};
const rings=rotationGizmo({children:[stub,stub,stub]});
rings.draw(p=>[3*p[0],-3*p[1],p[2]],[0,0,0],[10,10,10]);
const hit=rings.pick([0,0]);
const g={at:[0,0],ring:hit.ring,startTheta:hit.theta};
console.log(JSON.stringify([hit.ring.axis,hit.depth,ringDragAngle(g,[20,0])]));
"""
        axis, depth, radians = json.loads(subprocess.check_output(["node", "-e", source], text=True))
        self.assertEqual(axis, 1)
        self.assertGreater(depth, 70)
        self.assertAlmostEqual(radians, 20/77)

    def test_group_preview_matches_committed_mesh_and_remains_editable(self):
        from build_plate import transform_group
        original = np.array([[1, -4, 0], [7, 1, 0], [0, 3, 2], [-1, 2, 8]], dtype=float)
        faces = np.array([[0, 1, 2], [1, 3, 2]])
        parts = [Part.load("a", original, faces).transform((17, -25, 33), (73, 104, 202), (-8, 1)),
                 Part.load("b", original, faces).mirror(1).transform((10, 43, 67), 85, (12, -4))]
        source = (ROOT / "desktop/transform.js").read_text() + (ROOT / "desktop/group-transform.js").read_text() + """
const {parts,meshes,angles,scale,delta}=JSON.parse(require('fs').readFileSync(0,'utf8'));
const frame=selectionFrame(parts),center=[...frame.xy,frame.bottom+frame.size[2]/2];
const members=meshes.map(v=>({vertices:Float32Array.from(v),original:Float32Array.from(v)}));
previewGroup(members,center,frame,{angles,scale,xy:frame.xy.map((n,i)=>n+delta[i])});
console.log(JSON.stringify(members.map(p=>Array.from(p.vertices))));
"""
        def world(p):
            return p.xyz + np.array([*p.xy, p.bottom+p.size[2]/2])
        for angles, scale, delta in [((0, 39, 0), (100, 100, 100), (0, 0)),
                                     ((0, 0, 0), (162, 100, 100), (0, 0)),
                                     ((44, 0, 0), (100, 100, 100), (0, 0)),
                                     ((0, 0, 0), (84, 84, 84), (3, -5))]:
            data = dict(parts=[dict(size=p.size, xy=p.xy, bottom=p.bottom) for p in parts],
                        meshes=[world(p).flatten().tolist() for p in parts], angles=angles, scale=scale, delta=delta)
            previews = json.loads(subprocess.check_output(["node", "-e", source], input=json.dumps(data), text=True))
            parts = transform_group(parts, delta, angles, scale)
            self.assertAlmostEqual(min(p.bottom for p in parts), 0)
            for p, preview in zip(parts, previews):
                np.testing.assert_allclose(np.reshape(preview, (-1, 3)), world(p), atol=5e-6)
                np.testing.assert_allclose(p.transform(p.angles, p.scale, p.xy).xyz, p.xyz, atol=5e-6)
