// SPDX-License-Identifier: AGPL-3.0-only
mod hollow_stems;
mod pillar_route;
mod support_links;
mod support_passes;
use crate::{LowerContact, LowerContactShape, RaftStyle, Resin, SupportStyle};
use anyhow::{Result, ensure};
use boolmesh::prelude::{Manifold, OpType, compute_boolean};
use hollow_stems::Stem;
use parry3d_f64::{
    na::{Isometry3, Point3, Vector3},
    query::details::intersection_test_support_map_support_map,
    shape::{Capsule, SupportMap, Triangle},
    utils::point_cloud_support_point,
};
use std::{
    cmp::Ordering,
    collections::{BTreeMap, BinaryHeap, HashMap},
    fs::File,
    io::BufReader,
    ops::Range,
    path::Path,
};

pub type Point = [f64; 3];
pub type Face = [Point; 3];

pub fn load(path: &Path, part_faces: &[usize]) -> Result<(Vec<Face>, Vec<Range<usize>>)> {
    let mut reader = BufReader::new(File::open(path)?);
    // The slicer consumes face triplets in file order. Grow the buffer as
    // faces are read because the advertised binary STL count can be invalid.
    let mut result = Vec::new();
    let mut finite = true;
    for triangle in stl_io::create_stl_reader(&mut reader)? {
        let face = triangle?.vertices.map(|v| v.0.map(f64::from));
        finite &= face.iter().flatten().all(|x| x.is_finite());
        result.push(face);
    }
    ensure!(!result.is_empty(), "Пустая модель");
    ensure!(finite, "Некорректные координаты STL");
    let total = result.len();
    let sizes = if part_faces.is_empty() {
        std::slice::from_ref(&total)
    } else {
        part_faces
    };
    let mut ranges = Vec::with_capacity(sizes.len());
    let mut start = 0;
    for &count in sizes {
        ensure!(
            count > 0 && count <= total - start,
            "Неверное число граней детали"
        );
        let end = start + count;
        let part = &mut result[start..end];
        // Keep the relative winding of all shells belonging to the same file,
        // including inside surfaces that bound an existing void.
        if signed_volume(part) < 0. {
            for face in part {
                face.swap(1, 2);
            }
        }
        ranges.push(start..end);
        start = end;
    }
    ensure!(start == total, "Границы деталей не покрывают весь STL");
    Ok((result, ranges))
}

pub fn bounds(faces: &[Face]) -> [Point; 2] {
    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for p in faces.iter().flatten() {
        for k in 0..3 {
            lo[k] = lo[k].min(p[k]);
            hi[k] = hi[k].max(p[k]);
        }
    }
    [lo, hi]
}

fn normal([a, b, c]: &Face) -> Point {
    let u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    let v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    [
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    ]
}

fn height_at([a, b, c]: &Face, x: f64, y: f64) -> Option<f64> {
    let det = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
    if det.abs() < 1e-12 {
        return None;
    }
    let u = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / det;
    let v = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / det;
    (u >= -1e-8 && v >= -1e-8 && u + v <= 1.00000001)
        .then(|| a[2] + u * (b[2] - a[2]) + v * (c[2] - a[2]))
}

// For parity, a ray on a triangulation edge must cross exactly one incident
// triangle of a flat face. Keep the inclusive height_at for contact picking.
fn crosses_above(face: &Face, x: f64, y: f64, z: f64) -> bool {
    let [a, mut b, mut c] = *face;
    let area = normal(face)[2];
    if area == 0. {
        return false;
    }
    if area < 0. {
        std::mem::swap(&mut b, &mut c);
    }
    let mut height = 0.;
    for (p, q, opposite) in [(a, b, c), (b, c, a), (c, a, b)] {
        let edge = (p[0] - x) * (q[1] - y) - (p[1] - y) * (q[0] - x);
        let owns_edge = p[1] < q[1] || (p[1] == q[1] && p[0] > q[0]);
        if edge < 0. || (edge == 0. && !owns_edge) {
            return false;
        }
        height += edge * (opposite[2] - z);
    }
    height > 1e-6 * area.abs()
}

/// Find the first contact on each island, including steep tips that have no
/// downward face within the overhang angle. Equal-Z edges form one plateau.
fn island_minima(faces: &[Face]) -> Vec<(usize, Point)> {
    let mut ids = HashMap::new();
    let mut vertices = Vec::new();
    let mut vertex_faces = Vec::new();
    let mut parent = Vec::new();
    let mut has_lower = Vec::new();
    fn root(parent: &mut [usize], mut v: usize) -> usize {
        while parent[v] != v {
            parent[v] = parent[parent[v]];
            v = parent[v];
        }
        v
    }
    for (face_index, face) in faces.iter().enumerate() {
        let tri = face.map(|p| {
            *ids.entry(p.map(|v| if v == 0. { 0 } else { v.to_bits() }))
                .or_insert_with(|| {
                    let i = vertices.len();
                    vertices.push(p);
                    vertex_faces.push(face_index);
                    parent.push(i);
                    has_lower.push(false);
                    i
                })
        });
        for k in 0..3 {
            let (a, b) = (tri[k], tri[(k + 1) % 3]);
            match vertices[a][2].total_cmp(&vertices[b][2]) {
                std::cmp::Ordering::Greater => has_lower[a] = true,
                std::cmp::Ordering::Less => has_lower[b] = true,
                std::cmp::Ordering::Equal => {
                    let a = root(&mut parent, a);
                    let b = root(&mut parent, b);
                    parent[b] = a;
                }
            }
        }
    }
    for i in 0..vertices.len() {
        let r = root(&mut parent, i);
        has_lower[r] |= has_lower[i];
    }
    // Prefer a face interior over a boundary vertex on a flat island.
    let mut minima = BTreeMap::new();
    for i in 0..vertices.len() {
        let r = parent[i];
        if !has_lower[r] {
            minima.entry(r).or_insert((vertex_faces[i], vertices[i]));
        }
    }
    for (face_index, f) in faces.iter().enumerate() {
        if f[0][2] == f[1][2] && f[0][2] == f[2][2] && normal(f)[2] < 0. {
            let key = f[0].map(|v| if v == 0. { 0 } else { v.to_bits() });
            if let Some(p) = minima.get_mut(&parent[ids[&key]]) {
                *p = (
                    face_index,
                    std::array::from_fn(|k| (f[0][k] + f[1][k] + f[2][k]) / 3.),
                );
            }
        }
    }
    minima.into_values().collect()
}

fn overhang_points_at(faces: &[Face], spacing: f64, angle: f64, origin: Point) -> Vec<(usize, Point)> {
    let threshold = angle.to_radians().cos().powi(2);
    // Keep one lowest candidate per cell. Face centres also cover islands smaller than the grid.
    let mut points = BTreeMap::new();
    for (face_index, face) in faces.iter().enumerate() {
        let n = normal(face);
        if n[2] >= 0.
            || n[2] * n[2] + 1e-12 * n[2] * n[2] < threshold * n.iter().map(|v| v * v).sum::<f64>()
        {
            continue;
        }
        let [lo, hi] = bounds(std::slice::from_ref(face));
        let mut insert = |x: f64, y: f64, z: f64| {
            let key = (
                ((x - origin[0]) / spacing).round() as i64,
                ((y - origin[1]) / spacing).round() as i64,
                ((z - origin[2]) / spacing).floor() as i64,
            );
            let p = points.entry(key).or_insert((face_index, [x, y, z]));
            if z < p.1[2] {
                *p = (face_index, [x, y, z]);
            }
        };
        let mut sampled = false;
        let start = |axis: usize| ((lo[axis] - origin[axis]) / spacing).ceil() as i64;
        let end = |axis: usize| ((hi[axis] - origin[axis]) / spacing).floor() as i64;
        for j in start(1)..=end(1) {
            for i in start(0)..=end(0) {
                let (x, y) = (origin[0] + i as f64 * spacing, origin[1] + j as f64 * spacing);
                if let Some(z) = height_at(face, x, y) {
                    insert(x, y, z);
                    sampled = true;
                }
            }
        }
        if !sampled {
            let p: Point = std::array::from_fn(|k| face.iter().map(|v| v[k]).sum::<f64>() / 3.);
            insert(p[0], p[1], p[2]);
        }
    }
    points.into_values().collect()
}

fn auto_points(faces: &[Face], spacing: f64, origin: Point) -> Vec<(usize, Point)> {
    let mut contacts = overhang_points_at(faces, spacing, 45., origin);
    for (face, p) in island_minima(faces) {
        if !contacts
            .iter()
            .any(|(_, q)| (p[2] - q[2]).abs() < 0.01 && (p[0] - q[0]).hypot(p[1] - q[1]) < spacing)
        {
            contacts.push((face, p));
        }
    }
    contacts
}

const BRANCH_SLOPE: f64 = std::f64::consts::FRAC_PI_4;
const BRANCH_LENGTH: f64 = 10.;
const SIDES: usize = 20;

fn bin(v: f64) -> i32 {
    (v / 8.).floor() as i32
}

// A pair of polygonal rings bounds a convex section of a support.
struct RingSpan([Point3<f64>; 2 * SIDES]);

impl SupportMap for RingSpan {
    fn local_support_point(&self, direction: &Vector3<f64>) -> Point3<f64> {
        point_cloud_support_point(direction, &self.0)
    }
}

/// Triangle index for vertical rays and support clearance.
pub(crate) struct Surface<'a> {
    model: &'a [Face],
    buckets: BTreeMap<(i32, i32), Vec<usize>>,
}

impl<'a> Surface<'a> {
    pub(crate) fn new(model: &'a [Face]) -> Self {
        let mut buckets: BTreeMap<(i32, i32), Vec<usize>> = BTreeMap::new();
        for (i, f) in model.iter().enumerate() {
            let [lo, hi] = bounds(std::slice::from_ref(f));
            for y in bin(lo[1])..=bin(hi[1]) {
                for x in bin(lo[0])..=bin(hi[0]) {
                    buckets.entry((x, y)).or_default().push(i);
                }
            }
        }
        Self { model, buckets }
    }

    /// All vertical-ray crossings in the column under (x, y), unsorted.
    pub(crate) fn heights(&self, x: f64, y: f64) -> Vec<f64> {
        self.buckets
            .get(&(bin(x), bin(y)))
            .into_iter()
            .flatten()
            .filter_map(|&i| height_at(&self.model[i], x, y))
            .collect()
    }

    fn ground(&self, x: f64, y: f64, z: f64, floor: f64) -> (f64, bool, bool) {
        let mut base = floor;
        let mut upward = false;
        let mut downward = false;
        for &i in self.buckets.get(&(bin(x), bin(y))).into_iter().flatten() {
            if let Some(h) = height_at(&self.model[i], x, y) {
                if h < z - 0.01 {
                    base = base.max(h);
                } else if (h - z).abs() < 0.01 {
                    let nz = normal(&self.model[i])[2];
                    upward |= nz > 0.;
                    downward |= nz < 0.;
                }
            }
        }
        (base, upward, downward)
    }

    fn vertical_span_clear(
        &self,
        x: f64,
        y: f64,
        lo: (f64, f64),
        hi: (f64, f64),
        floor: Option<f64>,
    ) -> bool {
        if hi.0 <= lo.0 {
            return true;
        }
        let radius = lo.1.max(hi.1);
        let span = RingSpan(std::array::from_fn(|i| {
            let ring = if i < SIDES { lo } else { hi };
            Point3::from(ring_point(0., 0., (ring.0 - lo.0, ring.1), i % SIDES))
        }));
        let min = [x - radius, y - radius, lo.0];
        let max = [x + radius, y + radius, hi.0];
        // Intentional contact with the build plane is allowed.
        self.shape_clear(&span, [x, y, lo.0], min, max, |_, face_max| {
            floor.is_some_and(|z| face_max[2] <= z + 1e-7)
        })
    }

