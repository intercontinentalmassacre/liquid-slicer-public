// SPDX-License-Identifier: AGPL-3.0-only
//! Topological repair of an indexed, welded triangle mesh. Preserve all surviving face IDs
//! through an explicit correspondence table for support and drain annotations.
use anyhow::{Result, ensure};
use parry3d_f64::{
    bounding_volume::Aabb,
    na::{Isometry3, Point3, Vector2, Vector3},
    partitioning::Qbvh,
    query::details::distance_support_map_support_map,
    shape::{Segment, Triangle},
};
use serde::Serialize;
use spade::{ConstrainedDelaunayTriangulation, Point2, Triangulation};
use std::collections::{HashMap, HashSet};
use std::io::{Read, Write};

type Face = [u32; 3];
type Point = Vector3<f64>;
const REMOVED: u32 = u32::MAX;
const MAX_WARPED_RIM: usize = 64;
const MAX_SMALL_RIM: usize = 6;

#[derive(Clone, Copy, PartialEq, Eq, clap::ValueEnum)]
pub enum Mode {
    /// Clean, orient and fill eligible openings.
    Auto,
    /// Also remove redundant closed shells entirely enclosed in solid material.
    Advanced,
    /// Build a closed outer surface, removing enclosed shells and joining overlapping bodies.
    CoatedOuterSurface,
    /// Fill eligible openings with at most six boundary edges.
    SmallHoles,
    /// Fill eligible openings while preserving existing faces and winding.
    AllHoles,
    /// Align face winding while preserving openings.
    Orientation,
    /// Report defects of the original mesh without making repairs.
    Inspect,
}

fn is_zero(value: &usize) -> bool {
    *value == 0
}

#[derive(Default, Serialize)]
struct Report {
    duplicates: usize,
    degenerate: usize,
    flipped: usize,
    holes: usize,
    warped_holes: usize,
    open_edges: usize,
    open_edge_sample: Vec<(u32, u32)>,
    non_manifold: usize,
    conflicts: usize,
    face_count: usize,
    #[serde(skip_serializing_if = "is_zero")]
    vertex_count: usize,
    #[serde(skip_serializing_if = "is_zero")]
    removed_non_manifold_faces: usize,
    #[serde(skip_serializing_if = "is_zero")]
    remaining_duplicates: usize,
    #[serde(skip_serializing_if = "is_zero")]
    remaining_degenerate: usize,
    #[serde(skip_serializing_if = "is_zero")]
    inconsistent_edges: usize,
    #[serde(skip_serializing_if = "is_zero")]
    non_manifold_vertices: usize,
    #[serde(skip_serializing_if = "is_zero")]
    removed_shells: usize,
    #[serde(skip_serializing_if = "is_zero")]
    removed_shell_faces: usize,
    #[serde(skip_serializing_if = "is_zero")]
    redundant_shells: usize,
    #[serde(skip_serializing_if = "is_zero")]
    intersection_pairs: usize,
    #[serde(skip_serializing_if = "is_zero")]
    intersection_faces_unchecked: usize,
    #[serde(skip_serializing_if = "is_zero")]
    redundant_shells_unchecked: usize,
    #[serde(skip_serializing_if = "is_zero")]
    inverted_shells: usize,
    #[serde(skip_serializing_if = "is_zero")]
    inverted_shells_unchecked: usize,
}

fn key(mut f: Face) -> Face {
    f.sort_unstable();
    f
}

// The opposed vertex helps distinguish a missing patch from the outside of a flat sheet.
#[derive(Clone, Copy)]
struct Side {
    edge: (u32, u32),
    face: usize,
    forward: bool,
    opposite: u32,
}

struct Patch {
    faces: Vec<Face>,
    warped: bool,
}

struct Shell {
    origin: Point,
    bounds: Aabb,
    open_or_ambiguous: bool,
    volume: f64,
}

mod coat_union;
mod coated;
mod excess_shells;
mod inspect;

fn face_sides(face: usize, f: Face) -> [Side; 3] {
    std::array::from_fn(|k| {
        let (a, b) = (f[k], f[(k + 1) % 3]);
        Side {
            edge: (a.min(b), a.max(b)),
            forward: a < b,
            opposite: f[(k + 2) % 3],
            face,
        }
    })
}

fn measure_shells(vertices: &[Point], faces: &[Face], face_shells: &[u32], shells: &mut [Shell]) {
    let multiple = shells.len() > 1;
    for (&face, &id) in faces.iter().zip(face_shells) {
        let shell = &mut shells[id as usize];
        let points = face.map(|i| vertices[i as usize]);
        if multiple {
            for point in points {
                shell.bounds.take_point(Point3::from(point));
            }
        }
        if !shell.open_or_ambiguous {
            let [a, b, c] = points.map(|p| p - shell.origin);
            shell.volume += a.dot(&b.cross(&c));
        }
    }
}

fn isolated_inward_shells(shells: &[Shell]) -> Option<Vec<bool>> {
    let inward = |s: &Shell| !s.open_or_ambiguous && s.volume.is_finite() && s.volume < 0.;
    if !shells.iter().any(inward) {
        return None;
    }

    // An overlapping box may enclose a cavity or intersect the surface. Only
    // independently closed, spatially separate shells have an unambiguous outside.
    let multiple = shells.len() > 1;
    let mut index = Qbvh::new();
    if multiple {
        index.clear_and_rebuild(
            shells.iter().enumerate().map(|(i, s)| (i as u32, s.bounds)),
            0.,
        );
    }
    let mut nearby = Vec::new();
    Some(
        shells
            .iter()
            .map(|s| {
                if !inward(s) {
                    return false;
                }
                if !multiple {
                    return true;
                }
                nearby.clear();
                index.intersect_aabb(&s.bounds, &mut nearby);
                nearby.len() == 1
            })
            .collect(),
    )
}

fn orient_shells(
    vertices: &[Point],
    faces: &mut [Face],
    face_shells: &[u32],
    flipped: &[Option<bool>],
    shells: &mut [Shell],
    report: &mut Report,
) {
    if shells.iter().all(|s| s.open_or_ambiguous) {
        return;
    }
    measure_shells(vertices, faces, face_shells, shells);
    let Some(reverse) = isolated_inward_shells(shells) else {
        return;
    };
    for (shell, &reverse) in shells.iter_mut().zip(&reverse) {
        if reverse {
            shell.volume = -shell.volume;
        }
    }
    for (i, (face, &id)) in faces.iter_mut().zip(face_shells).enumerate() {
        if reverse[id as usize] {
            face.swap(1, 2);
            match flipped.get(i) {
                Some(Some(true)) => report.flipped -= 1,
                Some(_) => report.flipped += 1,
                None => {}
            }
        }
    }
}

fn face_bounds(f: Face, vertices: &[Point]) -> Aabb {
    Aabb::from_points(&f.map(|i| Point3::from(vertices[i as usize])))
}

fn degenerate(f: Face, vertices: &[Point]) -> bool {
    let [a, b, c] = f.map(|i| vertices[i as usize]);
    let ab = b - a;
    let ac = c - a;
    ab.cross(&ac).norm() <= 1e-14 * ab.norm() * ac.norm()
}

// A shared vertex permits point contact. Any further intersection reaches the
// opposite edge of at least one triangle (their intersection is convex).
fn clashes(cap: Face, wall: Face, vertices: &[Point]) -> bool {
    let origin = vertices[cap[0] as usize];
    let scale = cap
        .iter()
        .map(|&i| (vertices[i as usize] - origin).norm())
        .fold(0., f64::max);
    let point = |i: u32| Point3::from((vertices[i as usize] - origin) / scale);
    let triangle = |f: Face| Triangle::new(point(f[0]), point(f[1]), point(f[2]));
    let shared: Vec<_> = cap.into_iter().filter(|i| wall.contains(i)).collect();
    let identity = Isometry3::identity();
    const EPS: f64 = 1e-8;
    match shared.as_slice() {
        [] => distance_support_map_support_map(&identity, &triangle(cap), &triangle(wall)) <= EPS,
        &[v] => [(cap, wall), (wall, cap)].iter().any(|&(f, g)| {
            let i = f.iter().position(|&i| i == v).unwrap();
            let edge = Segment::new(point(f[(i + 1) % 3]), point(f[(i + 2) % 3]));
            distance_support_map_support_map(&identity, &edge, &triangle(g)) <= EPS
        }),
        &[a, b] => {
            // Two planes meeting along the shared edge can only overlap if
            // the opposite vertices lie in the same coplanar half-plane.
            let axis = point(b) - point(a);
            let transverse = |f: Face| {
                let c = f.into_iter().find(|&v| v != a && v != b).unwrap();
                axis.cross(&(point(c) - point(a))).normalize()
            };
            transverse(cap).dot(&transverse(wall)) >= 1. - EPS
        }
        _ => true,
    }
}

