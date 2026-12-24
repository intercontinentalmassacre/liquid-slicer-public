// SPDX-License-Identifier: AGPL-3.0-only
use super::{
    Contact, Face, Point, Point3, RingSpan, SIDES, Surface, Vector3, bin, normal,
    plate_foot_radius, ring_point,
};
use crate::{LowerContactShape, Resin};
use std::collections::{BTreeSet, HashMap, HashSet};

const TOLERANCE: f64 = 1e-5;

pub(super) fn enabled(opts: &Resin) -> bool {
    opts.support_clearance > 0. || opts.max_tip_offset > 0.
}

#[derive(Clone, Copy, PartialEq)]
pub(super) struct Ring {
    pub(super) center: Point,
    pub(super) radius: f64,
}

impl Ring {
    pub(super) fn vertex(self, side: usize) -> Point {
        let [x, y, z] = self.center;
        ring_point(x, y, (z, self.radius), side)
    }
}

#[derive(Clone, Copy)]
pub(super) struct Route {
    pub(super) base: Point,
    pub(super) rim: f64,
    pub(super) foot: f64,
    pub(super) shoulder: f64,
    pub(super) tip_start: f64,
    pub(super) apex: f64,
}

impl Route {
    fn new(base: Point, floor: f64, opts: &Resin, contact: &Contact, shaft: f64) -> Self {
        let height = contact.position[2] - base[2];
        let default_rim = (height * 0.22).min(0.65);
        let (rim, foot) = if base[2] == floor {
            (
                opts.base_height.unwrap_or(default_rim),
                plate_foot_radius(opts, shaft),
            )
        } else {
            let tip = if opts.support_passes.is_some() {
                contact.tip
            } else {
                opts.contact_diameter / 2.
            };
            (default_rim, tip)
        };
        let rim = rim.min(height);
        let apex = contact.position[2] + opts.penetration;
        let head_length = opts
            .head_width
            .unwrap_or((height * 0.25).min(1.) + opts.penetration);
        let shoulder = (apex - head_length).max(base[2] + rim);
        Self {
            base,
            rim,
            foot,
            shoulder,
            apex,
            tip_start: apex,
        }
    }

    pub(super) fn rings(self, contact: &Contact, shaft: f64, foot: (f64, f64)) -> [Ring; 6] {
        let [x, y, base] = self.base;
        let [tx, ty, _] = contact.position;
        [
            Ring {
                center: [x, y, foot.0],
                radius: foot.1,
            },
            Ring {
                center: [x, y, base + 0.4 * self.rim],
                radius: foot.1,
            },
            Ring {
                center: [x, y, base + self.rim],
                radius: shaft,
            },
            Ring {
                center: [x, y, self.shoulder],
                radius: shaft,
            },
            Ring {
                center: [tx, ty, self.tip_start],
                radius: contact.tip,
            },
            Ring {
                center: [tx, ty, self.apex],
                radius: contact.tip,
            },
        ]
    }
}

pub(super) fn legacy(floor: f64, opts: &Resin, contact: &Contact, base: f64, shaft: f64) -> Route {
    let [x, y, _] = contact.position;
    Route::new([x, y, base], floor, opts, contact, shaft)
}

struct WidenedSpan<'a>(&'a RingSpan, f64);

impl super::SupportMap for WidenedSpan<'_> {
    fn local_support_point(&self, direction: &Vector3<f64>) -> Point3<f64> {
        self.0.local_support_point(direction)
            + direction.try_normalize(0.).unwrap_or_default() * self.1
    }
}

fn clear(
    surface: &Surface,
    a: Ring,
    b: Ring,
    margin: f64,
    skip: impl Fn(&Face, Point) -> bool,
) -> bool {
    if a == b && margin == 0. {
        return true;
    }
    let origin = Point3::from(a.center);
    // Both horizontal rings are homothetic, so their convex hull is the
    // exact printed section even when the ring centers differ.
    let span = RingSpan(std::array::from_fn(|i| {
        let ring = if i < SIDES { a } else { b };
        Point3::from(Point3::from(ring.vertex(i % SIDES)) - origin)
    }));
    let radius = a.radius.max(b.radius) + margin;
    let min = [
        a.center[0].min(b.center[0]) - radius,
        a.center[1].min(b.center[1]) - radius,
        a.center[2].min(b.center[2]) - margin,
    ];
    let max = [
        a.center[0].max(b.center[0]) + radius,
        a.center[1].max(b.center[1]) + radius,
        a.center[2].max(b.center[2]) + margin,
    ];
    surface.shape_clear(&WidenedSpan(&span, margin), a.center, min, max, skip)
}