    fn capsule_clear(&self, p: Point, q: Point, radius: f64) -> bool {
        let min = std::array::from_fn(|k| p[k].min(q[k]) - radius);
        let max = std::array::from_fn(|k| p[k].max(q[k]) + radius);
        let capsule = Capsule::new(
            Point3::origin(),
            Point3::from(Point3::from(q) - Point3::from(p)),
            radius,
        );
        self.shape_clear(&capsule, p, min, max, |_, _| false)
    }

    fn shape_clear(
        &self,
        shape: &impl SupportMap,
        origin: Point,
        min: Point,
        max: Point,
        skip_face: impl Fn(&Face, Point) -> bool,
    ) -> bool {
        for row in bin(min[1])..=bin(max[1]) {
            for col in bin(min[0])..=bin(max[0]) {
                for &i in self.buckets.get(&(col, row)).into_iter().flatten() {
                    let face = &self.model[i];
                    let [aabb_min, aabb_max] = bounds(std::slice::from_ref(face));
                    if (0..3).any(|k| aabb_min[k] > max[k] || aabb_max[k] < min[k])
                        || skip_face(face, aabb_max)
                    {
                        continue;
                    }
                    let [a, b, c] = face
                        .map(|p| Point3::new(p[0] - origin[0], p[1] - origin[1], p[2] - origin[2]));
                    if intersection_test_support_map_support_map(
                        &Isometry3::identity(),
                        shape,
                        &Triangle::new(a, b, c),
                    ) {
                        return false;
                    }
                }
            }
        }
        true
    }

    /// A point is inside the model when a ray upwards crosses an odd number of
    /// surfaces. This catches tree spans fully enclosed by the model.
    /// shortcut: requires a closed mesh; open input can reject valid merges.
    fn inside(&self, x: f64, y: f64, z: f64) -> bool {
        let hits = self
            .buckets
            .get(&(bin(x), bin(y)))
            .into_iter()
            .flatten()
            .filter(|&&i| crosses_above(&self.model[i], x, y, z))
            .count();
        hits % 2 == 1
    }

    // Routing spans change height and use the same horizontal sections as the loft.
    fn branch_clear(&self, start: PipePoint, end: PipePoint) -> bool {
        let (a, b) = (start.pos, end.pos);
        let delta = direction(start, end);
        let [dx, dy, dz] = delta;
        let tangent = [dx, dy, dz.abs()];
        let width = start.radius.max(end.radius) * dx.hypot(dy).hypot(dz) / dz.abs();
        let start = PipePoint {
            pos: [0.; 3],
            ..start
        }
        .section(tangent);
        let end = PipePoint { pos: delta, ..end }.section(tangent);
        let span = RingSpan(std::array::from_fn(|i| {
            Point3::from(if i < SIDES {
                start[i]
            } else {
                end[i - SIDES]
            })
        }));
        let min = [
            a[0].min(b[0]) - width,
            a[1].min(b[1]) - width,
            a[2].min(b[2]),
        ];
        let max = [
            a[0].max(b[0]) + width,
            a[1].max(b[1]) + width,
            a[2].max(b[2]),
        ];
        self.shape_clear(&span, a, min, max, |_, _| false)
            && !self.inside((a[0] + b[0]) / 2., (a[1] + b[1]) / 2., (a[2] + b[2]) / 2.)
    }
}

fn cross(a: Point, b: Point) -> Point {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn distance(a: Point, b: Point) -> f64 {
    a.iter()
        .zip(b)
        .map(|(x, y)| (x - y) * (x - y))
        .sum::<f64>()
        .sqrt()
}

/// Intersection of two support cones, adapted from PrusaSlicer
/// SupportTreeUtils.hpp `find_merge_pt` (AGPL-3.0).
fn merge_point(a: Point, b: Point, slope: f64) -> Option<Point> {
    let diff = [b[0] - a[0], b[1] - a[1]];
    let length = diff[0].hypot(diff[1]);
    if length < 1e-6 {
        return None;
    }
    let dir = [diff[0] / length, diff[1] / length];
    let bx = length;
    let by = b[2] - a[2];
    let b_sqn = bx * bx + by * by;
    let sin2sig_a = if b_sqn > 1e-12 {
        by * by.abs() / b_sqn
    } else {
        0.
    };
    let sin2crit = -slope.sin() * slope.sin();
    let sin2sig_a = sin2sig_a.min(sin2crit);
    let sin2sig_b = (-sin2sig_a).min(sin2crit);
    let cos2_a = 1. - sin2sig_a.abs();
    let cos2_b = 1. - sin2sig_b.abs();
    let da = [
        cos2_a.sqrt().copysign(bx),
        sin2sig_a.abs().sqrt().copysign(sin2sig_a),
    ];
    let db = [
        -cos2_b.sqrt().copysign(bx),
        sin2sig_b.abs().sqrt().copysign(sin2sig_b),
    ];
    let t1 = (db[1] * bx - by * db[0]) / (da[0] * db[1] - da[1] * db[0]);
    if !t1.is_finite() || t1 < 0. {
        return None;
    }
    Some([
        a[0] + dir[0] * t1 * da[0],
        a[1] + dir[1] * t1 * da[0],
        a[2] + t1 * da[1],
    ])
}

fn ring_point(x: f64, y: f64, (z, r): (f64, f64), j: usize) -> Point {
    let a = std::f64::consts::TAU * j as f64 / SIDES as f64;
    [x + r.max(0.02) * a.cos(), y + r.max(0.02) * a.sin(), z]
}

fn cone(out: &mut Vec<Face>, x: f64, y: f64, rings: &[(f64, f64)], bottom: bool, top: bool) {
    for j in 0..SIDES {
        let next = (j + 1) % SIDES;
        for pair in rings.windows(2) {
            let (a, b, c, d) = (
                ring_point(x, y, pair[0], j),
                ring_point(x, y, pair[0], next),
                ring_point(x, y, pair[1], next),
                ring_point(x, y, pair[1], j),
            );
            out.extend([[a, b, c], [a, c, d]]);
        }
    }
    if bottom {
        let (z, _) = rings[0];
        let center = [x, y, z];
        for j in 0..SIDES {
            out.push([
                center,
                ring_point(x, y, rings[0], (j + 1) % SIDES),
                ring_point(x, y, rings[0], j),
            ]);
        }
    }
    if top {
        let last = *rings.last().unwrap();
        let center = [x, y, last.0];
        for j in 0..SIDES {
            out.push([
                center,
                ring_point(x, y, last, j),
                ring_point(x, y, last, (j + 1) % SIDES),
            ]);
        }
    }
}

pub(crate) fn segment(out: &mut Vec<Face>, a: Point, ra: f64, b: Point, rb: f64) {
    radial_segment(out, (a, ra), (b, rb), SIDES, 0.);
}

pub(super) fn radial_segment(
    out: &mut Vec<Face>,
    (a, ra): (Point, f64),
    (b, rb): (Point, f64),
    sides: usize,
    rotation: f64,
) {
    let d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    let length = d.iter().map(|v| v * v).sum::<f64>().sqrt();
    if length < 1e-6 {
        return;
    }
    let n = d.map(|v| v / length);
    let helper = if n[2].abs() < 0.9 {
        [0., 0., 1.]
    } else {
        [0., 1., 0.]
    };
    let u = cross(n, helper);
    let u = u.map(|v| v / u.iter().map(|x| x * x).sum::<f64>().sqrt());
    let v = cross(n, u);
    let ring = |p: Point, r: f64, j: usize| {
        let angle = rotation + std::f64::consts::TAU * j as f64 / sides as f64;
        let r = r.max(0.02);
        [
            p[0] + (u[0] * angle.cos() + v[0] * angle.sin()) * r,
            p[1] + (u[1] * angle.cos() + v[1] * angle.sin()) * r,
            p[2] + (u[2] * angle.cos() + v[2] * angle.sin()) * r,
        ]
    };
    for j in 0..sides {
        let next = (j + 1) % sides;
        let (a0, a1, b1, b0) = (
            ring(a, ra, j),
            ring(a, ra, next),
            ring(b, rb, next),
            ring(b, rb, j),
        );
        out.extend([[a0, a1, b1], [a0, b1, b0]]);
        out.push([a, a1, a0]);
        out.push([b, b0, b1]);
    }
}

fn plate_foot_radius(opts: &Resin, trunk_radius: f64) -> f64 {
    if opts.base_diameter > 0. {
        opts.base_diameter / 2.
    } else {
        (2. * trunk_radius).max(1.35)
    }
}

fn foot_profile(base: f64, rim: f64, foot: f64, top: f64) -> Vec<(f64, f64)> {
    if rim <= 1e-4 {
        vec![(base, top)]
    } else {
        vec![(base, foot), (base + rim * 0.4, foot), (base + rim, top)]
    }
}

fn flip_from(out: &mut [Face], start: usize) {
    for face in &mut out[start..] {
        face.swap(1, 2);
    }
}

fn box_mesh(out: &mut Vec<Face>, x0: f64, x1: f64, y0: f64, y1: f64, z0: f64, z1: f64) {
    let start = out.len();
    let p = [
        [x0, y0, z0],
        [x1, y0, z0],
        [x1, y1, z0],
        [x0, y1, z0],
        [x0, y0, z1],
        [x1, y0, z1],
        [x1, y1, z1],
        [x0, y1, z1],
    ];
    for [a, b, c, d] in [
        [0, 1, 2, 3],
        [4, 7, 6, 5],
        [0, 4, 5, 1],
        [1, 5, 6, 2],
        [2, 6, 7, 3],
        [3, 7, 4, 0],
    ] {
        out.extend([[p[a], p[b], p[c]], [p[a], p[c], p[d]]]);
    }
    flip_from(out, start);
}

fn wall_prism(out: &mut Vec<Face>, a: [f64; 2], b: [f64; 2], width: f64, z0: f64, z1: f64) {
    let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
    let length = dx.hypot(dy);
    if length < 1e-6 {
        return;
    }
    let (nx, ny) = (-dy / length * width / 2., dx / length * width / 2.);
    // The bottom quad runs clockwise from a - n to a + n, so its normal points down.
    let v = [
        [a[0] - nx, a[1] - ny, z0],
        [a[0] + nx, a[1] + ny, z0],
        [b[0] + nx, b[1] + ny, z0],
        [b[0] - nx, b[1] - ny, z0],
        [a[0] - nx, a[1] - ny, z1],
        [a[0] + nx, a[1] + ny, z1],
        [b[0] + nx, b[1] + ny, z1],
        [b[0] - nx, b[1] - ny, z1],
    ];
    for [i, j, k, l] in [
        [0, 1, 2, 3],
        [4, 7, 6, 5],
        [0, 4, 5, 1],
        [1, 5, 6, 2],
        [2, 6, 7, 3],
        [3, 7, 4, 0],
    ] {
        out.extend([[v[i], v[j], v[k]], [v[i], v[k], v[l]]]);
    }
}

fn quad(out: &mut Vec<Face>, a: Point, b: Point, c: Point, d: Point) {
    out.extend([[a, b, c], [a, c, d]]);
}

pub(crate) fn signed_volume(faces: &[Face]) -> f64 {
    faces
        .iter()
        .map(|[a, b, c]| {
            a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
        })
        .sum::<f64>()
        / 6.
}

/// Grid perimeter with a recessed lower edge and a vertical inner wall.
fn ring_mesh(
    out: &mut Vec<Face>,
    lo: [f64; 2],
    hi: [f64; 2],
    bevel: f64,
    frame: f64,
    z0: f64,
    z1: f64,
) {
    let start = out.len();
    let top = [
        [lo[0], lo[1]],
        [hi[0], lo[1]],
        [hi[0], hi[1]],
        [lo[0], hi[1]],
    ];
    let bottom = [
        [lo[0] + bevel, lo[1] + bevel],
        [hi[0] - bevel, lo[1] + bevel],
        [hi[0] - bevel, hi[1] - bevel],
        [lo[0] + bevel, hi[1] - bevel],
    ];
    let inner = [
        [lo[0] + frame, lo[1] + frame],
        [hi[0] - frame, lo[1] + frame],
        [hi[0] - frame, hi[1] - frame],
        [lo[0] + frame, hi[1] - frame],
    ];
    let p = |q: [f64; 2], z: f64| [q[0], q[1], z];
    for i in 0..4 {
        let j = (i + 1) % 4;
        quad(
            out,
            p(bottom[i], z0),
            p(bottom[j], z0),
            p(top[j], z1),
            p(top[i], z1),
        );
        quad(
            out,
            p(top[i], z1),
            p(top[j], z1),
            p(inner[j], z1),
            p(inner[i], z1),
        );
        quad(
            out,
            p(inner[i], z1),
            p(inner[j], z1),
            p(inner[j], z0),
            p(inner[i], z0),
        );
        quad(
            out,
            p(inner[i], z0),
            p(inner[j], z0),
            p(bottom[j], z0),
            p(bottom[i], z0),
        );
    }
    if signed_volume(&out[start..]) < 0. {
        flip_from(out, start);
    }
}

fn frustum_mesh(out: &mut Vec<Face>, lo: [f64; 2], hi: [f64; 2], bevel: f64, z0: f64, z1: f64) {
    let bottom = [
        [lo[0] + bevel, lo[1] + bevel],
        [hi[0] - bevel, lo[1] + bevel],
        [hi[0] - bevel, hi[1] - bevel],
        [lo[0] + bevel, hi[1] - bevel],
    ];
    let top = [
        [lo[0], lo[1]],
        [hi[0], lo[1]],
        [hi[0], hi[1]],
        [lo[0], hi[1]],
    ];
    let p = |q: [f64; 2], z: f64| [q[0], q[1], z];
    for i in 0..4 {
        let j = (i + 1) % 4;
        out.extend([
            [p(bottom[i], z0), p(bottom[j], z0), p(top[j], z1)],
            [p(bottom[i], z0), p(top[j], z1), p(top[i], z1)],
        ]);
    }
    out.extend([
        [p(bottom[0], z0), p(bottom[2], z0), p(bottom[1], z0)],
        [p(bottom[0], z0), p(bottom[3], z0), p(bottom[2], z0)],
        [p(top[0], z1), p(top[1], z1), p(top[2], z1)],
        [p(top[0], z1), p(top[2], z1), p(top[3], z1)],
    ]);
}

fn grid_lattice(
    out: &mut Vec<Face>,
    [inner_lo, inner_hi]: [[f64; 2]; 2],
    z0: f64,
    z1: f64,
    bar: f64,
    opening: f64,
    roots: &[(f64, f64, f64)],
) {
    // At the build plate the beveled rim is one bar wide.
    let bottom_lo = inner_lo.map(|v| v - bar);
    let bottom_hi = inner_hi.map(|v| v + bar);
    let mut walls = vec![
        [bottom_lo, [inner_lo[0], bottom_hi[1]]],
        [[inner_hi[0], bottom_lo[1]], bottom_hi],
        [bottom_lo, [bottom_hi[0], inner_lo[1]]],
        [[bottom_lo[0], inner_hi[1]], bottom_hi],
    ];
    let lattice_lo = inner_lo.map(|v| v - bar / 2.);
    let lattice_hi = inner_hi.map(|v| v + bar / 2.);
    let pitch = bar + opening;
    for axis in 0..2 {
        let mut start = lattice_lo[axis];
        while start < lattice_hi[axis] - 1e-6 {
            let (mut lo, mut hi) = (lattice_lo, lattice_hi);
            lo[axis] = start;
            hi[axis] = (start + bar).min(lattice_hi[axis]);
            box_mesh(out, lo[0], hi[0], lo[1], hi[1], z0, z1);
            walls.push([lo, hi]);
            start += pitch;
        }
    }

    for &(x, y, r) in roots {
        let foot = [x, y];
        let distance_to = |[lo, hi]: [[f64; 2]; 2]| -> f64 {
            (0..2)
                .map(|i| (foot[i] - foot[i].clamp(lo[i], hi[i])).powi(2))
                .sum()
        };
        let (distance, [lo, hi]) = walls
            .iter()
            .map(|&wall| (distance_to(wall), wall))
            .min_by(|a, b| a.0.total_cmp(&b.0))
            .unwrap();
        // The circular pad is faceted. Require a small overlap with the nearest wall.
        let pad_apothem = (r + 0.4) * (std::f64::consts::PI / SIDES as f64).cos();
        if distance >= (pad_apothem - 0.01).powi(2) {
            // End inside the wall so the bridge overlaps even a clipped bar or a corner.
            let anchor = std::array::from_fn(|i| {
                let inset = (hi[i] - lo[i]).min(bar) / 4.;
                foot[i].clamp(lo[i] + inset, hi[i] - inset)
            });
            wall_prism(out, foot, anchor, bar.min(2. * pad_apothem), z0, z1);
        }
    }
}

/// Axial cell coordinates. Each face points to the corresponding neighbour.
const HEX_NEIGHBOURS: [[i32; 2]; 6] = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]];
const SIN_60: f64 = 0.8660254037844386;
const HEX_NORMALS: [[f64; 2]; 6] = [
    [1., 0.],
    [0.5, SIN_60],
    [-0.5, SIN_60],
    [-1., 0.],
    [-0.5, -SIN_60],
    [0.5, -SIN_60],
];

