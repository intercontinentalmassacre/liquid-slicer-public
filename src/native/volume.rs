// SPDX-License-Identifier: AGPL-3.0-only
//! Sparse narrow-band signed distance hollowing, in the spirit of PrusaSlicer's
//! SLA hollowing but without OpenVDB. The inner surface is appended with inward
//! normals; the rasterizer's non-zero winding rule then empties the cavity.

use super::mesh::{Face, Point, Surface, bounds, radial_segment};
use anyhow::{Result, ensure};
use serde::Deserialize;
use std::collections::HashMap;
use std::path::Path;

const CUBE_EDGES: [[usize; 2]; 12] = [
    [0, 1],
    [0, 2],
    [0, 4],
    [1, 3],
    [1, 5],
    [2, 3],
    [2, 6],
    [3, 7],
    [4, 5],
    [4, 6],
    [5, 7],
    [6, 7],
];

fn quantize(p: Point) -> [i64; 3] {
    p.map(|v| (v * 10_000.).round() as i64)
}

fn is_closed(faces: &[Face]) -> bool {
    let mut edges: HashMap<([i64; 3], [i64; 3]), i32> = HashMap::new();
    for f in faces {
        for k in 0..3 {
            let (a, b) = (quantize(f[k]), quantize(f[(k + 1) % 3]));
            let edge = if a < b { (a, b) } else { (b, a) };
            *edges.entry(edge).or_default() += 1;
        }
    }
    !edges.is_empty() && edges.values().all(|&count| count == 2)
}

