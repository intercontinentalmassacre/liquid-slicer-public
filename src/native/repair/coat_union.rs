// SPDX-License-Identifier: AGPL-3.0-only
use super::{Face, Point, REMOVED, Shell, clashes, face_bounds, key};
use anyhow::{Context, Result, ensure};
use boolmesh::prelude::Manifold;
use parry3d_f64::{
    bounding_volume::{Aabb, BoundingVolume},
    na::Point3,
    partitioning::Qbvh,
};
use std::{collections::HashMap, f64::consts::TAU};

struct Relations {
    contained: Vec<bool>,
    contact: Vec<Vec<usize>>,
}

fn bounds_index(bounds: impl ExactSizeIterator<Item = (u32, Aabb)>) -> Qbvh<u32> {
    let mut tree = Qbvh::new();
    tree.clear_and_rebuild(bounds, 0.);
    tree
}

// The caller has established that the queried shell's surface misses this
// connected closed surface, so one sample classifies the entire queried shell.
fn contains_point(
    point: Point,
    volume: f64,
    vertices: &[Point],
    faces: &[Face],
    shell: &[usize],
) -> Result<bool> {
    let mut angle = 0.;
    for &i in shell {
        let [a, b, c] = faces[i].map(|v| vertices[v as usize] - point);
        let unit = |v: Point| v.try_normalize(f64::MIN_POSITIVE);
        let (Some(a), Some(b), Some(c)) = (unit(a), unit(b), unit(c)) else {
            anyhow::bail!("Не удалось отличить вложенную оболочку от соприкосновения поверхностей");
        };
        let numerator = a.dot(&b.cross(&c));
        let denominator = 1. + a.dot(&b) + b.dot(&c) + c.dot(&a);
        angle += 2. * numerator.atan2(denominator);
    }
    let winding = angle / (2. * TAU);
    const EPS: f64 = 1e-5;
    if winding.abs() < EPS {
        return Ok(false);
    }
    ensure!(
        (winding - volume.signum()).abs() < EPS,
        "Не удалось определить, находится ли одна оболочка внутри другой"
    );
    Ok(true)
}

fn relations(
    vertices: &[Point],
    faces: &[Face],
    by_shell: &[Vec<usize>],
    shells: &[Shell],
) -> Result<Relations> {
    let mut contained = vec![false; shells.len()];
    let mut contact = vec![Vec::new(); shells.len()];
    let tree = bounds_index(shells.iter().enumerate().map(|(i, s)| (i as u32, s.bounds)));
    let mut face_trees: Vec<Option<Qbvh<u32>>> = (0..shells.len()).map(|_| None).collect();
    let mut candidates = Vec::new();
    let mut nearby = Vec::new();
    for (i, shell) in shells.iter().enumerate() {
        if contained[i] {
            continue;
        }
        candidates.clear();
        tree.intersect_aabb(&shell.bounds, &mut candidates);
        candidates.sort_unstable();
        for j in candidates.iter().map(|&j| j as usize).filter(|&j| j > i) {
            // Containment by a removed shell also implies containment by its
            // outer boundary. Only retain relations among possible exteriors.
            if contained[j] {
                continue;
            }
            let (small, big) = if by_shell[i].len() <= by_shell[j].len() {
                (i, j)
            } else {
                (j, i)
            };
            let face_tree = face_trees[big].get_or_insert_with(|| {
                bounds_index(
                    by_shell[big]
                        .iter()
                        .enumerate()
                        .map(|(i, &f)| (i as u32, face_bounds(faces[f], vertices))),
                )
            });
            let touches = by_shell[small].iter().any(|&f| {
                nearby.clear();
                face_tree.intersect_aabb(&face_bounds(faces[f], vertices), &mut nearby);
                nearby.iter().any(|&g| {
                    let a = faces[f];
                    let b = faces[by_shell[big][g as usize]];
                    a.iter().any(|v| b.contains(v)) || clashes(a, b, vertices)
                })
            });
            if touches {
                contact[i].push(j);
                contact[j].push(i);
                continue;
            }
            for (inner, outer) in [(i, j), (j, i)] {
                if !contained[inner]
                    && shells[outer].bounds.contains(&shells[inner].bounds)
                    && contains_point(
                        shells[inner].origin,
                        shells[outer].volume,
                        vertices,
                        faces,
                        &by_shell[outer],
                    )?
                {
                    ensure!(
                        shells[inner].volume.abs() < shells[outer].volume.abs(),
                        "Не удалось надёжно определить вложенность оболочек"
                    );
                    contained[inner] = true;
                }
            }
            if contained[i] {
                break;
            }
        }
    }
    Ok(Relations { contained, contact })
}