// Trace the left side of the directed rim through the triangulation. Reject
// split or crossing constraints and any new diagonal already in the mesh.
fn projected_cap(ring: &[u32], poly: &[Vector2<f64>], sides: &[Side]) -> Option<Vec<Face>> {
    let n = ring.len();
    let points = poly.iter().map(|p| Point2::new(p.x, p.y)).collect();
    let constraints = (0..n).map(|i| [i, (i + 1) % n]).collect();
    let mut conflict = false;
    let mesh =
        ConstrainedDelaunayTriangulation::<_>::try_bulk_load_cdt(points, constraints, |_| {
            conflict = true;
        })
        .ok()?;
    if conflict || mesh.num_vertices() != n || mesh.num_constraints() != n {
        return None;
    }

    let mut outside = vec![false; mesh.num_all_faces()];
    outside[mesh.outer_face().index()] = true;
    let mut stack = Vec::new();
    for constraint in mesh
        .undirected_edges()
        .filter(|edge| edge.is_constraint_edge())
    {
        let edge = constraint.as_directed();
        let from = edge.from().index();
        let to = edge.to().index();
        let oriented = if (from + 1) % n == to {
            edge
        } else if (to + 1) % n == from {
            edge.rev()
        } else {
            return None;
        };
        stack.push(oriented.face().as_inner()?);
        outside[oriented.rev().face().index()] = true;
    }

    let mut seen = vec![false; mesh.num_all_faces()];
    let mut faces = Vec::with_capacity(n - 2);
    while let Some(face) = stack.pop() {
        let id = face.index();
        if outside[id] {
            return None;
        }
        if seen[id] {
            continue;
        }
        seen[id] = true;
        for edge in face
            .adjacent_edges()
            .into_iter()
            .filter(|edge| !edge.is_constraint_edge())
        {
            let a = ring[edge.from().index()];
            let b = ring[edge.to().index()];
            if sides
                .binary_search_by_key(&(a.min(b), a.max(b)), |s| s.edge)
                .is_ok()
            {
                return None;
            }
            stack.push(edge.rev().face().as_inner()?);
        }
        faces.push(face.vertices().map(|v| ring[v.index()]));
    }
    (faces.len() == n - 2).then_some(faces)
}

fn patch(
    ring: &[u32],
    vertices: &[Point],
    sides: &[Side],
    opposite: &[u32],
    allow_large_warped: bool,
) -> Option<Patch> {
    let p = |i: usize| vertices[ring[i % ring.len()] as usize];
    let n = ring.len();
    let span = (1..n).map(|i| (p(i) - p(0)).norm()).fold(0., f64::max);
    if !span.is_finite() || span <= 0. {
        return None;
    }
    let q = |i: usize| (p(i) - p(0)) / span;
    let normal = (0..n)
        .map(|i| q(i).cross(&q(i + 1)))
        .sum::<Point>()
        .try_normalize(1e-10)?;
    let warped = (1..n).any(|i| q(i).dot(&normal).abs() > 1e-8);
    if warped && n > MAX_WARPED_RIM && !allow_large_warped {
        return None;
    }
    let u = (q(1) - normal * q(1).dot(&normal)).try_normalize(1e-10)?;
    let v = normal.cross(&u);
    let mut poly = Vec::with_capacity(n);
    let mut sheet_like = true;
    for i in 0..n {
        let point = q(i);
        let edge = (q(i + 1) - point).try_normalize(1e-10)?;
        let inward = normal.cross(&edge).try_normalize(1e-10)?;
        let neighbor = (vertices[opposite[ring[i] as usize] as usize] - p(i)) / span;
        let depth = neighbor.dot(&normal).abs();
        let inside = neighbor.dot(&inward);
        sheet_like &= inside > neighbor.dot(&edge.cross(&inward)).abs();
        if !warped && depth <= 1e-8 && inside > 0. {
            return None;
        }
        poly.push(Vector2::new(point.dot(&u), point.dot(&v)));
    }
    if warped {
        let rim_vertices: HashSet<_> = ring.iter().copied().collect();
        if sheet_like
            || ring
                .iter()
                .all(|&v| rim_vertices.contains(&opposite[v as usize]))
        {
            return None; // The rim can be the outer perimeter of a folded sheet.
        }
    }
    const MIN_ALIGNMENT: f64 = 0.25; // Avoid nearly edge-on facets in a warped patch.
    if n > MAX_WARPED_RIM {
        let faces = projected_cap(ring, &poly, sides)?;
        if warped
            && faces.iter().any(|f| {
                let [a, b, c] = f.map(|i| vertices[i as usize]);
                (b - a).cross(&(c - a)).normalize().dot(&normal) <= MIN_ALIGNMENT
            })
        {
            return None;
        }
        return Some(Patch { faces, warped });
    }
    // Reject crossed or touching segments, including a reversal at an adjacent vertex.
    let turn = |a: usize, b: usize, c: usize| (poly[b] - poly[a]).perp(&(poly[c] - poly[a]));
    const EPS: f64 = 1e-10;
    for i in 0..n {
        let j = (i + 1) % n;
        let k = (j + 1) % n;
        if turn(i, j, k).abs() <= EPS && (poly[i] - poly[j]).dot(&(poly[k] - poly[j])) > 0. {
            return None;
        }
        for k in i + 2..n {
            let l = (k + 1) % n;
            if l == i {
                continue;
            }
            if (0..2).any(|d| {
                poly[i][d].max(poly[j][d]) + EPS < poly[k][d].min(poly[l][d])
                    || poly[k][d].max(poly[l][d]) + EPS < poly[i][d].min(poly[j][d])
            }) {
                continue;
            }
            let same_side = |a: f64, b: f64| (a > EPS && b > EPS) || (a < -EPS && b < -EPS);
            if !same_side(turn(i, j, k), turn(i, j, l)) && !same_side(turn(k, l, i), turn(k, l, j))
            {
                return None;
            }
        }
    }
    // Clip convex ears only. Preserve boundary vertices and avoid adding a third
    // incident face to a diagonal already present elsewhere in the mesh.
    let alignment =
        |a: usize, b: usize, c: usize| (q(b) - q(a)).cross(&(q(c) - q(a))).normalize().dot(&normal);
    let mut active: Vec<_> = (0..n).collect();
    let mut cap = Vec::with_capacity(n - 2);
    while active.len() > 3 {
        let count = active.len();
        let mut ear = None;
        let mut best_alignment = MIN_ALIGNMENT;
        for j in 0..count {
            let (a, b, c) = (
                active[(j + count - 1) % count],
                active[j],
                active[(j + 1) % count],
            );
            if turn(a, b, c) <= EPS {
                continue;
            }
            let edge = (ring[a].min(ring[c]), ring[a].max(ring[c]));
            if sides.binary_search_by_key(&edge, |s| s.edge).is_ok() {
                continue;
            }
            if active.iter().any(|&i| {
                i != a
                    && i != b
                    && i != c
                    && turn(a, b, i) >= -EPS
                    && turn(b, c, i) >= -EPS
                    && turn(c, a, i) >= -EPS
            }) {
                continue;
            }
            if warped {
                let mut score = alignment(a, b, c);
                if count == 4 {
                    // Both facets depend on this last choice of diagonal.
                    score = score.min(alignment(a, c, active[(j + 2) % count]));
                }
                if score <= best_alignment {
                    continue;
                }
                best_alignment = score;
            }
            ear = Some((j, [ring[a], ring[b], ring[c]]));
            if !warped {
                break;
            }
        }
        let (j, face) = ear?;
        cap.push(face);
        active.remove(j);
    }
    let [a, b, c] = active[..] else {
        return None;
    };
    if turn(a, b, c) <= EPS || (warped && alignment(a, b, c) <= MIN_ALIGNMENT) {
        return None;
    }
    cap.push([ring[a], ring[b], ring[c]]);
    Some(Patch { faces: cap, warped })
}

// A manifold vertex has one fan of triangles connected through the edges
// incident to that vertex. A second fan makes even a simple rim unsafe to cap.
fn mark_disconnected_fans(
    faces: &[Face],
    adjacent: &[[(usize, bool); 3]],
    bad_vertices: &mut [bool],
) {
    let mut visited = vec![[false; 3]; faces.len()];
    let mut seen_vertex = vec![false; bad_vertices.len()];
    let mut stack = Vec::new();
    for (i, face) in faces.iter().enumerate() {
        for (corner, &vertex) in face.iter().enumerate() {
            let v = vertex as usize;
            if visited[i][corner] || bad_vertices[v] || face[..corner].contains(&vertex) {
                continue;
            }
            if seen_vertex[v] {
                bad_vertices[v] = true;
                continue;
            }
            seen_vertex[v] = true;
            visited[i][corner] = true;
            stack.push(i);
            while let Some(face) = stack.pop() {
                for &(neighbor, _) in &adjacent[face] {
                    if neighbor != usize::MAX
                        && let Some(corner) = faces[neighbor].iter().position(|&id| id == vertex)
                        && !visited[neighbor][corner]
                    {
                        visited[neighbor][corner] = true;
                        stack.push(neighbor);
                    }
                }
            }
        }
    }
}

