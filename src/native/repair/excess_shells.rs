// SPDX-License-Identifier: AGPL-3.0-only
use super::{Face, Point, REMOVED, Report, Shell, clashes, face_bounds};
use parry3d_f64::{bounding_volume::BoundingVolume, partitioning::Qbvh};
use std::f64::consts::TAU;

struct Surfaces<'a> {
    vertices: &'a [Point],
    faces: &'a [Face],
    face_shells: &'a [u32],
    by_shell: Vec<Vec<usize>>,
    face_tree: Option<Qbvh<u32>>,
    clear: Vec<Option<bool>>,
}

impl Surfaces<'_> {
    // Solid angle distinguishes the interior from the empty portion of a
    // concave shell's bounding box. Keep ambiguous numerical results.
    fn contains_point(&self, shell: usize, point: Point, volume: f64) -> Option<bool> {
        let mut angle = 0.;
        for &face in &self.by_shell[shell] {
            let [a, b, c] = self.faces[face].map(|i| self.vertices[i as usize] - point);
            let a = a.try_normalize(f64::MIN_POSITIVE)?;
            let b = b.try_normalize(f64::MIN_POSITIVE)?;
            let c = c.try_normalize(f64::MIN_POSITIVE)?;
            let numerator = a.dot(&b.cross(&c));
            let denominator = 1. + a.dot(&b) + b.dot(&c) + c.dot(&a);
            angle += 2. * numerator.atan2(denominator);
        }
        let winding = angle / (2. * TAU);
        const EPS: f64 = 1e-5;
        if winding.abs() < EPS {
            Some(false)
        } else if (winding - volume.signum()).abs() < EPS {
            Some(true)
        } else {
            None
        }
    }

    // A connected shell whose surface misses its container lies wholly
    // inside or wholly outside it. Check self-intersections and contact with
    // other shells before trusting that classification.
    fn is_clear(&mut self, id: usize) -> bool {
        if let Some(clear) = self.clear[id] {
            return clear;
        }
        let index = self.face_tree.get_or_insert_with(|| {
            let mut index = Qbvh::new();
            index.clear_and_rebuild(
                self.faces
                    .iter()
                    .enumerate()
                    .map(|(i, &f)| (i as u32, face_bounds(f, self.vertices))),
                0.,
            );
            index
        });
        let mut nearby = Vec::new();
        let clear = self.by_shell[id].iter().all(|&i| {
            let face = self.faces[i];
            nearby.clear();
            index.intersect_aabb(&face_bounds(face, self.vertices), &mut nearby);
            nearby.iter().all(|&j| {
                let j = j as usize;
                let same_shell = self.face_shells[j] as usize == id;
                if same_shell && j <= i {
                    return true;
                }
                let other = self.faces[j];
                if !same_shell && face.iter().any(|v| other.contains(v)) {
                    return false;
                }
                !clashes(face, other, self.vertices)
            })
        });
        self.clear[id] = Some(clear);
        clear
    }
}

fn closed_volume(shell: &Shell) -> bool {
    !shell.open_or_ambiguous && shell.volume.is_finite() && shell.volume != 0.
}

fn is_redundant(id: usize, shells: &[Shell], nearby: &[u32], surfaces: &mut Surfaces<'_>) -> bool {
    let shell = &shells[id];
    let mut parent: Option<usize> = None;
    for other in nearby.iter().map(|&i| i as usize).filter(|&i| i != id) {
        let container = &shells[other];
        // An unresolved overlapping component could be filled on a subsequent repair.
        if !closed_volume(container) {
            return false;
        }
        if !container.bounds.contains(&shell.bounds) {
            continue;
        }
        match surfaces.contains_point(other, shell.origin, container.volume) {
            Some(false) => continue,
            Some(true) if surfaces.is_clear(other) => {}
            _ => return false,
        }
        // Disjoint closed surfaces enclosing the same shell are nested. The
        // closest boundary decides whether this region contains solid or void.
        if parent.is_none_or(|p| shells[p].bounds.contains(&container.bounds)) {
            parent = Some(other);
        }
    }
    parent.is_some_and(|p| shells[p].volume > 0.) && surfaces.is_clear(id)
}

pub(super) fn redundant_shells(
    vertices: &[Point],
    faces: &[Face],
    face_shells: &[u32],
    shells: &[Shell],
) -> Vec<bool> {
    let mut redundant = vec![false; shells.len()];
    if shells
        .iter()
        .filter(|s| closed_volume(s) && s.volume > 0.)
        .count()
        < 2
    {
        return redundant;
    }
    let mut tree = Qbvh::new();
    tree.clear_and_rebuild(
        shells.iter().enumerate().map(|(i, s)| (i as u32, s.bounds)),
        0.,
    );
    let mut by_shell = vec![Vec::new(); shells.len()];
    for (i, &id) in face_shells.iter().enumerate() {
        by_shell[id as usize].push(i);
    }
    let mut surfaces = Surfaces {
        vertices,
        faces,
        face_shells,
        by_shell,
        face_tree: None,
        clear: vec![None; shells.len()],
    };
    let mut nearby = Vec::new();
    for (id, shell) in shells.iter().enumerate() {
        if !closed_volume(shell) || shell.volume < 0. {
            continue;
        }
        nearby.clear();
        tree.intersect_aabb(&shell.bounds, &mut nearby);
        redundant[id] = is_redundant(id, shells, &nearby, &mut surfaces);
    }
    redundant
}

pub(super) fn remove(
    vertices: &[Point],
    faces: &mut Vec<Face>,
    face_shells: &[u32],
    shells: &[Shell],
    remap: &mut [u32],
    report: &mut Report,
) {
    let remove = redundant_shells(vertices, faces, face_shells, shells);
    report.removed_shells = remove.iter().filter(|&&drop| drop).count();
    if report.removed_shells == 0 {
        return;
    }

    let old_count = faces.len();
    let mut new_index = 0;
    let destinations: Vec<_> = face_shells
        .iter()
        .map(|&id| {
            if remove[id as usize] {
                REMOVED
            } else {
                let dest = new_index;
                new_index += 1;
                dest
            }
        })
        .collect();
    let mut by_face = destinations.iter();
    faces.retain(|_| *by_face.next().unwrap() != REMOVED);
    for dest in remap.iter_mut().filter(|dest| **dest != REMOVED) {
        *dest = destinations[*dest as usize];
    }
    report.removed_shell_faces = old_count - faces.len();
}
