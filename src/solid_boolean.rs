use std::{
    collections::{BTreeMap, HashSet},
    io::{BufRead, BufWriter, Read, Write},
};

use anyhow::{Context, Result, ensure};
use boolmesh::{
    Vec3,
    prelude::{Manifold, OpType, compute_boolean},
};
use clap::ValueEnum;

#[derive(Clone, Copy, ValueEnum)]
pub(crate) enum Operation {
    Union,
    Difference,
    Intersection,
}

#[derive(Clone, Default)]
struct Mesh {
    vertices: Vec<[f64; 3]>,
    faces: Vec<[u32; 3]>,
}

fn read_u32(reader: &mut impl Read) -> Result<u32> {
    let mut bytes = [0; 4];
    reader.read_exact(&mut bytes)?;
    Ok(u32::from_le_bytes(bytes))
}

fn read_mesh(reader: &mut impl Read) -> Result<Mesh> {
    let vertex_count = read_u32(reader)?;
    let face_count = read_u32(reader)?;
    ensure!(
        (vertex_count == 0) == (face_count == 0),
        "An empty solid must have zero vertices and zero triangles"
    );

    let mut mesh = Mesh::default();
    for _ in 0..vertex_count {
        let mut bytes = [0; 24];
        reader.read_exact(&mut bytes)?;
        let point = std::array::from_fn(|axis| {
            let start = 8 * axis;
            let value = f64::from_le_bytes(bytes[start..start + 8].try_into().unwrap());
            if value == 0.0 { 0.0 } else { value }
        });
        ensure!(point.iter().all(|v| v.is_finite()), "Non-finite vertex");
        mesh.vertices.push(point);
    }
    for _ in 0..face_count {
        let a = read_u32(reader)?;
        let b = read_u32(reader)?;
        let c = read_u32(reader)?;
        ensure!(
            a < vertex_count && b < vertex_count && c < vertex_count,
            "Triangle index is outside the vertex array"
        );
        mesh.faces.push([a, b, c]);
    }
    Ok(mesh)
}

pub(crate) fn write_mesh(
    writer: impl Write,
    vertices: &[[f64; 3]],
    faces: &[[u32; 3]],
) -> Result<()> {
    let mut writer = BufWriter::new(writer);
    writer.write_all(&u32::try_from(vertices.len())?.to_le_bytes())?;
    writer.write_all(&u32::try_from(faces.len())?.to_le_bytes())?;
    for coordinate in vertices.iter().flatten() {
        writer.write_all(&coordinate.to_le_bytes())?;
    }
    for index in faces.iter().flatten() {
        writer.write_all(&index.to_le_bytes())?;
    }
    writer.flush()?;
    Ok(())
}

impl Mesh {
    fn into_solid(mut self) -> Result<Option<Manifold>> {
        let Some(&origin) = self.vertices.first() else {
            return Ok(None);
        };
        let origin = Vec3::from_array(origin);
        let mut volume = 0.0;
        for face in &self.faces {
            let [a, b, c] = face.map(|i| Vec3::from_array(self.vertices[i as usize]));
            let area_squared = (b - a).cross(c - a).length_squared();
            ensure!(
                area_squared.is_finite() && area_squared > 0.0,
                "The solid contains a degenerate triangle"
            );
            volume += (a - origin).dot((b - origin).cross(c - origin));
        }
        ensure!(
            volume.is_finite() && volume != 0.0,
            "The solid has zero or invalid signed volume"
        );
        // A globally reversed winding can come from a reflection. Flip every shell
        // together so a negatively wound cavity stays a cavity.
        if volume < 0.0 {
            for face in &mut self.faces {
                face.swap(1, 2);
            }
        }
        let coords: Vec<_> = self.vertices.iter().flatten().copied().collect();
        let indices: Vec<_> = self.faces.iter().flatten().map(|&i| i as usize).collect();
        match Manifold::new(&coords, &indices) {
            Ok(solid) => Ok(Some(solid)),
            Err(message) if message == "Input mesh has an edge shared by more than two faces." => {
                self.join_indexed_shells().context(message).map(Some)
            }
            Err(message) => Err(anyhow::Error::msg(message)),
        }
    }