/// Intersect the six face planes. Adjacent cells use identical endpoints
/// on shared edges, including at a concave turn of the outer rim.
fn hex_ring(center: [f64; 2], distances: [f64; 6], z: f64) -> [Point; 6] {
    std::array::from_fn(|i| {
        let j = (i + 5) % 6;
        let a = (distances[i] - 0.5 * distances[j]) / 0.75;
        let b = (distances[j] - 0.5 * distances[i]) / 0.75;
        [
            center[0] + a * HEX_NORMALS[i][0] + b * HEX_NORMALS[j][0],
            center[1] + a * HEX_NORMALS[i][1] + b * HEX_NORMALS[j][1],
            z,
        ]
    })
}

fn honeycomb(out: &mut Vec<Face>, roots: &[(f64, f64, f64)], opts: &Resin, area: f64, floor: f64) {
    let bar = opts.grid_spacing.max(0.2);
    let apothem =
        (SIN_60 * opts.grid_opening.max(0.5).max((area / 20000.).sqrt())).max(bar / 2. + 0.05);
    let dx = 2. * apothem;
    let dy = SIN_60 * dx;
    let (ox, oy, _) = roots[0];
    let center = |q: i32, r: i32| {
        [
            ox + dx * (f64::from(q) + f64::from(r) / 2.),
            oy + dy * f64::from(r),
        ]
    };
    let mut lo = [i32::MAX; 3];
    let mut hi = [i32::MIN; 3];
    for &(x, y, radius) in roots {
        // Pick the nearest cell, then bound the footprint along all three grid axes.
        let row = ((y - oy) / dy).round() as i32;
        let (q, r) = (row - 1..=row + 1)
            .map(|r| (((x - ox) / dx - f64::from(r) / 2.).round() as i32, r))
            .min_by(|&(aq, ar), &(bq, br)| {
                let distance = |[cx, cy]: [f64; 2]| (x - cx).hypot(y - cy);
                distance(center(aq, ar)).total_cmp(&distance(center(bq, br)))
            })
            .unwrap();
        let [cx, cy] = center(q, r);
        // Join a foot inside a large open cell to its nearest wall.
        let (normal, gap) = HEX_NORMALS
            .iter()
            .map(|n| (n, apothem - (x - cx) * n[0] - (y - cy) * n[1]))
            .min_by(|a, b| a.1.total_cmp(&b.1))
            .unwrap();
        let pad_radius = radius + 0.4;
        let pad_apothem = pad_radius * (std::f64::consts::PI / SIDES as f64).cos();
        if gap - bar / 2. >= pad_apothem - 0.01 {
            wall_prism(
                out,
                [x, y],
                [x + gap * normal[0], y + gap * normal[1]],
                bar,
                floor,
                floor + opts.raft_thickness,
            );
        }
        // A pad is drawn in full below each foot. Quantize the extra footprint
        // separately on either side: an off-centre foot need not add a whole
        // ring on the opposite side of its cell.
        let row_offset = (y - cy) / dy;
        let col_offset = (x - cx) / dx - row_offset / 2.;
        let reach = (pad_radius + opts.raft_margin - apothem - bar / 2.) / dy;
        for (i, (k, offset)) in [
            (q, col_offset),
            (r, row_offset),
            (-q - r, -col_offset - row_offset),
        ]
        .into_iter()
        .enumerate()
        {
            let lower = (reach - offset).round().max(0.) as i32;
            let upper = (reach + offset).round().max(0.) as i32;
            lo[i] = lo[i].min(k - lower);
            hi[i] = hi[i].max(k + upper);
        }
    }

    let inside = |q, r| {
        (lo[0]..=hi[0]).contains(&q)
            && (lo[1]..=hi[1]).contains(&r)
            && (lo[2]..=hi[2]).contains(&(-q - r))
    };
    let inner = apothem - bar / 2.;
    let top = floor + opts.raft_thickness;
    let slope = opts.raft_slope.to_radians().tan();
    // Stop the flare before an exposed edge pinches off between two neighbours.
    let lip = (opts.raft_thickness / slope).min(inner * 0.95);
    let shoulder = (floor + lip * slope).min(top);
    for r in lo[1]..=hi[1] {
        for q in lo[0].max(-r - hi[2])..=hi[0].min(-r - lo[2]) {
            let c = center(q, r);
            let exposed = HEX_NEIGHBOURS.map(|[dq, dr]| !inside(q + dq, r + dr));
            let outer = |offset, z| {
                hex_ring(
                    c,
                    exposed.map(|edge| if edge { apothem + offset } else { apothem }),
                    z,
                )
            };
            let bottom = outer(bar / 2., floor);
            let rim = outer(bar / 2. + lip, shoulder);
            let upper = outer(bar / 2. + lip, top);
            let hole0 = hex_ring(c, [inner; 6], floor);
            let hole1 = hex_ring(c, [inner; 6], top);
            for i in 0..6 {
                let j = (i + 1) % 6;
                quad(out, bottom[j], bottom[i], hole0[i], hole0[j]);
                quad(out, upper[i], upper[j], hole1[j], hole1[i]);
                quad(out, hole1[i], hole1[j], hole0[j], hole0[i]);
                if exposed[i] {
                    quad(out, bottom[i], bottom[j], rim[j], rim[i]);
                    if shoulder < top {
                        quad(out, rim[i], rim[j], upper[j], upper[i]);
                    }
                }
            }
        }
    }
}

fn projection_area(model: &[Face]) -> f64 {
    use i_overlay::{core::fill_rule::FillRule, float::simplify::SimplifyShape};
    let contours: Vec<_> = model
        .iter()
        .filter_map(|face| {
            let mut path = face.map(|[x, y, _]| [x, y]);
            let nz = normal(face)[2];
            if nz == 0. {
                return None;
            }
            if nz < 0. {
                path.swap(1, 2);
            }
            Some(path.to_vec())
        })
        .collect();
    contours
        .simplify_shape(FillRule::NonZero)
        .iter()
        .map(|shape| {
            shape
                .iter()
                .map(|path| {
                    path.iter()
                        .zip(path.iter().cycle().skip(1))
                        .map(|(a, b)| a[0] * b[1] - a[1] * b[0])
                        .sum::<f64>()
                })
                .sum::<f64>()
                .abs()
                * 0.5
        })
        .sum()
}

mod raft_layout;