fn cap_fits(
    cap: &Patch,
    vertices: &[Point],
    faces: &[Face],
    face_tree: &mut Option<Qbvh<u32>>,
    nearby: &mut Vec<u32>,
) -> bool {
    let index = face_tree.get_or_insert_with(|| {
        let mut index = Qbvh::new();
        index.clear_and_rebuild(
            faces
                .iter()
                .enumerate()
                .map(|(i, &f)| (i as u32, face_bounds(f, vertices))),
            0.,
        );
        index
    });
    cap.faces.iter().all(|&f| {
        if degenerate(f, vertices) {
            return false;
        }
        nearby.clear();
        index.intersect_aabb(&face_bounds(f, vertices), nearby);
        !nearby.iter().any(|&i| {
            let wall = faces[i as usize];
            degenerate(wall, vertices) || clashes(f, wall, vertices)
        })
    })
}

struct BoundaryComponent {
    edges: Vec<usize>,
    bounds: Aabb,
}

// Reject both caps at an intersection. In particular, two coplanar nested rims
// may bound an opening that neither of their disk-shaped caps should seal.
fn overlapping_caps(caps: &[(BoundaryComponent, Patch)], vertices: &[Point]) -> Vec<bool> {
    let mut conflicts = vec![false; caps.len()];
    if caps.len() < 2 {
        return conflicts;
    }
    let faces: Vec<_> = caps
        .iter()
        .enumerate()
        .flat_map(|(id, (_, cap))| cap.faces.iter().map(move |&f| (id, f)))
        .collect();
    let bounds: Vec<_> = faces
        .iter()
        .map(|&(_, f)| face_bounds(f, vertices))
        .collect();
    let mut tree = Qbvh::new();
    tree.clear_and_rebuild(
        bounds
            .iter()
            .enumerate()
            .map(|(i, &bounds)| (i as u32, bounds)),
        0.,
    );
    let mut nearby = Vec::new();
    for (i, &(id, face)) in faces.iter().enumerate() {
        nearby.clear();
        tree.intersect_aabb(&bounds[i], &mut nearby);
        for &j in &nearby {
            let (other, wall) = faces[j as usize];
            if other > id && !(conflicts[id] && conflicts[other]) && clashes(face, wall, vertices) {
                conflicts[id] = true;
                conflicts[other] = true;
            }
        }
    }
    conflicts
}

fn fill_holes(
    vertices: &[Point],
    faces: &mut Vec<Face>,
    sides: &[Side],
    boundary: &[Side],
    unsafe_rim_side: &[bool],
    small_only: bool,
    report: &mut Report,
) {
    if boundary.is_empty() {
        return;
    }
    let mut incident = vec![Vec::new(); vertices.len()];
    let mut next = vec![REMOVED; vertices.len()];
    let mut opposite = vec![REMOVED; vertices.len()];
    for (i, s) in boundary.iter().enumerate() {
        let (lo, hi) = s.edge;
        incident[lo as usize].push(i);
        incident[hi as usize].push(i);
        let (a, b) = if s.forward { (hi, lo) } else { (lo, hi) };
        next[a as usize] = b;
        opposite[a as usize] = s.opposite;
    }

    let mut components = Vec::new();
    let mut seen = vec![false; boundary.len()];
    let mut seen_vertex = vec![false; vertices.len()];
    for seed in 0..boundary.len() {
        if seen[seed] {
            continue;
        }
        let mut edges = vec![seed];
        let mut bounds = Aabb::new_invalid();
        let mut cursor = 0;
        seen[seed] = true;
        while cursor < edges.len() {
            let (a, b) = boundary[edges[cursor]].edge;
            cursor += 1;
            for v in [a as usize, b as usize] {
                if seen_vertex[v] {
                    continue;
                }
                seen_vertex[v] = true;
                bounds.take_point(Point3::from(vertices[v]));
                for &e in &incident[v] {
                    if !seen[e] {
                        seen[e] = true;
                        edges.push(e);
                    }
                }
            }
        }
        components.push(BoundaryComponent { edges, bounds });
    }
    let tree = small_only.then(|| {
        // Include branched and inconsistently oriented rims in the overlap test.
        let mut tree = Qbvh::new();
        tree.clear_and_rebuild(
            components
                .iter()
                .enumerate()
                .map(|(i, c)| (i as u32, c.bounds)),
            0.,
        );
        tree
    });
    let mut nearby = Vec::new();
    let mut caps = Vec::new();
    for component in components {
        let n = component.edges.len();
        if n < 3
            || (small_only && n > MAX_SMALL_RIM)
            || component.edges.iter().any(|&i| {
                let side = &boundary[i];
                unsafe_rim_side[i]
                    || incident[side.edge.0 as usize].len() != 2
                    || incident[side.edge.1 as usize].len() != 2
            })
        {
            continue;
        }
        let start = boundary[component.edges[0]].edge.0;
        let mut ring = Vec::with_capacity(n);
        let mut v = start;
        while v != REMOVED && ring.len() < n {
            ring.push(v);
            v = next[v as usize];
            if v == start {
                break;
            }
        }
        if v != start || ring.len() != n {
            continue;
        }
        if let Some(tree) = &tree {
            nearby.clear();
            tree.intersect_aabb(&component.bounds, &mut nearby);
            if nearby.len() != 1 {
                continue;
            }
        }
        if let Some(cap) = patch(&ring, vertices, sides, &opposite, !small_only) {
            caps.push((component, cap));
        }
    }
    let conflicts = if small_only {
        vec![false; caps.len()]
    } else {
        overlapping_caps(&caps, vertices)
    };
    let original_count = faces.len();
    let mut face_tree = None;
    let mut filled = vec![false; boundary.len()];
    for ((component, cap), conflict) in caps.into_iter().zip(conflicts) {
        if !conflict
            && cap_fits(
                &cap,
                vertices,
                &faces[..original_count],
                &mut face_tree,
                &mut nearby,
            )
        {
            report.holes += 1;
            report.warped_holes += usize::from(cap.warped);
            report.open_edges -= component.edges.len();
            faces.extend(cap.faces);
            for i in component.edges {
                filled[i] = true;
            }
        }
    }
    report.open_edge_sample = boundary
        .iter()
        .zip(filled)
        .filter_map(|(side, filled)| (!filled).then_some(side.edge))
        .take(4096)
        .collect();
}

#[cfg(test)]
fn repair(vertices: &[Point], input: &[Face]) -> Result<(Report, Vec<Face>, Vec<u32>)> {
    repair_with_mode(vertices, input, Mode::Auto)
}

