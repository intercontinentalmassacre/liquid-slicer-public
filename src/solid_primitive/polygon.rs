use std::io::{self, Read};

use anyhow::{Context, Result, bail, ensure};
use serde::Deserialize;
use spade::{ConstrainedDelaunayTriangulation, Point2, Triangulation};

use super::{Face, Point};

mod curved;

const LIMIT: f64 = 10_000.0;
const MAX_POINTS: usize = 256;
const MAX_RINGS: usize = 32;
const MAX_TOTAL_POINTS: usize = 1024;
const MAX_PROFILE_BYTES: u64 = 128 * 1024;
const ROUNDING: f64 = 8.0 * f64::EPSILON;
type ProfilePoint = [f64; 2];
type BoundaryEdge = [u32; 2];
type ProfileTriangulation = ConstrainedDelaunayTriangulation<Point2<f64>>;

#[derive(Deserialize)]
#[serde(untagged)]
enum Profile {
    Single(Vec<ProfilePoint>),
    Multiple(Vec<Vec<ProfilePoint>>),
    Curved { curves: Vec<curved::Contour> },
}

fn difference(a: ProfilePoint, b: ProfilePoint) -> ProfilePoint {
    [a[0] - b[0], a[1] - b[1]]
}

fn cross_terms(a: ProfilePoint, b: ProfilePoint) -> (f64, f64) {
    (a[0] * b[1], a[1] * b[0])
}

fn orientation(a: ProfilePoint, b: ProfilePoint, p: ProfilePoint) -> i8 {
    let (left, right) = cross_terms(difference(b, a), difference(p, a));
    let cross = left - right;
    let tolerance = ROUNDING * (left.abs() + right.abs());
    i8::from(cross > tolerance) - i8::from(cross < -tolerance)
}

fn segments_touch(a: ProfilePoint, b: ProfilePoint, c: ProfilePoint, d: ProfilePoint) -> bool {
    (0..2).all(|axis| {
        a[axis].min(b[axis]).max(c[axis].min(d[axis]))
            <= a[axis].max(b[axis]).min(c[axis].max(d[axis]))
    }) && orientation(a, b, c) * orientation(a, b, d) <= 0
        && orientation(c, d, a) * orientation(c, d, b) <= 0
}

fn simplify_ring(points: &mut Vec<ProfilePoint>) -> Result<()> {
    loop {
        let count = points.len();
        let mut corners = Vec::with_capacity(count);
        for (index, &point) in points.iter().enumerate() {
            let previous = points[(index + count - 1) % count];
            let next = points[(index + 1) % count];
            if orientation(previous, point, next) != 0 {
                corners.push(point);
            } else {
                let into = difference(point, previous);
                let out = difference(next, point);
                ensure!(
                    into[0] * out[0] + into[1] * out[1] > 0.0,
                    "Adjacent polygon sides overlap or backtrack"
                );
            }
        }
        if corners.len() == count {
            return Ok(());
        }
        ensure!(corners.len() >= 3, "The polygon has zero area");
        *points = corners;
    }
}

fn double_area(points: &[ProfilePoint]) -> (f64, f64) {
    let origin = points[0];
    let mut area: f64 = 0.0;
    let mut correction = 0.0;
    let mut magnitude = 0.0;
    for (&a, &b) in points.iter().zip(points.iter().cycle().skip(1)) {
        let (left, right) = cross_terms(difference(a, origin), difference(b, origin));
        let term = left - right;
        let next = area + term;
        // Compensate for cancellation in concave profiles.
        correction += if area.abs() >= term.abs() {
            (area - next) + term
        } else {
            (term - next) + area
        };
        area = next;
        magnitude += left.abs() + right.abs();
    }
    (area + correction, magnitude)
}

fn checked_ring(mut points: Vec<ProfilePoint>) -> Result<Vec<ProfilePoint>> {
    ensure!(
        (3..=MAX_POINTS).contains(&points.len()),
        "A polygon needs between 3 and {MAX_POINTS} points"
    );
    ensure!(
        points
            .iter()
            .flatten()
            .all(|v| (-LIMIT..=LIMIT).contains(v)),
        "Polygon coordinates must be finite and between -10000 and 10000 mm"
    );
    for (index, point) in points.iter().enumerate() {
        ensure!(
            !points[..index].contains(point),
            "Polygon points must not repeat, including the closing point"
        );
    }

    simplify_ring(&mut points)?;
    let count = points.len();
    for i in 0..count {
        for j in i + 2..count {
            if i == 0 && j == count - 1 {
                continue;
            }
            ensure!(
                !segments_touch(points[i], points[i + 1], points[j], points[(j + 1) % count]),
                "Nonadjacent polygon sides intersect or touch"
            );
        }
    }
    let (area, magnitude) = double_area(&points);
    ensure!(
        area.abs() > ROUNDING * magnitude,
        "The polygon has zero area"
    );
    if area < 0.0 {
        points.reverse();
    }
    Ok(points)
}