fn shell_mesh(vertices: &[Point], faces: &[Face], shell: &[usize]) -> (Vec<[f64; 3]>, Vec<Face>) {
    let mut positions = Vec::new();
    let mut local = HashMap::new();
    let triangles = shell
        .iter()
        .map(|&f| {
            faces[f].map(|i| {
                *local.entry(i).or_insert_with(|| {
                    let index = positions.len() as u32;
                    positions.push(vertices[i as usize].into());
                    index
                })
            })
        })
        .collect();
    (positions, triangles)
}

fn point_key(point: Point) -> [u64; 3] {
    <[f64; 3]>::from(point).map(|v| if v == 0. { 0 } else { v.to_bits() })
}

fn append_union(
    solid: Manifold,
    vertices: &mut Vec<Point>,
    indices: &mut HashMap<[u64; 3], u32>,
    faces: &mut Vec<Face>,
    by_shell: &mut Vec<Vec<usize>>,
    shells: &mut Vec<Shell>,
) -> Result<()> {
    let mut global = Vec::with_capacity(solid.ps.len());
    for p in &solid.ps {
        let point = Point::from(p.to_array());
        ensure!(
            p.is_finite(),
            "В наружной оболочке получена недопустимая вершина"
        );
        let index = u32::try_from(vertices.len())?;
        global.push(*indices.entry(point_key(point)).or_insert_with(|| {
            vertices.push(point);
            index
        }));
    }

    let mut visited = vec![false; solid.nf];
    for start in 0..solid.nf {
        if visited[start] {
            continue;
        }
        let origin = vertices[global[solid.hs[3 * start].tail] as usize];
        let mut shell = Shell {
            origin,
            bounds: Aabb::from_points(&[Point3::from(origin)]),
            open_or_ambiguous: false,
            volume: 0.,
        };
        let first = faces.len();
        let mut pending = vec![start];
        visited[start] = true;
        while let Some(i) = pending.pop() {
            let half = &solid.hs[3 * i..3 * i + 3];
            let face = [0, 1, 2].map(|j| global[half[j].tail]);
            faces.push(face);
            let [a, b, c] = face.map(|v| vertices[v as usize]);
            for point in [a, b, c] {
                shell.bounds.take_point(Point3::from(point));
            }
            shell.volume += (a - origin).dot(&(b - origin).cross(&(c - origin)));
            for edge in half {
                let other = edge
                    .pair()
                    .context("После объединения поверхность осталась открытой")?
                    / 3;
                if !visited[other] {
                    visited[other] = true;
                    pending.push(other);
                }
            }
        }
        ensure!(
            shell.volume.is_finite() && shell.volume != 0.,
            "После объединения получена оболочка с недопустимым объёмом"
        );
        by_shell.push((first..faces.len()).collect());
        shells.push(shell);
    }
    Ok(())
}

