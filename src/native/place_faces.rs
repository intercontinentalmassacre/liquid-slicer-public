// SPDX-License-Identifier: AGPL-3.0-or-later
// Adapted from PrusaSlicer GLGizmoFlatten::update_planes (see THIRD_PARTY.md).
// Copyright (c) Prusa Research 2019–2023 and the contributors named there.
use anyhow::{Result, ensure};
use parry3d_f64::{
    na::{Point2, Point3, Vector3},
    transformation::try_convex_hull,
};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::io::{Read, Write};

pub fn run(mut input: impl Read, output: impl Write) -> Result<()> {
    let mut bytes = Vec::new();
    input.read_to_end(&mut bytes)?;
    let (triples, tail) = bytes.as_chunks::<12>();
    ensure!(tail.is_empty(), "Некорректный массив вершин");
    let mut points = Vec::with_capacity(triples.len());
    for p in triples {
        let coord = |i| f32::from_le_bytes(p[i..i + 4].try_into().unwrap()) as f64;
        let point = Point3::new(coord(0), coord(4), coord(8));
        ensure!(point.iter().all(|v| v.is_finite()), "Некорректная вершина");
        points.push(point);
    }
    serde_json::to_writer(output, &planes(&points)?)?;
    Ok(())
}

// Monotone chain in the plane basis, retaining the indices of the original 3D points.
fn perimeter(points: &[Point2<f64>]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..points.len()).collect();
    order.sort_unstable_by(|&a, &b| {
        points[a]
            .x
            .total_cmp(&points[b].x)
            .then_with(|| points[a].y.total_cmp(&points[b].y))
    });
    order.dedup_by(|a, b| points[*a] == points[*b]);
    let half = |ids: &[usize]| {
        let mut chain: Vec<usize> = Vec::new();
        for &k in ids {
            while chain.len() >= 2 {
                let a = points[chain[chain.len() - 2]];
                let b = points[chain[chain.len() - 1]];
                if (b - a).perp(&(points[k] - a)) > 1e-12 {
                    break;
                }
                chain.pop();
            }
            chain.push(k);
        }
        chain.pop();
        chain
    };
    let mut hull = half(&order);
    order.reverse();
    hull.extend(half(&order));
    hull
}

fn planes(points: &[Point3<f64>]) -> Result<Vec<Value>> {
    if points.len() < 3 {
        return Ok(Vec::new());
    }
    let (vertices, faces) = try_convex_hull(points)
        .map_err(|_| anyhow::anyhow!("Не удалось построить выпуклую оболочку детали"))?;
    let mut normals = Vec::with_capacity(faces.len());
    let mut adjacent = vec![Vec::new(); faces.len()];
    let mut edges = HashMap::new();
    for (i, f) in faces.iter().enumerate() {
        let [a, b, c] = f.map(|k| vertices[k as usize]);
        normals.push((b - a).cross(&(c - a)).try_normalize(1e-12));
        for (u, v) in [(f[0], f[1]), (f[1], f[2]), (f[2], f[0])] {
            if let Some(j) = edges.insert((u.min(v), u.max(v)), i) {
                adjacent[i].push(j);
                adjacent[j].push(i);
            }
        }
    }
    let mut used = vec![false; faces.len()];
    let mut result = Vec::new();
    for (seed, normal) in normals.iter().enumerate() {
        let Some(n) = normal else { continue };
        if used[seed] {
            continue;
        }
        let mut stack = vec![seed];
        used[seed] = true;
        let mut ids = Vec::new();
        while let Some(i) = stack.pop() {
            ids.extend(faces[i]);
            for &j in &adjacent[i] {
                if !used[j] && normals[j].is_some_and(|m| (m - n).amax() < 0.001) {
                    used[j] = true;
                    stack.push(j);
                }
            }
        }
        ids.sort_unstable();
        ids.dedup();
        if ids.len() == 3
            && (0..3).any(|k| {
                (vertices[ids[k] as usize] - vertices[ids[(k + 1) % 3] as usize]).norm() < 1.
            })
        {
            continue;
        }
        let tangent = if n.x.abs() < 0.8 {
            Vector3::x()
        } else {
            Vector3::y()
        };
        let u = n.cross(&tangent).normalize();
        let v = n.cross(&u);
        let projected: Vec<_> = ids
            .iter()
            .map(|&i| {
                let p = vertices[i as usize].coords;
                Point2::new(p.dot(&u), p.dot(&v))
            })
            .collect();
        let hull = perimeter(&projected);
        if hull.len() < 3 {
            continue;
        }
        let outline: Vec<_> = hull
            .iter()
            .map(|&i| vertices[ids[i] as usize].coords)
            .collect();
        let mut area: f64 = 0.;
        let mut narrow = false;
        for i in 0..outline.len() {
            let a = outline[i];
            let b = outline[(i + 1) % outline.len()];
            let c = outline[(i + outline.len() - 1) % outline.len()];
            area += a.cross(&b).dot(n);
            narrow |= (b - a).normalize().dot(&(c - a).normalize()) > 10f64.to_radians().cos();
        }
        let area = area.abs() * 0.5;
        if area < 5. || narrow {
            continue;
        }
        let center = outline.iter().sum::<Vector3<f64>>() / outline.len() as f64;
        let polygon: Vec<[f64; 3]> = outline
            .iter()
            .map(|p| (p * 0.9 + center * 0.1).into())
            .collect();
        result.push((area, *n, polygon));
    }
    result.sort_by(|a, b| b.0.total_cmp(&a.0));
    Ok(result
        .into_iter()
        .take(254)
        .map(|(area, n, polygon)| {
            let (lo, hi) = vertices
                .iter()
                .map(|p| p.coords.dot(&n))
                .fold((f64::INFINITY, f64::NEG_INFINITY), |(lo, hi), d| {
                    (lo.min(d), hi.max(d))
                });
            json!({"normal":[n.x,n.y,n.z],"polygon":polygon,"height":hi-lo,"area":area})
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn box_has_six_exterior_planes_despite_inner_vertices() {
        let mut pts = vec![Point3::origin()];
        for x in [-2., 2.] {
            for y in [-3., 3.] {
                for z in [-4., 4.] {
                    pts.push(Point3::new(x, y, z));
                }
            }
        }
        let faces = planes(&pts).unwrap();
        assert_eq!(faces.len(), 6);
        for face in faces {
            assert_eq!(face["polygon"].as_array().unwrap().len(), 4);
            let n: [f64; 3] = serde_json::from_value(face["normal"].clone()).unwrap();
            let n = Vector3::from(n);
            let max = pts
                .iter()
                .map(|p| p.coords.dot(&n))
                .fold(f64::NEG_INFINITY, f64::max);
            assert!((face["height"].as_f64().unwrap() - 2. * max).abs() < 1e-8);
            for p in face["polygon"].as_array().unwrap() {
                let p: [f64; 3] = serde_json::from_value(p.clone()).unwrap();
                assert!((Vector3::from(p).dot(&n) - max).abs() < 1e-8);
            }
        }
    }
}