fn triangulate(points: &[ProfilePoint]) -> Result<Vec<Face>> {
    let mut remaining: Vec<usize> = (0..points.len()).collect();
    let mut faces = Vec::with_capacity(points.len() - 2);
    while remaining.len() > 3 {
        let count = remaining.len();
        let ear = remaining.iter().enumerate().find_map(|(i, &current)| {
            let indices = [
                remaining[(i + count - 1) % count],
                current,
                remaining[(i + 1) % count],
            ];
            let [a, b, c] = indices.map(|index| points[index]);
            // Including points on the diagonal avoids creating a T-junction.
            let occupied = || {
                remaining.iter().any(|&index| {
                    let point = points[index];
                    !indices.contains(&index)
                        && orientation(a, b, point) >= 0
                        && orientation(b, c, point) >= 0
                        && orientation(c, a, point) >= 0
                })
            };
            (orientation(a, b, c) > 0 && !occupied()).then_some((i, indices))
        });
        let Some((index, triangle)) = ear else {
            bail!("The polygon could not be triangulated");
        };
        faces.push(triangle.map(|vertex| vertex as u32));
        remaining.remove(index);
    }
    let [a, b, c] = [remaining[0], remaining[1], remaining[2]];
    ensure!(
        orientation(points[a], points[b], points[c]) > 0,
        "The polygon could not be triangulated"
    );
    faces.push([a as u32, b as u32, c as u32]);
    Ok(faces)
}

fn checked_rings(rings: Vec<Vec<ProfilePoint>>) -> Result<Vec<Vec<ProfilePoint>>> {
    ensure!(
        (1..=MAX_RINGS).contains(&rings.len()),
        "A profile needs between 1 and {MAX_RINGS} contours"
    );
    ensure!(
        rings.iter().map(Vec::len).sum::<usize>() <= MAX_TOTAL_POINTS,
        "A profile may contain at most {MAX_TOTAL_POINTS} points"
    );
    let rings: Vec<_> = rings.into_iter().map(checked_ring).collect::<Result<_>>()?;
    for (index, ring) in rings.iter().enumerate() {
        for other in &rings[..index] {
            for (&a, &b) in ring.iter().zip(ring.iter().cycle().skip(1)) {
                for (&c, &d) in other.iter().zip(other.iter().cycle().skip(1)) {
                    ensure!(
                        !segments_touch(a, b, c, d),
                        "Polygon contours intersect or touch"
                    );
                }
            }
        }
    }
    Ok(rings)
}

fn filled_faces(mesh: &ProfileTriangulation) -> Result<Vec<bool>> {
    let mut neighbors = vec![Vec::new(); mesh.num_all_faces()];
    for edge in mesh.undirected_edges() {
        let directed = edge.as_directed();
        let left = directed.face().index();
        let right = directed.rev().face().index();
        let boundary = edge.is_constraint_edge();
        neighbors[left].push((right, boundary));
        neighbors[right].push((left, boundary));
    }
    // Crossing a contour changes parity, including at the boundary of an island.
    let outside = mesh.outer_face().index();
    let mut parity = vec![None; neighbors.len()];
    parity[outside] = Some(false);
    let mut stack = vec![(outside, false)];
    while let Some((face, inside)) = stack.pop() {
        for &(next, boundary) in &neighbors[face] {
            let next_inside = inside ^ boundary;
            if let Some(previous) = parity[next] {
                ensure!(previous == next_inside, "Inconsistent contour boundaries");
            } else {
                parity[next] = Some(next_inside);
                stack.push((next, next_inside));
            }
        }
    }
    parity
        .into_iter()
        .map(|inside| inside.context("The profile contains an unreachable region"))
        .collect()
}

