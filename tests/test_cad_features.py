"""Profile extrusion and Boolean history in the construction frame."""
from concurrent.futures import CancelledError
import json
from pathlib import Path
import math
import sys
import threading
import unittest

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from cad_features import (MAX_CONSTRAINTS, MAX_FEATURES, MAX_POLYGON_CONTOURS, MAX_POLYGON_POINTS, PLANES, build_features,
                          checked_features, attach_tangent_plane)


def feature(**changes):
    return dict(
        dict(plane="XY", shape="rectangle", u=0., v=0., offset=0., width=20., height=14., depth=6.,
             operation="new"),
        **changes,
    )


def polygon(points, **changes):
    return dict(dict(plane="XY", shape="polygon", points=points, offset=0., depth=6., operation="new"),
                **changes)


def polygon_contours(contours, **changes):
    return dict(dict(plane="XY", shape="polygon", contours=contours, offset=0., depth=6., operation="new"),
                **changes)


def polygon_curves(curves, **changes):
    return dict(dict(plane="XY", shape="polygon", curves=curves, offset=0., depth=6., operation="new"),
                **changes)


def constraint(kind, vertex, contour=0, **extra):
    return dict(kind=kind, vertex=vertex, contour=contour, **extra)


def linear_pattern(**changes):
    return dict(dict(operation="linearPattern", sourceFeature=1, direction=[20., 0., 0.],
                     spacing=5., count=3), **changes)


def circular_pattern(**changes):
    return dict(dict(operation="circularPattern", sourceFeature=1, axisOrigin=[0., 0., 0.],
                     axisDirection=[0., 0., 1.], angleDegrees=360., count=4), **changes)


def angle_constraint(**changes):
    return dict(dict(kind="angle", contour=0, vertex=0, otherContour=0, otherVertex=1,
                     value=90., side=-1), **changes)


