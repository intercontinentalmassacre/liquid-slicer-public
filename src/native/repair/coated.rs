// SPDX-License-Identifier: AGPL-3.0-only
use super::{
    Face, Mode, Point, REMOVED, Report, Shell, Side, clashes, coat_union, degenerate, face_bounds,
    face_sides, key, mark_disconnected_fans, repair_with_mode,
};
use anyhow::{Result, ensure};
use parry3d_f64::{bounding_volume::Aabb, na::Point3, partitioning::Qbvh};
use std::collections::{HashMap, HashSet};
use std::f64::consts::TAU;

const NO_CLOSED_SURFACE: &str =
    "Не удалось построить замкнутую многообразную наружную поверхность.";
const MAX_BRANCH_PATCHES: usize = 12;

type Mesh = (Report, Vec<Point>, Vec<Face>, Vec<u32>);

fn sides_of(faces: &[Face]) -> Vec<Side> {
    let mut sides: Vec<_> = faces
        .iter()
        .enumerate()
        .flat_map(|(i, &f)| face_sides(i, f))
        .collect();
    sides.sort_unstable_by_key(|s| (s.edge, s.face));
    sides
}

fn edges(sides: &[Side]) -> impl Iterator<Item = &[Side]> {
    sides.chunk_by(|a, b| a.edge == b.edge)
}

// Regular edges join faces within a patch. Including branch edges instead
// groups all of the patches competing for the same part of the surface.
fn face_groups(sides: &[Side], len: usize, cross_branches: bool) -> (Vec<usize>, usize) {
    let mut links = vec![Vec::new(); len];
    for edge in edges(sides) {
        if edge.len() == 2 || cross_branches {
            for side in &edge[1..] {
                links[edge[0].face].push(side.face);
                links[side.face].push(edge[0].face);
            }
        }
    }
    let mut labels = vec![usize::MAX; len];
    let mut count = 0;
    let mut stack = Vec::new();
    for seed in 0..len {
        if labels[seed] != usize::MAX {
            continue;
        }
        labels[seed] = count;
        stack.push(seed);
        while let Some(face) = stack.pop() {
            for &neighbor in &links[face] {
                if labels[neighbor] == usize::MAX {
                    labels[neighbor] = count;
                    stack.push(neighbor);
                }
            }
        }
        count += 1;
    }
    (labels, count)
}

fn closed_shells(vertices: &[Point], faces: &[Face]) -> Result<(Vec<u32>, Vec<Shell>)> {
    ensure!(!faces.is_empty(), "{NO_CLOSED_SURFACE}");
    let mut unique = HashSet::with_capacity(faces.len());
    ensure!(
        faces
            .iter()
            .all(|&f| f.iter().all(|&i| (i as usize) < vertices.len())
                && !degenerate(f, vertices)
                && unique.insert(key(f))),
        "{NO_CLOSED_SURFACE}"
    );
    drop(unique);
    let sides = sides_of(faces);
    let mut adjacent = vec![[(usize::MAX, false); 3]; faces.len()];
    let mut degree = vec![0; faces.len()];
    for edge in edges(&sides) {
        let [a, b] = edge else {
            anyhow::bail!("{NO_CLOSED_SURFACE}");
        };
        ensure!(a.forward != b.forward, "{NO_CLOSED_SURFACE}");
        for (a, b) in [(a, b), (b, a)] {
            adjacent[a.face][degree[a.face]] = (b.face, false);
            degree[a.face] += 1;
        }
    }
    let mut bad = vec![false; vertices.len()];
    mark_disconnected_fans(faces, &adjacent, &mut bad);
    ensure!(!bad.contains(&true), "{NO_CLOSED_SURFACE}");

    let mut labels = vec![REMOVED; faces.len()];
    let mut shells = Vec::new();
    let mut stack = Vec::new();
    for seed in 0..faces.len() {
        if labels[seed] != REMOVED {
            continue;
        }
        let label = u32::try_from(shells.len())?;
        labels[seed] = label;
        stack.push(seed);
        let mut shell = Shell {
            origin: vertices[faces[seed][0] as usize],
            bounds: Aabb::new_invalid(),
            open_or_ambiguous: false,
            volume: 0.,
        };
        while let Some(i) = stack.pop() {
            let points = faces[i].map(|i| vertices[i as usize]);
            for p in points {
                shell.bounds.take_point(Point3::from(p));
            }
            let [a, b, c] = points.map(|p| p - shell.origin);
            shell.volume += a.dot(&b.cross(&c));
            for &(j, _) in &adjacent[i] {
                if labels[j] == REMOVED {
                    labels[j] = label;
                    stack.push(j);
                }
            }
        }
        ensure!(
            shell.volume.is_finite() && shell.volume != 0.,
            "{NO_CLOSED_SURFACE}"
        );
        shells.push(shell);
    }
    Ok((labels, shells))
}

