// SPDX-License-Identifier: AGPL-3.0-only
use super::*;
use crate::StemDimensions;
use parry3d_f64::{bounding_volume::Aabb, query::details::intersection_test_aabb_triangle};

const AUTO_PORT_HEIGHT: f64 = 2.4;
const MIN_SAVING_MM3: f64 = 100.; // 0.1 mL

pub(super) struct Stem {
    faces: Range<usize>,
    x: f64,
    y: f64,
    bottom: f64,
    top: f64,
    radius: f64,
    bore: f64,
    port_size: Option<f64>,
    port_height: f64,
    roof_height: f64,
    transition: f64,
    fork_bevel: bool,
}

impl Stem {
    pub(super) fn collect(
        stems: &mut Vec<Self>,
        faces: Range<usize>,
        foot: Point,
        shoulder: f64,
        radius: f64,
        dimensions: &StemDimensions,
        fork_bevel: bool,
    ) {
        let bore = radius - dimensions.stem_wall.unwrap_or(radius * 0.5);
        let mut port_height = dimensions.stem_drain_size.unwrap_or(AUTO_PORT_HEIGHT);
        if radius * 2. < dimensions.stem_min_diameter.unwrap_or(6.)
            || bore < 0.1
            || dimensions
                .stem_drain_size
                .is_some_and(|width| width > 2. * bore)
        {
            return;
        }
        let gap = 1.;
        let mut cap = bore;
        let mut roof_height = if fork_bevel { radius + bore } else { bore };
        let mut transition = radius + 1.;
        let length = shoulder - foot[2];
        if length < 2. * (cap + port_height + transition) + roof_height + gap {
            if !fork_bevel {
                return;
            }
            // A wide core needs no equally thick plug at either end. The
            // caller already reserves the curved junction and the whole foot.
            let wall = radius - bore;
            cap = cap.min(wall);
            roof_height = radius;
            let per_window = (length - 2. * cap - roof_height - gap) * 0.5;
            let max_height = per_window - wall;
            if port_height > max_height {
                if dimensions.stem_drain_size.is_some() || max_height < 0.5 {
                    return;
                }
                port_height = max_height;
            }
            transition = transition.min(per_window - port_height);
        }
        let bottom = foot[2] + cap;
        let top = shoulder - cap;
        let straight = top - bottom - roof_height;
        let polygon_area =
            0.5 * SIDES as f64 * (std::f64::consts::TAU / SIDES as f64).sin() * bore.powi(2);
        if dimensions.stem_min_diameter.is_some() || polygon_area * straight >= MIN_SAVING_MM3 {
            stems.push(Self {
                faces,
                x: foot[0],
                y: foot[1],
                bottom,
                top,
                radius,
                bore,
                port_size: dimensions.stem_drain_size,
                port_height,
                roof_height,
                transition,
                fork_bevel,
            });
        }
    }

    // Check the generated shell: smoothing a short tree can move its axis
    // away from the routing knots. Only bore a genuinely cylindrical span.
    fn is_straight(&self, shell: &[Face]) -> bool {
        shell
            .iter()
            .filter(|f| {
                !f.iter().all(|p| p[2] <= self.bottom) && !f.iter().all(|p| p[2] >= self.top)
            })
            .all(|face| {
                face.iter().all(|p| {
                    ((p[0] - self.x).hypot(p[1] - self.y) - self.radius).abs() < 0.025 * self.radius
                })
            })
    }

    // Extend the selected arc radially to form a wide side slot in the same
    // connected cutting volume as the bore, including its very first layer.
    fn ring(&self, z: f64, bore: f64, port: Option<usize>) -> BranchRing {
        std::array::from_fn(|i| {
            let mut p = ring_point(self.x, self.y, (z, bore), i);
            if let Some(index) = port {
                if let Some(width) = self.port_size {
                    // The flat side faces keep the selected width all the way to the
                    // exterior. The remaining vertices follow the circular core.
                    let offset = (i + SIDES - index) % SIDES;
                    let steps = offset.min(SIDES - offset);
                    let half = width * 0.5;
                    let mouth_angle = (half / bore).asin();
                    let (forward, side) = if steps < 4 {
                        (self.radius + 1., half * steps as f64 / 3.)
                    } else {
                        let t = (steps - 4) as f64 / (SIDES / 2 - 4) as f64;
                        let angle = mouth_angle + (std::f64::consts::PI - mouth_angle) * t;
                        (bore * angle.cos(), bore * angle.sin())
                    };
                    let side = if offset > SIDES / 2 { -side } else { side };
                    let (dx, dy) = match index / (SIDES / 4) {
                        0 => (forward, side),
                        1 => (-side, forward),
                        2 => (-forward, -side),
                        _ => (side, -forward),
                    };
                    return [self.x + dx, self.y + dy, z];
                }
                let d = index.abs_diff(i);
                if d.min(SIDES - d) <= 3 {
                    let (dy, dx) = (std::f64::consts::TAU * index as f64 / SIDES as f64).sin_cos();
                    let extend = self.radius + 1. - ((p[0] - self.x) * dx + (p[1] - self.y) * dy);
                    p[0] += dx * extend;
                    p[1] += dy * extend;
                }
            }
            p
        })
    }

