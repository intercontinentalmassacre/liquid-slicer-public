//! Wrap a planar closed profile against the exact facets of the cylinder primitive.
use anyhow::{Result, ensure};
use serde::Deserialize;
use std::{
    collections::HashMap,
    f64::consts::TAU,
    io::{self, Read},
};

#[derive(Deserialize)]
struct Input {
    vertices: Vec<[f64; 3]>,
    faces: Vec<[u32; 3]>,
    radius: f64,
    angle: f64,
    direction: f64,
    low: f64,
    high: f64,
    center: [f64; 3],
    axis: [f64; 3],
    u_axis: [f64; 3],
    v_axis: [f64; 3],
    axial_origin: f64,
    axis_sign: f64,
    radial_sign: f64,
    step_angle: f64,
}

pub fn run() -> Result<()> {
    let input: Input = serde_json::from_reader(io::stdin().lock().take(32 * 1024 * 1024))?;
    ensure!(
        input.radius.is_finite()
            && input.radius > 0.
            && input.vertices.len() <= 250000
            && input.faces.len() <= 250000,
        "Invalid wrap input"
    );
    let mut points = input.vertices;
    let mut faces = input.faces;
    let step = TAU / crate::solid_primitive::SECTIONS as f64;
    let mut midpoints: HashMap<(u32, u32), u32> = HashMap::new();
    loop {
        let mut next = Vec::new();
        let mut changed = false;
        for [a, b, c] in faces {
            let mut selected = None;
            let mut longest = input.radius * input.step_angle;
            for (i, j, k) in [(a, b, c), (b, c, a), (c, a, b)] {
                ensure!(
                    (i as usize) < points.len() && (j as usize) < points.len(),
                    "Invalid wrap face"
                );
                let span = (points[i as usize][1] - points[j as usize][1]).abs();
                if span > longest {
                    longest = span;
                    selected = Some((i, j, k, 0.5));
                }
            }
            if let Some((i, j, k, t)) = selected {
                let key = (i.min(j), i.max(j));
                let m = if let Some(&m) = midpoints.get(&key) {
                    m
                } else {
                    let p = points[i as usize];
                    let q = points[j as usize];
                    let m = points.len() as u32;
                    points.push(std::array::from_fn(|axis| {
                        p[axis] + t * (q[axis] - p[axis])
                    }));
                    midpoints.insert(key, m);
                    m
                };
                next.push([i, m, k]);
                next.push([m, j, k]);
                changed = true;
            } else {
                next.push([a, b, c]);
            }
            ensure!(
                next.len() <= 250000,
                "Профиль обёртки слишком сложен для построения."
            );
        }
        faces = next;
        if !changed {
            break;
        }
    }
    let mut vertices = Vec::with_capacity(points.len());
    for p in points {
        let angle = input.angle + input.direction * p[1] / input.radius;
        let mid = (angle / step).floor() * step + step / 2.;
        let facet_radius = input.radius * (step / 2.).cos() / (angle - mid).cos();
        let r = facet_radius + input.low + p[2] * (input.high - input.low);
        ensure!(
            r > 0. && r.is_finite(),
            "Глубина обёртки достигает оси цилиндра."
        );
        vertices.push(std::array::from_fn(|i| {
            input.center[i]
                + input.axis[i] * (input.axial_origin + p[0] * input.axis_sign)
                + r * (input.u_axis[i] * angle.cos() + input.v_axis[i] * angle.sin())
        }));
    }
    // Mapping reverses orientation when the picked normal points inward.
    if input.direction * input.axis_sign * input.radial_sign > 0. {
        for face in &mut faces {
            face.swap(1, 2);
        }
    }
    crate::solid_boolean::write_mesh(io::stdout().lock(), &vertices, &faces)
}
