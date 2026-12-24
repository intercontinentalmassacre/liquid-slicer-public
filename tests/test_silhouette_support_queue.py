from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import manifold3d as mf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import ArrangementError, Part, check_layout, primitive
from fleet_queue import Queue
from virtual_plates import arrange_plates, arrange_selection
import support_file


class LayoutAndSupports(unittest.TestCase):
    def test_concave_parts_fit_on_one_plate_with_clearance(self):
        outline = mf.CrossSection([[(0,0), (22,0), (22,5), (5,5), (5,22), (0,22)]])
        mesh = outline.extrude(2).to_mesh()
        first = Part.load("L", mesh.vert_properties, mesh.tri_verts)
        other = replace(first, id="second").transform((0,0,180), first.scale, first.xy)
        bed = (29,25,30)
        self.assertEqual(len(arrange_plates([first,other], bed)), 2)
        packed, = arrange_plates([first,other], bed, options={"layoutShape":1, "layoutGap":1})
        check_layout(packed, bed)
        self.assertEqual(len(arrange_plates([first,other], bed, options={"layoutShape":1, "layoutGap":9})), 2)

    def test_large_recess_accepts_insert_with_larger_projected_area(self):
        section = mf.CrossSection([[(0,0), (110,0), (110,6), (6,6), (6,70), (0,70)]])
        mesh = section.extrude(2).to_mesh()
        part = Part.load("L", mesh.vert_properties, mesh.tri_verts)
        insert = primitive("cube", [75,45,2])
        packed, = arrange_plates([insert, part], (153.36,77.76,165), options={"layoutShape":1,"layoutGap":2})
        check_layout(packed, (153.36,77.76,165))

    def test_selected_layout_uses_fixed_model_hole_in_silhouette_mode(self):
        ring = mf.CrossSection.square((20, 20), True) - mf.CrossSection.square((12, 12), True)
        mesh = ring.extrude(2).to_mesh()
        fixed = Part.load("Ring", mesh.vert_properties, mesh.tri_verts)
        insert = replace(primitive("cube", [6, 6, 2]), xy=(18, 8))
        bed = (20, 20, 10)
        with self.assertRaises(ArrangementError):
            arrange_selection([fixed, insert], bed, [insert.id], options={"layoutGap": 2})
        unchanged, packed = arrange_selection(
            [fixed, insert], bed, [insert.id], options={"layoutGap": 2, "layoutShape": 1})
        self.assertIs(unchanged, fixed)
        self.assertEqual(packed.xy, (0., 0.))

    def test_support_file_rebinds_mirrored_model_and_preserves_other_anchors(self):
        first = primitive("cube", [6,5,4])
        other = replace(first, id="other")
        prepared = first.mirror(1).transform((20,0,10),(80,100,100),(21,2))
        mark = [0,.2,.5,.5]
        link = dict(kind="branch",source=[1,.2,.2],target=mark[:3],targetAt=.6)
        marks = ([mark, [12,0,0]], [], [link])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "part.liquidsupports")
            support_file.save(path,[prepared,other],prepared,marks[0],marks[2],
                              shape={"supportStyle":"tree", "bracing":1}, model="mars5-ultra")
            self.assertNotIn("vertices",path.read_text())
            parts, shape, restored = support_file.load(path,[other,first],first,([[0,0,0]], [], []),
                                                      model="mars5-ultra")
            self.assertEqual(parts[1].angles,prepared.angles)
            self.assertEqual(parts[1].mirrored,prepared.mirrored)
            self.assertEqual(parts[1].xy,first.xy)
            self.assertEqual(restored[0], [[0,0,0],[12,.2,.5,.5]])
            self.assertEqual(restored[2][0]["target"],[12,.2,.5])
            self.assertEqual(shape["supportStyle"], "tree")
            with self.assertRaisesRegex(ValueError,"Геометрия"):
                support_file.load(path, parts, primitive("cube",[5,5,5]), marks)

    def test_support_file_keeps_local_stem_diameter(self):
        part = primitive("cube", [6, 5, 4])
        mark = [0, .2, .5, 0, 0, 0, 0, 0, 2.8]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "part.liquidsupports")
            support_file.save(path, [part], part, [mark], [])
            self.assertEqual(json.loads(path.read_text())["version"], 2)
            _, _, marks = support_file.load(path, [part], part, ([], [], []))
            self.assertEqual(marks[0], [mark])


class FleetTest(unittest.TestCase):
    def test_dispatch_uses_physical_target_material_group_and_upload_receipt(self):
        with tempfile.TemporaryDirectory() as folder, patch("fleet_queue.run_job"):
            q = Queue(Path(folder)/"spool")
            a,b = "127.0.0.10","127.0.0.11"
            model = "mars5-ultra"
            q.register(a,model,"A","Main")
            q.register(b,model,"B","Main")
            source = Path(folder,"slice.ctb")
            source.write_bytes(b"original")
            for material, pool, pin in [("A","other",""),("A","Main",b),("A","Main",""),("B","Main",b),("A","Main","")]:
                q.enqueue(source,model,material,pool,pin)
            source.write_bytes(b"replaced")
            sent=[]
            states={a:"idle",b:"busy"}
            active_files={}
            def probe(d):
                ip=d["ip"]
                return "board-" + ip, states[ip], active_files.get(ip)
            def upload(args,_report):
                self.assertEqual(args[1].read_bytes(), b"original")
                sent.append(args[2])
            q.poll(probe, upload)
            self.assertEqual(sent,[a])
            q.poll(probe, upload)
            self.assertEqual(sent,[a])
            states[a],states[b]="printing","idle"
            active_files[a]=q.list()[1][2]["file"]
            q.poll(probe,upload)
            states[a]="idle"
            q.poll(probe,upload)
            q.poll(probe,upload)
            self.assertEqual(sent,[a,b,a])
            self.assertEqual([j["state"] for j in q.list()[1]],["waiting","waiting","done","sent","sent"])
            with self.assertRaises(ValueError):
                q.unregister(a)
            # A crash after assignment needs an operator's receipt check before retry.
            with q.database() as db:
                db.execute("UPDATE jobs SET state='sending' WHERE device=?", (a,))
            q.poll(probe,upload)
            self.assertEqual(sent,[a,b,a])
            self.assertEqual(q.list()[1][-1]["state"],"check")