fn sub(a: Point, b: Point) -> Point {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn dot(a: Point, b: Point) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn cross(a: Point, b: Point) -> Point {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

pub(super) fn point_triangle_distance2(p: Point, [a, b, c]: Face) -> f64 {
    let ab = sub(b, a);
    let ac = sub(c, a);
    let ap = sub(p, a);
    let d1 = dot(ab, ap);
    let d2 = dot(ac, ap);
    if d1 <= 0. && d2 <= 0. {
        return dot(ap, ap);
    }
    let bp = sub(p, b);
    let d3 = dot(ab, bp);
    let d4 = dot(ac, bp);
    if d3 >= 0. && d4 <= d3 {
        return dot(bp, bp);
    }
    let vc = d1 * d4 - d3 * d2;
    if vc <= 0. && d1 >= 0. && d3 <= 0. {
        let v = d1 / (d1 - d3);
        let q = [a[0] + ab[0] * v, a[1] + ab[1] * v, a[2] + ab[2] * v];
        return dot(sub(p, q), sub(p, q));
    }
    let cp = sub(p, c);
    let d5 = dot(ab, cp);
    let d6 = dot(ac, cp);
    if d6 >= 0. && d5 <= d6 {
        return dot(cp, cp);
    }
    let vb = d5 * d2 - d1 * d6;
    if vb <= 0. && d2 >= 0. && d6 <= 0. {
        let w = d2 / (d2 - d6);
        let q = [a[0] + ac[0] * w, a[1] + ac[1] * w, a[2] + ac[2] * w];
        return dot(sub(p, q), sub(p, q));
    }
    let va = d3 * d6 - d5 * d4;
    if va <= 0. && d4 - d3 >= 0. && d5 - d6 >= 0. {
        let w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        let q = [
            b[0] + (c[0] - b[0]) * w,
            b[1] + (c[1] - b[1]) * w,
            b[2] + (c[2] - b[2]) * w,
        ];
        return dot(sub(p, q), sub(p, q));
    }
    let denom = 1. / (va + vb + vc);
    let v = vb * denom;
    let w = vc * denom;
    let q = [
        a[0] + ab[0] * v + ac[0] * w,
        a[1] + ab[1] * v + ac[1] * w,
        a[2] + ab[2] * v + ac[2] * w,
    ];
    dot(sub(p, q), sub(p, q))
}

fn interpolate(a: Point, b: Point, va: f64, vb: f64, iso: f64) -> Point {
    let t = (iso - va) / (vb - va);
    [
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    ]
}

#[cfg(test)]
fn signed_volume(faces: &[Face]) -> f64 {
    faces
        .iter()
        .map(|[a, b, c]| {
            a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
        })
        .sum::<f64>()
        / 6.
}

#[derive(Deserialize)]
struct RawDrain {
    part: Option<usize>,
    point: Point,
    normal: Point,
    #[serde(default)]
    slope: f64,
    #[serde(flatten)]
    shape: DrainShape,
}

#[derive(Deserialize)]
#[serde(default)]
struct DrainShape {
    sides: usize,
    rotation: f64,
    tip_diameter: Option<f64>,
    through: bool,
    limit_depth: bool,
}

impl Default for DrainShape {
    fn default() -> Self {
        Self {
            sides: 20,
            rotation: 0.,
            tip_diameter: None,
            through: false,
            limit_depth: false,
        }
    }
}

pub struct Drain {
    pub part: Option<usize>,
    point: Point,
    normal: Point,
    radius: f64,
    pub(super) depth: f64,
    slope: f64,
    shape: DrainShape,
}

impl Drain {
    fn tip_radius(&self) -> f64 {
        self.shape
            .tip_diameter
            .map_or(self.radius, |diameter| diameter / 2.)
    }

    pub(super) fn extend_through(&mut self, faces: &[Face]) {
        if self.shape.through {
            let end = faces
                .iter()
                .flatten()
                .map(|p| dot(sub(*p, self.point), self.normal))
                .fold(0., f64::max);
            let through_depth = end + 0.1;
            self.depth = if self.shape.limit_depth {
                self.depth.min(through_depth)
            } else {
                through_depth
            };
        }
    }

    pub(super) fn intersects_post(&self, bottom: Point, top: Point, radius: f64) -> bool {
        use parry3d_f64::{
            na::Isometry3,
            query::{ClosestPoints, details::closest_points_segment_segment},
            shape::Segment,
        };
        let end: Point = std::array::from_fn(|k| self.point[k] + self.normal[k] * self.depth);
        let axis = Segment::new(self.point.into(), end.into());
        let post = Segment::new(bottom.into(), top.into());
        closest_points_segment_segment(
            &Isometry3::identity(),
            &axis,
            &post,
            self.radius.max(self.tip_radius()) + radius,
        ) != ClosestPoints::Disjoint
    }
}

pub fn read_drains(path: &Path, diameter: f64, depth: f64) -> Result<Vec<Drain>> {
    let radius = diameter / 2.;
    ensure!(
        (0.1..=10.).contains(&radius) && (0.1..=50.).contains(&depth),
        "Проверьте диаметр и глубину дренажа"
    );
    let raw: Vec<RawDrain> = serde_json::from_reader(std::fs::File::open(path)?)?;
    let mut drains = Vec::with_capacity(raw.len());
    for item in raw {
        ensure!(
            item.point.iter().chain(&item.normal).all(|v| v.is_finite()),
            "Некорректная точка дренажа"
        );
        let length = dot(item.normal, item.normal).sqrt();
        ensure!(length > 1e-9, "Некорректное направление дренажа");
        ensure!(
            (0. ..=100.).contains(&item.slope),
            "Некорректный наклон дренажа"
        );
        ensure!(
            (3..=64).contains(&item.shape.sides)
                && (-360. ..=360.).contains(&item.shape.rotation)
                && item
                    .shape
                    .tip_diameter
                    .is_none_or(|d| (0.2..=20.).contains(&d)),
            "Проверьте форму дренажного отверстия"
        );
        drains.push(Drain {
            part: item.part,
            point: item.point,
            normal: item.normal.map(|v| v / length),
            radius,
            depth,
            slope: item.slope,
            shape: item.shape,
        });
    }
    Ok(drains)
}

/// Reversed cylinders subtract from the hollow shell under the positive winding rule.
pub fn append_drain(faces: &mut Vec<Face>, drain: &Drain) {
    let end = std::array::from_fn(|k| drain.point[k] + drain.normal[k] * drain.depth);
    let first = faces.len();
    // Extend the cutter past the full slanted mouth, allowing for STL rounding.
    let extension = drain.radius * drain.slope + 0.0001;
    let start = std::array::from_fn(|k| drain.point[k] - drain.normal[k] * extension);
    radial_segment(
        faces,
        (start, drain.radius),
        (end, drain.tip_radius()),
        drain.shape.sides,
        drain.shape.rotation.to_radians(),
    );
    for face in &mut faces[first..] {
        face.swap(1, 2);
    }
}

pub fn prepare_drains(directory: &Path, model: Option<&Path>, resin: &crate::Resin) -> Result<()> {
    let marks = resin
        .drains
        .as_deref()
        .ok_or_else(|| anyhow::anyhow!("Укажите точки дренажа"))?;
    let mut drains = read_drains(marks, resin.drain_diameter, resin.drain_depth)?;
    if let Some(path) = model {
        let (faces, _) = super::mesh::load(path, &[])?;
        for drain in &mut drains {
            drain.extend_through(&faces);
        }
        let shell = if resin.hollow > 0. {
            inner_shell_with_options(
                &faces,
                resin.hollow,
                resin.hollow_quality,
                resin.cavity_close,
                resin.cavity_blocks.as_deref().unwrap_or_default(),
            )?
        } else {
            Vec::new()
        };
        super::mesh::save(&directory.join("shell.stl"), &shell)?;
        if resin.auto_drain && !shell.is_empty() {
            drains.extend(auto_drains(&faces, &shell, resin.drain_diameter)?);
        }
        if resin.cavity_supports {
            ensure!(
                (1.0..=30.).contains(&resin.cavity_spacing),
                "Шаг решётки должен быть от 1 до 30 мм"
            );
            let lattice = if shell.is_empty() {
                Vec::new()
            } else {
                super::mesh::cavity_lattice(
                    &shell,
                    &faces,
                    resin.hollow,
                    resin.cavity_spacing,
                    &drains,
                    0,
                )
            };
            super::mesh::save(&directory.join("lattice.stl"), &lattice)?;
        }
    } else {
        ensure!(
            drains.iter().all(|d| !d.shape.through),
            "Для сквозного дренажа нужна модель"
        );
    }
    let mut cutters = Vec::new();
    let mut counts = Vec::new();
    for drain in &drains {
        let first = cutters.len();
        append_drain(&mut cutters, drain);
        counts.push(cutters.len() - first);
    }
    super::mesh::save(&directory.join("cutters.stl"), &cutters)?;
    println!("{}", serde_json::to_string(&counts)?);
    Ok(())
}

pub(super) struct Cavity {
    points: Vec<Point>,
    faces: Vec<Face>,
}

pub(super) fn cavity_groups(shell: &[Face]) -> Vec<Cavity> {
    let mut ids: HashMap<[i64; 3], usize> = HashMap::new();
    let mut parent: Vec<usize> = Vec::new();
    fn find(parent: &mut [usize], mut id: usize) -> usize {
        while parent[id] != id {
            parent[id] = parent[parent[id]];
            id = parent[id];
        }
        id
    }
    for tri in shell {
        let mut vertices = [0usize; 3];
        for (k, point) in tri.iter().enumerate() {
            vertices[k] = *ids.entry(quantize(*point)).or_insert_with(|| {
                let id = parent.len();
                parent.push(id);
                id
            });
        }
        let root = find(&mut parent, vertices[0]);
        for vertex in &vertices[1..] {
            let other = find(&mut parent, *vertex);
            if other != root {
                parent[other] = root;
            }
        }
    }
    let mut groups = std::collections::BTreeMap::<usize, Cavity>::new();
    for tri in shell {
        let root = find(&mut parent, ids[&quantize(tri[0])]);
        let cavity = groups.entry(root).or_insert_with(|| Cavity {
            points: Vec::new(),
            faces: Vec::new(),
        });
        cavity.faces.push(*tri);
        cavity.points.extend(*tri);
    }
    for cavity in groups.values_mut() {
        cavity.points.sort_by_key(|point| quantize(*point));
        cavity.points.dedup_by_key(|point| quantize(*point));
    }
    groups.into_values().collect()
}

fn mesh_volume(faces: &[Face]) -> f64 {
    faces
        .iter()
        .map(|[a, b, c]| {
            a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
        })
        .sum::<f64>()
        / 6.
}

fn ray_triangle(origin: Point, direction: Point, [a, b, c]: Face) -> Option<f64> {
    let edge1 = sub(b, a);
    let edge2 = sub(c, a);
    let pvec = cross(direction, edge2);
    let det = dot(edge1, pvec);
    if det.abs() < 1e-12 {
        return None;
    }
    let inv = 1. / det;
    let tvec = sub(origin, a);
    let u = dot(tvec, pvec) * inv;
    if !(0. ..=1.).contains(&u) {
        return None;
    }
    let qvec = cross(tvec, edge1);
    let v = dot(direction, qvec) * inv;
    if v < 0. || u + v > 1. {
        return None;
    }
    let t = dot(edge2, qvec) * inv;
    (t > 0.01).then_some(t)
}

/// Count cavities reached by manual or automatic drains. Returns (cavities, drained).
pub(super) fn drainage(cavities: &[Cavity], drains: &[Drain], owner: usize) -> (usize, usize) {
    let drained = cavities
        .iter()
        .filter(|cavity| {
            drains
                .iter()
                .filter(|drain| drain.part.is_none_or(|part| part == owner))
                .any(|drain| {
                    cavity.faces.iter().any(|face| {
                        point_triangle_distance2(drain.point, *face) <= 1e-12
                            || ray_triangle(drain.point, drain.normal, *face)
                                .is_some_and(|t| t <= drain.depth)
                    })
                })
        })
        .count();
    (cavities.len(), drained)
}

/// Pick the lowest point of every sufficiently large cavity and drill straight down.
pub fn auto_drains(model: &[Face], shell: &[Face], diameter: f64) -> Result<Vec<Drain>> {
    let radius = diameter / 2.;
    ensure!((0.1..=10.).contains(&radius), "Проверьте диаметр дренажа");
    let surface = Surface::new(model);
    let mut drains = Vec::new();
    for cavity in cavity_groups(shell) {
        if mesh_volume(&cavity.faces).abs() < 1. {
            continue;
        }
        let min_z = cavity
            .points
            .iter()
            .map(|p| p[2])
            .fold(f64::INFINITY, f64::min);
        let count = cavity.points.len() as f64;
        let cx = cavity.points.iter().map(|p| p[0]).sum::<f64>() / count;
        let cy = cavity.points.iter().map(|p| p[1]).sum::<f64>() / count;
        let point = cavity
            .points
            .iter()
            .filter(|p| p[2] < min_z + 0.05)
            .min_by(|a, b| {
                (a[0] - cx)
                    .hypot(a[1] - cy)
                    .total_cmp(&(b[0] - cx).hypot(b[1] - cy))
            })
            .copied();
        let Some(point) = point else {
            continue;
        };
        let base = surface
            .heights(point[0], point[1])
            .into_iter()
            .filter(|h| *h < point[2] - 0.001)
            .fold(f64::NEG_INFINITY, f64::max);
        let depth = if base.is_finite() {
            point[2] - base + 1.
        } else {
            3.
        };
        if depth <= 0.2 {
            continue;
        }
        drains.push(Drain {
            part: None,
            point,
            normal: [0., 0., -1.],
            radius,
            depth,
            slope: 0.,
            shape: DrainShape::default(),
        });
    }
    Ok(drains)
}

/// Generate the inward-wound cavity surface. A part too thin to contain a
/// cavity stays solid when another part on the plate can be hollowed.
pub type CavityBlock = [Point; 4];
pub type CavityBlocks = Vec<CavityBlock>;

fn block_planes([_, a, b, c]: CavityBlock) -> [Point; 3] {
    [cross(b, c), cross(c, a), cross(a, b)]
}

pub fn valid_cavity_blocks(blocks: &[CavityBlock]) -> bool {
    blocks.len() <= 32
        && blocks.iter().all(|block| {
            block
                .iter()
                .flatten()
                .all(|v| v.is_finite() && v.abs() <= 1e6)
                && dot(block[1], block_planes(*block)[0]).abs() > 1e-18
        })
}

pub fn parse_cavity_blocks(value: &str) -> Result<CavityBlocks> {
    let blocks: CavityBlocks = serde_json::from_str(value)?;
    ensure!(
        valid_cavity_blocks(&blocks),
        "Проверьте координаты и размеры сплошных блоков"
    );
    Ok(blocks)
}

// Approximate opening of the void by eroding it by radius, then restoring
// wide regions with a 26-neighbour chamfer distance from the eroded void.
fn restore_cavity(field: &mut [f32], dim: [usize; 3], iso: f32, radius: f32, voxel: f32) {
    let [nx, ny, nz] = dim;
    let mut distances: Vec<f32> = field
        .iter()
        .map(|&v| if v < iso - radius { 0. } else { f32::INFINITY })
        .collect();
    let mut neighbours = Vec::with_capacity(13);
    for dz in -1i32..=0 {
        for dy in -1i32..=1 {
            for dx in -1i32..=1 {
                if (dz, dy, dx) < (0, 0, 0) {
                    neighbours.push(([dx, dy, dz], ((dx * dx + dy * dy + dz * dz) as f32).sqrt()));
                }
            }
        }
    }
    let limit = radius / voxel + 0.5;
    for sign in [1, -1] {
        for count in 0..distances.len() {
            let i = if sign == 1 {
                count
            } else {
                distances.len() - count - 1
            };
            if !field[i].is_finite() || field[i] >= iso + voxel || distances[i] == 0. {
                continue;
            }
            let [x, y, z] = [i % nx, i / nx % ny, i / (nx * ny)].map(|n| n as i32);
            for &([dx, dy, dz], distance) in &neighbours {
                let (xx, yy, zz) = (x + sign * dx, y + sign * dy, z + sign * dz);
                if xx >= 0
                    && xx < nx as i32
                    && yy >= 0
                    && yy < ny as i32
                    && zz >= 0
                    && zz < nz as i32
                {
                    let j = (zz as usize * ny + yy as usize) * nx + xx as usize;
                    distances[i] = distances[i].min(distances[j] + distance);
                }
            }
        }
    }
    for (value, distance) in field.iter_mut().zip(distances) {
        if value.is_finite() {
            *value = value.max(iso + ((distance - limit) * voxel).clamp(-2. * voxel, 2. * voxel));
        }
    }
}

#[cfg(test)]
fn inner_shell(faces: &[Face], thickness: f64, quality: f64) -> Result<Vec<Face>> {
    inner_shell_with_options(faces, thickness, quality, 0., &[])
}

pub fn inner_shell_with_options(
    faces: &[Face],
    thickness: f64,
    quality: f64,
    close: f64,
    blocks: &[CavityBlock],
) -> Result<Vec<Face>> {
    ensure!(
        thickness >= 0.1
            && quality.is_finite()
            && (0. ..=20.).contains(&close)
            && valid_cavity_blocks(blocks),
        "Проверьте толщину и качество полости"
    );
    ensure!(
        is_closed(faces),
        "Для полости нужна замкнутая модель без открытых краёв"
    );
    let [lo, hi] = bounds(faces);
    let max_dim = (0..3).map(|k| hi[k] - lo[k]).fold(0., f64::max);
    ensure!(max_dim > 0., "Пустая модель");
    let quality = quality.clamp(0., 1.);
    let mut voxel = ((max_dim / 240.) * (1.4 - 0.8 * quality)).clamp(0.25, 5.);
    voxel = voxel.min((thickness / 2.5).max(0.08));
    const BUDGET: usize = 20_000_000;
    let (nx, ny, nz, origin, band) = loop {
        let band = thickness + close / 2. + 2. * voxel;
        let origin = [
            lo[0] - band + 0.314 * voxel,
            lo[1] - band + 0.314 * voxel,
            lo[2] - band + 0.314 * voxel,
        ];
        let dim = |high: f64, offset: f64| (((high + band - offset) / voxel).ceil() as usize) + 1;
        let nx = dim(hi[0], origin[0]);
        let ny = dim(hi[1], origin[1]);
        let nz = dim(hi[2], origin[2]);
        let count = nx.saturating_mul(ny).saturating_mul(nz);
        if count <= BUDGET || voxel >= 5. {
            ensure!(
                count <= BUDGET,
                "Модель слишком велика для полости при выбранном качестве"
            );
            break (nx, ny, nz, origin, band);
        }
        voxel = (voxel * ((count as f64 / BUDGET as f64).cbrt().max(1.05))).min(5.);
    };
    let band2 = band * band;
    let mut field = vec![f32::NAN; nx * ny * nz];
    for face in faces {
        let [flo, fhi] = bounds(std::slice::from_ref(face));
        let i0 = (((flo[0] - band - origin[0]) / voxel).floor() as i64).max(0) as usize;
        let i1 =
            (((fhi[0] + band - origin[0]) / voxel).ceil() as i64).clamp(0, nx as i64 - 1) as usize;
        let j0 = (((flo[1] - band - origin[1]) / voxel).floor() as i64).max(0) as usize;
        let j1 =
            (((fhi[1] + band - origin[1]) / voxel).ceil() as i64).clamp(0, ny as i64 - 1) as usize;
        let k0 = (((flo[2] - band - origin[2]) / voxel).floor() as i64).max(0) as usize;
        let k1 =
            (((fhi[2] + band - origin[2]) / voxel).ceil() as i64).clamp(0, nz as i64 - 1) as usize;
        for k in k0..=k1 {
            for j in j0..=j1 {
                for (index, i) in ((k * ny + j) * nx + i0..).zip(i0..=i1) {
                    let p = [
                        origin[0] + i as f64 * voxel,
                        origin[1] + j as f64 * voxel,
                        origin[2] + k as f64 * voxel,
                    ];
                    let d2 = point_triangle_distance2(p, *face);
                    if d2 <= band2 {
                        let slot = &mut field[index];
                        if slot.is_nan() || d2 < f64::from(*slot) {
                            *slot = d2 as f32;
                        }
                    }
                }
            }
        }
    }
    ensure!(
        field.iter().any(|value| value.is_finite()),
        "Не удалось построить поле полости"
    );

    let surface = Surface::new(faces);
    let modified = close > 0. || !blocks.is_empty();
    for j in 0..ny {
        let y = origin[1] + j as f64 * voxel;
        for i in 0..nx {
            let x = origin[0] + i as f64 * voxel;
            let mut heights = surface.heights(x, y);
            if heights.is_empty() {
                continue;
            }
            heights.sort_by(f64::total_cmp);
            heights.dedup_by(|a, b| (*a - *b).abs() < 1e-6);
            for k in 0..nz {
                let index = (k * ny + j) * nx + i;
                let distance = field[index];
                if !modified && !distance.is_finite() {
                    continue;
                }
                let z = origin[2] + k as f64 * voxel;
                let above = heights.partition_point(|&h| h <= z + 1e-6);
                let inside = (heights.len() - above) % 2 == 1;
                let distance = if distance.is_finite() {
                    f64::from(distance).sqrt()
                } else {
                    band
                };
                field[index] = if inside { -distance } else { distance } as f32;
            }
        }
    }

    let iso = f64::from(-thickness as f32);
    if close > 0. {
        restore_cavity(
            &mut field,
            [nx, ny, nz],
            iso as f32,
            close as f32 / 2.,
            voxel as f32,
        );
    }
    for &block in blocks {
        let [offset, a, b, c] = block;
        let edges = [a, b, c];
        let base: Point = std::array::from_fn(|axis| lo[axis] + offset[axis]);
        let planes = block_planes(block).map(|n| {
            let length = dot(n, n).sqrt();
            n.map(|v| v / length)
        });
        let widths: Point = std::array::from_fn(|axis| dot(edges[axis], planes[axis]));
        let low: Point = std::array::from_fn(|axis| {
            base[axis] + edges.iter().map(|v| v[axis].min(0.)).sum::<f64>()
        });
        let high: Point = std::array::from_fn(|axis| {
            base[axis] + edges.iter().map(|v| v[axis].max(0.)).sum::<f64>()
        });
        let dims = [nx, ny, nz];
        let first: [usize; 3] = std::array::from_fn(|axis| {
            (((low[axis] - voxel - origin[axis]) / voxel).floor() as usize).min(dims[axis])
        });
        let end: [usize; 3] = std::array::from_fn(|axis| {
            (((high[axis] + voxel - origin[axis]) / voxel).ceil() as usize + 1).min(dims[axis])
        });
        for k in first[2]..end[2] {
            for j in first[1]..end[1] {
                for i in first[0]..end[0] {
                    let ijk = [i, j, k];
                    let p: Point = std::array::from_fn(|axis| {
                        origin[axis] + ijk[axis] as f64 * voxel - base[axis]
                    });
                    let inside = (0..3)
                        .map(|axis| {
                            let distance = dot(planes[axis], p) * widths[axis].signum();
                            distance.min(widths[axis].abs() - distance)
                        })
                        .fold(f64::INFINITY, f64::min);
                    let value = &mut field[(k * ny + j) * nx + i];
                    if value.is_finite() {
                        *value = value.max((iso + inside) as f32);
                    }
                }
            }
        }
    }
    let (cx, cy, cz) = (nx - 1, ny - 1, nz - 1);
    let mut cell_vertex = vec![u32::MAX; cx * cy * cz];
    let mut vertices: Vec<Point> = Vec::new();
    let point = |i: usize, j: usize, k: usize| {
        [
            origin[0] + i as f64 * voxel,
            origin[1] + j as f64 * voxel,
            origin[2] + k as f64 * voxel,
        ]
    };
    for k in 0..cz {
        for j in 0..cy {
            for i in 0..cx {
                let mut corners = [[0.; 3]; 8];
                let mut values = [0.; 8];
                let mut min = f64::INFINITY;
                let mut max = f64::NEG_INFINITY;
                let mut ok = true;
                for n in 0..8 {
                    let ii = i + (n & 1);
                    let jj = j + ((n >> 1) & 1);
                    let kk = k + ((n >> 2) & 1);
                    let value = field[(kk * ny + jj) * nx + ii];
                    if !value.is_finite() {
                        ok = false;
                        break;
                    }
                    corners[n] = point(ii, jj, kk);
                    values[n] = f64::from(value);
                    min = min.min(values[n]);
                    max = max.max(values[n]);
                }
                if !ok || !(min < iso && max >= iso) {
                    continue;
                }
                let mut sum = [0.; 3];
                let mut count = 0;
                for [a, b] in CUBE_EDGES {
                    if (values[a] < iso) == (values[b] < iso) {
                        continue;
                    }
                    let q = interpolate(corners[a], corners[b], values[a], values[b], iso);
                    sum = [sum[0] + q[0], sum[1] + q[1], sum[2] + q[2]];
                    count += 1;
                }
                if count == 0 {
                    continue;
                }
                let id = vertices.len();
                ensure!(id < u32::MAX as usize, "Слишком подробная полость");
                vertices.push([
                    sum[0] / count as f64,
                    sum[1] / count as f64,
                    sum[2] / count as f64,
                ]);
                cell_vertex[(k * cy + j) * cx + i] = id as u32;
            }
        }
    }

    let mut inner = Vec::new();
    let mut quad = |cells: [[usize; 3]; 4], reverse: bool| {
        let mut ids = [0u32; 4];
        for (n, [i, j, k]) in cells.into_iter().enumerate() {
            let id = cell_vertex[(k * cy + j) * cx + i];
            if id == u32::MAX {
                return;
            }
            ids[n] = id;
        }
        let mut q = [
            vertices[ids[0] as usize],
            vertices[ids[1] as usize],
            vertices[ids[2] as usize],
            vertices[ids[3] as usize],
        ];
        // Winding follows the crossed grid edge, including skewed or degenerate quads.
        if reverse {
            q.swap(1, 3);
        }
        inner.extend([[q[0], q[1], q[2]], [q[0], q[2], q[3]]]);
    };
    for k in 0..cz {
        for j in 0..cy {
            for i in 0..cx {
                let index = (k * ny + j) * nx + i;
                if j > 0 && k > 0 {
                    let a = field[index];
                    let b = field[index + 1];
                    if a.is_finite() && b.is_finite() && ((a < iso as f32) != (b < iso as f32)) {
                        quad(
                            [[i, j, k], [i, j - 1, k], [i, j - 1, k - 1], [i, j, k - 1]],
                            b > a,
                        );
                    }
                }
                if i > 0 && k > 0 {
                    let a = field[index];
                    let b = field[index + nx];
                    if a.is_finite() && b.is_finite() && ((a < iso as f32) != (b < iso as f32)) {
                        quad(
                            [[i, j, k], [i - 1, j, k], [i - 1, j, k - 1], [i, j, k - 1]],
                            b < a,
                        );
                    }
                }
                if i > 0 && j > 0 {
                    let a = field[index];
                    let b = field[index + nx * ny];
                    if a.is_finite() && b.is_finite() && ((a < iso as f32) != (b < iso as f32)) {
                        quad(
                            [[i, j, k], [i - 1, j, k], [i - 1, j - 1, k], [i, j - 1, k]],
                            b > a,
                        );
                    }
                }
            }
        }
    }
    Ok(inner)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn closes_narrow_voids_and_keeps_wide_chambers() {
        let narrow = cube(6.);
        assert!(!inner_shell(&narrow, 1., 0.5).unwrap().is_empty());
        assert!(
            inner_shell_with_options(&narrow, 1., 0.5, 5., &[])
                .unwrap()
                .is_empty()
        );
        let wide = inner_shell_with_options(&cube(14.), 1., 0.5, 5., &[]).unwrap();
        assert!(!wide.is_empty() && is_closed(&wide));
        assert_eq!(Surface::new(&wide).heights(7.07, 7.17).len(), 2);
    }

    #[test]
    fn solid_block_fills_only_its_local_region() {
        let shell = inner_shell_with_options(
            &cube(14.),
            1.,
            0.5,
            0.,
            &[[[3., 4., 0.], [4., 0., 0.], [0., 4., 0.], [0., 0., 7.]]],
        )
        .unwrap();
        assert!(!shell.is_empty() && is_closed(&shell));
        let surface = Surface::new(&shell);
        let bottom = |x, y| surface.heights(x, y).into_iter().reduce(f64::min).unwrap();
        assert!((bottom(5.18, 5.72) - 7.).abs() < 0.3);
        assert!((bottom(8.18, 5.72) - 1.).abs() < 0.3);
    }

    fn cube(size: f64) -> Vec<Face> {
        let v = [
            [0., 0., 0.],
            [size, 0., 0.],
            [size, size, 0.],
            [0., size, 0.],
            [0., 0., size],
            [size, 0., size],
            [size, size, size],
            [0., size, size],
        ];
        [
            [0, 2, 1],
            [0, 3, 2],
            [4, 5, 6],
            [4, 6, 7],
            [0, 1, 5],
            [0, 5, 4],
            [1, 2, 6],
            [1, 6, 5],
            [2, 3, 7],
            [2, 7, 6],
            [3, 0, 4],
            [3, 4, 7],
        ]
        .map(|t| t.map(|i| v[i]))
        .to_vec()
    }

    #[test]
    fn hollow_cube_removes_its_inner_volume() {
        let outer = cube(12.);
        let mut result = outer.clone();
        result.extend(inner_shell(&outer, 1.5, 0.5).unwrap());
        assert!(result.len() > outer.len());
        let volume = signed_volume(&result);
        // 12^3 minus the roughly 9^3 cavity.
        assert!((600. ..1_400.).contains(&volume), "{volume}");
        assert!(
            result
                .iter()
                .flatten()
                .all(|p| (-0.001..=12.001).contains(&p[0]))
        );
    }

    #[test]
    fn rotated_cube_has_consistently_wound_inner_faces() {
        let mut outer = cube(10.);
        let axis = [1., 2., 3.].map(|x| x / 14_f64.sqrt());
        let (sin, cos) = 0.614_f64.sin_cos();
        for p in outer.iter_mut().flatten() {
            let v = p.map(|x| x - 5.);
            let perpendicular = cross(axis, v);
            *p = std::array::from_fn(|k| {
                v[k] * cos + perpendicular[k] * sin + axis[k] * dot(axis, v) * (1. - cos)
            });
        }
        let shell = inner_shell(&outer, 1., 0.5).unwrap();
        let mut edges = HashMap::<_, i32>::new();
        for tri in shell {
            for k in 0..3 {
                let a = quantize(tri[k]);
                let b = quantize(tri[(k + 1) % 3]);
                if a != b {
                    *edges.entry((a.min(b), a.max(b))).or_default() += if a < b { 1 } else { -1 };
                }
            }
        }
        assert!(edges.values().all(|&balance| balance == 0));
    }

    #[test]
    fn hollow_rejects_open_meshes() {
        let mut open = cube(12.);
        open.pop();
        assert!(inner_shell(&open, 1.5, 0.5).is_err());
    }

    #[test]
    fn drain_json_accepts_legacy_and_scoped_owners() {
        let drains: Vec<RawDrain> = serde_json::from_str(
            r#"[{"point":[0,0,0],"normal":[0,0,1]},
                {"point":[0,0,0],"normal":[0,0,1],"part":0},
                {"point":[0,0,0],"normal":[0,0,1],"part":2}]"#,
        )
        .unwrap();
        assert_eq!(
            drains.iter().map(|drain| drain.part).collect::<Vec<_>>(),
            vec![None, Some(0), Some(2)]
        );
    }

    #[test]
    fn auto_drain_uses_the_lowest_cavity_point() {
        let outer = cube(12.);
        let shell = inner_shell(&outer, 1.5, 0.5).unwrap();
        let drains = auto_drains(&outer, &shell, 2.).unwrap();
        assert_eq!(drains.len(), 1);
        assert_eq!(drains[0].part, None);
        assert_eq!(drainage(&cavity_groups(&shell), &drains, 0), (1, 1));
        assert!(drains[0].point[2] < 2.);
        assert!(drains[0].depth > 1.5);
    }

    #[test]
    fn drainage_reports_whether_a_hole_reaches_the_cavity() {
        let outer = cube(12.);
        let shell = inner_shell(&outer, 1.5, 0.5).unwrap();
        assert_eq!(drainage(&cavity_groups(&shell), &[], 0), (1, 0));
        let mut drain = Drain {
            part: None,
            point: [6., 6., 12.],
            normal: [0., 0., -1.],
            radius: 1.,
            depth: 2.,
            slope: 0.,
            shape: DrainShape::default(),
        };
        assert_eq!(
            drainage(&cavity_groups(&shell), std::slice::from_ref(&drain), 0),
            (1, 1)
        );
        drain.part = Some(1);
        assert_eq!(
            drainage(&cavity_groups(&shell), std::slice::from_ref(&drain), 0),
            (1, 0)
        );
        assert_eq!(drainage(&cavity_groups(&shell), &[drain], 1), (1, 1));
    }
}