struct ContactPatch {
    center: Point3<f64>,
    faces: HashSet<*const Face>,
    planes: Vec<(Point3<f64>, Vector3<f64>)>,
}

impl ContactPatch {
    fn new(surface: &Surface, point: Point, side: f64, reach: f64) -> Self {
        let center = Point3::from(point);
        let mut nearby = BTreeSet::new();
        for y in bin(point[1] - reach)..=bin(point[1] + reach) {
            for x in bin(point[0] - reach)..=bin(point[0] + reach) {
                nearby.extend(surface.buckets.get(&(x, y)).into_iter().flatten().copied());
            }
        }
        let candidates: Vec<_> = nearby
            .into_iter()
            .filter_map(|i| {
                let face = surface.model[i];
                let n = Vector3::from(normal(&face)).try_normalize(0.)?;
                let distance = super::super::volume::point_triangle_distance2(point, face);
                (side * n.z > TOLERANCE && distance <= reach.powi(2)).then_some((i, n, distance))
            })
            .collect();
        let mut pending = Vec::new();
        let mut normals = Vec::new();
        for (index, (_, normal, distance)) in candidates.iter().enumerate() {
            if *distance <= TOLERANCE.powi(2) {
                pending.push(index);
                normals.push(*normal);
            }
        }
        let mut faces = HashSet::new();
        let mut planes = Vec::new();
        if pending.is_empty() {
            return Self {
                center,
                faces,
                planes,
            };
        }

        // A terminal cap can touch adjacent facets of a curved surface.
        // Traverse only shared local edges so nearby separate shells cannot
        // be treated as part of the selected contact.
        let key = |p: Point| p.map(|x| if x == 0. { 0 } else { x.to_bits() });
        let edges = |face: Face| {
            (0..3).filter_map(move |i| {
                let a = face[i];
                let b = face[(i + 1) % 3];
                let delta = Point3::from(b) - Point3::from(a);
                let from_a = center - Point3::from(a);
                let t = (from_a.dot(&delta) / delta.norm_squared()).clamp(0., 1.);
                let mut edge = [key(a), key(b)];
                edge.sort_unstable();
                ((from_a - t * delta).norm_squared() <= reach.powi(2)).then_some(edge)
            })
        };
        let mut adjacency: HashMap<_, Vec<_>> = HashMap::new();
        for (index, &(i, normal, _)) in candidates.iter().enumerate() {
            if normals.iter().any(|n| n.dot(&normal) > 0.) {
                for edge in edges(surface.model[i]) {
                    adjacency.entry(edge).or_default().push(index);
                }
            }
        }
        while let Some(index) = pending.pop() {
            let (i, normal, _) = candidates[index];
            let face = &surface.model[i];
            if faces.insert(std::ptr::from_ref(face)) {
                planes.push((Point3::from(face[0]), normal));
                for edge in edges(*face) {
                    if let Some(neighbors) = adjacency.remove(&edge) {
                        pending.extend(neighbors);
                    }
                }
            }
        }
        Self {
            center,
            faces,
            planes,
        }
    }

    fn owns(&self, face: &Face) -> bool {
        self.faces.contains(&std::ptr::from_ref(face))
    }

    fn outward(&self, face: &Face, a: Ring, b: Ring) -> bool {
        if !self.owns(face) {
            return false;
        }
        let n = Vector3::from(normal(face)).normalize();
        [a, b].iter().all(|ring| {
            n.dot(&(Point3::from(ring.center) - Point3::from(face[0])))
                >= n.x.hypot(n.y) * ring.radius - TOLERANCE
        })
    }

    fn tip_start(&self, radius: f64) -> f64 {
        self.planes
            .iter()
            .map(|(p, n)| {
                self.center.z + (n.x.hypot(n.y) * radius - n.dot(&(self.center - p))) / n.z
            })
            .fold(self.center.z, f64::min)
    }
}