fn orient_outward(faces: &mut [Face], labels: &[u32], shells: &mut [Shell]) {
    for (f, &id) in faces.iter_mut().zip(labels) {
        if shells[id as usize].volume < 0. {
            f.swap(1, 2);
        }
    }
    for shell in shells {
        shell.volume = shell.volume.abs();
    }
}

struct FaceIndex<'a> {
    vertices: &'a [Point],
    faces: &'a [Face],
    bounds: Vec<Aabb>,
    tree: Qbvh<u32>,
    nearby: Vec<u32>,
}

impl<'a> FaceIndex<'a> {
    fn new(vertices: &'a [Point], faces: &'a [Face]) -> Self {
        let bounds: Vec<_> = faces.iter().map(|&f| face_bounds(f, vertices)).collect();
        let mut tree = Qbvh::new();
        tree.clear_and_rebuild(
            bounds
                .iter()
                .enumerate()
                .map(|(i, &bounds)| (i as u32, bounds)),
            0.,
        );
        Self {
            vertices,
            faces,
            bounds,
            tree,
            nearby: Vec::new(),
        }
    }

    fn intersects(&mut self, f: Face, bounds: &Aabb, consider: impl Fn(usize) -> bool) -> bool {
        self.nearby.clear();
        self.tree.intersect_aabb(bounds, &mut self.nearby);
        self.nearby
            .iter()
            .map(|&i| i as usize)
            .any(|i| consider(i) && clashes(f, self.faces[i], self.vertices))
    }

    fn is_clear(&mut self, compare: impl Fn(usize, usize) -> bool) -> bool {
        for (i, &f) in self.faces.iter().enumerate() {
            let bounds = self.bounds[i];
            if self.intersects(f, &bounds, |j| j > i && compare(i, j)) {
                return false;
            }
        }
        true
    }

    fn contains(&self, point: Point) -> bool {
        let mut angle = 0.;
        for &face in self.faces {
            let [a, b, c] = face.map(|i| (self.vertices[i as usize] - point).normalize());
            angle += 2.
                * a.dot(&b.cross(&c))
                    .atan2(1. + a.dot(&b) + b.dot(&c) + c.dot(&a));
        }
        // Each closed, outward component contributes one full winding or zero.
        let winding = angle / (2. * TAU);
        winding > 0.5 && (winding - winding.round()).abs() < 1e-5
    }
}

