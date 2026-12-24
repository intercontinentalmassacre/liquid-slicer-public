use std::f64::consts::TAU;

use anyhow::{Result, ensure};
use serde::Deserialize;

use super::{
    LIMIT, MAX_POINTS, MAX_RINGS, MAX_TOTAL_POINTS, ProfilePoint, difference, segments_touch,
};

const SAGITTA: f64 = 0.02;
const MAX_SAMPLES: usize = 8192;
const INTERSECTION_ERROR: &str = "Sketch curves intersect, overlap or touch";

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub(super) enum Contour {
    Path {
        points: Vec<ProfilePoint>,
        bulges: Vec<f64>,
    },
    Circle {
        center: ProfilePoint,
        radius: f64,
    },
}

#[derive(Clone, Copy)]
struct Arc {
    center: ProfilePoint,
    radius: f64,
    partial: Option<(ProfilePoint, ProfilePoint, f64)>,
}

#[derive(Clone, Copy)]
enum Side {
    Line(ProfilePoint, ProfilePoint),
    Circular(Arc),
}

fn add(a: ProfilePoint, b: ProfilePoint) -> ProfilePoint {
    [a[0] + b[0], a[1] + b[1]]
}

fn scaled([x, y]: ProfilePoint, factor: f64) -> ProfilePoint {
    [x * factor, y * factor]
}

fn dot(a: ProfilePoint, b: ProfilePoint) -> f64 {
    a[0] * b[0] + a[1] * b[1]
}

fn cross(a: ProfilePoint, b: ProfilePoint) -> f64 {
    a[0] * b[1] - a[1] * b[0]
}

fn length([x, y]: ProfilePoint) -> f64 {
    x.hypot(y)
}

fn perp([x, y]: ProfilePoint) -> ProfilePoint {
    [-y, x]
}

fn near(a: ProfilePoint, b: ProfilePoint, tolerance: f64) -> bool {
    length(difference(a, b)) <= tolerance
}

fn valid_point(point: &ProfilePoint) -> bool {
    point
        .iter()
        .all(|coordinate| (-LIMIT..=LIMIT).contains(coordinate))
}

fn full_steps(radius: f64) -> usize {
    let angle = 4.0 * (SAGITTA / (2.0 * radius)).sqrt().min(1.0).asin();
    let steps = ((TAU / angle).ceil() as usize).clamp(96, 2048);
    steps.next_multiple_of(4)
}

impl Arc {
    fn sample(self, fraction: f64) -> ProfilePoint {
        if let Some((start, _, sweep)) = self.partial {
            let from_center = difference(start, self.center);
            let theta = sweep * fraction;
            // Keep shallow arcs accurate even when their center is far away.
            add(
                start,
                add(
                    scaled(from_center, -2.0 * (theta / 2.0).sin().powi(2)),
                    scaled(perp(from_center), theta.sin()),
                ),
            )
        } else {
            let (y, x) = (TAU * fraction).sin_cos();
            add(self.center, scaled([x, y], self.radius))
        }
    }

    fn steps(self) -> usize {
        let full = full_steps(self.radius);
        self.partial.map_or(full, |(_, _, sweep)| {
            ((full as f64 * sweep.abs() / TAU).ceil() as usize).max(2)
        })
    }

    fn contains_angle(self, point: ProfilePoint, tolerance: f64) -> bool {
        let Some((start, end, sweep)) = self.partial else {
            return true;
        };
        if near(start, point, tolerance) || near(end, point, tolerance) {
            return true;
        }
        let a = difference(start, self.center);
        let b = difference(point, self.center);
        let signed_angle = cross(a, b).atan2(dot(a, b)) * sweep.signum();
        signed_angle.rem_euclid(TAU) <= sweep.abs()
    }

    fn test_points(self) -> Vec<ProfilePoint> {
        self.partial.map_or_else(
            || (0..4).map(|i| self.sample(i as f64 / 4.0)).collect(),
            |(start, end, _)| vec![start, end, self.sample(0.5)],
        )
    }
}

impl Side {
    fn from_bulge(a: ProfilePoint, b: ProfilePoint, bulge: f64, tolerance: f64) -> Result<Self> {
        let chord = difference(b, a);
        let span = length(chord);
        ensure!(span > tolerance, "Sketch vertices must be distinct");
        let absolute = bulge.abs();
        // A displacement below arithmetic precision is geometrically a straight side.
        if span * absolute / 2.0 <= tolerance {
            return Ok(Self::Line(a, b));
        }
        let radius = span / 4.0 * (absolute + absolute.recip());
        let center = add(
            add(a, scaled(chord, 0.5)),
            scaled(perp(chord), (bulge.recip() - bulge) / 4.0),
        );
        let sweep = 4.0 * bulge.atan();
        ensure!(
            radius.is_finite()
                && center.iter().all(|coordinate| coordinate.is_finite())
                && sweep.abs() < TAU,
            "The arc is too large to represent safely"
        );
        Ok(Self::Circular(Arc {
            center,
            radius,
            partial: Some((a, b, sweep)),
        }))
    }