fn raft_mesh(floor: f64, opts: &Resin, roots: &[(f64, f64, f64)], model: &[Face]) -> Vec<Face> {
    let mut out = Vec::new();
    let mut lo = [f64::INFINITY; 2];
    let mut hi = [f64::NEG_INFINITY; 2];
    for &(x, y, r) in roots {
        lo[0] = lo[0].min(x - r);
        lo[1] = lo[1].min(y - r);
        hi[0] = hi[0].max(x + r);
        hi[1] = hi[1].max(y + r);
    }
    lo[0] -= opts.raft_margin;
    lo[1] -= opts.raft_margin;
    hi[0] += opts.raft_margin;
    hi[1] += opts.raft_margin;
    let z0 = floor;
    let z1 = floor + opts.raft_thickness;
    if z1 - z0 <= 1e-4 || hi[0] - lo[0] <= 0. || hi[1] - lo[1] <= 0. {
        return out;
    }
    if opts.raft_style == RaftStyle::Plate {
        let target = projection_area(model) * opts.raft_area / 100.;
        let [width, depth] = [hi[0] - lo[0], hi[1] - lo[1]];
        if target > width * depth {
            let [model_lo, model_hi] = bounds(model);
            let ratio = (model_hi[0] - model_lo[0]) / (model_hi[1] - model_lo[1]);
            let new_width = (target * ratio).sqrt().clamp(width, target / depth);
            for (axis, length) in [new_width, target / new_width].into_iter().enumerate() {
                let center = (hi[axis] + lo[axis]) / 2.;
                lo[axis] = center - length / 2.;
                hi[axis] = center + length / 2.;
            }
        }
        let bevel = (opts.raft_thickness / opts.raft_slope.to_radians().tan())
            .min((hi[0] - lo[0]).min(hi[1] - lo[1]) * 0.24);
        frustum_mesh(&mut out, lo, hi, bevel, z0, z1);
        return out;
    }
    if opts.raft_style == RaftStyle::Linear {
        let width = opts.grid_spacing.min(hi[1] - lo[1]);
        let pitch = width + opts.grid_opening;
        let count = (((hi[1] - lo[1] - width) / pitch).floor() as usize) + 1;
        let first = (lo[1] + hi[1] - (count - 1) as f64 * pitch) / 2.;
        let bevel = (opts.raft_thickness / opts.raft_slope.to_radians().tan())
            .min(width.min(hi[0] - lo[0]) * 0.24);
        for i in 0..count {
            let y = first + i as f64 * pitch;
            frustum_mesh(
                &mut out,
                [lo[0], y - width / 2.],
                [hi[0], y + width / 2.],
                bevel,
                z0,
                z1,
            );
        }
        if count > 1 {
            // Join the parallel strips at one end so each comes off the build plate with the raft.
            let end = first + (count - 1) as f64 * pitch;
            box_mesh(
                &mut out,
                lo[0],
                lo[0] + width.min(hi[0] - lo[0]),
                first,
                end,
                z0,
                z1,
            );
        }
        for &(x, y, r) in roots {
            let stripe =
                first + ((y - first) / pitch).round().clamp(0., (count - 1) as f64) * pitch;
            let pad = r + 0.4;
            box_mesh(
                &mut out,
                x - pad,
                x + pad,
                y.min(stripe) - pad,
                y.max(stripe) + pad,
                z0,
                z1,
            );
        }
        return out;
    }
    if opts.raft_style == RaftStyle::Honeycomb {
        let area = (hi[0] - lo[0]) * (hi[1] - lo[1]);
        honeycomb(&mut out, roots, opts, area, floor);
    } else {
        let bar = opts.grid_spacing.max(0.2);
        let bevel = (opts.raft_thickness / opts.raft_slope.to_radians().tan()).clamp(
            0.01,
            ((hi[0] - lo[0]).min(hi[1] - lo[1]) / 2. - bar).max(0.01),
        );
        let frame = bevel + bar;
        let inner = [
            [lo[0] + frame, lo[1] + frame],
            [hi[0] - frame, hi[1] - frame],
        ];
        if inner[1][0] - inner[0][0] <= 0.2 || inner[1][1] - inner[0][1] <= 0.2 {
            frustum_mesh(&mut out, lo, hi, bevel, z0, z1);
        } else {
            ring_mesh(&mut out, lo, hi, bevel, frame, z0, z1);
            grid_lattice(&mut out, inner, z0, z1, bar, opts.grid_opening, roots);
        }
    }
    for &(x, y, r) in roots {
        cone(&mut out, x, y, &[(z0, r + 0.4), (z1, r + 0.4)], true, true);
    }
    out
}

struct QueueItem {
    z: f64,
    id: usize,
}

impl PartialEq for QueueItem {
    fn eq(&self, other: &Self) -> bool {
        self.z == other.z && self.id == other.id
    }
}
impl Eq for QueueItem {}
impl PartialOrd for QueueItem {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}
impl Ord for QueueItem {
    fn cmp(&self, other: &Self) -> Ordering {
        self.z.total_cmp(&other.z)
    }
}

enum Kind {
    Leaf { apex: f64, tip: f64, contact: usize },
    Junction,
    Ground(Vec<Face>),
}

struct TreeNode {
    raft_unit: usize,
    pos: Point,
    radius: f64,
    weight: f64,
    model_foot: f64,
    alive: bool,
    children: Vec<usize>,
    kind: Kind,
}

type BranchRing = [Point; SIDES];

fn join_rings(out: &mut Vec<Face>, lower: &BranchRing, upper: &BranchRing) {
    for j in 0..SIDES {
        let k = (j + 1) % SIDES;
        out.extend([
            [lower[j], lower[k], upper[k]],
            [lower[j], upper[k], upper[j]],
        ]);
    }
}

#[derive(Clone, Copy)]
struct PipePoint {
    pos: Point,
    radius: f64,
}

impl PipePoint {
    fn node(node: &TreeNode) -> Self {
        Self {
            pos: node.pos,
            radius: node.radius,
        }
    }

    fn lerp(self, other: Self, t: f64) -> Self {
        Self {
            pos: std::array::from_fn(|k| self.pos[k] + t * (other.pos[k] - self.pos[k])),
            radius: self.radius + t * (other.radius - self.radius),
        }
    }

    // A horizontal slice of a circular tube is an ellipse. Its projection
    // normal to the tangent is a regular polygon of the specified radius.
    fn section(self, tangent: Point) -> BranchRing {
        let [x, y, z] = self.pos;
        let [dx, dy, dz] = tangent;
        let run = dx.hypot(dy);
        std::array::from_fn(|j| {
            let [px, py, _] = ring_point(x, y, (z, self.radius), j);
            if run == 0. {
                return [px, py, z];
            }
            let (ux, uy) = (dx / run, dy / run);
            let stretch = ((px - x) * ux + (py - y) * uy) * (run.hypot(dz) / dz - 1.);
            [px + ux * stretch, py + uy * stretch, z]
        })
    }
}

fn direction(from: PipePoint, to: PipePoint) -> Point {
    std::array::from_fn(|k| to.pos[k] - from.pos[k])
}

// Routing can legitimately place a fork almost against the next fork or
// shoulder. Giving both knots their own elbow forces the whole section to
// turn within a fraction of its radius, making a visible horizontal flange.
// Keep the shoulder and the attachment stations fixed. Coalesce shorter
// routing spans from the tip down before fitting the swept surface.
fn pipe_knots(path: &[PipePoint], surface: &Surface) -> Vec<PipePoint> {
    if path.len() <= 3 {
        return path.to_vec();
    }
    let mut kept = Vec::with_capacity(path.len());
    kept.extend(path[path.len() - 2..].iter().rev().copied());
    for i in (1..path.len() - 2).rev() {
        let p = path[i];
        let next = *kept.last().unwrap();
        let crowded = distance(p.pos, next.pos) < p.radius.min(next.radius)
            || distance(p.pos, path[0].pos) < p.radius.min(path[0].radius);
        let prev = path[i - 1];
        if !crowded || !surface.branch_clear(prev, next) {
            kept.push(p);
        }
    }
    kept.push(path[0]);
    kept.reverse();
    kept
}

// Loft an entire path with its own full circumference. Round its axis first,
// then construct normal-width sections, including on the inside of a bend.
fn pipe_rings(path: &[PipePoint], cap: PipePoint) -> Vec<BranchRing> {
    let last = *path.last().unwrap();
    let vertical = [0., 0., 1.];
    let mut rings = vec![cap.section(vertical)];
    let mut append = |p: PipePoint, tangent: Point| rings.push(p.section(tangent));
    for w in path.windows(3) {
        let (prev, corner, next) = (w[0], w[1], w[2]);
        let incoming = direction(prev, corner);
        let outgoing = direction(corner, next);
        if incoming[0] == 0. && incoming[1] == 0. && outgoing[0] == 0. && outgoing[1] == 0. {
            append(corner, vertical);
            continue;
        }
        let a = corner.lerp(
            prev,
            (1.5 * corner.radius / distance(prev.pos, corner.pos)).min(0.45),
        );
        let b = corner.lerp(
            next,
            (1.5 * corner.radius / distance(next.pos, corner.pos)).min(0.45),
        );
        for t in [0., 0.25, 0.5, 0.75, 1.] {
            let left = a.lerp(corner, t);
            let right = corner.lerp(b, t);
            append(left.lerp(right, t), direction(left, right));
        }
    }
    append(last, vertical);
    fair_pipe(rings, path[path.len() - 2].radius)
}

// Average the actual loft contours over a shaft radius. An oblique tube has
// a wider section than a vertical one. At closely spaced elbows that width
// can change almost instantly, even when the centerline itself is smooth.
fn fair_pipe(rings: Vec<BranchRing>, half_width: f64) -> Vec<BranchRing> {
    let first = &rings[0];
    let last = rings.last().unwrap();
    let bottom = first[0][2];
    let top = last[0][2];
    let w = half_width.min((top - bottom) * 0.5);
    let has_ledge = rings.windows(2).any(|pair| {
        let dz = pair[1][0][2] - pair[0][0][2];
        pair[0]
            .iter()
            .zip(&pair[1])
            .any(|(a, b)| (b[0] - a[0]).hypot(b[1] - a[1]) > 1.6 * dz)
    });
    if !has_ledge || rings.len() <= 2 || w < 1e-7 {
        return rings;
    }
    let mut heights = Vec::new();
    for pair in rings.windows(2) {
        let (a, b) = (pair[0][0][2], pair[1][0][2]);
        if b - a > 3. * w {
            heights.extend([a + w, b - w]);
        }
        if b < top {
            heights.push(b);
        }
    }
    let mut out = vec![*first];
    for z in heights {
        // Odd reflection about each end keeps the foot and contact exact.
        let under = (bottom - (z - w)).max(0.);
        let over = ((z + w) - top).max(0.);
        let lo = z - w + 2. * under;
        let hi = z + w - 2. * over;
        let mut ring: BranchRing = std::array::from_fn(|j| {
            [
                2. * (under * first[j][0] + over * last[j][0]),
                2. * (under * first[j][1] + over * last[j][1]),
                z,
            ]
        });
        let start = rings.partition_point(|r| r[0][2] <= lo).saturating_sub(1);
        for pair in rings[start..].windows(2) {
            let (a, b) = (&pair[0], &pair[1]);
            let (za, zb) = (a[0][2], b[0][2]);
            if za >= hi {
                break;
            }
            let (l, h) = (lo.max(za), hi.min(zb));
            if h <= l {
                continue;
            }
            let t = (0.5 * (l + h) - za) / (zb - za);
            for j in 0..SIDES {
                for k in 0..2 {
                    ring[j][k] += (h - l) * (a[j][k] + t * (b[j][k] - a[j][k]));
                }
            }
        }
        for p in &mut ring {
            p[0] /= 2. * w;
            p[1] /= 2. * w;
        }
        out.push(ring);
    }
    out.push(*last);
    out
}

fn pipe_mesh(rings: &[BranchRing], start: Point, end: Point, foot: Option<&[Face]>) -> Vec<Face> {
    let mut out = Vec::with_capacity(rings.len() * 2 * SIDES);
    let first = &rings[0];
    let last = rings.last().unwrap();
    if let Some(foot) = foot {
        out.extend_from_slice(foot);
    } else {
        for j in 0..SIDES {
            out.push([start, first[(j + 1) % SIDES], first[j]]);
        }
    }
    for pair in rings.windows(2) {
        join_rings(&mut out, &pair[0], &pair[1]);
    }
    for j in 0..SIDES {
        out.push([end, last[j], last[(j + 1) % SIDES]]);
    }
    out
}