    fn cutter(&self, low_port: usize, high_port: usize) -> Vec<Face> {
        let bore = self.bore;
        let roof = self.top - self.roof_height;
        let taper = self.transition;
        let height = self.port_height;
        let mut rings = vec![
            self.ring(self.bottom, bore, Some(low_port)),
            self.ring(self.bottom + height, bore, Some(low_port)),
            self.ring(self.bottom + height + taper, bore, None),
            self.ring(roof - height - taper, bore, None),
            self.ring(roof - height, bore, Some(high_port)),
            self.ring(roof, bore, Some(high_port)),
        ];
        let mut end = [self.x, self.y, self.top];
        if self.fork_bevel {
            // Fade the side slot back into the bore before ending the bore
            // itself. The last quarter of the bevel has a continuous outer wall.
            let direction = ring_point(0., 0., (0., 1.), high_port);
            end[0] += 0.6 * bore * direction[0];
            end[1] += 0.6 * bore * direction[1];
            let open = *rings.last().unwrap();
            // Keep the inner target narrower than the mouth so the lips
            // converge even when the selected drain is narrower than the bore.
            let half_width = self.port_size.map_or(bore, |w| 0.5 * w);
            let core = self.ring(roof, 0.5 * half_width, None);
            let radial_axis = (high_port / (SIDES / 4)) % 2;
            for t in [0.15_f64, 0.3, 0.45, 0.55, 0.65, 0.75, 0.9, 0.97, 0.995] {
                let scale = (1. - t * t).sqrt();
                // Bring the lips together before retracting the nose through
                // the surface, so the outside groove also ends in a bevel.
                let radial = ((t - 0.35) / 0.4).clamp(0., 1.);
                let reach = (1. - radial).powi(2) * (1. + 2. * radial);
                let width = (1. - (t / 0.75).min(1.)).powi(2);
                rings.push(std::array::from_fn(|i| {
                    let coordinate = |axis: usize| {
                        let blend = if axis == radial_axis { reach } else { width };
                        let rim = core[i][axis] + blend * (open[i][axis] - core[i][axis]);
                        end[axis] + scale * (rim - end[axis])
                    };
                    [coordinate(0), coordinate(1), roof + self.roof_height * t]
                }));
            }
        } else {
            rings.push(self.ring(self.top, bore.min(0.2), None));
        }
        pipe_mesh(&rings, [self.x, self.y, self.bottom], end, None)
    }

    fn cut(
        &self,
        supports: &Surface,
        model: &Surface,
        upper: Option<&[bool]>,
    ) -> Result<Option<SupportMesh>> {
        let shell = &supports.model[self.faces.clone()];
        if !self.is_straight(shell) {
            return Ok(None);
        }
        let bore = self.bore;
        let clear = |min, max| {
            box_clear(supports, min, max, &self.faces) && box_clear(model, min, max, &(0..0))
        };
        if !clear(
            [self.x - bore, self.y - bore, self.bottom],
            [self.x + bore, self.y + bore, self.top],
        ) {
            return Ok(None);
        }
        let find_port = |z0, z1, first| {
            (0..4).map(|i| (first + i) % 4).find(|&side| {
                let mut min = [self.x - bore, self.y - bore, z0];
                let mut max = [self.x + bore, self.y + bore, z1];
                let axis = side % 2;
                let reach = self.radius + 2.; // includes space outside the mouth
                let center = [self.x, self.y][axis];
                if side < 2 {
                    max[axis] = center + reach;
                } else {
                    min[axis] = center - reach;
                }
                clear(min, max)
            })
        };
        let span = self.port_height + self.transition;
        let Some(low) = find_port(self.bottom, self.bottom + span, 0usize) else {
            return Ok(None);
        };
        let Some(high) = find_port(self.top - self.roof_height - span, self.top, (low + 2) % 4)
        else {
            return Ok(None);
        };
        let cutter = self.cutter(low * SIDES / 4, high * SIDES / 4);
        let result = compute_boolean(
            &solid_from_faces(shell, upper)?,
            &solid_from_faces(&cutter, upper.map(|_| &[][..]))?,
            OpType::Subtract,
        )
        .map_err(anyhow::Error::msg)?;
        Ok(Some(faces_from_solid(&result, upper.is_some())))
    }
}

// Includes the case where an entire query box lies inside another closed
// solid. Signed crossings also work when several independent supports overlap.
fn box_clear(surface: &Surface, min: Point, max: Point, ignore: &Range<usize>) -> bool {
    let aabb = Aabb::new(Point3::from(min), Point3::from(max));
    for row in bin(min[1])..=bin(max[1]) {
        for col in bin(min[0])..=bin(max[0]) {
            for &i in surface.buckets.get(&(col, row)).into_iter().flatten() {
                if ignore.contains(&i) {
                    continue;
                }
                let face = &surface.model[i];
                if face.iter().all(|p| p[2] < min[2]) || face.iter().all(|p| p[2] > max[2]) {
                    continue;
                }
                let [a, b, c] = face.map(Point3::from);
                if intersection_test_aabb_triangle(&aabb, &Triangle::new(a, b, c)) {
                    return false;
                }
            }
        }
    }
    let p = aabb.center();
    let winding: i32 = surface
        .buckets
        .get(&(bin(p.x), bin(p.y)))
        .into_iter()
        .flatten()
        .filter(|i| !ignore.contains(i))
        .map(|&i| &surface.model[i])
        .filter(|f| crosses_above(f, p.x, p.y, p.z))
        .map(|f| normal(f)[2].signum() as i32)
        .sum();
    winding == 0
}