    fn join_indexed_shells(&self) -> Result<Manifold> {
        // A Boolean union may keep edge-touching shells topologically separate.
        // Build them independently so the constructor doesn't weld their shared edge.
        let mut parents: Vec<_> = (0..self.vertices.len()).collect();
        for &[a, b, c] in &self.faces {
            let a = component_root(&mut parents, a as usize);
            let b = component_root(&mut parents, b as usize);
            let c = component_root(&mut parents, c as usize);
            parents[b] = a;
            parents[c] = a;
        }
        let mut components = BTreeMap::<_, Vec<_>>::new();
        for face in &self.faces {
            let root = component_root(&mut parents, face[0] as usize);
            components.entry(root).or_default().push(face);
        }
        ensure!(components.len() > 1, "Expected separate indexed shells");

        let mut local_indices = vec![usize::MAX; self.vertices.len()];
        let mut solids = Vec::with_capacity(components.len());
        for faces in components.into_values() {
            let origin = Vec3::from_array(self.vertices[faces[0][0] as usize]);
            let mut coords = Vec::new();
            let mut indices = Vec::with_capacity(3 * faces.len());
            let mut volume = 0.0;
            for face in faces {
                let [a, b, c] = face.map(|i| Vec3::from_array(self.vertices[i as usize]) - origin);
                volume += a.dot(b.cross(c));
                for &index in face {
                    let index = index as usize;
                    if local_indices[index] == usize::MAX {
                        local_indices[index] = coords.len() / 3;
                        coords.extend(self.vertices[index]);
                    }
                    indices.push(local_indices[index]);
                }
            }
            ensure!(
                volume.is_finite() && volume > 0.0,
                "Each touching shell must enclose positive volume"
            );
            let shell = Manifold::new(&coords, &indices).map_err(anyhow::Error::msg)?;
            ensure!(
                shell.ps.len() == coords.len() / 3,
                "The touching shell requires vertex welding"
            );
            solids.push(shell);
        }
        let mut solids = solids.into_iter();
        let first = solids.next().unwrap();
        solids.try_fold(first, |a, b| {
            compute_boolean(&a, &b, OpType::Add).map_err(anyhow::Error::msg)
        })
    }

    fn from_solid(solid: Manifold) -> Result<Self> {
        let vertices = solid.ps.into_iter().map(|p| p.to_array()).collect();
        let faces = solid
            .hs
            .chunks_exact(3)
            .map(|triangle| {
                Ok([
                    u32::try_from(triangle[0].tail)?,
                    u32::try_from(triangle[1].tail)?,
                    u32::try_from(triangle[2].tail)?,
                ])
            })
            .collect::<Result<_>>()?;
        Ok(Self { vertices, faces })
    }

    fn check_reload(&self) -> Result<()> {
        let mut positions = HashSet::with_capacity(self.vertices.len());
        let has_duplicates = self
            .vertices
            .iter()
            .any(|point| !positions.insert(point.map(|v| if v == 0.0 { 0 } else { v.to_bits() })));
        if has_duplicates {
            // Separate vertices at a contact can become one nonmanifold edge
            // when the result is loaded for another edit.
            self.clone()
                .into_solid()
                .context("The Boolean result would not be editable as an indexed solid")?;
        }
        Ok(())
    }
}

fn component_root(parents: &mut [usize], mut index: usize) -> usize {
    while parents[index] != index {
        parents[index] = parents[parents[index]];
        index = parents[index];
    }
    index
}