fn trustworthy_subset(
    vertices: &[Point],
    faces: &[Face],
    patches: &[usize],
    retained: usize,
    dangling: &[bool],
) -> bool {
    let keep = |p: usize| retained & (1 << p) != 0;
    let candidate: Vec<_> = faces
        .iter()
        .zip(patches)
        .filter_map(|(&f, &p)| keep(p).then_some(f))
        .collect();
    let Ok((_, mut oriented, _)) = repair_with_mode(vertices, &candidate, Mode::Orientation) else {
        return false;
    };
    let Ok((labels, mut shells)) = closed_shells(vertices, &oriented) else {
        return false;
    };
    orient_outward(&mut oriented, &labels, &mut shells);
    let mut index = FaceIndex::new(vertices, &oriented);
    let mut classified = dangling.to_vec();
    index.is_clear(|_, _| true)
        && faces
            .iter()
            .zip(patches)
            .filter(|&(_, &p)| !keep(p))
            .all(|(&f, &p)| {
                if index.intersects(f, &face_bounds(f, vertices), |_| true) {
                    return false;
                }
                // A regular edge has two faces in this patch. The patch
                // cannot cross the retained wall through a shared regular edge.
                if classified[p] {
                    return true;
                }
                let [a, b, c] = f.map(|i| vertices[i as usize]);
                classified[p] = index.contains(a + (b - a) / 3. + (c - a) / 3.);
                classified[p]
            })
}

fn resolve_branches(vertices: &[Point], faces: &[Face]) -> Result<Vec<bool>> {
    let sides = sides_of(faces);
    if edges(&sides).all(|e| e.len() <= 2) {
        return Ok(vec![true; faces.len()]);
    }
    let (groups, count) = face_groups(&sides, faces.len(), true);
    let mut ambiguous = vec![false; count];
    for e in edges(&sides).filter(|e| e.len() > 2) {
        ambiguous[groups[e[0].face]] = true;
    }
    let mut by_group = vec![Vec::new(); count];
    for (i, &group) in groups.iter().enumerate() {
        if ambiguous[group] {
            by_group[group].push(i);
        }
    }
    let mut keep = vec![true; faces.len()];
    for group in by_group.iter().filter(|group| !group.is_empty()) {
        let local: Vec<_> = group.iter().map(|&i| faces[i]).collect();
        let sides = sides_of(&local);
        let (patches, count) = face_groups(&sides, local.len(), false);
        ensure!(count <= MAX_BRANCH_PATCHES, "{NO_CLOSED_SURFACE}");

        // Edge incidence is constant within a patch selection. Only free
        // and branched edges can invalidate a candidate that keeps whole patches.
        let junctions: Vec<Vec<_>> = edges(&sides)
            .filter(|e| e.len() != 2)
            .map(|e| e.iter().map(|s| patches[s.face]).collect())
            .collect();
        let mut free = vec![false; count];
        for e in &junctions {
            if let [p] = e.as_slice() {
                free[*p] = true;
            }
        }
        let mut found = None;
        for retained in 1usize..(1 << count) {
            let selected = |p: usize| retained & (1usize << p) != 0;
            let mut attached = vec![0; count];
            if junctions.iter().any(|e| {
                let degree = e.iter().filter(|&&p| selected(p)).count();
                if degree == 2 {
                    for &p in e.iter().filter(|&&p| !selected(p)) {
                        attached[p] += 1;
                    }
                }
                degree != 0 && degree != 2
            }) {
                continue;
            }
            // An open flap joined along one edge can hang off the valid wall.
            // A closed partition is removable only inside the candidate surface.
            let dangling: Vec<_> = free
                .iter()
                .zip(attached)
                .map(|(&open, attachment)| open && attachment == 1)
                .collect();
            if trustworthy_subset(vertices, &local, &patches, retained, &dangling) {
                ensure!(found.is_none(), "{NO_CLOSED_SURFACE}");
                found = Some(retained);
            }
        }
        let retained = found.ok_or_else(|| anyhow::anyhow!("{NO_CLOSED_SURFACE}"))?;
        for (&i, &p) in group.iter().zip(&patches) {
            keep[i] = retained & (1 << p) != 0;
        }
    }
    Ok(keep)
}