pub(super) fn apply(mesh: SupportMesh, stems: &[Stem], model: &Surface) -> Result<SupportMesh> {
    if stems.is_empty() {
        return Ok(mesh);
    }
    let supports = Surface::new(&mesh.faces);
    let mut output = SupportMesh::new(mesh.upper.is_some());
    let copy_unmodified = |out: &mut SupportMesh, range: Range<usize>| {
        if let (Some(out_tags), Some(tags)) = (&mut out.upper, &mesh.upper) {
            out_tags.resize(out.faces.len(), false);
            out_tags.extend_from_slice(&tags[range.start.min(tags.len())..range.end.min(tags.len())]);
        }
        out.faces.extend_from_slice(&mesh.faces[range]);
    };
    let mut copied = 0;
    for stem in stems {
        let upper = mesh
            .upper
            .as_deref()
            .map(|tags| &tags[stem.faces.start.min(tags.len())..stem.faces.end.min(tags.len())]);
        if let Some(cut) = stem.cut(&supports, model, upper)? {
            copy_unmodified(&mut output, copied..stem.faces.start);
            output.extend(cut);
            copied = stem.faces.end;
        }
    }
    if copied == 0 {
        return Ok(mesh);
    }
    copy_unmodified(&mut output, copied..mesh.faces.len());
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manual_threshold_and_dimensions_apply_to_each_trunk() {
        let options = StemDimensions {
            stem_min_diameter: Some(4.),
            stem_wall: Some(1.),
            stem_drain_size: Some(2.),
        };
        let eligible = |radius, options: &StemDimensions| {
            let mut stems = Vec::new();
            Stem::collect(&mut stems, 0..0, [0.; 3], 30., radius, options, true);
            stems.len() == 1
        };
        // Inclusive threshold, even below the default minimum resin saving.
        assert!(eligible(2., &options));
        assert!(!eligible(1.99, &options));
        assert!(!eligible(
            2.,
            &StemDimensions {
                stem_wall: Some(2.),
                ..options
            }
        ));
        assert!(!eligible(
            2.,
            &StemDimensions {
                stem_drain_size: Some(2.1),
                ..options
            }
        ));
    }

    #[test]
    fn compact_windows_fit_the_straight_span_without_resizing_manual_drains() {
        let make = |size| {
            let mut stems = Vec::new();
            let dims = StemDimensions {
                stem_min_diameter: Some(1.),
                stem_wall: Some(0.35),
                stem_drain_size: size,
            };
            Stem::collect(&mut stems, 0..0, [0.; 3], 6.5, 2.5, &dims, true);
            stems
        };
        let auto = make(None);
        assert!((0.5..AUTO_PORT_HEIGHT).contains(&auto[0].port_height));
        assert_eq!(make(Some(0.3))[0].port_height, 0.3);
        assert!(make(Some(2.)).is_empty());
    }

    #[test]
    fn ports_turn_away_from_obstacles_or_leave_the_stem_solid() {
        let mut stem_faces = Vec::new();
        cone(&mut stem_faces, 0., 0., &[(0., 4.), (40., 4.)], true, true);
        let mut stems = Vec::new();
        Stem::collect(
            &mut stems,
            0..stem_faces.len(),
            [0.; 3],
            40.,
            4.,
            &StemDimensions::default(),
            false,
        );
        let stem = &stems[0];
        let mut walls = Vec::new();
        for (i, (x, y)) in [(5., 0.), (0., 5.), (-5., 0.), (0., -5.)]
            .into_iter()
            .enumerate()
        {
            box_mesh(&mut walls, x - 0.2, x + 0.2, y - 0.2, y + 0.2, 2.1, 4.);
            // Test both model obstructions and neighboring supports/rails.
            for other_support in [false, true] {
                let mut supports = stem_faces.clone();
                let model = if other_support {
                    supports.extend_from_slice(&walls);
                    &[][..]
                } else {
                    walls.as_slice()
                };
                let cut = stem
                    .cut(&Surface::new(&supports), &Surface::new(model), None)
                    .unwrap();
                if i == 3 {
                    assert!(cut.is_none());
                } else {
                    let cut = cut.unwrap();
                    let result = Surface::new(&cut.faces);
                    assert!(result.inside(3., 0.01, 2.5));
                    let dir = [[0., 1.], [-1., 0.], [0., -1.]][i];
                    assert!(!result.inside(dir[0] * 3. + 0.01, dir[1] * 3. + 0.01, 2.5));
                }
            }
        }
    }
}
