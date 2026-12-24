import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import combined, direction_basis, primitive, world_vertices
import resin_editor as editor
from support_links import checked_links, engine_links
from surface_transfer import mirror_marks, replacement, replacement_marks, symmetry_planes, triangles


class SurfaceTransfer(unittest.TestCase):
    def test_replacement_preserves_close_hits_and_drain_direction(self):
        old = primitive("cube", [8, 8, 4]).transform((0, 0, 40), (120, 80, 100), (12, 14))
        other = primitive("sphere", [4, 4, 4])
        changed = primitive("cube", [8, 8, 7])
        new = replacement(old, "revised.stl", changed.original, changed.faces[::-1])
        self.assertEqual((new.id, new.xy, new.angles, new.scale), (old.id, old.xy, old.angles, old.scale))
        z = world_vertices(old)[old.faces][:, :, 2]
        bottom = int(np.where(np.all(z == 0., axis=1))[0][0])
        top = int(np.where(np.all(z == 4., axis=1))[0][0])
        contacts = [[bottom, .2, .3, .6], [top, .25, .25], [len(old.faces), .3, .2]]
        drain = [bottom, .15, .55, .2, -.3, -.4]
        result, counts, mapped = replacement_marks([old, other], [new, other], old, new, (contacts, [drain]))
        self.assertEqual(counts, [(1, 1), (1, 0)])
        self.assertEqual(result[0][0][3], .6)
        self.assertNotEqual(result[0][0][0], bottom)
        self.assertEqual(result[0][1], contacts[2])
        self.assertIsNone(mapped(contacts[1]))
        u, v = drain[1:3]
        f, a, b, *params = result[1][0]
        np.testing.assert_allclose(np.array([1-u-v, u, v]) @ triangles(old)[bottom],
                                   np.array([1-a-b, a, b]) @ triangles(new)[f])
        np.testing.assert_allclose(np.asarray(drain[3:]) @ direction_basis(triangles(old)[bottom]),
                                   np.asarray(params) @ direction_basis(triangles(new)[f]))

    def test_mirror_keeps_existing_and_binds_both_attachment_types(self):
        part = primitive("cube", [12, 10, 5]).transform((0, 0, 0), 100, (17, 5))
        underside = np.where(np.all(triangles(part)[:, :, 2] == 0, axis=1))[0][0]
        first = [int(underside), .15, .22]
        second = [int(underside), .33, .31]
        links = [
            dict(kind="branch", source=[int(underside), .4, .35], target=first, targetAt=.5),
            dict(kind="brace", source=first, sourceAt=.35, target=second, targetAt=.7),
        ]
        points, mirrored, result = mirror_marks(part, 0, 0, [first+[.7], second], links)
        self.assertEqual(result, (2, 2, 0))
        self.assertEqual(mirror_marks(part, 0, 0, points, mirrored)[2], (0, 0, 0))
        self.assertEqual(points[:2], [first+[.7], second])
        self.assertEqual(points[2][3], .7)
        self.assertEqual(checked_links(mirrored, len(part.faces), points), mirrored)
        commands = engine_links(mirrored, points, lambda mark: mark, lambda _: None)
        self.assertNotIn("contact_diameter", commands[0])
        self.assertEqual(commands[-1]["source"], [2, .35])
        self.assertEqual(commands[-1]["target"], [3, .7])
        with self.assertRaises(ValueError):
            checked_links([{**links[0], "targetAt": float("nan")}], len(part.faces), points)

    def test_branch_engine_arguments_use_the_source_model_diameter(self):
        source = primitive("cube", [12, 12, 12])
        target = primitive("cube", [12, 12, 12]).transform((0, 0, 0), 100, (14, 0))
        parts = [source, target]
        xyz, faces, offset = combined(parts)
        boundary = len(source.faces)
        ends = (boundary, len(target.faces))
        marks = [[0, .3, .3], [boundary, .3, .3]]
        message = dict(mode="manual", diameter=.2, points=marks, token="scene",
                       device=editor.DEFAULTS["printers"][0], resin=editor.DEFAULTS["resins"][0],
                       supportLinks=[
                           dict(kind="branch", source=[0, .1, .2], target=marks[1], targetAt=.2),
                           dict(kind="branch", source=[boundary, .1, .2], target=marks[0], targetAt=.2)])
        expected = [.9, None]

        def inspect(args, report):
            links = json.loads(args[args.index("--support-links") + 1].read_text())
            self.assertEqual([link.get("contact_diameter") for link in links], expected)
            self.assertEqual([link["target"][0] for link in links], [1, 0])
            return ""

        with tempfile.TemporaryDirectory() as tmp, patch.object(editor, "STATE", Path(tmp)), \
                patch.object(editor, "run_job", side_effect=inspect) as job:
            run, _, _ = editor.ResinEditor().slice_work(
                "preview", message, "Cubes", xyz, faces, ends, [{"diameter": .9}, {}], offset, parts, False)
            run(lambda _: None)
            job.assert_called_once()

    def test_discover_and_mirror_rotated_plane_preserves_lower_contact_and_brace(self):
        angle = np.radians(33)
        part = primitive("cube", [12, 9, 5]).transform((0, 0, 33), 100, (17, 5))
        expected = np.array([np.cos(angle), np.sin(angle), 0])
        planes = symmetry_planes(part)
        self.assertEqual(len(planes), 3)
        plane = next(r for r in planes if np.allclose(r["normal"], expected))
        source = triangles(part)
        # Select two points off the symmetry plane regardless of the primitive's triangulation.
        floor = np.flatnonzero(np.all(source[:, :, 2] == 0, axis=1))
        first, second = sorted(
            ([int(face), u, v] for face in floor for u, v in ((.1, .2), (.15, .6), (.6, .2))),
            key=lambda mark: (np.array([1-mark[1]-mark[2], mark[1], mark[2]]) @ source[mark[0]]) @ expected,
        )[:2]
        profile = [0., 2., .4, .2, 3.]
        brace = dict(kind="brace", source=first, target=second, sourceAt=.5, targetAt=.55)
        points, links, counts = mirror_marks(part, 0, plane, [first+profile, second], [brace])
        self.assertEqual(counts, (2, 1, 0))
        self.assertEqual(points[2][3:], profile)
        self.assertEqual(links[1]["source"], points[2][:3])
        self.assertEqual(links[1]["target"], points[3][:3])
        self.assertEqual(mirror_marks(part, 0, plane, points, links)[2], (0, 0, 0))
        horizontal = next(r for r in planes if abs(r["normal"][2]) > .99)
        self.assertEqual(mirror_marks(part, 0, horizontal, [first, second], [brace])[2], (0, 0, 2))