// Each triangulated quad contributes two edges to the horizontal contour.
// Fit the *buried cap only* inside that contour, including where rounding
// has moved the parent away from its original routing polyline.
fn buried_cap(rings: &[BranchRing], z: f64, radius: f64) -> PipePoint {
    let i = rings
        .partition_point(|r| r[0][2] < z)
        .clamp(1, rings.len() - 1);
    let (lo, hi) = (&rings[i - 1], &rings[i]);
    let t = ((z - lo[0][2]) / (hi[0][2] - lo[0][2])).clamp(0., 1.);
    let intersect = |a: Point, b: Point| [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])];
    let contour: [[f64; 2]; 2 * SIDES] =
        std::array::from_fn(|k| intersect(lo[k / 2], hi[k.div_ceil(2) % SIDES]));
    let x = contour.iter().map(|p| p[0]).sum::<f64>() / contour.len() as f64;
    let y = contour.iter().map(|p| p[1]).sum::<f64>() / contour.len() as f64;
    let mut clearance = radius;
    for j in 0..contour.len() {
        let a = contour[j];
        let b = contour[(j + 1) % contour.len()];
        let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
        let len = dx.hypot(dy);
        if len > 1e-10 {
            clearance = clearance.min(((x - a[0]) * dy - (y - a[1]) * dx).abs() / len);
        }
    }
    PipePoint {
        pos: [x, y, z],
        radius: clearance * 0.9,
    }
}

pub(super) struct SupportMesh {
    pub(super) faces: Vec<Face>,
    upper: Option<Vec<bool>>,
}

impl SupportMesh {
    pub(super) fn new(report: bool) -> Self {
        Self {
            faces: Vec::new(),
            upper: report.then(Vec::new),
        }
    }

    fn mark_upper(&mut self, start: usize) {
        if let Some(upper) = &mut self.upper {
            upper.resize(start, false);
            upper.resize(self.faces.len(), true);
        }
    }

    fn extend(&mut self, other: Self) {
        if let (Some(upper), Some(tags)) = (&mut self.upper, other.upper) {
            upper.resize(self.faces.len(), false);
            upper.extend(tags);
        }
        self.faces.extend(other.faces);
    }

    pub(super) fn write_view_report(&self, path: &Path) -> Result<()> {
        #[derive(serde::Serialize)]
        #[serde(untagged)]
        enum TopRange {
            Span(usize, usize),
            Repeated(usize, usize, usize, usize),
        }

        #[derive(serde::Serialize)]
        #[serde(rename_all = "camelCase")]
        struct View {
            support_exterior_faces: usize,
            support_top_ranges: Vec<TopRange>,
        }

        let upper = self.upper.as_deref().unwrap_or_default();
        let mut ranges: Vec<Range<usize>> = Vec::new();
        let mut i = 0;
        while i < upper.len() {
            if !upper[i] {
                i += 1;
                continue;
            }
            let start = i;
            while upper.get(i) == Some(&true) {
                i += 1;
            }
            ranges.push(start..i);
        }
        // Pillar STL rows are emitted by side, with the head last on every side.
        // Encode repeating runs without changing the triangle order.
        let mut encoded = Vec::new();
        let mut i = 0;
        while i < ranges.len() {
            let first = &ranges[i];
            let mut end = i + 1;
            let mut stride = 0;
            if let Some(next) = ranges.get(end) {
                stride = next.start - first.start;
                while ranges.get(end).is_some_and(|r| {
                    r.len() == first.len() && r.start == first.start + (end - i) * stride
                }) {
                    end += 1;
                }
            }
            encoded.push(if end - i == 1 {
                TopRange::Span(first.start, first.end)
            } else {
                TopRange::Repeated(first.start, first.end, stride, end - i)
            });
            i = end;
        }
        serde_json::to_writer(
            File::create_new(path)?,
            &View {
                support_exterior_faces: self.faces.len(),
                support_top_ranges: encoded,
            },
        )?;
        Ok(())
    }
}

fn solid_from_faces(faces: &[Face], upper: Option<&[bool]>) -> Result<Manifold> {
    let coords: Vec<_> = faces
        .iter()
        .flatten()
        .flatten()
        .map(|&v| if v == 0. { 0. } else { v })
        .collect();
    let ids: Vec<_> = (0..coords.len() / 3).collect();
    if let Some(upper) = upper {
        // Per-corner attributes survive intersection, triangulation and sorting.
        // These are annotations only. Coordinates and connectivity use the usual CSG path.
        let tags: Vec<_> = (0..faces.len())
            .flat_map(|i| [if upper.get(i) == Some(&true) { 1. } else { 0. }; 3])
            .collect();
        Manifold::new_with_values(&coords, &ids, &tags).map_err(anyhow::Error::msg)
    } else {
        Manifold::new(&coords, &ids).map_err(anyhow::Error::msg)
    }
}

fn faces_from_solid(solid: &Manifold, report: bool) -> SupportMesh {
    // CSG can introduce edges too small for the STL preview's f32 vertices.
    // Snap once for both consumers and omit triangles that collapse on export.
    let vertices: Vec<Point> = solid
        .ps
        .iter()
        .map(|p| p.to_array().map(|v| f64::from(v as f32)))
        .collect();
    let mut out = SupportMesh::new(report);
    for (i, hs) in solid.hs.chunks_exact(3).enumerate() {
        let [a, b, c] = std::array::from_fn(|j| vertices[hs[j].tail]);
        if a != b && b != c && c != a {
            let start = out.faces.len();
            out.faces.push([a, b, c]);
            if report && solid.vals[3 * i..3 * i + 3].iter().all(|&v| v > 0.5) {
                out.mark_upper(start);
            }
        }
    }
    out
}

fn union_paths(mut paths: Vec<SupportMesh>, report: bool) -> Result<SupportMesh> {
    if paths.len() == 1 {
        return Ok(paths.pop().unwrap());
    }
    let mut solids: Vec<_> = paths
        .into_iter()
        .map(|p| solid_from_faces(&p.faces, p.upper.as_deref()))
        .collect::<Result<_>>()?;
    // Pairwise reduction avoids repeatedly intersecting a growing mesh with
    // every leaf. Disconnected support trees are handled independently.
    while solids.len() > 1 {
        let mut next = Vec::with_capacity(solids.len().div_ceil(2));
        let mut it = solids.into_iter();
        while let Some(a) = it.next() {
            next.push(if let Some(b) = it.next() {
                compute_boolean(&a, &b, OpType::Add).map_err(anyhow::Error::msg)?
            } else {
                a
            });
        }
        solids = next;
    }
    let solid = solids.pop().unwrap();
    Ok(faces_from_solid(&solid, report))
}

// A half-edge of overlap usually buries the side path's end cap. At clustered
// forks that half-edge can be shorter than the shaft radius. Follow the
// incoming route far enough to bury the cap before the next turn.
fn side_lead(path: &[PipePoint]) -> Vec<PipePoint> {
    let Some((fork, incoming)) = path.split_last() else {
        unreachable!()
    };
    let Some(prev) = incoming.last() else {
        return path.to_vec();
    };
    let mut remaining = fork.radius.max(0.5 * distance(prev.pos, fork.pos));
    for i in (1..path.len()).rev() {
        let (a, b) = (path[i - 1], path[i]);
        let length = distance(a.pos, b.pos);
        if length - remaining > 1e-8 {
            let mut lead = vec![b.lerp(a, remaining / length)];
            lead.extend_from_slice(&path[i..]);
            return lead;
        }
        remaining -= length;
        if remaining <= 1e-8 {
            return path[i - 1..].to_vec();
        }
    }
    path.to_vec()
}

// Follow one arm through each fork; start its sibling inside the incoming
// shaft, so its entire circular section overlaps the parent before diverging.
fn tree_shell(
    nodes: &[TreeNode],
    root: usize,
    used: &mut [bool],
    surface: &Surface,
    report: bool,
) -> Result<SupportMesh> {
    let Kind::Ground(foot) = &nodes[root].kind else {
        unreachable!()
    };
    let mut paths = Vec::new();
    let mut pending = vec![(
        vec![PipePoint::node(&nodes[root])],
        nodes[root].children[0],
        Some(foot.as_slice()),
        PipePoint::node(&nodes[root]),
        None,
    )];
    while let Some((mut path, mut id, base, cap, mut fork_height)) = pending.pop() {
        let first_side = pending.len();
        loop {
            let node = &nodes[id];
            let here = PipePoint::node(node);
            let prev = *path.last().unwrap();
            if here.pos[2] > prev.pos[2] {
                path.push(here);
            }
            match node.kind {
                Kind::Leaf { apex, tip, contact } => {
                    used[contact] = true;
                    path.push(PipePoint {
                        pos: [here.pos[0], here.pos[1], apex],
                        radius: tip,
                    });
                    let knots = pipe_knots(&path, surface);
                    let rings = pipe_rings(&knots, cap);
                    let mut mesh = SupportMesh::new(report);
                    mesh.faces = pipe_mesh(&rings, cap.pos, knots.last().unwrap().pos, base);
                    if report {
                        // The arm starts at the last fork (at the shoulder for a single
                        // pillar). Rounded lofts can have no ring exactly on that knot.
                        let start = fork_height.unwrap_or(here.pos[2]);
                        let ring = rings
                            .iter()
                            .enumerate()
                            .min_by(|(_, a), (_, b)| {
                                (a[0][2] - start).abs().total_cmp(&(b[0][2] - start).abs())
                            })
                            .unwrap()
                            .0;
                        mesh.mark_upper(base.map_or(SIDES, <[Face]>::len) + ring * 2 * SIDES);
                    }
                    paths.push(mesh);
                    for (side, _, _, cap, _) in &mut pending[first_side..] {
                        *cap = buried_cap(&rings, side[0].pos[2], side[0].radius);
                    }
                    break;
                }
                Kind::Junction => {
                    let [main, side] = node.children[..] else {
                        unreachable!()
                    };
                    fork_height = Some(here.pos[2]);
                    pending.push((side_lead(&path), side, None, here, fork_height));
                    id = main;
                }
                Kind::Ground(_) => unreachable!(),
            }
        }
    }
    union_paths(paths, report)
}

fn branch_radius(base: f64, weight: f64) -> f64 {
    (base + 0.025 * weight).min(base * 3.)
}

#[derive(Clone, Copy)]
struct BracePost {
    x: f64,
    y: f64,
    bottom: f64,
    top: f64,
    radius: f64,
}

fn brace_levels(bottom: f64, top: f64, run: f64, datum: f64, interval: Option<f64>) -> Vec<f64> {
    // Keep intermediate nodes on shared planes. A short final panel joins the
    // preceding one; a pair with insufficient rise cannot form a diagonal.
    let min_rise = run * 35_f64.to_radians().tan();
    if top - bottom < min_rise {
        return Vec::new();
    }
    let step = interval.unwrap_or(5.);
    let pitch = step * (min_rise / step).ceil().max(1.);
    let mut levels = vec![bottom];
    let mut z = datum + (((bottom - datum) / pitch).floor() + 1.) * pitch;
    while z <= top - min_rise {
        if z - levels.last().unwrap() >= min_rise {
            levels.push(z);
        }
        z += pitch;
    }
    levels.push(top);
    levels
}

#[derive(Clone, Copy)]
struct BraceJoint {
    z: f64,
    connections: usize,
}

fn shared_level(joints: &[BraceJoint], requested: f64, tolerance: f64) -> f64 {
    // The first accepted connection fixes a node for neighboring panels.
    joints
        .iter()
        .filter(|j| (j.z - requested).abs() <= tolerance)
        .min_by(|a, b| (a.z - requested).abs().total_cmp(&(b.z - requested).abs()))
        .map_or(requested, |j| j.z)
}

fn brace_clear(p: Point, q: Point, radius: f64, surface: &Surface) -> bool {
    surface.capsule_clear(p, q, radius) && !surface.inside(p[0], p[1], p[2])
}