pub(super) fn find(
    surface: &Surface,
    floor: f64,
    opts: &Resin,
    contact: &Contact,
    shaft: f64,
) -> Option<Route> {
    let [tx, ty, tz] = contact.position;
    let top = ContactPatch::new(
        surface,
        contact.position,
        -1.,
        2. * contact.tip + opts.penetration,
    );
    if top.faces.is_empty() {
        return None;
    }
    // End the taper where the contact-width shaft first touches the local
    // plane. Only this narrow terminal section can enter the selected surface.
    let tip_start = top.tip_start(contact.tip);
    let tip = Ring {
        center: [tx, ty, tip_start],
        radius: contact.tip,
    };
    let apex = Ring {
        center: [tx, ty, tz + opts.penetration],
        radius: contact.tip,
    };
    if !clear(surface, tip, apex, 0., |face, _| top.owns(face)) {
        return None;
    }
    let floor_route = Route::new([tx, ty, floor], floor, opts, contact, shaft);
    let try_axis = |x: f64, y: f64| {
        // A sloped underside can lie below the contact at the shifted XY
        // position while still lying safely above the vertical stem.
        let (base, _, _) = surface.ground(x, y, floor_route.shoulder + 0.01, floor);
        if tz - base <= 0.01 || (opts.build_plate_only && base > floor) {
            return None;
        }
        let lower =
            (base > floor).then(|| ContactPatch::new(surface, [x, y, base], 1., 2. * shaft));
        if lower.as_ref().is_some_and(|patch| patch.faces.is_empty()) {
            return None;
        }
        let mut route = Route::new([x, y, base], floor, opts, contact, shaft);
        route.tip_start = tip_start;
        if route.shoulder >= tip_start - 0.01
            || (x - tx).hypot(y - ty) > tip_start - route.shoulder + TOLERANCE
        {
            return None;
        }

        let lower_shape = contact.lower.as_ref().unwrap_or(&opts.lower_contact);
        let mut contacts_clear = true;
        let foot_profile =
            if lower.is_some() && lower_shape.lower_contact_shape != LowerContactShape::Legacy {
                lower_shape.profiles(
                    surface,
                    route.base,
                    route.rim,
                    floor,
                    shaft,
                    |center, profile| {
                        let patch = ContactPatch::new(
                            surface,
                            center,
                            1.,
                            lower_shape.lower_contact_diameter + lower_shape.lower_contact_depth,
                        );
                        contacts_clear &= !patch.faces.is_empty()
                            && profile.windows(2).all(|pair| {
                                let ring = |(z, radius)| Ring {
                                    center: [center[0], center[1], z],
                                    radius,
                                };
                                clear(surface, ring(pair[0]), ring(pair[1]), 0., |face, _| {
                                    patch.owns(face)
                                })
                            });
                    },
                )
            } else {
                (base, route.foot)
            };
        let [foot, foot_top, stem, shoulder, _, _] = route.rings(contact, shaft, foot_profile);
        let at_base = |face: &Face, max: Point| {
            if let Some(patch) = &lower {
                patch.owns(face)
            } else {
                max[2] <= floor + TOLERANCE
            }
        };
        if !contacts_clear
            || surface.inside(x, y, (stem.center[2] + shoulder.center[2]) * 0.5)
            || !clear(
                surface,
                stem,
                shoulder,
                (opts.support_clearance - TOLERANCE).max(0.),
                |_, _| false,
            )
            || !clear(surface, foot, foot_top, 0., at_base)
            || !clear(surface, foot_top, stem, 0., at_base)
            || !clear(surface, shoulder, tip, 0., |face, _| {
                top.outward(face, shoulder, tip)
            })
        {
            return None;
        }
        Some(route)
    };
    if let Some(route) = try_axis(tx, ty) {
        return Some(route);
    }
    // No taper can shift farther horizontally than its vertical rise.
    let limit = opts
        .max_tip_offset
        .min(opts.head_width.unwrap_or(1. + opts.penetration));
    let steps = (limit / 0.1).ceil().min(64.) as usize;
    for step in 1..=steps {
        let distance = limit * step as f64 / steps as f64;
        for side in 0..32 {
            let angle = std::f64::consts::TAU * side as f64 / 32.;
            let (sin, cos) = angle.sin_cos();
            if let Some(route) = try_axis(tx + distance * cos, ty + distance * sin) {
                return Some(route);
            }
        }
    }
    None
}