class CadFeatureTests(unittest.TestCase):
    def test_wrap_inside_hole_and_large_angular_span(self):
        base = feature(width=30, height=30, depth=20)
        hole = feature(shape="circle", operation="difference", width=10, depth=20)
        frame = dict(origin=[5, 0, 10], x=[0, 0, 1], normal=[-1, 0, 0])
        datum = attach_tangent_plane([base, hole], dict(operation="tangentPlane", frame=frame))
        wrap = feature(plane="face", frame=frame, planeFeature=2, operation="wrapCut",
                       offset=0, depth=.1, width=2, height=2, v=.1)
        baseline = trimesh.Trimesh(*build_features([base, hole]), process=False).volume
        for operation, sign in (("wrapCut", -1), ("wrapEmboss", 1)):
            vertices, faces = build_features([base, hole, datum, dict(wrap, operation=operation)])
            self.assertGreater(sign * (trimesh.Trimesh(vertices, faces, process=False).volume - baseline), .1)
        large = dict(wrap, height=300 * math.pi / 180 * 5, depth=.2)
        vertices, faces = build_features([base, hole, datum, large])
        self.assertTrue(trimesh.Trimesh(vertices, faces, process=False).is_volume)

    def test_thin_wrap_at_facet_midpoint_and_missing_surface(self):
        base = feature(shape="circle", width=20, depth=20)
        angle = math.pi / 96
        frame = dict(origin=[10 * math.cos(angle), 10 * math.sin(angle), 10],
                     x=[0, 0, 1], normal=[math.cos(angle), math.sin(angle), 0])
        datum = attach_tangent_plane([base], dict(operation="tangentPlane", frame=frame))
        wrap = feature(plane="face", frame=frame, planeFeature=1, operation="wrapCut",
                       offset=0, depth=.001, width=2, height=2)
        baseline = trimesh.Trimesh(*build_features([base]), process=False).volume
        for operation, sign in (("wrapCut", -1), ("wrapEmboss", 1)):
            vertices, faces = build_features([base, datum, dict(wrap, operation=operation)])
            volume = trimesh.Trimesh(vertices, faces, process=False).volume
            self.assertGreater(sign * (volume - baseline), .001)
        removed = feature(operation="difference", u=10, width=4, height=8, depth=20)
        for operation in ("wrapCut", "wrapEmboss"):
            with self.assertRaisesRegex(ValueError, "поверхность|Поверхность"):
                build_features([base, datum, removed, dict(wrap, operation=operation)])

    def test_wrap_profile_builds_solid_and_preserves_holes(self):
        base = feature(shape="circle", width=20, depth=20)
        datum = attach_tangent_plane([base], dict(operation="tangentPlane", frame=dict(
            origin=[10, 0, 10], x=[0, 0, 1], normal=[1, 0, 0])))
        outer = [[-4, -4], [4, -4], [4, 4], [-4, 4]]
        hole = [[-2, -2], [-2, 2], [2, 2], [2, -2]]
        profile = polygon_contours([outer, hole], plane="face", frame=datum["frame"],
                                   planeFeature=1, operation="wrapCut", offset=0, depth=1)
        baseline = trimesh.Trimesh(*build_features([base]), process=False).volume
        volumes = []
        for operation in ("wrapCut", "wrapEmboss"):
            vertices, faces = build_features([base, datum, dict(profile, operation=operation)])
            mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
            self.assertTrue(mesh.is_volume)
            volumes.append(mesh.volume)
        self.assertLess(volumes[0], baseline)
        self.assertGreater(volumes[1], baseline)
        self.assertLess(baseline - volumes[0], 60)
        # A profile crossing the cylindrical angular seam remains valid.
        seam = dict(profile, contours=[[[0, 28], [4, 28], [4, 34], [0, 34]]])
        self.assertTrue(len(build_features([base, datum, seam])[1]))

    def test_wrap_rejects_invalid_attachment_extent_and_limits(self):
        base = feature(shape="circle", width=20, depth=20)
        datum = attach_tangent_plane([base], dict(operation="tangentPlane", frame=dict(
            origin=[10, 0, 10], x=[0, 0, 1], normal=[1, 0, 0])))
        wrap = feature(plane="face", frame=datum["frame"], planeFeature=1,
                       operation="wrapCut", offset=0, depth=1, width=4, height=4)
        for changes in (dict(offset=1), dict(depth=-1), dict(extent="blind"), dict(planeFeature=0)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                checked_features([base, datum, dict(wrap, **changes)])
        with self.assertRaises(ValueError):
            checked_features([base, dict(datum, attachment=None), wrap])
        for changes in (dict(u=10), dict(height=64), dict(depth=11)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build_features([base, datum, dict(wrap, **changes)])

    def test_associative_tangent_plane_tracks_cylinder_and_linked_sketch(self):
        cylinder = feature(shape="circle", width=10, u=2, v=3, offset=4, depth=-8)
        frame = dict(origin=[7, 3, 2], x=[0, 0, -1], normal=[-1, 0, 0])
        datum = attach_tangent_plane([cylinder], dict(operation="tangentPlane", frame=frame))
        self.assertEqual(datum["attachment"], dict(cylinderFeature=0, angleDegrees=0., axialFraction=.25,
                                                   normalSign=-1, axisSign=-1))
        sketch = feature(plane="face", frame=frame, planeFeature=1, operation="difference")
        changed = dict(cylinder, width=20, u=5, depth=-12)
        result = checked_features([changed, datum, sketch])
        np.testing.assert_allclose(result[1]["frame"]["origin"], [15, 3, 1])
        self.assertEqual(result[2]["frame"], result[1]["frame"])
        for extent, extra, expected in (("symmetric", {}, 2), ("twoSided", {"reverseDepth": 4}, 3)):
            source = dict(cylinder, extent=extent, depth=8, **extra)
            resolved = checked_features([source, datum])[1]
            self.assertAlmostEqual(resolved["frame"]["origin"][2], expected)

    def test_tangent_attachment_matching_and_validation(self):
        cylinder = feature(shape="circle", width=10, depth=8)
        datum = dict(operation="tangentPlane", frame=dict(origin=[5, 0, 4], x=[0, 0, 1], normal=[1, 0, 0]))
        attached = attach_tangent_plane([cylinder], datum)
        self.assertIn("attachment", attached)
        cut = dict(cylinder, operation="difference")
        self.assertEqual(attach_tangent_plane([cylinder, cut], datum), datum)
        self.assertIn("attachment", attach_tangent_plane([feature(), cut], datum))
        for frame in (dict(datum["frame"], origin=[4, 0, 4]),
                      dict(datum["frame"], origin=[5, 0, 9]),
                      dict(datum["frame"], x=[0, 1, 0])):
            self.assertNotIn("attachment", attach_tangent_plane([cylinder], dict(datum, frame=frame)))
        through = dict(cut, extent="throughAll")
        del through["depth"]
        self.assertNotIn("attachment", attach_tangent_plane([feature(), through], datum))
        for change in (dict(cylinderFeature=1), dict(angleDegrees=float("nan")), dict(axialFraction=2),
                       dict(axisSign=True), dict(normalSign=0)):
            bad = dict(attached, attachment=dict(attached["attachment"], **change))
            with self.assertRaisesRegex(ValueError, "Операция 2"):
                checked_features([cylinder, bad])
        with self.assertRaisesRegex(ValueError, "Операция 2"):
            checked_features([feature(), attached])
        with self.assertRaisesRegex(ValueError, "касательной плоскости"):
            checked_features([dict(cylinder, attachment=attached["attachment"])])

    def test_face_frame_and_through_all(self):
        frame = dict(origin=[100, 0, 0], x=[0, 1, 0], normal=[1, 0, 0])
        cut = feature(plane="face", frame=frame, operation="difference", extent="throughAll", width=2, height=2)
        del cut["depth"]
        vertices, faces = build_features([feature(width=20, height=20, offset=-10, depth=20), cut])
        mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        self.assertTrue(mesh.is_volume)
        self.assertAlmostEqual(mesh.volume, 7920, places=4)
        self.assertEqual(checked_features([feature(), cut])[1]["frame"], frame)
        for invalid in (dict(origin=[0, 0, 0], x=[2, 0, 0], normal=[0, 0, 1]),
                        dict(origin=[0, 0, 0], x=[1, 0, 0], normal=[1, 0, 0]),
                        dict(origin=[float("nan"), 0, 0], x=[1, 0, 0], normal=[0, 0, 1])):
            with self.assertRaises(ValueError):
                checked_features([feature(), dict(cut, frame=invalid)])
        with self.assertRaises(ValueError):
            checked_features([feature(frame=frame)])
        with self.assertRaises(ValueError):
            checked_features([dict(cut, operation="new")])

    def test_depth_extent_fields_require_an_extrusion(self):
        for operation in ("mesh", "linearPattern", "circularPattern", "chamfer", "fillet"):
            for fields in ({"extent": "blind"}, {"reverseDepth": 3}):
                with self.subTest(operation=operation, fields=fields):
                    with self.assertRaisesRegex(ValueError, "только для выдавливания"):
                        checked_features([dict(operation=operation, **fields)])

    def test_extent_bounds_and_validation(self):
        for extent, extra, expected in (("symmetric", {}, (-2., 4.)),
                                        ("twoSided", {"reverseDepth": 2.}, (-1., 7.))):
            for shape in ("rectangle", "polygon"):
                item = (feature(offset=1., extent=extent, **extra) if shape == "rectangle" else
                        polygon([[0, 0], [4, 0], [4, 4], [0, 4]], offset=1., extent=extent, **extra))
                vertices, faces = build_features([item])
                mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
                self.assertTrue(mesh.is_volume)
                np.testing.assert_allclose(mesh.bounds[:, 2], expected)
        for change in (dict(extent="bad"), dict(extent="symmetric", depth=-1),
                       dict(extent="twoSided", reverseDepth=0), dict(extent="blind", reverseDepth=2),
                       dict(extent="throughAll")):
            with self.assertRaises(ValueError):
                checked_features([feature(**change)])

    def test_through_all_uses_current_mesh_bounds_in_each_plane(self):
        source_vertices, source_faces = build_features([feature(width=20, height=20, depth=20, offset=-10)])
        for plane in PLANES:
            cut = feature(plane=plane, operation="difference", extent="throughAll", width=2, height=2, offset=100)
            del cut["depth"]
            result = build_features([dict(operation="mesh"), cut], source=(source_vertices, source_faces))
            mesh = trimesh.Trimesh(vertices=result[0], faces=result[1], process=False)
            self.assertTrue(mesh.is_volume)
            self.assertAlmostEqual(mesh.volume, 8000 - 80, places=4)
            np.testing.assert_allclose(mesh.bounds, [[-10, -10, -10], [10, 10, 10]])

    def test_point_distance_moves_circle_center_relative_to_arc_endpoint(self):
        arc = dict(kind="path", points=[[-12., 0.], [12., 0.]], bulges=[0., 1.])
        circle = dict(kind="circle", center=[-4., 3.], radius=1.5)
        distance = constraint("pointDistance", 0, otherContour=1, otherVertex=0, value=9.)
        profile = polygon_curves([arc, circle], constraints=[
            constraint("fixed", 0, value=arc["points"][0]), distance])
        with self.assertRaisesRegex(ValueError, "не удовлетворяет"):
            checked_features([profile])
        [solved] = checked_features([profile], solve_constraints=True)
        self.assertEqual(solved["curves"][0], arc)
        np.testing.assert_allclose(solved["curves"][1]["center"], [-12 + 72 / math.sqrt(73), 27 / math.sqrt(73)])
        self.assertEqual(solved["curves"][1]["radius"], circle["radius"])
        self.assertEqual(checked_features([solved])[0], solved)
        self.assertEqual(circle["center"], [-4., 3.])

    def test_point_distance_preserves_axis_and_angle_constraints(self):
        points = [[0., 0.], [4., 0.], [4., 4.], [0., 4.]]
        distance = constraint("pointDistance", 1, otherContour=0, otherVertex=2, value=5.)
        profile = polygon(points, constraints=[constraint("fixed", 1, value=points[1]),
                                               constraint("vertical", 1), angle_constraint(), distance])
        [solved] = checked_features([profile], solve_constraints=True)
        np.testing.assert_allclose(solved["points"][2], [4., 5.])
        self.assertEqual(checked_features([solved])[0], solved)
        profile["constraints"].append(constraint("distanceV", 1, value=4.))
        with self.assertRaisesRegex(ValueError, "согласовать расстояние"):
            checked_features([profile], solve_constraints=True)

    def test_point_distances_to_two_fixed_centers_resolve_collinear_start(self):
        centers = [[0., 0.], [6., 0.], [2., 0.]]
        circles = [dict(kind="circle", center=center, radius=.5) for center in centers]
        constraints = [constraint("fixed", 0, contour=i, value=centers[i]) for i in (0, 1)]
        constraints.extend(constraint("pointDistance", 0, contour=i, otherContour=2, otherVertex=0, value=5.)
                           for i in (0, 1))
        profile = polygon_curves(circles, constraints=constraints)
        [solved] = checked_features([profile], solve_constraints=True)
        self.assertEqual([curve["center"] for curve in solved["curves"]], [[0., 0.], [6., 0.], [3., 4.]])
        self.assertEqual(checked_features([solved])[0], solved)

    def test_point_distance_rejects_bad_references_values_and_duplicate_pairs(self):
        points = [[0., 0.], [4., 0.], [4., 4.], [0., 4.]]
        distance = constraint("pointDistance", 0, otherContour=0, otherVertex=1, value=4.)
        cases = [
            ([dict(distance, otherVertex=0)], "разные точки"),
            ([dict(distance, otherContour=1)], "разные точки"),
            ([dict(distance, otherVertex=True)], "разные точки"),
            ([dict(distance, value=0)], "положительное расстояние"),
            ([dict(distance, value=math.inf)], "положительное расстояние"),
            ([distance, dict(distance, vertex=1, otherVertex=0)], "повторяется"),
        ]
        for constraints, error in cases:
            with self.subTest(constraints=constraints), self.assertRaisesRegex(ValueError, error):
                checked_features([polygon(points, constraints=constraints)], solve_constraints=True)

    def test_angle_uses_outgoing_rays_and_retains_length_until_an_axis_drives_it(self):
        points = [[0., 0.], [4., 0.], [4., 4.], [0., 4.]]
        initial = polygon(points, constraints=[angle_constraint()])
        self.assertEqual(checked_features([initial])[0], initial)
        angle = angle_constraint(value=60.)
        edited = dict(initial, constraints=[angle])
        with self.assertRaisesRegex(ValueError, "не удовлетворяет"):
            checked_features([edited])
        resolved = checked_features([edited], solve_constraints=True)[0]
        np.testing.assert_allclose(resolved["points"], [[0., 0.], [4., 0.], [2., math.sqrt(12.)], [0., 4.]])
        self.assertEqual(checked_features([resolved])[0], resolved)
        self.assertEqual(initial["points"], points)

        driven = dict(initial, constraints=[constraint("horizontal", 0), constraint("distanceV", 1, value=4.), angle])
        resolved = checked_features([driven], solve_constraints=True)[0]
        np.testing.assert_allclose(resolved["points"][2], [4. - 4. / math.sqrt(3.), 4.])
        self.assertTrue(trimesh.Trimesh(*build_features([resolved]), process=False).is_volume)
        fixed = [constraint("fixed", i, value=points[i]) for i in range(3)]
        with self.assertRaisesRegex(ValueError, "согласовать угловое ограничение"):
            checked_features([dict(edited, constraints=[angle, *fixed])], solve_constraints=True)

    def test_multiple_angles_preserve_previous_relations(self):
        points = [[0., 0.], [4., 0.], [4., 4.], [0., 4.]]
        constraints = [angle_constraint(otherVertex=2, value=150., side=1), angle_constraint(value=60.)]
        fixed = [constraint("fixed", i, value=points[i]) for i in (0, 1)]
        step = polygon(points, constraints=[*fixed, *constraints])
        result = checked_features([step], solve_constraints=True)[0]
        self.assertEqual(result["points"][:2], points[:2])
        self.assertEqual(checked_features([result])[0], result)

    def test_angle_validation_rejects_bad_refs_duplicate_reverse_and_wrong_branch(self):
        points = [[0., 0.], [4., 0.], [4., 4.], [0., 4.]]
        for changes in (dict(otherContour=1), dict(otherVertex=0), dict(otherVertex=True),
                        dict(value=0), dict(value=180), dict(side=True), dict(side=0), dict(side=1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                checked_features([polygon(points, constraints=[angle_constraint(**changes)])])
        duplicate = [angle_constraint(), angle_constraint(vertex=1, otherVertex=0, side=1)]
        with self.assertRaisesRegex(ValueError, "повторяется"):
            checked_features([polygon(points, constraints=duplicate)])
        arc = polygon_curves([dict(kind="path", points=points, bulges=[0., .2, 0., 0.])],
                             constraints=[angle_constraint()])
        with self.assertRaisesRegex(ValueError, "прямые стороны"):
            checked_features([arc])

    def test_angle_may_connect_two_contours(self):
        outer = [[0., 0.], [20., 0.], [20., 20.], [0., 20.]]
        hole = [[6., 6.], [10., 6.], [10., 10.], [6., 10.]]
        angle = angle_constraint(otherContour=1, otherVertex=0, value=30., side=1)
        result = checked_features([polygon_contours([outer, hole], constraints=[angle])], solve_constraints=True)[0]
        self.assertEqual(result["contours"][0], outer)
        np.testing.assert_allclose(result["contours"][1][1], [6. + math.sqrt(12.), 8.])
        self.assertEqual(checked_features([result])[0], result)

    def test_circular_pattern_rotates_about_the_local_line_with_signed_angles(self):
        stock = feature(width=20., height=20., offset=-10., depth=20.)
        hole = feature(operation="difference", shape="circle", plane="YZ", offset=-11., depth=22.,
                       u=4., v=3., width=1.5)
        mesh = trimesh.Trimesh(*build_features([stock, hole]), process=False)
        cases = [
            (360., 4, [(4., 3.), (1., 6.), (-2., 3.), (1., 0.)]),
            (-360., 4, [(4., 3.), (1., 6.), (-2., 3.), (1., 0.)]),
            (-90., 2, [(4., 3.), (1., 0.)]),
        ]
        for angle, count, centers in cases:
            with self.subTest(angle=angle, count=count):
                pattern = circular_pattern(axisOrigin=[2., 1., 3.], axisDirection=[5., 0., 0.],
                                           angleDegrees=angle, count=count)
                rotated = trimesh.Trimesh(*build_features([stock, hole, pattern]), process=False)
                self.assertTrue(rotated.is_volume)
                self.assertAlmostEqual(8000 - rotated.volume, count * (8000 - mesh.volume), places=5)
                for center in centers:
                    radii = np.linalg.norm(rotated.vertices[:, 1:] - center, axis=1)
                    self.assertGreater(np.count_nonzero(np.isclose(radii, .75)), 32)

    def test_circular_pattern_with_overlapping_or_initially_outside_tools(self):
        stock = feature(height=30.)
        cut = feature(operation="difference", u=12., width=2., height=2., offset=-1., depth=8.)
        stock_volume = 20 * 30 * 6
        path = circular_pattern(angleDegrees=90., count=2)
        original = trimesh.Trimesh(*build_features([stock, cut]), process=False)
        rotated = trimesh.Trimesh(*build_features([stock, cut, path]), process=False)
        self.assertAlmostEqual(original.volume, stock_volume)
        self.assertAlmostEqual(rotated.volume, stock_volume - 2 * 2 * 6)
        overlap = dict(cut, u=1., width=4., height=4.)
        path = dict(path, angleDegrees=180.)
        rotated = trimesh.Trimesh(*build_features([stock, overlap, path]), process=False)
        self.assertTrue(rotated.is_volume)
        self.assertAlmostEqual(rotated.volume, stock_volume - 6 * 4 * 6, places=5)

    def test_circular_pattern_validation(self):
        first = feature()
        hole = feature(operation="difference", u=4., width=2., height=2.)
        for changes in (dict(sourceFeature=0), dict(sourceFeature=2), dict(count=True), dict(count=129),
                        dict(axisOrigin=[0., 0.]), dict(axisOrigin=[0., 10001., 0.]),
                        dict(axisDirection=[0., 0., 0.]), dict(axisDirection=[float("inf"), 0., 1.]),
                        dict(angleDegrees=0.), dict(angleDegrees=-361.), dict(angleDegrees=True)):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "Операция 3"):
                checked_features([first, hole, circular_pattern(**changes)])

    def test_linear_pattern_replays_the_source_cutter_in_the_construction_frame(self):
        block = feature()
        hole = feature(operation="difference", shape="circle", u=-5., v=0., width=1.5, offset=-1., depth=8.)
        original = trimesh.Trimesh(*build_features([block, hole]), process=False)
        patterned = trimesh.Trimesh(*build_features([block, hole, linear_pattern()]), process=False)
        self.assertTrue(patterned.is_volume)
        stock_volume = 20 * 14 * 6
        self.assertAlmostEqual(stock_volume - patterned.volume, 3 * (stock_volume - original.volume), places=5)
        np.testing.assert_array_equal(patterned.bounds, original.bounds)
        for center in (-5., 0., 5.):
            wall = patterned.vertices[np.abs(patterned.vertices[:, 0] - center) < .8]
            self.assertGreater(len(wall), 32)

    def test_overlapping_pattern_members_cut_shared_material_once(self):
        base = feature()
        slot = feature(operation="difference", u=-8., width=4., height=2., depth=6.)
        row = linear_pattern(count=128, spacing=2.)
        mesh = trimesh.Trimesh(*build_features([base, slot, row]), process=False)
        self.assertTrue(mesh.is_volume)
        self.assertAlmostEqual(mesh.volume, 20 * (14 - 2) * 6, places=5)

    def test_linear_pattern_rejects_bad_inputs_and_empty_result(self):
        base = feature()
        cut = feature(operation="difference", u=-16., width=18., height=30., offset=-1., depth=9.)
        for changes in (dict(sourceFeature=0), dict(sourceFeature=2), dict(sourceFeature=True),
                        dict(direction=[0, 0, 0]), dict(direction=[float("nan"), 0, 0]),
                        dict(direction=[1, 0, True]), dict(count=1), dict(count=129), dict(count=2.0),
                        dict(spacing=0), dict(spacing=10001)):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "Операция 3"):
                checked_features([base, cut, linear_pattern(**changes)])
        with self.assertRaisesRegex(ValueError, "Операция 3.*не даёт объёмной детали"):
            build_features([base, cut, linear_pattern(count=2, spacing=17.)])
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(CancelledError):
            build_features([base, cut, linear_pattern()], cancel=cancelled)

    def test_signed_extrusions_on_the_three_construction_planes(self):
        for plane, low, high in [
            ("XY", [0, -8, 3], [6, 0, 5]),
            ("XZ", [0, -5, -8], [6, -3, 0]),
            ("YZ", [3, 0, -8], [5, 6, 0]),
        ]:
            with self.subTest(plane=plane):
                vertices, faces = build_features([
                    feature(plane=plane, u=3, v=-4, offset=5, width=6, height=8, depth=-2)
                ])
                np.testing.assert_allclose(vertices.min(axis=0), low)
                np.testing.assert_allclose(vertices.max(axis=0), high)
                mesh = trimesh.Trimesh(vertices, faces, process=False)
                self.assertTrue(mesh.is_volume)
                self.assertAlmostEqual(mesh.volume, 96.)

    def test_editing_the_first_operation_recomputes_the_hole_at_its_fixed_center(self):
        plate = feature()
        hole = feature(shape="circle", u=4, v=-2, offset=-1, width=6, depth=8, operation="difference")
        sections = 96
        hole_area = sections * 9. * math.sin(2 * math.pi / sections) / 2
        for width, u in [(20., 0.), (26., -1.)]:
            with self.subTest(width=width, u=u):
                vertices, faces = build_features([dict(plate, width=width, u=u), hole])
                result = trimesh.Trimesh(vertices, faces, process=False)
                self.assertTrue(result.is_volume)
                self.assertAlmostEqual(result.volume, (width * 14 - hole_area) * 6., places=6)
                np.testing.assert_allclose(vertices.min(axis=0), [u-width/2, -7, 0])
                np.testing.assert_allclose(vertices.max(axis=0), [u+width/2, 7, 6])
                radii = np.linalg.norm(vertices[:, :2] - [4, -2], axis=1)
                self.assertGreaterEqual(np.count_nonzero(np.isclose(radii, 3)), sections * 2)
        self.assertEqual(plate, feature())

    def test_intermediate_empty_result_is_attributed_to_the_failing_operation(self):
        for third in [
            feature(u=100, operation="intersection"),
            feature(width=25, height=20, depth=10, offset=-1, operation="difference"),
        ]:
            with self.subTest(operation=third["operation"]):
                with self.assertRaisesRegex(ValueError, "Операция 3.*не даёт объёмной детали"):
                    build_features([feature(), feature(u=2, operation="union"), third, feature(operation="union")])

    def test_checked_features_validate_values_and_preserve_small_positive_dimensions(self):
        malformed = [
            [], [feature()] * (MAX_FEATURES + 1), [feature(depth=0)], [feature(width=math.nan)],
            [feature(offset=10001)], [feature(depth=-10001)], [feature(height=True)], [feature(plane=[])],
            [feature(operation="union")], [feature(), feature()], [None],
        ]
        for sequence in malformed:
            with self.subTest(sequence=sequence[:2]):
                with self.assertRaises(ValueError):
                    checked_features(sequence)
        source = feature(shape="circle", width=.005)
        del source["height"]
        [normal] = checked_features([source])
        self.assertEqual(normal["height"], .005)
        self.assertNotIn("height", source)
        vertices, _ = build_features([normal])
        np.testing.assert_allclose(np.ptp(vertices, axis=0), [.005, .005, 6.])

    def test_build_honors_cancel(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(CancelledError):
            build_features([feature()], cancel=cancel)

    def test_concave_polygon_on_each_plane_at_both_depths_and_windings(self):
        l_shape = [[-2, -1], [4, -1], [4, 1], [1, 1], [1, 5], [-2, 5]]
        for plane in PLANES:
            for depth in (-2., 2.):
                for points in (l_shape, l_shape[::-1]):
                    with self.subTest(plane=plane, depth=depth, reversed=points is not l_shape):
                        vertices, faces = build_features([polygon(points, plane=plane, offset=3, depth=depth)])
                        mesh = trimesh.Trimesh(vertices, faces, process=False)
                        self.assertTrue(mesh.is_volume)
                        self.assertAlmostEqual(mesh.volume, 48.)
                        self.assertEqual(len(faces), 20)
                        local = vertices @ PLANES[plane]
                        np.testing.assert_array_equal(local.min(axis=0), [-2, -1, min(3, 3 + depth)])
                        np.testing.assert_array_equal(local.max(axis=0), [4, 5, max(3, 3 + depth)])

    def test_polygon_keeps_collinear_points_in_history_but_not_in_mesh(self):
        points = [[0, 0], [1, 0], [4, 0], [4, 2], [4, 3], [0, 3]]
        [checked] = checked_features([polygon(points, depth=2)])
        self.assertEqual(checked["points"], points)
        self.assertEqual(set(checked), {"shape", "plane", "points", "offset", "depth", "operation"})
        vertices, faces = build_features([checked])
        self.assertEqual(len(vertices), 8)
        self.assertEqual(len(faces), 12)
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_volume)
        self.assertAlmostEqual(mesh.volume, 24.)

    def test_boolean_with_a_concave_polygon_rebuilds_after_profile_edit(self):
        points = [[-2, -1], [4, -1], [4, 1], [1, 1], [1, 5], [-2, 5]]
        for delta, area in [(0, 24), (-1, 21)]:
            contour = [[u, v+delta if v == 5 else v] for u, v in points]
            with self.subTest(delta=delta):
                result = build_features([feature(), polygon(contour, operation="difference", offset=-1, depth=8)])
                mesh = trimesh.Trimesh(*result, process=False)
                self.assertTrue(mesh.is_volume)
                self.assertAlmostEqual(mesh.volume, (20*14 - area)*6)

    def test_polygon_rejects_non_simple_or_invalid_contours(self):
        invalid = [
            ([[0, 0], [2, 2], [0, 2], [2, 0]], "пересекаться"),
            ([[0, 0], [4, 0], [4, 4], [2, 0], [0, 4]], "касаться"),
            ([[0, 0], [3, 0], [1, 0], [1, 2], [0, 2]], "накладываться"),
            ([[0, 0], [4, 0], [4, 4], [3, 4], [3, 0], [1, 0], [1, 4], [0, 4]], "касаться"),
            ([[0, 0], [2, 0], [2, 2], [0, 0]], "повторяться"),
            ([[0, 0], [3, 0], [1, 0]], "накладываться"),
            ([[0, 0], [1, 0]], "от 3"),
            ([[i, 0] for i in range(MAX_POLYGON_POINTS + 1)], f"до {MAX_POLYGON_POINTS}"),
            ([[0, 0], [1, 0], [1, math.nan]], "Координаты"),
            ([[0, 0], [10_001, 0], [1, 1]], "Координаты"),
            ([[0, 0], [1, True], [1, 1]], "Координаты"),
        ]
        for points, message in invalid:
            with self.subTest(points=points[:6]):
                with self.assertRaisesRegex(ValueError, "Операция 1.*" + message):
                    checked_features([polygon(points)])

    def test_largest_polygon_profile_is_watertight(self):
        steps = np.linspace(0, 2 * math.pi, MAX_POLYGON_POINTS, endpoint=False)
        radii = np.repeat([3., 5.], MAX_POLYGON_POINTS // 2).reshape(2, -1).T.ravel()
        points = np.column_stack((radii * np.cos(steps), radii * np.sin(steps)))
        vertices, faces = build_features([polygon(points.tolist(), depth=2)])
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_volume)
        self.assertEqual(len(vertices), 2 * MAX_POLYGON_POINTS)
        self.assertAlmostEqual(mesh.volume, MAX_POLYGON_POINTS * 3 * 5 * math.sin(2 * math.pi / MAX_POLYGON_POINTS))

    def test_multiple_contours_keep_holes_islands_and_disjoint_bodies(self):
        outer = [[0, 0], [10, 0], [10, 10], [0, 10]]
        hole = [[2, 2], [8, 2], [8, 8], [2, 8]]
        island = [[3, 3], [7, 3], [7, 7], [3, 7]]
        inner_hole = [[4, 4], [6, 4], [6, 6], [4, 6]]
        separate = [[20, 0], [24, 0], [24, 4], [20, 4]]
        contours = [inner_hole, separate, hole[::-1], outer[::-1], island]
        [checked] = checked_features([polygon_contours(contours, plane="YZ", offset=3, depth=-2)])
        self.assertEqual(checked["contours"], contours)
        self.assertNotIn("points", checked)
        vertices, faces = build_features([checked])
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_volume)
        self.assertAlmostEqual(mesh.volume, (100 - 36 + 16 - 4 + 16) * 2)
        np.testing.assert_array_equal(vertices.min(axis=0), [1., 0., 0.])
        np.testing.assert_array_equal(vertices.max(axis=0), [3., 24., 10.])
        local_triangles = (vertices @ PLANES["YZ"])[faces]
        cap = local_triangles[np.all(local_triangles[..., 2] == 3., axis=1)]
        for u, v, filled in [(1, 1, True), (2.5, 2.5, False), (3.5, 3.5, True), (5, 5, False), (22, 2, True)]:
            sample = np.broadcast_to([u, v, 3.], (len(cap), 3))
            barycentric = trimesh.triangles.points_to_barycentric(cap, sample)
            self.assertEqual(bool(np.any(np.all(barycentric >= -1e-10, axis=1))), filled)

    def test_contoured_polygon_can_cut_a_ring(self):
        outer = [[-4, -4], [4, -4], [4, 4], [-4, 4]]
        hole = [[-2, -2], [2, -2], [2, 2], [-2, 2]]
        cut = polygon_contours([outer, hole], operation="difference", offset=-1, depth=8)
        vertices, faces = build_features([feature(), cut])
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_volume)
        self.assertAlmostEqual(mesh.volume, (20*14 - (64 - 16))*6)

    def test_contour_validation_rejects_touching_and_invalid_encodings(self):
        outer = [[0, 0], [10, 0], [10, 10], [0, 10]]
        tangent = [[10, 5], [12, 4], [12, 6]]
        crossing = [[8, 2], [12, 2], [12, 6], [8, 6]]
        overlap_side = [[10, 2], [12, 2], [12, 6], [10, 6]]
        for other in (tangent, crossing, overlap_side, outer[::-1]):
            with self.assertRaisesRegex(ValueError, "Контуры.*пересекаться или касаться"):
                checked_features([polygon_contours([outer, other])])
        for invalid in [polygon_contours([]), polygon_contours([outer] * (MAX_POLYGON_CONTOURS + 1)),
                        polygon_contours([outer], points=outer),
                        polygon_contours([[[i, j] for i in range(256)] for j in range(5)])]:
            with self.assertRaisesRegex(ValueError, "Операция 1"):
                checked_features([invalid])

    def test_curves_stay_parametric_and_can_extrude_a_hole(self):
        outer = dict(kind="path", points=[[-4, 0], [4, 0]], bulges=[1., 1.])
        inner = dict(kind="circle", center=[1, 0], radius=1.)
        source = polygon_curves([inner, outer], plane="XZ", offset=2, depth=-3)
        [checked] = checked_features([source])
        self.assertEqual(checked["curves"], source["curves"])
        self.assertNotIn("points", checked)
        self.assertNotIn("contours", checked)
        vertices, faces = build_features([checked])
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_volume)
        self.assertAlmostEqual(mesh.volume, 48 * 15 * math.sin(math.tau / 96) * 3)
        np.testing.assert_allclose(vertices.min(axis=0), [-4, -2, -4], atol=1e-12)
        np.testing.assert_allclose(vertices.max(axis=0), [4, 1, 4], atol=1e-12)

    def test_curve_sampling_increases_with_radius_and_keeps_quadrant_extents(self):
        radius = 1000.
        center = [-7., 13.]
        source = polygon_curves([dict(kind="circle", center=center, radius=radius)], depth=2.)
        vertices, faces = build_features([source])
        steps = min(2048, max(96, 4 * math.ceil(math.pi / (8 * math.asin(math.sqrt(.01 / radius))))))
        self.assertEqual(len(vertices), 2 * steps)
        np.testing.assert_allclose(vertices.min(axis=0), [center[0] - radius, center[1] - radius, 0.])
        np.testing.assert_allclose(vertices.max(axis=0), [center[0] + radius, center[1] + radius, 2.])
        self.assertTrue(trimesh.Trimesh(vertices, faces, process=False).is_volume)

    def test_curve_validation_rejects_analytic_tangent_and_invalid_metadata(self):
        alpha = .358
        circle = dict(kind="circle", center=[0, 0], radius=2.)
        tangent = dict(kind="circle", center=[2.5 * math.cos(alpha), 2.5 * math.sin(alpha)], radius=.5)
        with self.assertRaisesRegex(ValueError, "curves intersect, overlap or touch"):
            checked_features([polygon_curves([circle, tangent])])
        for invalid in [
            polygon_curves([circle], points=[[0, 0], [1, 0], [0, 1]]),
            polygon_curves([dict(circle, center=[9999, 0])]),
            polygon_curves([dict(circle, radius=math.nan)]),
            polygon_curves([dict(kind="path", points=[[-2, 0], [2, 0]], bulges=[True, 0])]),
            polygon_curves([dict(kind="path", points=[[-2, 0], [2, 0]], bulges=[1])]),
        ]:
            with self.assertRaisesRegex(ValueError, "Операция 1"):
                checked_features([invalid])

    def test_curved_profiles_can_send_1024_points_and_bulges_through_stdin(self):
        samples = np.linspace(0, math.tau, 256, endpoint=False) + .014
        curves = [dict(kind="path", points=np.column_stack((3 * ring + np.cos(samples),
                                                           np.sin(samples))).tolist(),
                       bulges=[-1.2345678901234567e-8] * 256)
                  for ring in range(4)]
        self.assertGreater(len(json.dumps({"curves": curves}, separators=(",", ":"))), 64 * 1024)
        vertices, faces = build_features([polygon_curves(curves)])
        self.assertTrue(trimesh.Trimesh(vertices, faces, process=False).is_volume)

    def test_solved_constraints_round_trip_and_keep_geometry_in_every_polygon_encoding(self):
        rectangular = [[0, 0], [4, 0], [4, 3], [0, 3]]
        constraints = [
            constraint("fixed", 1, value=[4, 0]),
            constraint("horizontal", 0),
            constraint("vertical", 3),
            constraint("distanceV", 1, value=3),
            constraint("distanceU", 2, value=-4),
        ]
        profiles = [
            polygon(rectangular, constraints=constraints),
            polygon_contours([rectangular], constraints=constraints),
            polygon_curves([dict(kind="path", points=rectangular, bulges=[0., 0., 0., 0.])],
                           constraints=constraints),
        ]
        for feature in profiles:
            with self.subTest(encoding=next(k for k in ("points", "contours", "curves") if k in feature)):
                [validated] = checked_features([feature])
                self.assertEqual(validated["constraints"], constraints)
                expected = build_features([{key: value for key, value in feature.items() if key != "constraints"}])
                actual = build_features([validated])
                np.testing.assert_array_equal(actual[0], expected[0])
                np.testing.assert_array_equal(actual[1], expected[1])
        self.assertNotIn("constraints", checked_features([polygon(rectangular, constraints=[])])[0])

    def test_curve_constraints_only_target_straight_sides_or_real_fixed_points(self):
        arc = dict(kind="path", points=[[-3, 0], [3, 0]], bulges=[1., 0.])
        circle = dict(kind="circle", center=[1, 2], radius=.5)
        allowed = [constraint("fixed", 0, contour=1, value=[1, 2]), constraint("distanceU", 1, value=-6.)]
        [checked] = checked_features([polygon_curves([arc, circle], constraints=allowed)])
        self.assertEqual(checked["constraints"], allowed)
        for bad, label in [
            (constraint("horizontal", 0), "прямого отрезка"),
            (constraint("distanceV", 0, contour=1, value=0), "прямого отрезка"),
            (constraint("fixed", 1, contour=1, value=[1.5, 2]), "Вершина"),
            (constraint("fixed", 0, contour=2, value=[1, 2]), "Контур"),
        ]:
            with self.subTest(constraint=bad):
                with self.assertRaisesRegex(ValueError, label):
                    checked_features([polygon_curves([arc, circle], constraints=[bad])])

    def test_constraints_reject_inconsistent_cycles_or_unsolved_geometry(self):
        points = [[0, 0], [4, 0], [4, 3], [0, 3]]
        bad_sets = [
            ([constraint("horizontal", 0), constraint("distanceV", 0, value=.25)], "противоречит"),
            ([constraint("fixed", 0, value=[0, 0]), constraint("fixed", 1, value=[5, 0]),
              constraint("distanceU", 0, value=4)], "противоречит"),
            ([constraint("distanceU", i, value=v) for i, v in enumerate([4, 0, -4, 1])], "противоречит"),
            ([constraint("distanceU", 2, value=4)], "не удовлетворяет"),
            ([constraint("vertical", 0)], "не удовлетворяет"),
            ([constraint("fixed", 0, value=[1, 0])], "не удовлетворяет"),
            ([constraint("horizontal", 0)] * 2, "повторяется"),
            ([constraint("horizontal", 0, value=0)], "не требуется"),
            ([constraint("distanceV", 0, value=math.nan)], "Расстояние"),
            ([constraint("distanceU", 0, value=20_001)], "Расстояние"),
            ([constraint("horizontal", True)], "Вершина"),
            ([constraint("horizontal", 0)] * (MAX_CONSTRAINTS + 1), "список"),
        ]
        for values, label in bad_sets:
            with self.subTest(label=label, constraints=values[:4]):
                with self.assertRaisesRegex(ValueError, label):
                    checked_features([polygon(points, constraints=values)])
        with self.assertRaisesRegex(ValueError, "только в контурном"):
            checked_features([feature(constraints=[constraint("horizontal", 0)])])
        [accepted] = checked_features([polygon(points, constraints=[constraint("distanceU", 0, value=4 + 1e-8)])])
        self.assertEqual(accepted["constraints"][0]["value"], 4 + 1e-8)


if __name__ == "__main__":
    unittest.main()