    fn endpoints(self) -> Option<(ProfilePoint, ProfilePoint)> {
        match self {
            Self::Line(a, b) => Some((a, b)),
            Self::Circular(arc) => arc.partial.map(|(a, b, _)| (a, b)),
        }
    }

    fn samples(self) -> usize {
        match self {
            Self::Line(..) => 1,
            Self::Circular(arc) => arc.steps(),
        }
    }

    fn append_samples(self, ring: &mut Vec<ProfilePoint>) {
        match self {
            Self::Line(a, _) => ring.push(a),
            Self::Circular(arc) => {
                let steps = arc.steps();
                ring.extend((0..steps).map(|i| arc.sample(i as f64 / steps as f64)));
            }
        }
    }
}

fn allowed_contact(point: ProfilePoint, shared: &[ProfilePoint], tolerance: f64) -> bool {
    shared
        .iter()
        .any(|&endpoint| near(endpoint, point, tolerance))
}

fn line_arc_conflict(
    a: ProfilePoint,
    b: ProfilePoint,
    arc: Arc,
    shared: &[ProfilePoint],
    tolerance: f64,
) -> bool {
    let line = difference(b, a);
    let span = length(line);
    let unit = scaled(line, 1.0 / span);
    let crosses = |point| {
        let along = dot(difference(point, a), unit);
        along >= -tolerance
            && along <= span + tolerance
            && arc.contains_angle(point, tolerance)
            && !allowed_contact(point, shared, tolerance)
    };
    if let Some(&known) = shared.first() {
        // Knowing one root avoids a spurious second crossing due to square-root cancellation.
        let other = add(
            known,
            scaled(unit, -2.0 * dot(difference(known, arc.center), unit)),
        );
        return crosses(other);
    }
    let from_line = difference(arc.center, a);
    let distance = cross(unit, from_line).abs();
    if distance > arc.radius + tolerance {
        return false;
    }
    let projection = add(a, scaled(unit, dot(from_line, unit)));
    let height = ((arc.radius - distance).max(0.0) * (arc.radius + distance)).sqrt();
    crosses(add(projection, scaled(unit, height)))
        || crosses(add(projection, scaled(unit, -height)))
}

fn circle_conflict(a: Arc, b: Arc, shared: &[ProfilePoint], tolerance: f64) -> bool {
    let delta = difference(b.center, a.center);
    let separation = length(delta);
    let radius_difference = (a.radius - b.radius).abs();
    let radius_sum = a.radius + b.radius;
    let crosses = |point| {
        a.contains_angle(point, tolerance)
            && b.contains_angle(point, tolerance)
            && !allowed_contact(point, shared, tolerance)
    };
    if separation <= tolerance {
        // Concentric circular arcs can only overlap when their radii coincide.
        return radius_difference <= tolerance
            && a.test_points()
                .into_iter()
                .chain(b.test_points())
                .any(crosses);
    }
    if separation > radius_sum + tolerance || separation < radius_difference - tolerance {
        return false;
    }
    let unit = scaled(delta, 1.0 / separation);
    if let Some(&known) = shared.first() {
        let projection = add(
            a.center,
            scaled(unit, dot(difference(known, a.center), unit)),
        );
        return crosses(add(projection, difference(projection, known)));
    }
    let along = ((a.radius - b.radius) * radius_sum / separation + separation) / 2.0;
    let projection = add(a.center, scaled(unit, along));
    // The factored form retains accuracy for tangencies.
    let height = ((radius_sum - separation).max(0.0)
        * (radius_sum + separation)
        * (separation - radius_difference).max(0.0)
        * (separation + radius_difference))
        .sqrt()
        / (2.0 * separation);
    let normal = scaled(perp(unit), height);
    crosses(add(projection, normal)) || crosses(difference(projection, normal))
}