pub(super) fn exterior(
    vertices: &[Point],
    faces: &[Face],
    face_shells: &[u32],
    shells: &[Shell],
) -> Result<(Vec<Point>, Vec<Face>, Vec<u32>, usize, usize)> {
    if shells.len() <= 1 {
        return Ok((
            vertices.to_vec(),
            faces.to_vec(),
            (0..faces.len() as u32).collect(),
            0,
            0,
        ));
    }
    let mut by_shell = vec![Vec::new(); shells.len()];
    for (i, &id) in face_shells.iter().enumerate() {
        by_shell[id as usize].push(i);
    }
    let Relations { contained, contact } = relations(vertices, faces, &by_shell, shells)?;
    let mut groups = Vec::new();
    let mut replaced = vec![false; shells.len()];
    for i in 0..shells.len() {
        if contained[i] || replaced[i] || contact[i].iter().all(|&j| contained[j]) {
            continue;
        }
        let mut group = vec![i];
        let mut cursor = 0;
        replaced[i] = true;
        while cursor < group.len() {
            for &j in &contact[group[cursor]] {
                if !contained[j] && !replaced[j] {
                    replaced[j] = true;
                    group.push(j);
                }
            }
            cursor += 1;
        }
        groups.push(group);
    }

    let mut removed_shells = 0;
    let mut removed_faces = 0;
    for (shell, &drop) in by_shell.iter().zip(&contained) {
        if drop {
            removed_shells += 1;
            removed_faces += shell.len();
        }
    }
    if groups.is_empty() {
        let mut surface = Vec::with_capacity(faces.len() - removed_faces);
        let remap = faces
            .iter()
            .zip(face_shells)
            .map(|(&face, &id)| {
                if contained[id as usize] {
                    REMOVED
                } else {
                    let dest = surface.len() as u32;
                    surface.push(face);
                    dest
                }
            })
            .collect();
        return Ok((
            vertices.to_vec(),
            surface,
            remap,
            removed_shells,
            removed_faces,
        ));
    }

    let mut positions = vertices.to_vec();
    let mut surface = Vec::with_capacity(faces.len());
    let mut ids = Vec::with_capacity(faces.len());
    let mut output_shells = Vec::new();
    let mut by_output = Vec::new();
    for (i, shell) in shells.iter().enumerate() {
        if contained[i] || replaced[i] {
            ids.push(None);
        } else {
            ids.push(Some(by_output.len()));
            by_output.push(Vec::with_capacity(by_shell[i].len()));
            output_shells.push(Shell { ..*shell });
        }
    }
    for (&face, &id) in faces.iter().zip(face_shells) {
        if let Some(output) = ids[id as usize] {
            by_output[output].push(surface.len());
            surface.push(face);
        }
    }
    let mut indices = vertices
        .iter()
        .enumerate()
        .map(|(i, &point)| (point_key(point), i as u32))
        .collect();
    for group in groups {
        let result = crate::solid_boolean::union_shells(
            group
                .iter()
                .map(|&i| shell_mesh(vertices, faces, &by_shell[i])),
        )
        .context(
            "Не удалось построить наружную оболочку на пересечениях или касаниях поверхностей",
        )?;
        append_union(
            result,
            &mut positions,
            &mut indices,
            &mut surface,
            &mut by_output,
            &mut output_shells,
        )?;
    }
    // Joining exterior parts can seal a void and any other parts in it.
    let final_relations = relations(&positions, &surface, &by_output, &output_shells)?;
    ensure!(
        final_relations
            .contact
            .iter()
            .enumerate()
            .all(|(i, nearby)| {
                final_relations.contained[i] || nearby.iter().all(|&j| final_relations.contained[j])
            }),
        "После объединения оболочки пересекаются или соприкасаются"
    );
    for (shell, drop) in output_shells.iter().zip(&final_relations.contained) {
        ensure!(
            *drop || shell.volume > 0.,
            "После объединения получена вывернутая наружная оболочка"
        );
    }
    if final_relations.contained.contains(&true) {
        let mut hidden = vec![false; surface.len()];
        for (shell, drop) in by_output.iter().zip(final_relations.contained) {
            if drop {
                removed_shells += 1;
                removed_faces += shell.len();
                for &f in shell {
                    hidden[f] = true;
                }
            }
        }
        let mut flags = hidden.into_iter();
        surface.retain(|_| !flags.next().unwrap());
    }
    ensure!(
        !surface.is_empty(),
        "После объединения не осталось наружной поверхности"
    );

    let destinations: HashMap<_, _> = surface
        .iter()
        .enumerate()
        .map(|(i, &f)| (key(f), i as u32))
        .collect();
    let remap = faces
        .iter()
        .map(|&f| destinations.get(&key(f)).copied().unwrap_or(REMOVED))
        .collect();
    Ok((positions, surface, remap, removed_shells, removed_faces))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::native::repair::measure_shells;

    #[derive(Default)]
    struct Scene {
        vertices: Vec<Point>,
        faces: Vec<Face>,
        labels: Vec<u32>,
        shells: Vec<Shell>,
    }

    impl Scene {
        fn add(&mut self, vertices: Vec<Point>, faces: Vec<Face>) {
            let origin = vertices[0];
            let base = self.vertices.len() as u32;
            self.vertices.extend(vertices);
            self.labels
                .extend(std::iter::repeat_n(self.shells.len() as u32, faces.len()));
            self.faces
                .extend(faces.into_iter().map(|f| f.map(|v| v + base)));
            self.shells.push(Shell {
                origin,
                bounds: Aabb::new_invalid(),
                open_or_ambiguous: false,
                volume: 0.,
            });
        }

        fn block(&mut self, min: Point, max: Point) {
            let vertices = vec![
                Point::new(min.x, min.y, min.z),
                Point::new(max.x, min.y, min.z),
                Point::new(max.x, max.y, min.z),
                Point::new(min.x, max.y, min.z),
                Point::new(min.x, min.y, max.z),
                Point::new(max.x, min.y, max.z),
                Point::new(max.x, max.y, max.z),
                Point::new(min.x, max.y, max.z),
            ];
            let faces = [
                [0, 3, 2, 1],
                [4, 5, 6, 7],
                [0, 1, 5, 4],
                [1, 2, 6, 5],
                [2, 3, 7, 6],
                [3, 0, 4, 7],
            ]
            .into_iter()
            .flat_map(quad)
            .collect();
            self.add(vertices, faces);
        }

        fn cube(&mut self, min: Point, size: f64) {
            self.block(min, min.add_scalar(size));
        }

        fn coat(&mut self) -> (Vec<Point>, Vec<Face>, Vec<u32>, usize, usize) {
            measure_shells(&self.vertices, &self.faces, &self.labels, &mut self.shells);
            assert!(self.shells.iter().all(|s| s.volume > 0.));
            exterior(&self.vertices, &self.faces, &self.labels, &self.shells).unwrap()
        }
    }

    fn quad([a, b, c, d]: [u32; 4]) -> [Face; 2] {
        [[a, b, c], [a, c, d]]
    }

    fn volume(points: &[Point], faces: &[Face]) -> f64 {
        faces
            .iter()
            .map(|f| {
                let [a, b, c] = f.map(|i| points[i as usize]);
                a.dot(&b.cross(&c)) / 6.
            })
            .sum()
    }

    #[test]
    fn intersecting_shells_keep_only_the_union_boundary() {
        let mut scene = Scene::default();
        scene.cube(Point::zeros(), 2.);
        scene.cube(Point::repeat(1.), 2.);
        scene.cube(Point::repeat(10.), 1.);
        let (points, faces, remap, removed, _) = scene.coat();
        assert!((volume(&points, &faces) - 16.).abs() < 1e-10);
        assert!(points.len() > scene.vertices.len());
        assert_eq!(removed, 0);
        assert_eq!(&faces[..12], &scene.faces[24..]);
        assert_eq!(&remap[24..], &(0..12).collect::<Vec<_>>());
        for (&old, &new) in scene.faces.iter().zip(&remap) {
            if new != REMOVED {
                assert_eq!(key(old), key(faces[new as usize]));
            }
        }
        assert!(remap[..24].contains(&REMOVED));
        assert!(remap[..24].iter().any(|&v| v != REMOVED));
    }

    #[test]
    fn coated_repair_is_idempotent_after_a_coplanar_union() {
        let mut scene = Scene::default();
        scene.cube(Point::zeros(), 2.);
        scene.cube(Point::new(1., 0., 0.), 2.);
        let (_, points, faces, _) =
            crate::native::repair::coated::repair(&scene.vertices, &scene.faces).unwrap();
        assert!((volume(&points, &faces) - 12.).abs() < 1e-10);
        let (_, points_again, faces_again, remap) =
            crate::native::repair::coated::repair(&points, &faces).unwrap();
        assert_eq!(points_again, points);
        assert_eq!(faces_again, faces);
        assert_eq!(remap, (0..faces.len() as u32).collect::<Vec<_>>());
    }

    #[test]
    fn nested_shells_are_discarded_without_retriangulating_the_exterior() {
        let mut scene = Scene::default();
        scene.cube(Point::repeat(1.5), 1.);
        scene.cube(Point::repeat(1.), 2.);
        scene.cube(Point::zeros(), 4.);
        let (_, faces, remap, removed, removed_faces) = scene.coat();
        assert_eq!(faces, scene.faces[24..]);
        assert_eq!(&remap[..24], &[REMOVED; 24]);
        assert_eq!(&remap[24..], &(0..12).collect::<Vec<_>>());
        assert_eq!((removed, removed_faces), (2, 24));
    }

    #[test]
    fn disjoint_shells_keep_geometry_order_and_correspondence() {
        let mut scene = Scene::default();
        scene.cube(Point::zeros(), 2.);
        scene.cube(Point::repeat(3.), 2.);
        let (points, faces, remap, removed, removed_faces) = scene.coat();
        assert_eq!(points, scene.vertices);
        assert_eq!(faces, scene.faces);
        assert_eq!(remap, (0..24).collect::<Vec<_>>());
        assert_eq!((removed, removed_faces), (0, 0));
    }

    #[test]
    fn solid_in_a_torus_channel_is_not_enclosed() {
        const N: u32 = 24;
        let mut points = Vec::new();
        let mut faces = Vec::new();
        let id = |u, v| (u % N) * N + v % N;
        for u in 0..N {
            let (sin_u, cos_u) = (TAU * f64::from(u) / f64::from(N)).sin_cos();
            for v in 0..N {
                let (sin_v, cos_v) = (TAU * f64::from(v) / f64::from(N)).sin_cos();
                let radius = 3. + cos_v;
                points.push(Point::new(radius * cos_u, radius * sin_u, sin_v));
                faces.extend(quad([
                    id(u, v),
                    id(u + 1, v),
                    id(u + 1, v + 1),
                    id(u, v + 1),
                ]));
            }
        }
        let mut scene = Scene::default();
        scene.add(points, faces);
        scene.cube(Point::repeat(-0.25), 0.5);
        let (points, faces, remap, removed, removed_faces) = scene.coat();
        assert_eq!(points, scene.vertices);
        assert_eq!(faces, scene.faces);
        assert_eq!(remap, (0..faces.len() as u32).collect::<Vec<_>>());
        assert_eq!((removed, removed_faces), (0, 0));
    }

    #[test]
    fn union_seals_a_cavity_and_subsumes_solids_inside_it() {
        let mut scene = Scene::default();
        let mut points = Vec::new();
        for radius in [3., 1.] {
            for z in [-1., 1.] {
                for (x, y) in [(-1., -1.), (1., -1.), (1., 1.), (-1., 1.)] {
                    points.push(Point::new(radius * x, radius * y, z));
                }
            }
        }
        let mut faces = Vec::new();
        for i in 0..4 {
            let j = (i + 1) % 4;
            faces.extend(quad([i, j, 4 + j, 4 + i]));
            faces.extend(quad([8 + j, 8 + i, 12 + i, 12 + j]));
            faces.extend(quad([4 + i, 4 + j, 12 + j, 12 + i]));
            faces.extend(quad([j, i, 8 + i, 8 + j]));
        }
        scene.add(points, faces);
        scene.cube(Point::repeat(-0.2), 0.4);
        scene.block(Point::new(-1.5, -1.5, 0.5), Point::new(1.5, 1.5, 1.5));
        scene.block(Point::new(-1.5, -1.5, -1.5), Point::new(1.5, 1.5, -0.5));
        let (points, faces, remap, removed, _) = scene.coat();
        assert!((volume(&points, &faces) - 81.).abs() < 1e-10);
        assert_eq!(removed, 2);
        assert_eq!(&remap[32..44], &[REMOVED; 12]);
    }
}
