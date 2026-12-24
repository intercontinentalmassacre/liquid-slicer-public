//! Explicit connections between straight supports, resolved against the built shafts.
use super::{
    Face, Point, Point3, RingSpan, SIDES, SupportMesh, Surface, Vector3, bin, bounds, normal, segment,
};
use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use std::{fs::File, path::Path};

#[derive(Clone, Copy)]
pub(super) struct Stem {
    pub axis: [Point; 2],
    pub radius: f64,
}

#[derive(Deserialize)]
struct Attachment(usize, f64);

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Link {
    Branch {
        source: Point,
        target: Attachment,
        contact_diameter: Option<f64>,
    },
    Brace {
        source: Attachment,
        target: Attachment,
    },
}

fn interpolate(a: Point, b: Point, t: f64) -> Point {
    std::array::from_fn(|i| a[i] + (b[i] - a[i]) * t)
}

fn anchor(stems: &[Option<Stem>], at: Attachment) -> Result<(Point, f64)> {
    ensure!(
        (0.05..=0.95).contains(&at.1),
        "Некорректная высота крепления"
    );
    let Stem {
        axis: [a, b],
        radius,
    } = stems
        .get(at.0)
        .and_then(|s| *s)
        .context("Стойка для крепления недоступна")?;
    Ok((interpolate(a, b, at.1), radius))
}

fn contact_normal(surface: &Surface, a: Point, b: Point) -> Option<Vector3<f64>> {
    let direction = Point3::from(b) - Point3::from(a);
    surface
        .buckets
        .get(&(bin(a[0]), bin(a[1])))
        .into_iter()
        .flatten()
        .find_map(|&i| {
            let face = surface.model[i];
            let n = Vector3::from(normal(&face)).try_normalize(0.)?;
            (super::super::volume::point_triangle_distance2(a, face) <= 1e-8
                && n.dot(&direction) > 0.)
                .then_some(n)
        })
}

fn branch_clear(surface: &Surface, source: Point, normal: Vector3<f64>, faces: &[Face]) -> bool {
    let origin = Point3::from(source);
    // Each segment panel has two wall triangles followed by the two end caps.
    let span = RingSpan(std::array::from_fn(|i| {
        let panel = &faces[4 * (i % SIDES)..];
        let p = if i < SIDES { panel[0][0] } else { panel[1][2] };
        Point3::from(Point3::from(p) - origin)
    }));
    let [min, max] = bounds(faces);
    surface.shape_clear(&span, source, min, max, |face, _| {
        // The tip may embed behind the contact plane, across neighboring facets.
        face.iter()
            .all(|p| normal.dot(&(Point3::from(*p) - origin)) <= 1e-4)
    })
}

pub(super) fn add(
    path: &Path,
    output: &mut SupportMesh,
    stems: &[Option<Stem>],
    surface: &Surface,
    shaft: f64,
    tip: f64,
    penetration: f64,
) -> Result<()> {
    let links: Vec<Link> = serde_json::from_reader(File::open(path)?)?;
    ensure!(links.len() <= 2000, "Допустимо не более 2000 ручных связей");
    for (i, link) in links.into_iter().enumerate() {
        let build = |out: &mut SupportMesh| -> Result<()> {
            let (a, b, radius, branch_tip) = match link {
                Link::Branch {
                    source,
                    target,
                    contact_diameter,
                } => {
                    let branch_tip = if let Some(diameter) = contact_diameter {
                        ensure!(
                            (0.1..=2.).contains(&diameter) && diameter <= shaft * 2.,
                            "Диаметр контакта ветви должен быть от 0,1 до 2 мм и не больше диаметра стойки"
                        );
                        diameter / 2.
                    } else {
                        tip.min(shaft * 0.5)
                    };
                    let (target, radius) = anchor(stems, target)?;
                    (source, target, radius * 0.5, Some(branch_tip))
                }
                Link::Brace { source, target } => {
                    ensure!(source.0 != target.0, "Выберите разные стойки");
                    let (source, source_radius) = anchor(stems, source)?;
                    let (target, target_radius) = anchor(stems, target)?;
                    (source, target, source_radius.min(target_radius) * 0.5, None)
                }
            };
            ensure!(
                a.iter().chain(b.iter()).all(|n| n.is_finite()),
                "Некорректное крепление"
            );
            let length = (0..3).map(|i| (b[i] - a[i]).powi(2)).sum::<f64>().sqrt();
            ensure!(length > radius * 2.5, "Крепления слишком близко");
            if let Some(tip) = branch_tip {
                ensure!(
                    a[2] > b[2] + 0.01,
                    "От контакта ветвь должна спускаться к стойке"
                );
                let normal = contact_normal(surface, a, b)
                    .context("Ветвь должна выходить из поверхности модели")?;
                let test_start = interpolate(a, b, radius * 2. / length);
                let contact = interpolate(a, b, -penetration / length);
                let start = out.faces.len();
                segment(&mut out.faces, contact, tip, b, radius);
                ensure!(
                    surface.capsule_clear(test_start, b, radius)
                        && branch_clear(surface, a, normal, &out.faces[start..]),
                    "Связь проходит через модель"
                );
                out.mark_upper(start);
            } else {
                ensure!(
                    surface.capsule_clear(a, b, radius),
                    "Связь проходит через модель"
                );
                segment(&mut out.faces, a, radius, b, radius);
            }
            Ok(())
        };
        build(output).with_context(|| format!("Ручная связь №{}", i + 1))?;
    }
    Ok(())
}