fn repair_with_mode(
    vertices: &[Point],
    input: &[Face],
    mode: Mode,
) -> Result<(Report, Vec<Face>, Vec<u32>)> {
    let mut report = Report::default();
    let mut faces = Vec::new();
    let mut lookup = HashMap::new();
    let mut remap = Vec::with_capacity(input.len());
    let coated = mode == Mode::CoatedOuterSurface;
    let auto = matches!(mode, Mode::Auto | Mode::Advanced | Mode::CoatedOuterSurface);
    let only_fill = matches!(mode, Mode::SmallHoles | Mode::AllHoles);
    let inspect = mode == Mode::Inspect;
    let mut unsafe_face = Vec::with_capacity(input.len());
    for &f in input {
        ensure!(
            f.iter().all(|&i| (i as usize) < vertices.len()),
            "Индекс вершины вне сетки."
        );
        let invalid = degenerate(f, vertices);
        if invalid {
            if auto {
                remap.push(REMOVED);
                report.degenerate += 1;
                continue;
            }
            report.remaining_degenerate += 1;
        }
        let duplicate = lookup.get(&key(f)).copied();
        if let Some(id) = duplicate {
            if auto {
                remap.push(id);
                report.duplicates += 1;
                continue;
            }
            report.remaining_duplicates += 1;
            unsafe_face[id as usize] = true;
        }
        let id = u32::try_from(faces.len())?;
        lookup.insert(key(f), id);
        remap.push(id);
        faces.push(f);
        unsafe_face.push(invalid || duplicate.is_some());
    }
    ensure!(
        !faces.is_empty(),
        "После удаления вырожденных граней в модели не остаётся поверхности."
    );
    drop(lookup);
    let mut sides = Vec::with_capacity(faces.len() * 3);
    for (face, &f) in faces.iter().enumerate() {
        sides.extend(
            face_sides(face, f)
                .into_iter()
                .filter(|s| auto || s.edge.0 != s.edge.1),
        );
    }
    if auto {
        sides.sort_unstable_by_key(|s| s.edge);
    } else {
        sides.sort_unstable_by_key(|s| (s.edge, s.face));
        sides.dedup_by_key(|s| (s.edge, s.face));
    }
    let mut adjacent = vec![[(usize::MAX, false); 3]; faces.len()];
    let mut degree = vec![0; faces.len()];
    let check_fans = !auto || mode == Mode::Advanced || coated;
    let mut bad_vertices = if check_fans {
        vec![false; vertices.len()]
    } else {
        Vec::new()
    };
    let mut boundary = Vec::new();
    for edge in sides.chunk_by(|a, b| a.edge == b.edge) {
        match edge {
            [s] => boundary.push(*s),
            [a, b] => {
                for (a, b) in [(a, b), (b, a)] {
                    adjacent[a.face][degree[a.face]] = (b.face, a.forward == b.forward);
                    degree[a.face] += 1;
                }
            }
            many => {
                report.non_manifold += 1;
                if !auto {
                    let (a, b) = many[0].edge;
                    bad_vertices[a as usize] = true;
                    bad_vertices[b as usize] = true;
                }
                for s in many {
                    unsafe_face[s.face] = true;
                }
            }
        }
    }
    if check_fans {
        mark_disconnected_fans(&faces, &adjacent, &mut bad_vertices);
        report.non_manifold_vertices = bad_vertices.iter().filter(|&&bad| bad).count();
        if !auto && mode != Mode::AllHoles {
            for (face, bad) in faces.iter().zip(&mut unsafe_face) {
                *bad |= face.iter().any(|&v| bad_vertices[v as usize]);
            }
        }
    }
    let mut flip = vec![None; faces.len()];
    let mut shells = Vec::new();
    let mut face_shells = vec![REMOVED; faces.len()];
    for seed in 0..faces.len() {
        if flip[seed].is_some() {
            continue;
        }
        let mut component = vec![seed];
        flip[seed] = Some(false);
        let mut cursor = 0;
        let mut conflict = false;
        while cursor < component.len() {
            let i = component[cursor];
            cursor += 1;
            for &(j, reverse) in &adjacent[i][..degree[i]] {
                let required = flip[i].unwrap() ^ reverse;
                if let Some(old) = flip[j] {
                    conflict |= old != required;
                } else {
                    flip[j] = Some(required);
                    component.push(j);
                }
            }
        }
        report.conflicts += usize::from(conflict);
        let blocked = conflict || component.iter().any(|&i| unsafe_face[i]);
        let misoriented = inspect && component.iter().any(|&i| flip[i] == Some(true));
        let invert =
            component.iter().filter(|&&i| flip[i] == Some(true)).count() > component.len() / 2;
        let shell = u32::try_from(shells.len())?;
        shells.push(Shell {
            origin: vertices[faces[seed][0] as usize],
            bounds: Aabb::new_invalid(),
            open_or_ambiguous: blocked || misoriented,
            volume: 0.,
        });
        for i in component {
            face_shells[i] = shell;
            if mode != Mode::AllHoles {
                unsafe_face[i] = blocked;
            }
            flip[i] = Some(!inspect && !only_fill && !blocked && (flip[i].unwrap() ^ invert));
            if flip[i] == Some(true) {
                faces[i].swap(1, 2);
                report.flipped += 1;
            }
        }
    }
    report.open_edges = boundary.len();
    if coated {
        let unsafe_rim_side: Vec<_> = boundary
            .iter_mut()
            .map(|s| {
                s.forward ^= flip[s.face].unwrap();
                unsafe_face[s.face]
                    || bad_vertices[s.edge.0 as usize]
                    || bad_vertices[s.edge.1 as usize]
            })
            .collect();
        fill_holes(
            vertices,
            &mut faces,
            &sides,
            &boundary,
            &unsafe_rim_side,
            false,
            &mut report,
        );
        report.face_count = faces.len();
        return Ok((report, faces, remap));
    }
    if !auto {
        let forward = |side: &Side| side.forward ^ flip[side.face].unwrap();
        report.inconsistent_edges = sides
            .chunk_by(|a, b| a.edge == b.edge)
            .filter(|edge| matches!(edge, [a, b] if forward(a) == forward(b)))
            .count();
        if only_fill {
            let unsafe_rim_side: Vec<_> = boundary
                .iter()
                .map(|s| {
                    unsafe_face[s.face]
                        || bad_vertices[s.edge.0 as usize]
                        || bad_vertices[s.edge.1 as usize]
                })
                .collect();
            fill_holes(
                vertices,
                &mut faces,
                &sides,
                &boundary,
                &unsafe_rim_side,
                mode == Mode::SmallHoles,
                &mut report,
            );
        } else {
            for side in &boundary {
                shells[face_shells[side.face] as usize].open_or_ambiguous = true;
            }
            report.open_edge_sample = boundary.iter().map(|side| side.edge).take(4096).collect();
            if inspect {
                inspect::detect(vertices, &faces, &face_shells, &mut shells, &mut report);
            } else {
                orient_shells(
                    vertices,
                    &mut faces,
                    &face_shells,
                    &flip,
                    &mut shells,
                    &mut report,
                );
            }
        }
        report.face_count = faces.len();
        return Ok((report, faces, remap));
    }
    let mut next = vec![REMOVED; vertices.len()];
    let mut opposite = vec![REMOVED; vertices.len()];
    let mut incidence = vec![(0u32, 0u32); vertices.len()];
    for s in &boundary {
        let (lo, hi) = s.edge;
        let (a, b) = if s.forward ^ flip[s.face].unwrap() {
            (hi, lo)
        } else {
            (lo, hi)
        };
        incidence[a as usize].0 += 1;
        incidence[b as usize].1 += 1;
        if !unsafe_face[s.face] {
            next[a as usize] = b;
            opposite[a as usize] = s.opposite;
        }
    }
    let mut seen = vec![false; vertices.len()];
    let mut rings = Vec::new();
    for start in 0..vertices.len() {
        if seen[start] || next[start] == REMOVED {
            continue;
        }
        let mut ring = Vec::new();
        let mut at = start;
        while !seen[at] && incidence[at] == (1, 1) && next[at] != REMOVED {
            seen[at] = true;
            ring.push(at as u32);
            at = next[at] as usize;
        }
        if !ring.is_empty() {
            let mut bounds = Aabb::new_invalid();
            for &v in &ring {
                bounds.take_point(Point3::from(vertices[v as usize]));
            }
            rings.push((ring, bounds, at == start));
        }
    }
    // Ambiguous nearby or nested loops must not be sealed by overlapping caps.
    let mut tree = Qbvh::new();
    tree.clear_and_rebuild(rings.iter().enumerate().map(|(i, r)| (i as u32, r.1)), 0.);
    let mut capped = vec![false; vertices.len()];
    let original_count = faces.len();
    let mut face_tree = None;
    for (ring, bounds, closed) in &rings {
        if !closed || ring.len() < 3 {
            continue;
        }
        let mut nearby = Vec::new();
        tree.intersect_aabb(bounds, &mut nearby);
        if nearby.len() == 1
            && let Some(cap) = patch(ring, vertices, &sides, &opposite, false)
        {
            // Cap triangles are disjoint in projection and previous caps
            // belong to disjoint rim boxes. Only the old surface can interfere.
            if !cap_fits(
                &cap,
                vertices,
                &faces[..original_count],
                &mut face_tree,
                &mut nearby,
            ) {
                continue;
            }
            report.warped_holes += usize::from(cap.warped);
            for &v in ring {
                capped[v as usize] = true;
            }
            let a = ring[0];
            let b = ring[1];
            let boundary_edge = (a.min(b), a.max(b));
            let side = sides
                .binary_search_by_key(&boundary_edge, |s| s.edge)
                .unwrap();
            face_shells.extend(std::iter::repeat_n(
                face_shells[sides[side].face],
                cap.faces.len(),
            ));
            faces.extend(cap.faces);
            report.holes += 1;
            report.open_edges -= ring.len();
        }
    }
    for side in boundary {
        if !capped[side.edge.0 as usize] {
            shells[face_shells[side.face] as usize].open_or_ambiguous = true;
            if report.open_edge_sample.len() < 4096 {
                report.open_edge_sample.push(side.edge);
            }
        }
    }
    orient_shells(
        vertices,
        &mut faces,
        &face_shells,
        &flip,
        &mut shells,
        &mut report,
    );
    if mode == Mode::Advanced {
        for (face, &id) in faces.iter().zip(&face_shells) {
            if face.iter().any(|&v| bad_vertices[v as usize]) {
                shells[id as usize].open_or_ambiguous = true;
            }
        }
        excess_shells::remove(
            vertices,
            &mut faces,
            &face_shells,
            &shells,
            &mut remap,
            &mut report,
        );
    }
    report.face_count = faces.len();
    Ok((report, faces, remap))
}