fn brace_diagonals(
    posts: [BracePost; 2],
    joints: [&[BraceJoint]; 2],
    levels: &[f64],
    starts_at_a: bool,
    radius: f64,
    tolerance: f64,
    surface: &Surface,
) -> (Vec<(Point, Point)>, usize) {
    let mut rods = Vec::new();
    let mut reused = 0;
    let min_rise =
        (posts[0].x - posts[1].x).hypot(posts[0].y - posts[1].y) * 35_f64.to_radians().tan();
    for (k, zs) in levels.windows(2).enumerate() {
        let from = usize::from((k % 2 == 0) != starts_at_a);
        let to = 1 - from;
        let p = [
            posts[from].x,
            posts[from].y,
            shared_level(joints[from], zs[0], tolerance),
        ];
        let q = [posts[to].x, posts[to].y, shared_level(joints[to], zs[1], tolerance)];
        if q[2] - p[2] >= min_rise && brace_clear(p, q, radius, surface) {
            reused += usize::from(joints[from].iter().any(|j| j.z == p[2]));
            reused += usize::from(joints[to].iter().any(|j| j.z == q[2]));
            rods.push((p, q));
        }
    }
    (rods, reused)
}

fn add_braces(posts: &mut [BracePost], opts: &Resin, surface: &Surface, floor: f64) -> Vec<Face> {
    let dimensions = &opts.brace_dimensions;
    let max_span = dimensions.brace_xy_interval.unwrap_or(10.);
    const MAX_NEIGHBORS: usize = 3;
    let radius = dimensions.brace_diameter.map_or_else(
        || {
            (opts.pillar_diameter * 0.3)
                .clamp(0.15, 0.8)
                .min(opts.pillar_diameter * 0.4)
        },
        |diameter| diameter / 2.,
    );
    posts.sort_by(|a, b| {
        a.x.total_cmp(&b.x)
            .then_with(|| a.y.total_cmp(&b.y))
            .then_with(|| a.bottom.total_cmp(&b.bottom))
            .then_with(|| a.top.total_cmp(&b.top))
    });
    let mut pairs = Vec::new();
    for (i, a) in posts.iter().enumerate() {
        for (j, b) in posts.iter().enumerate().skip(i + 1) {
            if b.x - a.x > max_span {
                break;
            }
            let run = (b.x - a.x).hypot(b.y - a.y);
            if run > a.radius + b.radius && run <= max_span {
                pairs.push((run, i, j));
            }
        }
    }
    pairs.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut neighbors: Vec<Vec<[f64; 2]>> = vec![Vec::new(); posts.len()];
    let mut phase = vec![None; posts.len()];
    let start = dimensions.brace_start_height.map(|height| floor + height);
    let datum = start.unwrap_or_else(|| {
        posts.iter().map(|p| p.bottom).fold(f64::INFINITY, f64::min) + radius
    });
    let mut joints: Vec<Vec<BraceJoint>> = vec![Vec::new(); posts.len()];
    let mut links = Vec::new();
    for (run, i, j) in pairs {
        let (a, b) = (posts[i], posts[j]);
        let dir = [(b.x - a.x) / run, (b.y - a.y) / run];
        let reverse = [-dir[0], -dir[1]];
        // Prefer the nearest post in each direction. This avoids a fan of
        // overlapping rods reaching past intermediate posts in a dense row.
        let available = |index: usize, v: [f64; 2]| {
            neighbors[index].len() < MAX_NEIGHBORS
                && neighbors[index]
                    .iter()
                    .all(|u| u[0] * v[0] + u[1] * v[1] < 55_f64.to_radians().cos())
        };
        if !available(i, dir) || !available(j, reverse) {
            continue;
        }
        let levels = brace_levels(
            (a.bottom.max(b.bottom) + radius).max(start.unwrap_or(f64::NEG_INFINITY)),
            a.top.min(b.top) - radius,
            run,
            datum,
            dimensions.brace_z_interval,
        );
        if levels.is_empty() {
            continue;
        }
        let mut starts_at_i = phase[i].unwrap_or_else(|| !phase[j].unwrap_or(false));
        let build = |phase| {
            brace_diagonals(
                [a, b],
                [&joints[i], &joints[j]],
                &levels,
                phase,
                radius,
                dimensions.brace_z_interval.unwrap_or(5.) / 2.,
                surface,
            )
        };
        let (mut rods, reused) = build(starts_at_i);
        if rods.len() < levels.len() - 1 || !joints[i].is_empty() || !joints[j].is_empty() {
            let (other, matches) = build(!starts_at_i);
            if (other.len(), matches) > (rods.len(), reused) {
                rods = other;
                starts_at_i = !starts_at_i;
            }
        }
        if rods.is_empty() {
            continue;
        }
        phase[i].get_or_insert(starts_at_i);
        phase[j].get_or_insert(!starts_at_i);
        neighbors[i].push(dir);
        neighbors[j].push(reverse);
        for (p, q) in rods {
            let (from, to) = if p[0] == a.x && p[1] == a.y {
                (i, j)
            } else {
                (j, i)
            };
            let mut node = |post: usize, z: f64| {
                let entries = &mut joints[post];
                if let Some(idx) = entries.iter().position(|j| j.z == z) {
                    entries[idx].connections += 1;
                    return (post, idx);
                }
                entries.push(BraceJoint { z, connections: 1 });
                (post, entries.len() - 1)
            };
            links.push((node(from, p[2]), node(to, q[2])));
        }
    }
    let mut out = Vec::new();
    for ((a, ai), (b, bi)) in links {
        let (a_node, b_node) = (joints[a][ai], joints[b][bi]);
        let p = [posts[a].x, posts[a].y, a_node.z];
        let q = [posts[b].x, posts[b].y, b_node.z];
        let run = (q[0] - p[0]).hypot(q[1] - p[1]);
        let (dx, dy) = ((q[0] - p[0]) / run, (q[1] - p[1]) / run);
        // Seat the end disk inside the inscribed circle of the post.
        let seat = |joint: BraceJoint, post: BracePost| {
            if joint.connections > 1 {
                (post.radius * (std::f64::consts::PI / SIDES as f64).cos() - radius).max(0.)
            } else {
                0.
            }
        };
        let a_seat = seat(a_node, posts[a]);
        let b_seat = seat(b_node, posts[b]);
        let start = [p[0] + dx * a_seat, p[1] + dy * a_seat, p[2]];
        let end = [q[0] - dx * b_seat, q[1] - dy * b_seat, q[2]];
        if (a_seat != 0. || b_seat != 0.) && brace_clear(start, end, radius, surface) {
            segment(&mut out, start, radius, end, radius);
        } else {
            segment(&mut out, p, radius, q, radius);
        }
    }
    out
}

fn tree_contact_head(
    z: f64,
    base: f64,
    base_height: Option<f64>,
    head_width: Option<f64>,
    penetration: f64,
) -> Option<(f64, f64)> {
    let height = z - base;
    let rim = base_height.unwrap_or((height * 0.22).min(0.65)).min(height);
    let apex = z + penetration;
    let head_length = head_width.unwrap_or((height * 0.25).min(1.) + penetration);
    let shoulder = (apex - head_length).max(base + rim);
    (shoulder < apex - 0.01).then_some((shoulder, apex))
}

fn tree_supports(
    surface: &Surface,
    floor: f64,
    opts: &Resin,
    points: &[Contact],
    used: &mut [bool],
    roots: &mut Vec<raft_layout::Root>,
    stems: &mut Vec<Stem>,
) -> Result<SupportMesh> {
    let tip = opts.contact_diameter / 2.;
    let shaft = opts.pillar_diameter / 2.;
    let mut braces = Vec::new();
    let mut nodes: Vec<TreeNode> = Vec::new();
    let mut queue = BinaryHeap::new();
    for (index, contact) in points.iter().enumerate() {
        let [x, y, z] = contact.position;
        ensure!(
            [x, y, z].iter().all(|v| v.is_finite()),
            "Некорректная точка опоры"
        );
        let (base, upward, downward) = surface.ground(x, y, z, floor);
        ensure!(
            opts.contacts.is_none() || !upward || downward,
            "Вертикальная опора проходит сквозь модель. Перенесите ручную точку на нижнюю поверхность."
        );
        if opts.build_plate_only && base > floor {
            ensure!(
                opts.contacts.is_none(),
                "Под ручной точкой находится модель. Перенесите точку или разрешите опоры от модели."
            );
            continue;
        }
        let height = z - base;
        if height <= 0.01 {
            continue;
        }
        let Some((shoulder, apex)) = tree_contact_head(
            z,
            base,
            if base == floor { opts.base_height } else { None },
            opts.head_width,
            opts.penetration,
        ) else {
            continue;
        };
        let id = nodes.len();
        nodes.push(TreeNode {
            raft_unit: contact.raft_unit,
            pos: [x, y, shoulder],
            radius: shaft,
            weight: 0.,
            model_foot: if opts.support_passes.is_some() {
                contact.tip
            } else {
                tip
            },
            alive: true,
            children: Vec::new(),
            kind: Kind::Leaf {
                apex,
                tip: contact.tip,
                contact: index,
            },
        });
        queue.push(QueueItem { z: shoulder, id });
    }
    ensure!(
        !nodes.is_empty() || opts.contacts.is_none(),
        "Нет точек для построения опор"
    );
    let mut to_ground = Vec::new();
    while let Some(QueueItem { id, .. }) = queue.pop() {
        if !nodes[id].alive {
            continue;
        }
        let mut candidates = Vec::new();
        for j in 0..nodes.len() {
            if j == id || !nodes[j].alive || nodes[id].raft_unit != nodes[j].raft_unit {
                continue;
            }
            let (p, q) = (nodes[id].pos, nodes[j].pos);
            if (p[0] - q[0]).powi(2) + (p[1] - q[1]).powi(2)
                > (2. * BRANCH_LENGTH) * (2. * BRANCH_LENGTH)
            {
                continue;
            }
            let Some(mp) = merge_point(p, q, BRANCH_SLOPE) else {
                continue;
            };
            if mp[2] > p[2] - 0.01 || mp[2] > q[2] - 0.01 {
                continue;
            }
            let (a, b) = (distance(p, mp), distance(q, mp));
            if a <= 0.05 || b <= 0.05 || a > BRANCH_LENGTH || b > BRANCH_LENGTH {
                continue;
            }
            let weight = nodes[id].weight.max(nodes[j].weight) + a.max(b);
            let radius = branch_radius(nodes[id].radius.max(nodes[j].radius), weight);
            if mp[2] < floor + radius + 0.2 {
                continue;
            }
            candidates.push((a, j, mp, weight, radius));
        }
        candidates.sort_by(|a, b| a.0.total_cmp(&b.0));
        let merge = candidates.into_iter().find(|&(_, j, pos, _, radius)| {
            let fork = PipePoint { pos, radius };
            surface.branch_clear(PipePoint::node(&nodes[id]), fork)
                && surface.branch_clear(PipePoint::node(&nodes[j]), fork)
        });
        if let Some((_, j, mp, weight, radius)) = merge {
            let parent = nodes.len();
            nodes.push(TreeNode {
                raft_unit: nodes[id].raft_unit,
                pos: mp,
                radius,
                weight,
                model_foot: nodes[id].model_foot.max(nodes[j].model_foot),
                alive: true,
                children: vec![id, j],
                kind: Kind::Junction,
            });
            nodes[id].alive = false;
            nodes[j].alive = false;
            queue.push(QueueItem {
                z: mp[2],
                id: parent,
            });
            continue;
        }
        nodes[id].alive = false;
        to_ground.push(id);
    }
    to_ground.reverse();
    while let Some(id) = to_ground.pop() {
        let [x, y, z] = nodes[id].pos;
        let (base, _, _) = surface.ground(x, y, z, floor);
        let height = z - base;
        if (opts.build_plate_only && base > floor) || height <= 0.01 {
            // A merged trunk can land on a ledge even when both arms have a
            // route to the plate. Keep those subtrees and try their own feet.
            to_ground.extend(nodes[id].children.iter().rev().copied());
            continue;
        }
        let default_rim = (height * 0.22).min(0.65);
        let rim = if base == floor {
            opts.base_height.unwrap_or(default_rim)
        } else {
            default_rim
        }
        .min(height);
        let node_radius = nodes[id].radius;
        let foot_radius = if base == floor {
            plate_foot_radius(opts, node_radius)
        } else {
            nodes[id].model_foot
        };
        let rings = foot_profile(base, rim, foot_radius, node_radius);
        let top_ring = *rings.last().unwrap();
        if base == floor && !nodes[id].children.is_empty() {
            let clear = |lo, hi| surface.vertical_span_clear(x, y, lo, hi, Some(floor));
            if !clear(top_ring, (z, node_radius)) || !rings.windows(2).all(|w| clear(w[0], w[1])) {
                to_ground.extend(nodes[id].children.iter().rev().copied());
                continue;
            }
        }
        let mut foot = Vec::new();
        cone(&mut foot, x, y, &rings, true, false);
        if base == floor {
            roots.push((nodes[id].raft_unit, (x, y, foot_radius.max(node_radius))));
        }
        nodes.push(TreeNode {
            raft_unit: nodes[id].raft_unit,
            pos: [x, y, top_ring.0],
            radius: node_radius,
            weight: 0.,
            model_foot: foot_radius,
            alive: false,
            children: vec![id],
            kind: Kind::Ground(foot),
        });
    }
    let report = opts.support_view_report.is_some();
    let mut out = SupportMesh::new(report);
    for (id, node) in nodes.iter().enumerate() {
        if matches!(node.kind, Kind::Ground(_)) {
            let start = out.faces.len();
            out.extend(tree_shell(&nodes, id, used, surface, report)?);
            let fork = &nodes[node.children[0]];
            if opts.hollow_stems {
                Stem::collect(
                    stems,
                    start..out.faces.len(),
                    node.pos,
                    fork.pos[2] - 1.5 * fork.radius,
                    node.radius,
                    &opts.stem_dimensions,
                    matches!(fork.kind, Kind::Junction),
                );
            }
            if opts.bracing {
                braces.push(BracePost {
                    x: node.pos[0],
                    y: node.pos[1],
                    bottom: node.pos[2],
                    // The swept trunk starts curving before the routing knot.
                    top: fork.pos[2] - 1.5 * fork.radius,
                    radius: node.radius,
                });
            }
        }
    }
    if opts.bracing {
        let raft_height = if opts.raft_style == RaftStyle::None {
            0.
        } else {
            opts.raft_thickness
        };
        out.faces
            .extend(add_braces(&mut braces, opts, surface, floor - raft_height));
    }
    ensure!(
        !out.faces.is_empty() || opts.contacts.is_none(),
        "Нет доступных опор"
    );
    Ok(out)
}