fn compact(vertices: Vec<Point>, faces: &mut [Face]) -> Result<Vec<Point>> {
    let mut indices = vec![REMOVED; vertices.len()];
    for &i in faces.iter().flatten() {
        indices[i as usize] = 0;
    }
    let mut used = Vec::new();
    for (point, i) in vertices.into_iter().zip(&mut indices) {
        if *i != REMOVED {
            *i = u32::try_from(used.len())?;
            used.push(point);
        }
    }
    for i in faces.iter_mut().flatten() {
        *i = indices[*i as usize];
    }
    Ok(used)
}

pub(super) fn repair(vertices: &[Point], input: &[Face]) -> Result<Mesh> {
    let mut unique = HashMap::new();
    let mut cleaned = Vec::with_capacity(input.len());
    let mut remap = Vec::with_capacity(input.len());
    let mut duplicates = 0;
    let mut degenerate_faces = 0;
    for &f in input {
        ensure!(
            f.iter().all(|&i| (i as usize) < vertices.len()),
            "Индекс вершины вне сетки."
        );
        let dest = if degenerate(f, vertices) {
            degenerate_faces += 1;
            REMOVED
        } else if let Some(&id) = unique.get(&key(f)) {
            duplicates += 1;
            id
        } else {
            let id = u32::try_from(cleaned.len())?;
            unique.insert(key(f), id);
            cleaned.push(f);
            id
        };
        remap.push(dest);
    }
    drop(unique);

    let keep = resolve_branches(vertices, &cleaned)?;
    let mut retained = Vec::new();
    let retained_ids: Vec<_> = cleaned
        .iter()
        .zip(keep)
        .map(|(&f, keep)| {
            if !keep {
                return Ok(REMOVED);
            }
            let id = u32::try_from(retained.len())?;
            retained.push(f);
            Ok(id)
        })
        .collect::<Result<_>>()?;

    let (mut report, mut oriented, _) =
        repair_with_mode(vertices, &retained, Mode::CoatedOuterSurface)?;
    ensure!(
        report.open_edges == 0 && report.non_manifold == 0 && report.conflicts == 0,
        "{NO_CLOSED_SURFACE}"
    );
    let (labels, mut shells) = closed_shells(vertices, &oriented)?;
    orient_outward(&mut oriented, &labels, &mut shells);
    report.flipped = retained
        .iter()
        .zip(&oriented)
        .filter(|(a, b)| a != b)
        .count();
    // Two separate closed components may intersect before the union.
    ensure!(
        FaceIndex::new(vertices, &oriented).is_clear(|a, b| labels[a] == labels[b]),
        "Наружную поверхность невозможно построить: оболочка пересекает сама себя."
    );
    let (new_vertices, mut faces, destinations, removed_shells, removed_shell_faces) =
        coat_union::exterior(vertices, &oriented, &labels, &shells)?;
    if new_vertices != vertices || faces != oriented {
        ensure!(
            new_vertices.iter().all(|p| p.iter().all(|x| x.is_finite())),
            "Некорректные координаты сетки."
        );
        let (_, new_shells) = closed_shells(&new_vertices, &faces)?;
        ensure!(
            new_shells.iter().all(|s| s.volume > 0.),
            "{NO_CLOSED_SURFACE}"
        );
        ensure!(
            FaceIndex::new(&new_vertices, &faces).is_clear(|_, _| true),
            "Наружную поверхность невозможно построить: в результате остались пересекающиеся грани."
        );
    }

    for dest in remap.iter_mut().filter(|d| **d != REMOVED) {
        *dest = retained_ids[*dest as usize];
        if *dest != REMOVED {
            *dest = destinations[*dest as usize];
        }
    }
    let vertices = compact(new_vertices, &mut faces)?;
    report.duplicates = duplicates;
    report.degenerate = degenerate_faces;
    report.removed_non_manifold_faces = cleaned.len() - retained.len();
    report.removed_shells = removed_shells;
    report.removed_shell_faces = removed_shell_faces;
    report.vertex_count = vertices.len();
    report.face_count = faces.len();
    Ok((report, vertices, faces, remap))
}