fn conflicts(a: Side, b: Side, shared: &[ProfilePoint], tolerance: f64) -> bool {
    match (a, b) {
        (Side::Line(a, b), Side::Line(c, d)) => {
            if !segments_touch(a, b, c, d) {
                false
            } else if shared.is_empty() {
                true
            } else {
                let direction = difference(b, a);
                let length = length(direction);
                let unit = scaled(direction, 1.0 / length);
                if cross(unit, difference(c, a)).abs() > tolerance
                    || cross(unit, difference(d, a)).abs() > tolerance
                {
                    return false;
                }
                let c = dot(difference(c, a), unit);
                let d = dot(difference(d, a), unit);
                c.max(d).min(length) - c.min(d).max(0.0) > tolerance
            }
        }
        (Side::Circular(arc), Side::Line(a, b)) | (Side::Line(a, b), Side::Circular(arc)) => {
            line_arc_conflict(a, b, arc, shared, tolerance)
        }
        (Side::Circular(a), Side::Circular(b)) => circle_conflict(a, b, shared, tolerance),
    }
}

fn shared_endpoints(a: Side, b: Side) -> Vec<ProfilePoint> {
    let (Some((a, b)), Some((c, d))) = (a.endpoints(), b.endpoints()) else {
        return Vec::new();
    };
    [a, b]
        .into_iter()
        .filter(|point| *point == c || *point == d)
        .collect()
}

fn validate_intersections(paths: &[Vec<Side>], tolerance: f64) -> Result<()> {
    for (index, path) in paths.iter().enumerate() {
        for (i, &side) in path.iter().enumerate() {
            for (j, &other) in path[..i].iter().enumerate() {
                let shared = if j + 1 == i || (j == 0 && i == path.len() - 1) {
                    shared_endpoints(side, other)
                } else {
                    Vec::new()
                };
                ensure!(
                    !conflicts(side, other, &shared, tolerance),
                    INTERSECTION_ERROR
                );
            }
            for other in paths[..index].iter().flatten() {
                ensure!(!conflicts(side, *other, &[], tolerance), INTERSECTION_ERROR);
            }
        }
    }
    Ok(())
}

pub(super) fn sampled_rings(contours: Vec<Contour>) -> Result<Vec<Vec<ProfilePoint>>> {
    ensure!(
        (1..=MAX_RINGS).contains(&contours.len()),
        "A profile needs between 1 and {MAX_RINGS} contours"
    );
    let mut total_points = 0;
    let mut measure: f64 = 1.0;
    for contour in &contours {
        match contour {
            Contour::Circle { center, radius } => {
                ensure!(
                    valid_point(center) && (0.0..=LIMIT).contains(radius) && *radius > 0.0,
                    "A circle needs a finite center and radius in the allowed range"
                );
                measure = measure
                    .max(center[0].abs())
                    .max(center[1].abs())
                    .max(*radius);
                total_points += 2;
            }
            Contour::Path { points, bulges } => {
                ensure!(
                    (2..=MAX_POINTS).contains(&points.len()) && points.len() == bulges.len(),
                    "A path needs 2 to {MAX_POINTS} points and one bulge per side"
                );
                ensure!(
                    points.iter().all(valid_point) && bulges.iter().all(|bulge| bulge.is_finite()),
                    "Path coordinates and bulges must be finite and coordinates must be in range"
                );
                for (i, point) in points.iter().enumerate() {
                    ensure!(!points[..i].contains(point), "Path points must not repeat");
                    measure = measure.max(point[0].abs()).max(point[1].abs());
                }
                total_points += points.len();
            }
        }
    }
    ensure!(
        total_points <= MAX_TOTAL_POINTS,
        "A profile may contain at most {MAX_TOTAL_POINTS} points"
    );
    let tolerance = 64.0 * f64::EPSILON * measure;
    let paths = contours
        .into_iter()
        .map(|contour| match contour {
            Contour::Circle { center, radius } => {
                ensure!(
                    radius > tolerance,
                    "Circle radius is too small for the sketch coordinates"
                );
                Ok(vec![Side::Circular(Arc {
                    center,
                    radius,
                    partial: None,
                })])
            }
            Contour::Path { points, bulges } => points
                .iter()
                .zip(points.iter().cycle().skip(1))
                .zip(bulges)
                .map(|((&a, &b), bulge)| Side::from_bulge(a, b, bulge, tolerance))
                .collect(),
        })
        .collect::<Result<Vec<Vec<_>>>>()?;
    ensure!(
        paths
            .iter()
            .flatten()
            .map(|side| side.samples())
            .sum::<usize>()
            <= MAX_SAMPLES,
        "A curved profile may contain at most {MAX_SAMPLES} sampled points"
    );
    let rings: Vec<Vec<_>> = paths
        .iter()
        .map(|path| {
            let mut ring = Vec::new();
            for side in path {
                side.append_samples(&mut ring);
            }
            ring
        })
        .collect();
    ensure!(
        rings.iter().flatten().all(valid_point),
        "Curve outline coordinates must be between -10000 and 10000 mm"
    );
    validate_intersections(&paths, tolerance)?;
    Ok(rings)
}