fn triangulate_rings(
    rings: Vec<Vec<ProfilePoint>>,
) -> Result<(Vec<ProfilePoint>, Vec<Face>, Vec<BoundaryEdge>)> {
    let mut coordinates = Vec::new();
    let mut constraints = Vec::new();
    for ring in rings {
        let base = coordinates.len();
        constraints.extend((0..ring.len()).map(|i| [base + i, base + (i + 1) % ring.len()]));
        coordinates.extend(ring);
    }
    let vertices = coordinates
        .iter()
        .map(|&[x, y]| Point2::new(x, y))
        .collect();
    let mut conflict = false;
    let mesh = ProfileTriangulation::try_bulk_load_cdt(vertices, constraints, |_| conflict = true)
        .context("The profile contours could not be triangulated")?;
    ensure!(
        !conflict
            && mesh.num_vertices() == coordinates.len()
            && mesh.num_constraints() == coordinates.len(),
        "The profile contours could not be triangulated without changing the boundary"
    );
    let filled = filled_faces(&mesh)?;
    let cap: Vec<_> = mesh
        .inner_faces()
        .filter(|face| filled[face.index()])
        .map(|face| face.vertices().map(|vertex| vertex.index() as u32))
        .collect();
    ensure!(!cap.is_empty(), "The profile encloses no filled area");
    let mut boundary = Vec::new();
    for edge in mesh
        .undirected_edges()
        .filter(|edge| edge.is_constraint_edge())
    {
        let directed = edge.as_directed();
        let directed = if filled[directed.face().index()] {
            directed
        } else {
            directed.rev()
        };
        // The filled cap is on the left. This also orients the walls of holes inward.
        boundary.push([directed.from().index() as u32, directed.to().index() as u32]);
    }
    Ok((coordinates, cap, boundary))
}

fn extrude(offset: f64, depth: f64, profile: Profile) -> Result<(Vec<Point>, Vec<Face>)> {
    ensure!(
        (-LIMIT..=LIMIT).contains(&offset),
        "Polygon offset must be between -10000 and 10000 mm"
    );
    ensure!(
        (-LIMIT..=LIMIT).contains(&depth) && depth != 0.0,
        "Polygon depth must be nonzero and between -10000 and 10000 mm"
    );
    let end = offset + depth;
    ensure!(end != offset, "Polygon depth is too small for the offset");

    let (points, cap, boundary) = match profile {
        Profile::Single(points) => {
            let ring = checked_ring(points)?;
            let cap = triangulate(&ring)?;
            let count = ring.len() as u32;
            let boundary = (0..count).map(|a| [a, (a + 1) % count]).collect();
            (ring, cap, boundary)
        }
        Profile::Multiple(rings) => triangulate_rings(checked_rings(rings)?)?,
        Profile::Curved { curves } => triangulate_rings(curved_rings(curves)?)?,
    };
    let count = points.len() as u32;
    let vertices = [offset.min(end), offset.max(end)]
        .into_iter()
        .flat_map(|z| points.iter().map(move |&[x, y]| [x, y, z]))
        .collect();
    let mut faces = Vec::with_capacity(2 * cap.len() + 2 * boundary.len());
    for [a, b, c] in cap {
        faces.extend([[c, b, a], [a + count, b + count, c + count]]);
    }
    for [a, b] in boundary {
        faces.extend([[a, b, b + count], [a, b + count, a + count]]);
    }
    Ok((vertices, faces))
}

fn curved_rings(curves: Vec<curved::Contour>) -> Result<Vec<Vec<ProfilePoint>>> {
    let mut rings = curved::sampled_rings(curves)?;
    for ring in &mut rings {
        ensure!(ring.len() >= 3, "The sketch contour has zero area");
        simplify_ring(ring)?;
        let (area, magnitude) = double_area(ring);
        ensure!(
            area.abs() > ROUNDING * magnitude,
            "The sketch contour has zero area"
        );
    }
    Ok(rings)
}

pub(crate) fn run(offset: f64, depth: f64, points: Option<&str>, validate: bool) -> Result<()> {
    let mut buffer = String::new();
    let points = if let Some(points) = points {
        points
    } else {
        io::stdin()
            .lock()
            .take(MAX_PROFILE_BYTES + 1)
            .read_to_string(&mut buffer)
            .context("Could not read the polygon profile from stdin")?;
        buffer.as_str()
    };
    ensure!(
        points.len() as u64 <= MAX_PROFILE_BYTES,
        "The polygon profile exceeds 128 KiB"
    );
    let profile =
        serde_json::from_str(points).context("Expected polygon points, contours, or curves")?;
    if validate {
        match profile {
            Profile::Single(points) => {
                checked_ring(points)?;
            }
            Profile::Multiple(rings) => {
                checked_rings(rings)?;
            }
            Profile::Curved { curves } => {
                curved_rings(curves)?;
            }
        }
        return crate::solid_boolean::write_mesh(io::stdout().lock(), &[], &[]);
    }
    let (vertices, faces) = extrude(offset, depth, profile)?;
    crate::solid_boolean::write_mesh(io::stdout().lock(), &vertices, &faces)
}