/// Input is a little-endian u32 vertex count, f64 XYZ triples, then u32 face triples.
/// Output is one JSON report line, repaired face triples and one destination ID per old face.
/// The coated mode includes a vertex count in the report and writes f64 XYZ triples before faces.
/// Targeted modes keep every original face ID and report defects they leave in place.
pub fn run(mode: Mode, mut input: impl Read, mut output: impl Write) -> Result<()> {
    let mut bytes = Vec::new();
    input.read_to_end(&mut bytes)?;
    ensure!(bytes.len() >= 4, "Пустая сетка.");
    let count = u32::from_le_bytes(bytes[..4].try_into()?) as usize;
    let end = 4 + count
        .checked_mul(24)
        .ok_or_else(|| anyhow::anyhow!("Размер сетки слишком велик."))?;
    ensure!(
        end <= bytes.len() && (bytes.len() - end).is_multiple_of(12),
        "Некорректная сетка."
    );
    let mut vertices = Vec::with_capacity(count);
    for v in bytes[4..end].as_chunks::<24>().0 {
        let value = |i: usize| f64::from_le_bytes(v[i..i + 8].try_into().unwrap());
        let p = Point::new(value(0), value(8), value(16));
        ensure!(
            p.iter().all(|x| x.is_finite()),
            "Некорректные координаты сетки."
        );
        vertices.push(p);
    }
    let faces: Vec<Face> = bytes[end..]
        .as_chunks::<12>()
        .0
        .iter()
        .map(|f| {
            let value = |i: usize| u32::from_le_bytes(f[i..i + 4].try_into().unwrap());
            [value(0), value(4), value(8)]
        })
        .collect();
    drop(bytes);
    let (report, fixed_vertices, fixed, remap) = if mode == Mode::CoatedOuterSurface {
        coated::repair(&vertices, &faces)?
    } else {
        let (report, fixed, remap) = repair_with_mode(&vertices, &faces, mode)?;
        (report, Vec::new(), fixed, remap)
    };
    serde_json::to_writer(&mut output, &report)?;
    output.write_all(b"\n")?;
    for point in fixed_vertices {
        for value in point.iter() {
            output.write_all(&value.to_le_bytes())?;
        }
    }
    for i in fixed.into_iter().flatten().chain(remap) {
        output.write_all(&i.to_le_bytes())?;
    }
    output.flush()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cube() -> (Vec<Point>, Vec<Face>) {
        let vertices = [
            [0., 0., 0.],
            [1., 0., 0.],
            [1., 1., 0.],
            [0., 1., 0.],
            [0., 0., 1.],
            [1., 0., 1.],
            [1., 1., 1.],
            [0., 1., 1.],
        ]
        .map(Point::from)
        .to_vec();
        let faces = vec![
            [0, 2, 1],
            [0, 3, 2],
            [0, 1, 5],
            [0, 5, 4],
            [1, 2, 6],
            [1, 6, 5],
            [2, 3, 7],
            [2, 7, 6],
            [3, 0, 4],
            [3, 4, 7],
            [4, 5, 6],
            [4, 6, 7],
        ];
        (vertices, faces)
    }

    #[test]
    fn coated_removes_a_welded_inner_partition_and_dangling_face() {
        let (mut vertices, _) = cube();
        let seam: Vec<_> = vertices[..4]
            .iter()
            .map(|p| Point::new(p.x, p.y, 0.5))
            .collect();
        vertices.extend(seam);
        vertices.push(Point::new(0.5, -1., 1.));
        let mut outer = vec![[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7]];
        for i in 0..4 {
            let j = (i + 1) % 4;
            outer.extend([
                [i, j, j + 8],
                [i, j + 8, i + 8],
                [i + 8, j + 8, j + 4],
                [i + 8, j + 4, i + 4],
            ]);
        }
        let mut input = outer.clone();
        input.extend([[8, 9, 10], [8, 10, 11], [5, 4, 12]]);
        let (report, positions, faces, remap) = coated::repair(&vertices, &input).unwrap();
        assert_eq!(report.removed_non_manifold_faces, 3);
        assert_eq!(positions, vertices[..12]);
        assert_eq!(faces, outer);
        assert!(
            remap[..outer.len()]
                .iter()
                .copied()
                .eq(0..outer.len() as u32)
        );
        assert_eq!(remap[outer.len()..], [REMOVED; 3]);
    }

    #[test]
    fn coated_preserves_a_closed_through_bore_exactly() {
        let outline = [[0., 0.], [4., 0.], [4., 4.], [0., 4.]];
        let hole = [[1., 1.], [3., 1.], [3., 3.], [1., 3.]];
        let vertices: Vec<_> = [0., 1.]
            .into_iter()
            .flat_map(|z| {
                outline
                    .into_iter()
                    .chain(hole)
                    .map(move |[x, y]| Point::new(x, y, z))
            })
            .collect();
        let mut input = Vec::new();
        for i in 0..4 {
            let j = (i + 1) % 4;
            for [a, b, c, d] in [
                [i, j, j + 8, i + 8],
                [i + 4, i + 12, j + 12, j + 4],
                [i + 8, j + 8, j + 12, i + 12],
                [i, i + 4, j + 4, j],
            ] {
                input.extend([[a, b, c], [a, c, d]]);
            }
        }
        let (report, positions, faces, remap) = coated::repair(&vertices, &input).unwrap();
        assert_eq!((report.holes, report.flipped, report.open_edges), (0, 0, 0));
        assert_eq!(positions, vertices);
        assert_eq!(faces, input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    #[test]
    fn coated_binary_stream_writes_vertices_and_remaps_only_geometric_survivors() {
        let (vertices, mut input) = cube();
        input.truncate(10);
        input[3].swap(1, 2);
        input.extend([[5, 1, 0], [3, 3, 4]]);
        let encode = |faces: &[Face]| {
            let mut request = (vertices.len() as u32).to_le_bytes().to_vec();
            for point in &vertices {
                request.extend(point.iter().flat_map(|x| x.to_le_bytes()));
            }
            request.extend(faces.iter().flatten().flat_map(|i| i.to_le_bytes()));
            request
        };
        let mut result = Vec::new();
        run(
            Mode::CoatedOuterSurface,
            encode(&input).as_slice(),
            &mut result,
        )
        .unwrap();
        let end = result.iter().position(|&b| b == b'\n').unwrap();
        let report: serde_json::Value = serde_json::from_slice(&result[..end]).unwrap();
        assert_eq!(report["vertex_count"], 8);
        assert_eq!(report["face_count"], 12);
        assert_eq!(report["holes"], 1);
        assert_eq!(report["flipped"], 1);
        assert_eq!(report["duplicates"], 1);
        assert_eq!(report["degenerate"], 1);
        let bytes = &result[end + 1..];
        assert_eq!(&bytes[..8 * 24], &encode(&[])[4..]);
        let (faces, remap) = bytes[8 * 24..].split_at(12 * 12);
        let integers = |bytes: &[u8]| {
            bytes
                .as_chunks::<4>()
                .0
                .iter()
                .map(|b| u32::from_le_bytes(*b))
                .collect::<Vec<_>>()
        };
        assert_eq!(integers(remap), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 2, REMOVED]);
        let fixed: Vec<_> = faces
            .as_chunks::<12>()
            .0
            .iter()
            .map(|b| integers(b).try_into().unwrap())
            .collect();
        let (report, positions, again, _) = coated::repair(&vertices, &fixed).unwrap();
        assert_eq!((report.holes, report.flipped), (0, 0));
        assert_eq!(positions, vertices);
        assert_eq!(again, fixed);

        let mut failed = Vec::new();
        assert!(
            run(
                Mode::CoatedOuterSurface,
                encode(&input[..1]).as_slice(),
                &mut failed
            )
            .is_err()
        );
        assert!(failed.is_empty());
    }

    #[test]
    fn cleans_caps_reorients_and_is_idempotent() {
        let (v, mut faces) = cube();
        faces.truncate(10);
        faces[3].swap(1, 2);
        faces.extend([[5, 1, 0], [3, 3, 4]]);
        let (r, f, map) = repair(&v, &faces).unwrap();
        assert_eq!(
            (
                r.duplicates,
                r.degenerate,
                r.flipped,
                r.holes,
                r.open_edges,
                r.non_manifold
            ),
            (1, 1, 1, 1, 0, 0)
        );
        assert_eq!((map[10], map[11]), (2, REMOVED));
        assert_eq!(f.len(), 12);
        let (r, again, _) = repair(&v, &f).unwrap();
        assert_eq!((r.flipped, r.holes, r.open_edges), (0, 0, 0));
        assert_eq!(f, again);
    }

    #[test]
    fn no_fake_cap_on_a_sheet_or_a_branched_edge() {
        let (v, _) = cube();
        let (r, _, _) = repair(&v, &[[0, 2, 1], [0, 3, 2]]).unwrap();
        assert_eq!((r.holes, r.open_edges), (0, 4));
        let (r, _, _) = repair(&v, &[[0, 1, 2], [0, 1, 3], [0, 1, 4]]).unwrap();
        assert_eq!((r.holes, r.non_manifold, r.open_edges), (0, 1, 6));
        assert!(repair(&v, &[[0, 0, 0]]).is_err());
        assert!(repair(&v, &[[0, 1, 20]]).is_err());
    }

    #[test]
    fn closes_a_tilted_concave_prism_with_collinear_boundary_vertices() {
        // The first corner is reflex, and the straight section has an extra vertex.
        let outline = [
            (1., 1.),
            (1., 3.),
            (0., 3.),
            (0., 0.),
            (1., 0.),
            (3., 0.),
            (3., 1.),
        ];
        let vertices: Vec<_> = [0., 1.]
            .into_iter()
            .flat_map(|h| {
                outline.map(move |(x, y)| Point::new(x + 12., y - 50., h + 0.3 * x + 0.7 * y))
            })
            .collect();
        let mut input = vec![[0, 2, 1], [0, 3, 2], [0, 4, 3], [0, 5, 4], [0, 6, 5]];
        for i in 0..7 {
            let j = (i + 1) % 7;
            input.extend([[i, j, j + 7], [i, j + 7, i + 7]]);
        }
        for reversed in [false, true] {
            if reversed {
                for f in &mut input {
                    f.swap(1, 2);
                }
            }
            let (r, faces, _) = repair(&vertices, &input).unwrap();
            assert_eq!(
                (r.holes, r.open_edges, faces.len()),
                (1, 0, input.len() + 5)
            );
            assert!(r.open_edge_sample.is_empty());
            let area: f64 = faces[input.len()..]
                .iter()
                .map(|f| {
                    let [a, b, c] = f.map(|i| vertices[i as usize]);
                    (b - a).cross(&(c - a)).z * 0.5
                })
                .sum();
            assert!((area - 5.).abs() < 1e-9);
            let (again, same, _) = repair(&vertices, &faces).unwrap();
            assert_eq!((again.holes, again.flipped, again.open_edges), (0, 0, 0));
            assert_eq!(faces, same);
        }
    }

    #[test]
    fn repairs_both_planar_and_warped_rims_but_leaves_crossed_rims_open() {
        let (mut v, mut f) = cube();
        f.truncate(10);
        let (mut bent, walls) = cube();
        bent[6].z += 0.2;
        v.extend(bent.into_iter().map(|p| p + Point::new(3., 0., 0.)));
        f.extend(walls[..10].iter().map(|f| f.map(|i| i + 8)));
        let (r, fixed, mapping) = repair(&v, &f).unwrap();
        assert_eq!((r.holes, r.warped_holes, r.open_edges), (2, 1, 0));
        assert!(r.open_edge_sample.is_empty());
        assert_eq!(&fixed[..f.len()], f);
        assert!(mapping.into_iter().eq(0..f.len() as u32));
        let (again, same, _) = repair(&v, &fixed).unwrap();
        assert_eq!(
            (
                again.holes,
                again.flipped,
                again.open_edges,
                again.non_manifold
            ),
            (0, 0, 0, 0)
        );
        assert_eq!(fixed, same);
        let (mut v, f) = cube();
        v.swap(6, 7);
        v[6].x -= 0.5; // Crossed contour with nonzero signed area.
        let (r, _, _) = repair(&v, &f[..10]).unwrap();
        assert_eq!((r.holes, r.open_edges), (0, 4));
    }

    #[test]
    fn skips_a_warped_patch_that_cuts_through_a_folded_wall() {
        let (mut v, mut f) = cube();
        f.truncate(10);
        v[6].z += 0.25;
        // Pull a bottom corner through the missing top, into its interior.
        v[0] = Point::new(0.4, 0.4, 1.5);
        let (r, fixed, _) = repair(&v, &f).unwrap();
        assert_eq!((r.holes, r.open_edges), (0, 4));
        assert_eq!(r.open_edge_sample, vec![(4, 5), (4, 7), (5, 6), (6, 7)]);
        assert_eq!(fixed, f);
        let sheet = [[4, 5, 6], [4, 6, 7]];
        let (r, fixed, _) = repair(&v, &sheet).unwrap();
        assert_eq!((r.holes, r.open_edges), (0, 4));
        assert_eq!(fixed, sheet);
    }

    #[test]
    fn skips_a_planar_patch_that_cuts_through_a_closed_shell() {
        let (mut vertices, mut faces) = cube();
        faces.truncate(10);
        let (obstacle, obstacle_faces) = cube();
        vertices.extend(
            obstacle
                .into_iter()
                .map(|p| p * 0.25 + Point::new(0.35, 0.35, 0.9)),
        );
        faces.extend(obstacle_faces.into_iter().map(|f| f.map(|i| i + 8)));
        for mode in [Mode::Auto, Mode::SmallHoles, Mode::AllHoles] {
            let (report, fixed, remap) = repair_with_mode(&vertices, &faces, mode).unwrap();
            assert_eq!((report.holes, report.open_edges), (0, 4));
            assert_eq!(
                report.open_edge_sample,
                vec![(4, 5), (4, 7), (5, 6), (6, 7)]
            );
            assert_eq!(fixed, faces);
            assert!(remap.into_iter().eq(0..faces.len() as u32));
        }
    }

    #[test]
    fn closes_a_dense_concave_planar_rim_without_changing_original_faces() {
        let n = 96u32;
        let mut vertices: Vec<_> = [0., 1.]
            .into_iter()
            .flat_map(|z| {
                (0..n).map(move |i| {
                    let t = f64::from(i) * std::f64::consts::TAU / f64::from(n);
                    let r = if i % 2 == 0 { 1. } else { 0.85 };
                    Point::new(r * t.cos(), r * t.sin(), z)
                })
            })
            .collect();
        vertices.push(Point::zeros());
        let mut input = Vec::new();
        for i in 0..n {
            let j = (i + 1) % n;
            input.extend([[i, j, j + n], [i, j + n, i + n], [2 * n, j, i]]);
        }
        let (report, fixed, remap) = repair(&vertices, &input).unwrap();
        assert_eq!(
            (report.holes, report.open_edges, report.warped_holes),
            (1, 0, 0)
        );
        assert_eq!(fixed.len(), input.len() + n as usize - 2);
        assert_eq!(fixed[..input.len()], input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
        let area: f64 = fixed[input.len()..]
            .iter()
            .map(|&face| {
                let [a, b, c] = face.map(|i| vertices[i as usize]);
                (b - a).cross(&(c - a)).z * 0.5
            })
            .sum();
        let expected = 0.5 * f64::from(n) * 0.85 * (std::f64::consts::TAU / f64::from(n)).sin();
        assert!((area - expected).abs() < 1e-10);
        let (report, again, _) = repair(&vertices, &fixed).unwrap();
        assert_eq!(
            (
                report.holes,
                report.open_edges,
                report.flipped,
                report.non_manifold
            ),
            (0, 0, 0, 0)
        );
        assert_eq!(again, fixed);
        for point in &mut vertices[n as usize..2 * n as usize] {
            let radius = point.xy().norm();
            point.x /= radius;
            point.y /= radius;
        }
        vertices.swap(n as usize + 20, n as usize + 21);
        let (report, unresolved, _) = repair(&vertices, &input).unwrap();
        assert_eq!((report.holes, report.open_edges), (0, n as usize));
        assert_eq!(unresolved, input);
    }

    #[test]
    fn collision_tests_allow_only_shared_mesh_features() {
        let v = [
            [0., 0., 0.],
            [2., 0., 0.],
            [0., 2., 0.],
            [0.4, 0.4, -1.],
            [0.4, 0.4, 1.],
            [0., -2., 0.],
            [1., 1., 0.],
            [0.2, 0.2, 0.],
            [0.3, 0.2, 0.],
            [0.2, 0.3, 0.],
        ]
        .map(Point::from);
        let cap = [0, 1, 2];
        assert!(!clashes(cap, [1, 0, 5], &v)); // Shared edge, flat extension.
        assert!(clashes(cap, [1, 0, 6], &v)); // Coplanar overlap along that edge.
        assert!(clashes(cap, [0, 3, 4], &v)); // Intersection extends from the shared vertex.
        assert!(!clashes(cap, [0, 5, 3], &v)); // Only the vertex is shared.
        assert!(clashes(cap, [3, 4, 5], &v)); // Piercing wall with no common vertex.
        assert!(clashes(cap, [7, 8, 9], &v)); // Coplanar interior triangle.
    }

    #[test]
    fn leaves_nested_open_rims_for_manual_repair() {
        let (mut v, mut f) = cube();
        f.truncate(10);
        let (inner, faces) = cube();
        v.extend(
            inner
                .into_iter()
                .map(|p| Point::new(0.25 + p.x / 2., 0.25 + p.y / 2., 0.5 + p.z / 2.)),
        );
        f.extend(faces[..10].iter().map(|f| f.map(|i| i + 8)));
        for mode in [Mode::Auto, Mode::AllHoles] {
            let (r, fixed, _) = repair_with_mode(&v, &f, mode).unwrap();
            assert_eq!((r.holes, r.open_edges), (0, 8));
            assert_eq!(fixed, f);
        }
    }

    #[test]
    fn fixes_an_inverted_closed_shell_but_keeps_a_nested_cavity() {
        let (mut v, outer) = cube();
        let mut inverted = outer.clone();
        for f in &mut inverted {
            f.swap(1, 2);
        }
        let (r, out, _) = repair(&v, &inverted).unwrap();
        assert_eq!(r.flipped, 12);
        assert_eq!(outer, out);
        let inner: Vec<_> = v.iter().map(|p| p * 0.5 + Point::repeat(0.25)).collect();
        v.extend(inner);
        let mut shells = outer;
        shells.extend(inverted.iter().map(|f| f.map(|i| i + 8)));
        let (r, out, _) = repair(&v, &shells).unwrap();
        assert_eq!((r.flipped, r.holes, r.open_edges), (0, 0, 0));
        assert_eq!(shells, out);
    }

    fn append_cube(
        vertices: &mut Vec<Point>,
        faces: &mut Vec<Face>,
        origin: Point,
        size: f64,
        inward: bool,
    ) {
        let (points, shell) = cube();
        let offset = vertices.len() as u32;
        vertices.extend(points.into_iter().map(|p| origin + p * size));
        faces.extend(shell.into_iter().map(|mut f| {
            if inward {
                f.swap(1, 2);
            }
            f.map(|i| i + offset)
        }));
    }

    #[test]
    fn inspect_reports_original_defects_without_editing_faces() {
        let (mut vertices, mut input) = cube();
        input.truncate(10);
        input[3].swap(1, 2);
        let first = vertices.len() as u32;
        vertices.extend([
            Point::new(4., 0., 0.),
            Point::new(6., 0., 0.),
            Point::new(4., 2., 0.),
            Point::new(4.5, 0.5, -1.),
            Point::new(4.5, 0.5, 1.),
            Point::new(4.5, 1., 0.),
        ]);
        input.extend([
            [first, first + 1, first + 2],
            [first + 3, first + 4, first + 5],
        ]);
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Inspect).unwrap();
        assert_eq!(
            (r.open_edges, r.inconsistent_edges, r.intersection_pairs),
            (10, 2, 1)
        );
        assert_eq!(
            (r.holes, r.flipped, r.intersection_faces_unchecked),
            (0, 0, 0)
        );
        assert_eq!(fixed, input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    #[test]
    fn inspect_distinguishes_redundant_shells_from_cavities_and_separate_bodies() {
        let (mut vertices, mut input) = cube();
        append_cube(&mut vertices, &mut input, Point::repeat(0.1), 0.2, false);
        append_cube(&mut vertices, &mut input, Point::repeat(0.5), 0.4, true);
        append_cube(&mut vertices, &mut input, Point::repeat(0.6), 0.1, false);
        append_cube(&mut vertices, &mut input, Point::repeat(3.), 1., false);
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Inspect).unwrap();
        assert_eq!(
            (r.redundant_shells, r.removed_shells, r.intersection_pairs),
            (1, 0, 0)
        );
        assert_eq!(r.inverted_shells, 0);
        assert_eq!(fixed, input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    #[test]
    fn inspect_reports_an_independently_closed_inverted_shell() {
        let (vertices, mut input) = cube();
        for face in &mut input {
            face.swap(1, 2);
        }
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Inspect).unwrap();
        assert_eq!(
            (r.inverted_shells, r.inconsistent_edges, r.flipped),
            (1, 0, 0)
        );
        assert_eq!(fixed, input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    #[test]
    fn advanced_repairs_openings_removes_redundant_shells_and_remaps_original_faces() {
        let (mut vertices, mut input) = cube();
        input.truncate(10);
        append_cube(&mut vertices, &mut input, Point::repeat(0.1), 0.8, false);
        append_cube(&mut vertices, &mut input, Point::repeat(0.2), 0.6, true);
        append_cube(&mut vertices, &mut input, Point::repeat(0.3), 0.4, false);
        append_cube(&mut vertices, &mut input, Point::repeat(0.4), 0.2, false);
        append_cube(&mut vertices, &mut input, Point::repeat(2.), 1., false);
        input.extend([input[13], input[28], [0, 0, 0]]);
        let (auto, auto_faces, _) = repair(&vertices, &input).unwrap();
        assert_eq!((auto.holes, auto.removed_shells), (1, 0));
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Advanced).unwrap();
        assert_eq!(
            (
                r.holes,
                r.open_edges,
                r.removed_shells,
                r.removed_shell_faces
            ),
            (1, 0, 2, 24)
        );
        assert_eq!(fixed.len(), 48);
        for i in [0..10, 22..46, 58..70].into_iter().flatten() {
            assert_eq!(fixed[remap[i] as usize], input[i]);
        }
        for i in [10..22, 46..58].into_iter().flatten().chain([70, 72]) {
            assert_eq!(remap[i], REMOVED);
        }
        assert_eq!(remap[71], remap[28]);
        assert_eq!(&fixed[46..], &auto_faces[70..]);
        let (again, same, remap) = repair_with_mode(&vertices, &fixed, Mode::Advanced).unwrap();
        assert_eq!(
            (again.holes, again.flipped, again.removed_shells),
            (0, 0, 0)
        );
        assert_eq!(same, fixed);
        assert!(remap.into_iter().eq(0..fixed.len() as u32));
    }

    #[test]
    fn advanced_checks_inside_a_concave_shell_instead_of_its_bounds() {
        let outline = [(0., 0.), (3., 0.), (3., 1.), (1., 1.), (1., 3.), (0., 3.)];
        let mut vertices: Vec<_> = [0., 3.]
            .into_iter()
            .flat_map(|z| outline.map(|(x, y)| Point::new(x, y, z)))
            .collect();
        let mut input = Vec::new();
        for i in 1..5 {
            input.extend([[0, i + 1, i], [6, i + 6, i + 7]]);
        }
        for i in 0..6 {
            let j = (i + 1) % 6;
            input.extend([[i, j, j + 6], [i, j + 6, i + 6]]);
        }
        append_cube(
            &mut vertices,
            &mut input,
            Point::new(1.5, 1.5, 1.5),
            0.3,
            false,
        );
        append_cube(
            &mut vertices,
            &mut input,
            Point::new(0.2, 1.5, 0.4),
            0.3,
            false,
        );
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Advanced).unwrap();
        assert_eq!((r.removed_shells, r.removed_shell_faces), (1, 12));
        assert_eq!(fixed, input[..32]);
        assert!(remap[..32].iter().copied().eq(0..32));
        assert!(remap[32..].iter().all(|&dest| dest == REMOVED));

        // Move the separate cube so a triangle pierces the concave wall,
        // while its bounding box stays strictly within the outer bounds.
        for point in &mut vertices[12..20] {
            point.x -= 0.6;
        }
        let (r, fixed, _) = repair_with_mode(&vertices, &input, Mode::Advanced).unwrap();
        assert_eq!(r.removed_shells, 0);
        assert_eq!(fixed, input);
    }

    #[test]
    fn advanced_preserves_tangent_shells_with_distinct_vertices() {
        let (mut vertices, mut input) = cube();
        append_cube(
            &mut vertices,
            &mut input,
            Point::new(0., 0.25, 0.25),
            0.5,
            false,
        );
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Advanced).unwrap();
        assert_eq!(r.removed_shells, 0);
        assert_eq!(fixed, input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    #[test]
    fn orients_separate_solids_even_when_another_shell_is_open() {
        let (mut vertices, cube) = cube();
        let outer: Vec<_> = vertices
            .iter()
            .map(|p| p + Point::new(2., 0., 0.))
            .collect();
        vertices.extend(outer);
        vertices.extend([
            Point::new(4., 0., 0.),
            Point::new(5., 0., 0.),
            Point::new(4., 1., 0.),
        ]);
        let mut expected = cube.clone();
        expected.extend(cube.iter().map(|f| f.map(|i| i + 8)));
        expected.push([16, 17, 18]);
        let mut input = expected.clone();
        for face in &mut input[13..24] {
            face.swap(1, 2);
        }
        let (report, fixed, remap) = repair(&vertices, &input).unwrap();
        assert_eq!(
            (report.flipped, report.holes, report.open_edges),
            (11, 0, 3)
        );
        assert_eq!(fixed, expected);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    fn uncapped_prism(n: u32, offset: Point) -> (Vec<Point>, Vec<Face>) {
        let mut vertices: Vec<_> = [0., 1.]
            .into_iter()
            .flat_map(|z| {
                (0..n).map(move |i| {
                    let t = f64::from(i) * std::f64::consts::TAU / f64::from(n);
                    Point::new(t.cos(), t.sin(), z) + offset
                })
            })
            .collect();
        vertices.push(offset);
        let mut faces = Vec::new();
        for i in 0..n {
            let j = (i + 1) % n;
            faces.extend([[i, j, j + n], [i, j + n, i + n], [2 * n, j, i]]);
        }
        (vertices, faces)
    }

    #[test]
    fn small_holes_caps_six_edges_and_leaves_seven_open() {
        let (mut vertices, mut input) = uncapped_prism(6, Point::zeros());
        // A globally reversed shell must keep its winding, including at the cap.
        for face in &mut input {
            face.swap(1, 2);
        }
        let offset = vertices.len() as u32;
        let (other, walls) = uncapped_prism(7, Point::new(4., 0., 0.));
        vertices.extend(other);
        input.extend(walls.into_iter().map(|f| f.map(|i| i + offset)));
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::SmallHoles).unwrap();
        assert_eq!(
            (r.holes, r.flipped, r.open_edges, r.inconsistent_edges),
            (1, 0, 7, 0)
        );
        assert_eq!(r.open_edge_sample.len(), 7);
        assert_eq!(fixed.len(), input.len() + 4);
        assert_eq!(fixed[..input.len()], input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
        let (r, same, _) = repair_with_mode(&vertices, &fixed, Mode::SmallHoles).unwrap();
        assert_eq!((r.holes, r.inconsistent_edges), (0, 0));
        assert_eq!(same, fixed);
    }

    #[test]
    fn all_holes_closes_separate_openings_with_overlapping_bounds() {
        let (mut vertices, mut input) = uncapped_prism(8, Point::zeros());
        for face in &mut input {
            face.swap(1, 2);
        }
        let offset = vertices.len() as u32;
        let (other, walls) = uncapped_prism(8, Point::new(1.5, 1.5, 0.));
        vertices.extend(other);
        input.extend(walls.into_iter().map(|f| f.map(|i| i + offset)));
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::AllHoles).unwrap();
        assert_eq!((r.holes, r.flipped, r.open_edges), (2, 0, 0));
        assert!(r.open_edge_sample.is_empty());
        assert_eq!(fixed.len(), input.len() + 12);
        assert_eq!(fixed[..input.len()], input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
        let (r, same, _) = repair_with_mode(&vertices, &fixed, Mode::AllHoles).unwrap();
        assert_eq!((r.holes, r.inconsistent_edges), (0, 0));
        assert_eq!(same, fixed);
    }

    #[test]
    fn all_holes_closes_dense_warped_rim() {
        let n = 96;
        let (mut vertices, input) = uncapped_prism(n, Point::zeros());
        for p in &mut vertices[n as usize..2 * n as usize] {
            p.z += 0.02 * (p.x * p.x - p.y * p.y);
        }
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::AllHoles).unwrap();
        assert_eq!((r.holes, r.warped_holes, r.open_edges), (1, 1, 0));
        assert_eq!(fixed.len(), input.len() + n as usize - 2);
        assert_eq!(fixed[..input.len()], input);
        assert!(remap.into_iter().eq(0..input.len() as u32));

        let (r, unchanged, _) = repair(&vertices, &input).unwrap();
        assert_eq!((r.holes, r.open_edges), (0, n as usize));
        assert_eq!(unchanged, input);
    }

    #[test]
    fn all_holes_repairs_an_eligible_rim_away_from_other_defects() {
        let (vertices, mut input) = uncapped_prism(7, Point::zeros());
        input.push(input[2]);
        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::AllHoles).unwrap();
        assert_eq!((r.holes, r.open_edges, r.remaining_duplicates), (1, 0, 1));
        assert_eq!((r.duplicates, r.flipped), (0, 0));
        assert_eq!(fixed[..input.len()], input);
        assert!(remap.into_iter().eq(0..input.len() as u32));
    }

    #[test]
    fn small_holes_leaves_touching_caps_and_inconsistent_rims_open() {
        let (mut vertices, mut input) = cube();
        input.truncate(10);
        let (other, walls) = cube();
        vertices.extend(other.into_iter().map(|p| p + Point::new(1., 1., 0.)));
        input.extend(walls[..10].iter().map(|f| f.map(|i| i + 8)));
        let (r, fixed, _) = repair_with_mode(&vertices, &input, Mode::SmallHoles).unwrap();
        assert_eq!((r.holes, r.open_edges), (0, 8));
        assert_eq!(fixed, input);

        input.truncate(10);
        input[3].swap(1, 2);
        let (r, fixed, _) = repair_with_mode(&vertices, &input, Mode::SmallHoles).unwrap();
        assert_eq!(
            (r.holes, r.flipped, r.open_edges, r.inconsistent_edges),
            (0, 0, 4, 2)
        );
        assert_eq!(fixed, input);
    }

    #[test]
    fn targeted_modes_preserve_bad_faces_and_report_them() {
        let (mut vertices, mut input) = cube();
        input.truncate(10);
        vertices.extend([
            Point::new(3., 0., 0.),
            Point::new(3., 1., 0.),
            Point::new(4., 0., 0.),
        ]);
        let bad = [[8, 8, 9], [8, 9, 10], [10, 9, 8]];
        input.extend(bad);
        for mode in [Mode::SmallHoles, Mode::AllHoles, Mode::Orientation] {
            let (r, fixed, remap) = repair_with_mode(&vertices, &input, mode).unwrap();
            assert_eq!((r.duplicates, r.degenerate, r.flipped), (0, 0, 0));
            assert_eq!(
                (
                    r.remaining_duplicates,
                    r.remaining_degenerate,
                    r.non_manifold
                ),
                (1, 1, 1)
            );
            assert_eq!(fixed[..input.len()], input);
            assert!(remap.into_iter().eq(0..input.len() as u32));
            assert_eq!(r.holes, usize::from(mode != Mode::Orientation));
        }
    }

    #[test]
    fn targeted_modes_skip_pinched_vertices() {
        let (mut vertices, mut input) = cube();
        input.truncate(10);
        vertices.extend([Point::new(-1., 0., 2.), Point::new(0., -1., 2.)]);
        input.push([4, 8, 9]);
        for mode in [Mode::SmallHoles, Mode::AllHoles, Mode::Orientation] {
            let (r, fixed, _) = repair_with_mode(&vertices, &input, mode).unwrap();
            assert_eq!(
                (r.holes, r.flipped, r.non_manifold_vertices, r.open_edges),
                (0, 0, 1, 7)
            );
            assert_eq!(fixed, input);
        }
    }

    #[test]
    fn orientation_preserves_openings_and_inward_nested_shells() {
        let (mut vertices, faces) = cube();
        let inner: Vec<_> = vertices
            .iter()
            .map(|p| p * 0.5 + Point::repeat(0.25))
            .collect();
        vertices.extend(inner);
        let mut expected = faces[..10].to_vec();
        expected.extend(faces.iter().map(|f| [f[0] + 8, f[2] + 8, f[1] + 8]));
        let mut input = expected.clone();
        for i in [3, 10] {
            input[i].swap(1, 2);
        }

        let (r, fixed, remap) = repair_with_mode(&vertices, &input, Mode::Orientation).unwrap();
        assert_eq!(
            (r.flipped, r.holes, r.open_edges, r.inconsistent_edges),
            (2, 0, 4, 0)
        );
        assert_eq!(r.open_edge_sample, vec![(4, 5), (4, 7), (5, 6), (6, 7)]);
        assert_eq!(fixed, expected);
        assert!(remap.into_iter().eq(0..input.len() as u32));
        let (r, same, _) = repair_with_mode(&vertices, &fixed, Mode::Orientation).unwrap();
        assert_eq!((r.flipped, r.holes, r.open_edges), (0, 0, 4));
        assert_eq!(same, fixed);
    }
}