impl LowerContact {
    pub(super) fn valid(&self) -> bool {
        (0.1..=5.).contains(&self.lower_contact_diameter)
            && (0.0..=5.).contains(&self.lower_contact_depth)
            && (1..=8).contains(&self.lower_contact_count)
    }

    fn from_mark([shape, diameter, depth, count]: [f64; 4]) -> Result<Self> {
        let lower_contact_shape = match shape {
            1. => LowerContactShape::Cylinder,
            2. => LowerContactShape::Cone,
            3. => LowerContactShape::Ball,
            _ => anyhow::bail!("Неверная форма нижнего контакта"),
        };
        ensure!(count.fract() == 0., "Некорректное число нижних контактов");
        let result = Self {
            lower_contact_shape,
            lower_contact_diameter: diameter,
            lower_contact_depth: depth,
            lower_contact_count: count as u8,
        };
        ensure!(result.valid(), "Проверьте размеры нижнего контакта");
        Ok(result)
    }

    fn mesh(
        &self,
        out: &mut Vec<Face>,
        surface: &Surface,
        base: Point,
        rim: f64,
        floor: f64,
        shaft: f64,
    ) -> (f64, f64) {
        self.profiles(surface, base, rim, floor, shaft, |[x, y, _], rings| {
            cone(out, x, y, rings, true, true);
        })
    }

    fn profiles(
        &self,
        surface: &Surface,
        [x, y, base]: Point,
        rim: f64,
        floor: f64,
        shaft: f64,
        mut emit: impl FnMut(Point, &[(f64, f64)]),
    ) -> (f64, f64) {
        let radius = self.lower_contact_diameter / 2.;
        let count = self.lower_contact_count;
        let spread = if count > 1 {
            radius * 1.1 / (std::f64::consts::PI / f64::from(count)).sin()
        } else {
            0.
        };
        let join = base + rim * 0.4;
        let top = base + rim * 0.6;
        for i in 0..count {
            let angle = std::f64::consts::TAU * f64::from(i) / f64::from(count);
            let (sin, cos) = angle.sin_cos();
            let fallback = spread.min(radius * 0.04);
            let mut position = (x + fallback * cos, y + fallback * sin, base);
            for scale in [1., 0.75, 0.5, 0.25] {
                let px = x + spread * cos * scale;
                let py = y + spread * sin * scale;
                let height = surface.ground(px, py, join + 0.01, floor).0;
                if height > floor && height >= base - radius.max(rim) {
                    position = (px, py, height);
                    break;
                }
            }
            let (px, py, height) = position;
            let start = (height - self.lower_contact_depth).max(floor);
            let line = match self.lower_contact_shape {
                LowerContactShape::Cylinder => vec![(start, radius), (top, radius)],
                LowerContactShape::Cone => vec![(start, radius * 0.12), (top, radius)],
                LowerContactShape::Ball => {
                    let extent = (top - start).min(radius * 1.85);
                    let mut rings: Vec<_> = (0..=8)
                        .map(|j| {
                            let dz = extent * f64::from(j) / 8.;
                            let width = (radius * radius - (radius - dz).powi(2)).max(0.).sqrt();
                            (start + dz, width)
                        })
                        .collect();
                    if start + extent < top {
                        rings.push((top, rings.last().unwrap().1));
                    }
                    rings
                }
                LowerContactShape::Legacy => unreachable!(),
            };
            emit([px, py, height], &line);
        }
        (join, shaft.max(spread + radius))
    }
}

struct Contact {
    raft_unit: usize,
    position: Point,
    lower: Option<LowerContact>,
    tip: f64,
    shaft: Option<f64>,
    face: Option<usize>,
    route: Option<pillar_route::Route>,
}

// Match PrusaSlicer's inverse square root of area density, with a 10% floor.
fn support_spacing(density: i32, shaft: f64) -> f64 {
    (4. / (density as f64 / 100.).max(0.1).sqrt()).max(2. * shaft)
}

/// Shearing a 45° family of rods onto the vertical axis lets us clip every
/// lattice line against the actual shell using the same edge rule as ray picking.
pub(super) fn cavity_lattice(
    shell: &[Face],
    outer: &[Face],
    wall: f64,
    pitch: f64,
    drains: &[super::volume::Drain],
    owner: usize,
) -> Vec<Face> {
    let [lo, hi] = bounds(shell);
    let center: Point = std::array::from_fn(|i| (lo[i] + hi[i]) * 0.5);
    let exterior = Surface::new(outer);
    let radius = 0.35_f64.min(wall * 0.4).min(pitch * 0.1);
    let embed = radius * 0.5;
    let mut rods = Vec::new();
    for axis in [0, 1] {
        let across = 1 - axis;
        for slope in [-1., 1.] {
            let mut hits = BTreeMap::<(i32, i32), Vec<f64>>::new();
            for tri in shell {
                let projected = tri.map(|p| {
                    let z = p[2] - center[2];
                    [
                        (p[axis] - center[axis] - slope * z) / pitch,
                        (p[across] - center[across]) / pitch,
                        z,
                    ]
                });
                let [min, max] = bounds(std::slice::from_ref(&projected));
                for u in min[0].ceil() as i32..=max[0].floor() as i32 {
                    for v in min[1].ceil() as i32..=max[1].floor() as i32 {
                        let (x, y) = (f64::from(u), f64::from(v));
                        if crosses_above(&projected, x, y, min[2] - 1.)
                            && let Some(z) = height_at(&projected, x, y)
                        {
                            hits.entry((u, v)).or_default().push(z);
                        }
                    }
                }
            }
            for ((u, v), mut crossings) in hits {
                crossings.sort_unstable_by(f64::total_cmp);
                let point = |z: f64| {
                    let mut p = center;
                    p[axis] += f64::from(u) * pitch + slope * z;
                    p[across] += f64::from(v) * pitch;
                    p[2] += z;
                    p
                };
                for span in crossings.chunks_exact(2) {
                    if span[1] - span[0] < radius {
                        continue;
                    }
                    let (a, b) = (point(span[0] - embed), point(span[1] + embed));
                    if drains.iter().any(|d| {
                        d.part.is_none_or(|p| p == owner) && d.intersects_post(a, b, radius)
                    }) || !exterior.capsule_clear(a, b, radius)
                    {
                        continue;
                    }
                    segment(&mut rods, a, radius, b, radius);
                }
            }
        }
    }
    rods
}

