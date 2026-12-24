// SPDX-License-Identifier: AGPL-3.0-only
use super::{
    Face, Point, Report, Shell, clashes, degenerate, excess_shells, face_bounds,
    isolated_inward_shells, key, measure_shells,
};
use parry3d_f64::partitioning::Qbvh;

const MAX_GEOMETRY_FACES: usize = 250_000;
const MAX_INTERSECTION_CANDIDATES: usize = 1_000_000;
const MAX_SHELLS: usize = 512;

fn intersections(
    vertices: &[Point],
    faces: &[Face],
    face_shells: &[u32],
    shells: &mut [Shell],
    report: &mut Report,
) {
    if faces.len() > MAX_GEOMETRY_FACES {
        report.intersection_faces_unchecked = faces.len();
        return;
    }
    let valid: Vec<_> = faces
        .iter()
        .map(|&face| !degenerate(face, vertices))
        .collect();
    let bounds: Vec<_> = faces
        .iter()
        .map(|&face| face_bounds(face, vertices))
        .collect();
    let mut tree = Qbvh::new();
    tree.clear_and_rebuild(
        bounds
            .iter()
            .enumerate()
            .map(|(i, bounds)| (i as u32, *bounds)),
        0.,
    );
    let mut nearby = Vec::new();
    let mut remaining = MAX_INTERSECTION_CANDIDATES;
    for (i, &face) in faces.iter().enumerate() {
        if !valid[i] {
            continue;
        }
        nearby.clear();
        tree.intersect_aabb(&bounds[i], &mut nearby);
        for j in nearby.iter().map(|&j| j as usize).filter(|&j| j > i) {
            if remaining == 0 {
                report.intersection_faces_unchecked = faces.len() - i;
                return;
            }
            remaining -= 1;
            if valid[j] && key(face) != key(faces[j]) && clashes(face, faces[j], vertices) {
                report.intersection_pairs += 1;
                shells[face_shells[i] as usize].open_or_ambiguous = true;
                shells[face_shells[j] as usize].open_or_ambiguous = true;
            }
        }
    }
}

pub(super) fn detect(
    vertices: &[Point],
    faces: &[Face],
    face_shells: &[u32],
    shells: &mut [Shell],
    report: &mut Report,
) {
    intersections(vertices, faces, face_shells, shells, report);
    let possible_solids = shells.iter().filter(|s| !s.open_or_ambiguous).count();
    if possible_solids == 0 {
        return;
    }
    if report.intersection_faces_unchecked > 0 {
        report.inverted_shells_unchecked = possible_solids;
    } else {
        measure_shells(vertices, faces, face_shells, shells);
        if let Some(inward) = isolated_inward_shells(shells) {
            report.inverted_shells = inward.into_iter().filter(|&inward| inward).count();
        }
    }
    if possible_solids < 2 {
        return;
    }
    if report.intersection_faces_unchecked > 0 || shells.len() > MAX_SHELLS {
        report.redundant_shells_unchecked = possible_solids;
        return;
    }
    report.redundant_shells = excess_shells::redundant_shells(vertices, faces, face_shells, shells)
        .into_iter()
        .filter(|&redundant| redundant)
        .count();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reports_unchecked_faces_when_geometry_limit_is_exceeded() {
        let faces = vec![[0, 1, 2]; MAX_GEOMETRY_FACES + 1];
        let mut report = Report::default();
        intersections(&[], &faces, &[], &mut [], &mut report);
        assert_eq!(report.intersection_faces_unchecked, faces.len());
        assert_eq!(report.intersection_pairs, 0);
    }
}
