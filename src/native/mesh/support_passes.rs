// SPDX-License-Identifier: AGPL-3.0-only
use super::{
    Contact, Face, Point, SupportMesh, Surface, island_minima, overhang_points_at, pillar_route,
    raft_layout, report_contacts, support_geometry, support_spacing, tree_contact_head,
};
use crate::{RaftStyle, Resin, SupportStyle, native::PartSettings};
use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use std::{collections::HashMap, fs::File, io::BufReader, ops::Range, path::Path};

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Target {
    Overhangs,
    Islands,
    Both,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Pass {
    target: Target,
    density: i32,
    diameter: f64,
    angle: Option<f64>,
    support_style: Option<SupportStyle>,
    build_plate_only: Option<bool>,
    pillar_diameter: Option<f64>,
    support_clearance: Option<f64>,
    max_tip_offset: Option<f64>,
    penetration: Option<f64>,
    base_diameter: Option<f64>,
    #[serde(default, deserialize_with = "present_optional")]
    base_height: Option<Option<f64>>,
    #[serde(default, deserialize_with = "present_optional")]
    head_width: Option<Option<f64>>,
    bracing: Option<bool>,
}

fn present_optional<'de, D: serde::Deserializer<'de>>(
    value: D,
) -> Result<Option<Option<f64>>, D::Error> {
    Option::<f64>::deserialize(value).map(Some)
}

#[derive(PartialEq)]
struct Geometry {
    style: SupportStyle,
    plate_only: bool,
    shaft: f64,
    clearance: f64,
    tip_offset: f64,
    penetration: f64,
    base_diameter: f64,
    base_height: Option<f64>,
    head_width: Option<f64>,
    bracing: bool,
}

impl Geometry {
    fn resolve(pass: &Pass, opts: &Resin) -> Self {
        Self {
            style: pass.support_style.unwrap_or(opts.support_style),
            plate_only: pass.build_plate_only.unwrap_or(opts.build_plate_only),
            shaft: pass.pillar_diameter.unwrap_or(opts.pillar_diameter),
            clearance: pass.support_clearance.unwrap_or(opts.support_clearance),
            tip_offset: pass.max_tip_offset.unwrap_or(opts.max_tip_offset),
            penetration: pass.penetration.unwrap_or(opts.penetration),
            base_diameter: pass.base_diameter.unwrap_or(opts.base_diameter),
            base_height: pass.base_height.unwrap_or(opts.base_height),
            head_width: pass.head_width.unwrap_or(opts.head_width),
            bracing: pass.bracing.unwrap_or(opts.bracing),
        }
    }

    fn apply(&self, opts: &Resin) -> Resin {
        Resin {
            support_style: self.style,
            build_plate_only: self.plate_only,
            pillar_diameter: self.shaft,
            support_clearance: self.clearance,
            max_tip_offset: self.tip_offset,
            penetration: self.penetration,
            base_diameter: self.base_diameter,
            base_height: self.base_height,
            head_width: self.head_width,
            bracing: self.bracing,
            ..opts.clone()
        }
    }
}

pub(super) fn read(path: &Path, opts: &Resin) -> Result<Vec<Pass>> {
    let passes: Vec<Pass> = serde_json::from_reader(BufReader::new(File::open(path)?))
        .context("Неверный список проходов автоподдержек")?;
    for (index, pass) in passes.iter().enumerate() {
        let geom = Geometry::resolve(pass, opts);
        ensure!(
            (1..=10000).contains(&pass.density)
                && (0.1..=2.).contains(&pass.diameter)
                && pass.diameter <= geom.shaft
                && (0.1..=15.).contains(&geom.shaft)
                && (0.0..=30.).contains(&geom.clearance)
                && (0.0..=30.).contains(&geom.tip_offset)
                && (0.0..=5.).contains(&geom.penetration)
                && (0.0..=30.).contains(&geom.base_diameter)
                && geom.base_height.is_none_or(|v| (0.0..=30.).contains(&v))
                && geom.head_width.is_none_or(|v| {
                    (0.0..=20.).contains(&v) && (geom.style == SupportStyle::Pillar || v > 0.01)
                })
                && pass.angle.is_none_or(|v| (0.0..=90.).contains(&v)),
            "Проход {}: проверьте плотность, угол и размеры опоры",
            index + 1
        );
    }
    Ok(passes)
}

pub(super) fn build(
    model: &[Face],
    parts: &[Range<usize>],
    settings: &[PartSettings],
    opts: &Resin,
    surface: &Surface,
    floor: f64,
    support_floor: f64,
    passes: &[Pass],
) -> Result<SupportMesh> {
    // Compatible passes share a bracing network and accumulate raft feet.
    let mut groups: Vec<(Geometry, Vec<Contact>)> = Vec::new();
    let cell_size = passes
        .iter()
        .map(|p| Geometry::resolve(p, opts).shaft)
        .fold(0., f64::max);
    let cell = |p: Point| p.map(|v| (v / cell_size).floor() as i64);
    for (owner, (range, overrides)) in parts.iter().zip(settings).enumerate() {
        let faces = &model[range.clone()];
        let origin = raft_layout::support_origin(opts, faces);
        let mut previous = HashMap::new();
        let mut minima = None;
        for pass in passes {
            let geom = Geometry::resolve(pass, opts);
            let spacing =
                support_spacing(overrides.density.unwrap_or(pass.density), geom.shaft / 2.);
            let tip = overrides.diameter.unwrap_or(pass.diameter) / 2.;
            ensure!(
                2. * tip <= geom.shaft,
                "Диаметр контакта детали превышает диаметр стойки прохода"
            );
            let mut samples = if matches!(pass.target, Target::Overhangs | Target::Both) {
                overhang_points_at(faces, spacing, pass.angle.unwrap_or(45.), origin)
            } else {
                Vec::new()
            };
            if matches!(pass.target, Target::Islands | Target::Both) {
                for &(face, p) in minima.get_or_insert_with(|| island_minima(faces)).iter() {
                    if !samples.iter().any(|(_, q)| {
                        (p[2] - q[2]).abs() < 0.01 && (p[0] - q[0]).hypot(p[1] - q[1]) < spacing
                    }) {
                        samples.push((face, p));
                    }
                }
            }
            let (geom, group) = match groups.iter().position(|(existing, _)| *existing == geom) {
                Some(index) => &mut groups[index],
                None => groups.push_mut((geom, Vec::new())),
            };
            let start = group.len();
            let routed = (geom.style == SupportStyle::Pillar
                && (geom.clearance > 0. || geom.tip_offset > 0.))
                .then(|| geom.apply(opts));
            for (face, p) in samples {
                if already_covered(&previous, cell(p), p, geom.shaft) {
                    continue;
                }
                if routed.is_none() {
                    let (base, _, _) = surface.ground(p[0], p[1], p[2], support_floor);
                    if p[2] - base <= 0.01 || (geom.plate_only && base != support_floor) {
                        continue;
                    }
                    // A tree contact that cannot form a head must leave room for later passes.
                    if geom.style == SupportStyle::Tree
                        && tree_contact_head(
                            p[2],
                            base,
                            if base == support_floor { geom.base_height } else { None },
                            geom.head_width,
                            geom.penetration,
                        )
                        .is_none()
                    {
                        continue;
                    }
                }
                let mut contact = Contact {
                    raft_unit: raft_layout::unit(opts, owner),
                    face: Some(range.start + face),
                    position: p,
                    lower: None,
                    tip,
                    shaft: None,
                    route: None,
                };
                if let Some(opts) = &routed {
                    let Some(route) =
                        pillar_route::find(surface, support_floor, opts, &contact, geom.shaft / 2.)
                    else {
                        continue;
                    };
                    contact.route = Some(route);
                }
                group.push(contact);
            }
            for contact in &group[start..] {
                previous
                    .entry(cell(contact.position))
                    .or_insert_with(Vec::new)
                    .push((contact.position, geom.shaft));
            }
        }
    }
    let mut roots = Vec::new();
    let mut out = SupportMesh::new(opts.support_view_report.is_some());
    let mut reports = Vec::new();
    for (geom, points) in groups {
        if points.is_empty() {
            continue;
        }
        let mut used = vec![false; points.len()];
        out.extend(support_geometry(
            surface,
            support_floor,
            &geom.apply(opts),
            &points,
            &mut used,
            &mut roots,
        )?);
        reports.push((points, used));
    }
    if opts.raft_style != RaftStyle::None {
        out.faces
            .extend(raft_layout::build(floor, opts, &roots, model, parts)?);
    }
    ensure!(
        !out.faces.is_empty() || opts.raft_report.is_some() || opts.elevation == 0.,
        "Нет доступных опор"
    );
    let report: Vec<_> = reports
        .iter()
        .map(|(p, u)| (p.as_slice(), u.as_slice()))
        .collect();
    report_contacts(opts, &report, true)?;
    Ok(out)
}

fn already_covered(
    bins: &HashMap<[i64; 3], Vec<(Point, f64)>>,
    [x, y, z]: [i64; 3],
    point: Point,
    shaft: f64,
) -> bool {
    for dx in -1..=1 {
        for dy in -1..=1 {
            for dz in -1..=1 {
                if let Some(neighbors) = bins.get(&[x + dx, y + dy, z + dz]) {
                    for (q, previous_shaft) in neighbors {
                        let d2: f64 = point.iter().zip(q).map(|(a, b)| (a - b).powi(2)).sum();
                        if d2 <= ((shaft + previous_shaft) / 2.).powi(2) {
                            return true;
                        }
                    }
                }
            }
        }
    }
    false
}