pub(super) fn supports(
    model: &[Face],
    floor: f64,
    opts: &Resin,
    parts: &[Range<usize>],
    settings: &[super::PartSettings],
) -> Result<SupportMesh> {
    let shaft = opts.pillar_diameter / 2.;
    let surface = Surface::new(model);
    let passes = opts
        .support_passes
        .as_deref()
        .map(|path| support_passes::read(path, opts))
        .transpose()?
        .unwrap_or_default();
    let raft = opts.raft_style != RaftStyle::None;
    let support_floor = floor + if raft { opts.raft_thickness } else { 0. };
    if !passes.is_empty() {
        return support_passes::build(
            model,
            parts,
            settings,
            opts,
            &surface,
            floor,
            support_floor,
            &passes,
        );
    }
    let points: Vec<Contact> = match &opts.contacts {
        Some(path) => {
            let rows: Vec<Vec<f64>> = serde_json::from_reader(BufReader::new(File::open(path)?))?;
            let mut contacts = Vec::with_capacity(rows.len());
            ensure!(
                opts.raft_contact_units.is_empty() || opts.raft_contact_units.len() == rows.len(),
                "Число отметок подложки не совпадает с числом ручных опор"
            );
            let model_tips = settings.iter().any(|s| s.diameter.is_some());
            for (i, row) in rows.into_iter().enumerate() {
                ensure!(
                    matches!(row.len(), 3 | 4 | 8 | 9),
                    "Неверный формат ручной точки опоры"
                );
                let position = row[..3].try_into()?;
                let tip_override = row.get(3).copied().unwrap_or(0.);
                let diameter = if tip_override == 0. && row.len() != 4 {
                    if model_tips {
                        let [x, y, _] = position;
                        let face = surface
                            .buckets
                            .get(&(bin(x), bin(y)))
                            .into_iter()
                            .flatten()
                            .copied()
                            .map(|i| {
                                (
                                    super::volume::point_triangle_distance2(position, model[i]),
                                    i,
                                )
                            })
                            .filter(|(d, _)| *d <= 1e-8)
                            .min_by(|a, b| a.0.total_cmp(&b.0));
                        face.and_then(|(_, i)| {
                            settings[parts.partition_point(|r| r.end <= i)].diameter
                        })
                        .unwrap_or(opts.contact_diameter)
                    } else {
                        opts.contact_diameter
                    }
                } else {
                    tip_override
                };
                let stem_override = row.get(8).copied().filter(|&value| value != 0.);
                if let Some(value) = stem_override {
                    ensure!(
                        (0.1..=15.).contains(&value),
                        "Диаметр ствола стойки должен быть от 0,1 до 15 мм"
                    );
                }
                let effective_diameter = if opts.support_style == SupportStyle::Tree {
                    opts.pillar_diameter
                } else {
                    stem_override.unwrap_or(opts.pillar_diameter)
                };
                ensure!(
                    (0.1..=2.).contains(&diameter) && diameter <= effective_diameter,
                    "Диаметр выбранного контакта должен быть от 0,1 до 2 мм и не больше диаметра стойки"
                );
                let lower = if row.len() >= 8 && (row.len() == 8 || row[4..8] != [0.; 4]) {
                    Some(LowerContact::from_mark(row[4..8].try_into()?)?)
                } else {
                    None
                };
                contacts.push(Contact {
                    raft_unit: opts.raft_contact_units.get(i).copied().unwrap_or(0),
                    position,
                    lower,
                    tip: diameter / 2.,
                    shaft: stem_override.map(|value| value / 2.),
                    face: Some(i),
                    route: None,
                });
            }
            contacts
        }
        None => {
            let density_changed =
                |s: &super::PartSettings| s.density.is_some_and(|d| d != opts.support_density);
            let mut samples = Vec::new();
            if opts.raft_units.is_empty() && settings.iter().any(|s| !density_changed(s)) {
                samples = auto_points(model, support_spacing(opts.support_density, shaft), [0.; 3]);
                samples.retain(|(face, _)| {
                    !density_changed(&settings[parts.partition_point(|r| r.end <= *face)])
                });
            }
            for (range, s) in parts
                .iter()
                .zip(settings)
                .filter(|(_, s)| !opts.raft_units.is_empty() || density_changed(s))
            {
                samples.extend(
                    auto_points(
                        &model[range.clone()],
                        support_spacing(s.density.unwrap_or(opts.support_density), shaft),
                        raft_layout::support_origin(opts, &model[range.clone()]),
                    )
                    .into_iter()
                    .map(|(face, point)| (range.start + face, point)),
                );
            }
            samples
                .into_iter()
                .map(|(face, position)| {
                    let owner = parts.partition_point(|r| r.end <= face);
                    Contact {
                        raft_unit: raft_layout::unit(opts, owner),
                        position,
                        lower: None,
                        tip: settings[owner].diameter.unwrap_or(opts.contact_diameter) / 2.,
                        shaft: None,
                        face: Some(face),
                        route: None,
                    }
                })
                .collect()
        }
    };
    ensure!(
        !points.is_empty() || opts.raft_report.is_some(),
        "Нет точек для построения опор"
    );
    let mut used = vec![false; points.len()];
    let mut roots = Vec::new();
    let mut out = support_geometry(
        &surface,
        support_floor,
        opts,
        &points,
        &mut used,
        &mut roots,
    )?;
    if raft {
        out.faces
            .extend(raft_layout::build(floor, opts, &roots, model, parts)?);
    }
    report_contacts(opts, &[(&points, &used)], false)?;
    ensure!(
        !out.faces.is_empty()
            || opts.raft_report.is_some()
            || (opts.elevation == 0. && opts.contacts.is_none()),
        "Нет доступных опор"
    );
    Ok(out)
}

fn report_contacts(
    opts: &Resin,
    groups: &[(&[Contact], &[bool])],
    include_tip: bool,
) -> Result<()> {
    if let Some(path) = &opts.contact_report {
        #[derive(serde::Serialize)]
        struct Anchor(
            usize,
            Point,
            #[serde(skip_serializing_if = "Option::is_none")] Option<f64>,
        );
        let anchors: Vec<_> = groups
            .iter()
            .flat_map(|(points, used)| points.iter().zip(*used))
            .filter(|(_, used)| **used)
            .filter_map(|(p, _)| {
                p.face
                    .map(|face| Anchor(face, p.position, include_tip.then_some(2. * p.tip)))
            })
            .collect();
        serde_json::to_writer(File::create_new(path)?, &anchors)?;
    }
    Ok(())
}

fn support_geometry(
    surface: &Surface,
    support_floor: f64,
    opts: &Resin,
    points: &[Contact],
    used: &mut [bool],
    roots: &mut Vec<raft_layout::Root>,
) -> Result<SupportMesh> {
    let tip = opts.contact_diameter / 2.;
    let shaft = opts.pillar_diameter / 2.;
    let mut stems = Vec::new();
    if opts.support_style == SupportStyle::Tree {
        ensure!(
            opts.support_links.is_none() && opts.support_stem_report.is_none(),
            "Ручные связи доступны для прямых стоек"
        );
        let out = tree_supports(
            surface,
            support_floor,
            opts,
            points,
            used,
            roots,
            &mut stems,
        )?;
        return hollow_stems::apply(out, &stems, surface);
    }
    let mut braces = Vec::new();
    let mut out = SupportMesh::new(opts.support_view_report.is_some());
    let mut shafts = vec![None; points.len()];
    for (index, contact) in points.iter().enumerate() {
        let shaft = contact.shaft.unwrap_or(shaft);
        let [x, y, z] = contact.position;
        ensure!(
            [x, y, z].iter().all(|v| v.is_finite()),
            "Некорректная точка опоры"
        );
        let route = if let Some(route) = contact.route {
            route
        } else if pillar_route::enabled(opts) {
            let Some(route) = pillar_route::find(surface, support_floor, opts, contact, shaft)
            else {
                ensure!(
                    opts.contacts.is_none(),
                    "Ручная опора №{} недоступна с этим зазором и пределом смещения наконечника.",
                    index + 1
                );
                continue;
            };
            route
        } else {
            let (base, upward, downward) = surface.ground(x, y, z, support_floor);
            ensure!(
                opts.contacts.is_none() || !upward || downward,
                "Вертикальная опора проходит сквозь модель. Перенесите ручную точку на нижнюю поверхность."
            );
            if opts.build_plate_only && base > support_floor {
                ensure!(
                    opts.contacts.is_none(),
                    "Под ручной точкой находится модель. Перенесите точку или разрешите опоры от модели."
                );
                continue;
            }
            if z - base <= 0.01 {
                continue;
            }
            pillar_route::legacy(support_floor, opts, contact, base, shaft)
        };
        let [x, y, base] = route.base;
        let pillar_route::Route {
            rim,
            foot,
            shoulder,
            ..
        } = route;
        used[index] = true;
        if base == support_floor {
            roots.push((contact.raft_unit, (x, y, foot)));
        }
        if shoulder > base + rim + 0.01 {
            shafts[index] = Some(support_links::Stem {
                axis: [[x, y, base + rim], [x, y, shoulder]],
                radius: shaft,
            });
        }
        if opts.bracing {
            braces.push(BracePost {
                x,
                y,
                bottom: base + rim,
                top: shoulder,
                radius: shaft,
            });
        }
        let lower = contact.lower.as_ref().unwrap_or(&opts.lower_contact);
        let (foot_z, foot) =
            if base > support_floor && lower.lower_contact_shape != LowerContactShape::Legacy {
                lower.mesh(
                    &mut out.faces,
                    surface,
                    [x, y, base],
                    rim,
                    support_floor,
                    shaft,
                )
            } else {
                (base, foot)
            };
        let start = out.faces.len();
        let rings = route.rings(contact, shaft, (foot_z, foot));
        let apex = rings[5];
        for j in 0..SIDES {
            let next = (j + 1) % SIDES;
            out.faces.push([[x, y, foot_z], rings[0].vertex(next), rings[0].vertex(j)]);
            let mut upper_start = None;
            for (section, pair) in rings.windows(2).enumerate() {
                if pair[0] == pair[1] {
                    continue;
                }
                if section >= 3 {
                    upper_start.get_or_insert(out.faces.len());
                }
                let (a, b, c, d) = (
                    pair[0].vertex(j),
                    pair[0].vertex(next),
                    pair[1].vertex(next),
                    pair[1].vertex(j),
                );
                out.faces.extend([[a, b, c], [a, c, d]]);
            }
            let cap = out.faces.len();
            out.faces.push([apex.center, apex.vertex(j), apex.vertex(next)]);
            out.mark_upper(upper_start.unwrap_or(cap));
        }
        if opts.hollow_stems {
            Stem::collect(
                &mut stems,
                start..out.faces.len(),
                [x, y, base + rim],
                shoulder,
                shaft,
                &opts.stem_dimensions,
                false,
            );
        }
    }
    if opts.bracing {
        let raft_height = if opts.raft_style == RaftStyle::None {
            0.
        } else {
            opts.raft_thickness
        };
        out.faces.extend(add_braces(
            &mut braces,
            opts,
            surface,
            support_floor - raft_height,
        ));
    }
    if let Some(path) = &opts.support_links {
        support_links::add(
            path,
            &mut out,
            &shafts,
            &surface,
            shaft,
            tip,
            opts.penetration,
        )?;
    }
    if let Some(path) = &opts.support_stem_report {
        let axes: Vec<_> = shafts
            .iter()
            .map(|stem| stem.map(|stem| stem.axis))
            .collect();
        serde_json::to_writer(File::create_new(path)?, &axes)?;
    }
    hollow_stems::apply(out, &stems, surface)
}

pub fn save(path: &Path, triangles: &[Face]) -> Result<()> {
    let mut file = File::create_new(path)?;
    stl_io::write_stl(
        &mut file,
        triangles.iter().map(|t| stl_io::Triangle {
            normal: stl_io::Normal::new(normal(t).map(|x| x as f32)),
            vertices: t.map(|p| stl_io::Vertex::new(p.map(|x| x as f32))),
        }),
    )?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn truss_panels_share_nodes_and_clear_thin_obstacles() {
        let a = BracePost {
            x: 0.,
            y: 0.,
            bottom: 0.,
            top: 15.,
            radius: 0.5,
        };
        let b = BracePost { x: 4., ..a };
        let levels = brace_levels(0., 15., 4., 0., None);
        let rods =
            brace_diagonals([a, b], [&[], &[]], &levels, true, 0.3, 2.5, &Surface::new(&[])).0;
        assert_eq!(rods.len(), 3);
        assert!(rods.windows(2).all(|w| w[0].1 == w[1].0));
        assert!(brace_levels(1., 2., 4., 0., None).is_empty());

        // A thin wall intersects only the first ascending diagonal.
        let wall = [[[1., -1., 1.], [1., 1., 1.], [1., 0., 1.6]]];
        let surface = Surface::new(&wall);
        assert_eq!(
            brace_diagonals([a, b], [&[], &[]], &levels, true, 0.3, 2.5, &surface).0,
            rods[1..]
        );
        assert_eq!(
            brace_diagonals([a, b], [&[], &[]], &levels, false, 0.3, 2.5, &surface)
                .0
                .len(),
            3
        );
    }

    #[test]
    fn neighboring_panels_share_the_existing_post_joint() {
        let post = BracePost {
            x: 0.,
            y: 0.,
            bottom: 0.,
            top: 13.,
            radius: 0.5,
        };
        let neighbor = BracePost { x: 4., ..post };
        let first = [BraceJoint {
            z: 10.5,
            connections: 1,
        }];
        let empty = Surface::new(&[]);
        let (rods, reused) = brace_diagonals(
            [post, neighbor],
            [&first, &[]],
            &[0.3, 5.3, 9.3],
            true,
            0.3,
            2.5,
            &empty,
        );
        assert_eq!(reused, 1);
        assert_eq!(rods[1].1, [0., 0., 10.5]);
    }

    #[test]
    fn vertical_ray_counts_each_triangulated_surface_once() {
        // The caps use different diagonals. A ray below both must remain
        // outside even if it strikes the shared edge of just one cap.
        let cap = |z| [[0., 0., z], [2., 0., z], [2., 2., z], [0., 2., z]];
        let [a, b, c, d] = cap(0.);
        let [e, f, g, h] = cap(1.);
        let faces = [[a, c, b], [a, d, c], [e, f, h], [f, g, h]];
        let surface = Surface::new(&faces);
        for (x, y) in [(0.5, 0.5), (1.5, 0.5), (1., 1.)] {
            assert!(!surface.inside(x, y, -1.));
            assert!(surface.inside(x, y, 0.5));
            assert!(!surface.inside(x, y, 2.));
        }
    }
}