fn apply(
    operation: Operation,
    left: Option<Manifold>,
    right: Option<Manifold>,
) -> Result<Option<Manifold>> {
    let (a, b) = match (left, right) {
        (Some(a), Some(b)) => (a, b),
        (a, b) => {
            return Ok(match operation {
                Operation::Union => a.or(b),
                Operation::Difference => a,
                Operation::Intersection => None,
            });
        }
    };
    if a.bb.max.cmplt(b.bb.min).any() || b.bb.max.cmplt(a.bb.min).any() {
        match operation {
            Operation::Union => {}
            Operation::Difference => return Ok(Some(a)),
            Operation::Intersection => return Ok(None),
        }
    }

    let op = match operation {
        Operation::Union => OpType::Add,
        Operation::Difference => OpType::Subtract,
        Operation::Intersection => OpType::Intersect,
    };
    match compute_boolean(&a, &b, op) {
        Ok(result) => Ok((result.nf != 0).then_some(result)),
        // boolmesh 0.2.2 reports a face-free Boolean result as an error.
        Err(message) if matches!(message.as_str(), "empty pos matrix" | "empty idx matrix") => {
            Ok(None)
        }
        Err(message) => Err(anyhow::Error::msg(message)),
    }
}

pub(crate) fn union_shells(
    shells: impl IntoIterator<Item = (Vec<[f64; 3]>, Vec<[u32; 3]>)>,
) -> Result<Manifold> {
    fn signed_volume(solid: &Manifold) -> f64 {
        let origin = solid.ps[0];
        solid
            .hs
            .chunks_exact(3)
            .map(|face| {
                let [a, b, c] = [0, 1, 2].map(|i| solid.ps[face[i].tail] - origin);
                a.dot(b.cross(c))
            })
            .sum()
    }

    let mut solids = shells.into_iter().map(|(vertices, faces)| {
        Mesh { vertices, faces }
            .into_solid()?
            .context("Expected a non-empty closed shell")
    });
    let mut result = solids.next().context("Expected shells to unite")??;
    let mut volume = signed_volume(&result);
    ensure!(volume.is_finite() && volume > 0., "Invalid enclosed volume");
    for next in solids {
        let next = next?;
        let next_volume = signed_volume(&next);
        let total_volume = volume + next_volume;
        ensure!(
            next_volume > 0. && total_volume.is_finite(),
            "Invalid enclosed volume"
        );
        let min = result.bb.min.min(next.bb.min);
        let max = result.bb.max.max(next.bb.max);
        result = apply(Operation::Union, Some(result), Some(next))?
            .context("Union of closed shells returned an empty mesh")?;

        let tolerance = 8. * result.eps;
        ensure!(
            result.bb.min.cmpge(min - tolerance).all()
                && result.bb.min.cmple(min + tolerance).all()
                && result.bb.max.cmpge(max - tolerance).all()
                && result.bb.max.cmple(max + tolerance).all(),
            "Union changed the extent of the closed shells"
        );
        let result_volume = signed_volume(&result);
        let volume_tolerance = 1e-8 * total_volume;
        ensure!(
            result_volume.is_finite()
                && result_volume >= volume.max(next_volume) - volume_tolerance
                && result_volume <= total_volume + volume_tolerance,
            "Union returned an inconsistent enclosed volume"
        );
        volume = result_volume;
    }
    Ok(result)
}

pub(crate) fn run(
    operation: Operation,
    mut reader: impl BufRead,
    writer: impl Write,
) -> Result<()> {
    ensure!(
        !reader.fill_buf()?.is_empty(),
        "Expected a base solid on stdin"
    );
    let mut solid = read_mesh(&mut reader)
        .and_then(Mesh::into_solid)
        .context("Invalid base mesh")?;
    let mut index = 2;
    while !reader.fill_buf()?.is_empty() {
        let next = read_mesh(&mut reader)
            .and_then(Mesh::into_solid)
            .with_context(|| format!("Invalid mesh {index}"))?;
        solid = apply(operation, solid, next)
            .with_context(|| format!("Boolean operation failed at mesh {index}"))?;
        index += 1;
    }
    let mesh = solid.map(Mesh::from_solid).transpose()?.unwrap_or_default();
    mesh.check_reload()?;
    write_mesh(writer, &mesh.vertices, &mesh.faces)
}
