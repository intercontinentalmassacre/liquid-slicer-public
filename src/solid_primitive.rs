//! Closed, outward-facing primitive meshes in millimetres.
use anyhow::{Result, bail, ensure};
use std::f64::consts::TAU;

mod polygon;
pub(crate) use polygon::run as run_polygon;

pub(crate) const SECTIONS: usize = 96;
const LATITUDES: usize = 48;
type Point = [f64; 3];
type Face = [u32; 3];

fn primitive(kind: &str, dimensions: [f64; 3]) -> Result<(Vec<Point>, Vec<Face>)> {
    ensure!(
        dimensions
            .iter()
            .all(|d| d.is_finite() && (0.01..=10000.0).contains(d)),
        "Primitive dimensions must be between 0.01 and 10000 mm"
    );
    let [x, y, z] = dimensions.map(|v| v / 2.0);
    let mut vertices = Vec::new();
    let mut faces = Vec::new();
    match kind {
        "cube" => {
            vertices = vec![
                [-x, -y, -z],
                [x, -y, -z],
                [x, y, -z],
                [-x, y, -z],
                [-x, -y, z],
                [x, -y, z],
                [x, y, z],
                [-x, y, z],
            ];
            faces = vec![
                [0, 2, 1],
                [0, 3, 2],
                [4, 5, 6],
                [4, 6, 7],
                [0, 1, 5],
                [0, 5, 4],
                [1, 2, 6],
                [1, 6, 5],
                [2, 3, 7],
                [2, 7, 6],
                [3, 0, 4],
                [3, 4, 7],
            ];
        }
        "cylinder" | "cone" => {
            for i in 0..SECTIONS {
                let a = TAU * i as f64 / SECTIONS as f64;
                vertices.push([x * a.cos(), y * a.sin(), -z]);
            }
            let bottom = vertices.len() as u32;
            vertices.push([0.0, 0.0, -z]);
            if kind == "cylinder" {
                let top_start = vertices.len() as u32;
                for i in 0..SECTIONS {
                    let a = TAU * i as f64 / SECTIONS as f64;
                    vertices.push([x * a.cos(), y * a.sin(), z]);
                }
                let top = vertices.len() as u32;
                vertices.push([0.0, 0.0, z]);
                for i in 0..SECTIONS {
                    let a = i as u32;
                    let b = ((i + 1) % SECTIONS) as u32;
                    faces.extend([
                        [bottom, b, a],
                        [a, b, top_start + b],
                        [a, top_start + b, top_start + a],
                        [top, top_start + a, top_start + b],
                    ]);
                }
            } else {
                let apex = vertices.len() as u32;
                vertices.push([0.0, 0.0, z]);
                for i in 0..SECTIONS {
                    let a = i as u32;
                    let b = ((i + 1) % SECTIONS) as u32;
                    faces.extend([[bottom, b, a], [a, b, apex]]);
                }
            }
        }
        "sphere" => {
            // Single vertices at the poles avoid degenerate triangles and duplicated seams.
            vertices.push([0.0, 0.0, z]);
            for j in 1..LATITUDES {
                let theta = std::f64::consts::PI * j as f64 / LATITUDES as f64;
                for i in 0..SECTIONS {
                    let a = TAU * i as f64 / SECTIONS as f64;
                    vertices.push([
                        x * theta.sin() * a.cos(),
                        y * theta.sin() * a.sin(),
                        z * theta.cos(),
                    ]);
                }
            }
            let bottom = vertices.len() as u32;
            vertices.push([0.0, 0.0, -z]);
            for i in 0..SECTIONS {
                let next = (i + 1) % SECTIONS;
                faces.push([0, 1 + i as u32, 1 + next as u32]);
                for j in 0..LATITUDES - 2 {
                    let a = (1 + j * SECTIONS + i) as u32;
                    let b = (1 + j * SECTIONS + next) as u32;
                    let c = a + SECTIONS as u32;
                    let d = b + SECTIONS as u32;
                    faces.extend([[a, c, b], [b, c, d]]);
                }
                let a = (1 + (LATITUDES - 2) * SECTIONS + i) as u32;
                let b = (1 + (LATITUDES - 2) * SECTIONS + next) as u32;
                faces.push([a, bottom, b]);
            }
        }
        _ => bail!("Unknown primitive: {kind}"),
    }
    Ok((vertices, faces))
}

pub fn run(kind: &str, dimensions: [f64; 3]) -> Result<()> {
    let (vertices, faces) = primitive(kind, dimensions)?;
    crate::solid_boolean::write_mesh(std::io::stdout().lock(), &vertices, &faces)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    #[test]
    fn bounds_winding_and_manifold_edges() {
        for kind in ["cube", "cylinder", "sphere", "cone"] {
            let dimensions = [4.0, 6.0, 8.0];
            let (vertices, faces) = primitive(kind, dimensions).unwrap();
            let mut edges = HashMap::<(u32, u32), (usize, i32)>::new();
            let mut volume = 0.0;
            for face in faces {
                let [a, b, c] = face.map(|i| vertices[i as usize]);
                let cross = [
                    b[1] * c[2] - b[2] * c[1],
                    b[2] * c[0] - b[0] * c[2],
                    b[0] * c[1] - b[1] * c[0],
                ];
                volume += (0..3).map(|i| a[i] * cross[i]).sum::<f64>() / 6.0;
                for (u, v) in [(face[0], face[1]), (face[1], face[2]), (face[2], face[0])] {
                    let entry = edges.entry((u.min(v), u.max(v))).or_default();
                    entry.0 += 1;
                    entry.1 += if u < v { 1 } else { -1 };
                }
            }
            assert!(volume > 0.0, "{kind} has inward winding");
            assert!(
                edges
                    .values()
                    .all(|&(count, direction)| count == 2 && direction == 0),
                "{kind} is not closed and consistently oriented"
            );
            for axis in 0..3 {
                let min = vertices
                    .iter()
                    .map(|p| p[axis])
                    .fold(f64::INFINITY, f64::min);
                let max = vertices
                    .iter()
                    .map(|p| p[axis])
                    .fold(f64::NEG_INFINITY, f64::max);
                assert!(
                    (min + dimensions[axis] / 2.0).abs() < 1e-10,
                    "{kind} min axis {axis}"
                );
                assert!(
                    (max - dimensions[axis] / 2.0).abs() < 1e-10,
                    "{kind} max axis {axis}"
                );
            }
        }
    }

    #[test]
    fn rejects_invalid_input() {
        for dimensions in [
            [0.0, 1.0, 1.0],
            [10000.01, 1.0, 1.0],
            [f64::NAN, 1.0, 1.0],
            [f64::INFINITY, 1.0, 1.0],
        ] {
            assert!(primitive("cube", dimensions).is_err());
        }
        assert!(primitive("unknown", [1.0; 3]).is_err());
        assert!(primitive("cube", [0.01, 10000.0, 1.0]).is_ok());
    }
}
