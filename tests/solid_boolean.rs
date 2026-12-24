use std::{
    io::Write,
    process::{Command, Output, Stdio},
};

const ENGINE: &str = env!("CARGO_BIN_EXE_liquid-slicer-engine");

fn cube(offset: [f64; 3], width: f64) -> Vec<u8> {
    let edge = width.to_string();
    let output = Command::new(ENGINE)
        .args(["solid-primitive", "cube", &edge, &edge, &edge])
        .output()
        .unwrap();
    assert!(output.status.success());
    let mut mesh = output.stdout;
    for vertex in mesh[8..8 + 8 * 24].chunks_exact_mut(24) {
        for (coordinate, offset) in vertex.chunks_exact_mut(8).zip(offset) {
            let value = f64::from_le_bytes(coordinate.try_into().unwrap());
            coordinate.copy_from_slice(&(value + offset).to_le_bytes());
        }
    }
    mesh
}

fn run(operation: &str, meshes: &[&[u8]]) -> Output {
    let mut child = Command::new(ENGINE)
        .args(["solid-boolean", operation])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    for mesh in meshes {
        stdin.write_all(mesh).unwrap();
    }
    drop(stdin);
    child.wait_with_output().unwrap()
}

fn volume(output: Output) -> f64 {
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let mesh = output.stdout;
    let [vertex_count, face_count] = std::array::from_fn(|i| {
        u32::from_le_bytes(mesh[4 * i..4 * i + 4].try_into().unwrap()) as usize
    });
    let vertices_end = 8 + 24 * vertex_count;
    assert_eq!(mesh.len(), vertices_end + 12 * face_count);
    if face_count == 0 {
        assert_eq!(vertex_count, 0);
    }
    let vertices: Vec<_> = mesh[8..vertices_end]
        .chunks_exact(24)
        .map(|point| {
            boolmesh::Vec3::from_array(std::array::from_fn(|i| {
                f64::from_le_bytes(point[8 * i..8 * i + 8].try_into().unwrap())
            }))
        })
        .collect();
    let faces = mesh[vertices_end..].chunks_exact(12).map(|face| {
        std::array::from_fn::<_, 3, _>(|i| {
            vertices[u32::from_le_bytes(face[4 * i..4 * i + 4].try_into().unwrap()) as usize]
        })
    });
    faces.map(|[a, b, c]| a.dot(b.cross(c)) / 6.0).sum()
}

fn assert_volume(operation: &str, meshes: &[&[u8]], expected: f64) {
    let actual = volume(run(operation, meshes));
    assert!(
        (actual - expected).abs() < 1e-8,
        "{operation} volume: expected {expected}, got {actual}"
    );
}

#[test]
fn overlapping_cubes_and_multiple_cutters() {
    let base = cube([0.0; 3], 2.0);
    let left = cube([-1.5, 0.0, 0.0], 2.0);
    let right = cube([1.5, 0.0, 0.0], 2.0);

    assert_volume("union", &[&base, &left, &right], 20.0);
    assert_volume("difference", &[&base, &left, &right], 4.0);
    assert_volume("intersection", &[&base, &left], 2.0);
    assert_volume("intersection", &[&base, &left, &right], 0.0);
}

#[test]
fn disjoint_touching_empty_and_coincident_solids() {
    let base = cube([0.0; 3], 2.0);
    let disjoint = cube([3.0, 0.0, 0.0], 2.0);
    let touching = cube([2.0, 0.0, 0.0], 2.0);
    let edge_touching = cube([2.0, 2.0, 0.0], 2.0);
    let empty = [0; 8];

    for second in [&disjoint, &touching, &edge_touching] {
        assert_volume("union", &[&base, second], 16.0);
        assert_volume("difference", &[&base, second], 8.0);
        assert_volume("intersection", &[&base, second], 0.0);
    }
    assert_volume("union", &[&base, &base], 8.0);
    assert_volume("difference", &[&base, &base], 0.0);
    assert_volume("intersection", &[&base, &base], 8.0);
    assert_volume("union", &[&empty, &base], 8.0);
    assert_volume("difference", &[&empty, &base], 0.0);
    assert_volume("intersection", &[&base, &empty], 0.0);
    assert_volume("union", &[&base, &edge_touching, &disjoint], 24.0);
}

#[test]
fn contained_cutter_creates_a_cavity() {
    let base = cube([0.0; 3], 4.0);
    let inner = cube([0.0; 3], 2.0);
    assert_volume("difference", &[&base, &inner], 56.0);
    assert_volume("intersection", &[&base, &inner], 8.0);
}

#[test]
fn touching_unions_can_be_used_as_input_again() {
    let base = cube([0.0; 3], 2.0);
    let cutter = cube([-1.0, 0.0, 0.0], 1.0);
    for offset in [[2.0, 0.0, 0.0], [2.0, 2.0, 0.0]] {
        let touching = cube(offset, 2.0);
        let union = run("union", &[&base, &touching]);
        assert!(
            union.status.success(),
            "{}",
            String::from_utf8_lossy(&union.stderr)
        );
        assert_volume("difference", &[&union.stdout, &cutter], 15.5);
    }
}

#[test]
fn edge_contact_with_an_internal_cavity_fails_without_emitting_a_mesh() {
    let base = cube([0.0; 3], 2.0);
    let touching = cube([2.0, 2.0, 0.0], 2.0);
    let cutter = cube([0.0; 3], 1.0);
    let union = run("union", &[&base, &touching]);
    assert!(union.status.success());
    let output = run("difference", &[&union.stdout, &cutter]);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    assert!(
        String::from_utf8_lossy(&output.stderr)
            .contains("The Boolean result would not be editable as an indexed solid")
    );
}

#[test]
fn reversed_winding_is_corrected() {
    let mut reversed = cube([0.0; 3], 2.0);
    for face in reversed[8 + 8 * 24..].chunks_exact_mut(12) {
        let last: [u8; 4] = face[8..12].try_into().unwrap();
        face.copy_within(4..8, 8);
        face[4..8].copy_from_slice(&last);
    }
    let overlapping = cube([1.0, 0.0, 0.0], 2.0);
    assert_volume("intersection", &[&reversed, &overlapping], 4.0);
}

#[test]
fn malformed_or_open_meshes_fail_without_stdout() {
    let base = cube([0.0; 3], 2.0);
    let mut open = base[..base.len() - 12].to_vec();
    open[4..8].copy_from_slice(&11_u32.to_le_bytes());
    let mut invalid_index = base.clone();
    invalid_index[8 + 8 * 24..8 + 8 * 24 + 4].copy_from_slice(&8_u32.to_le_bytes());
    let mut nonfinite = base.clone();
    nonfinite[8..16].copy_from_slice(&f64::NAN.to_le_bytes());

    for bad in [&base[..7], &open[..], &invalid_index, &nonfinite] {
        let output = run("intersection", &[&[0; 8], bad]);
        assert!(!output.status.success());
        assert!(output.stdout.is_empty());
        assert!(String::from_utf8_lossy(&output.stderr).contains("Invalid mesh 2"));
    }
    let output = run("union", &[]);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
}