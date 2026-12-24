use std::{
    io::Write,
    process::{Command, Output, Stdio},
};

const ENGINE: &str = env!("CARGO_BIN_EXE_liquid-slicer-engine");

fn polygon(offset: &str, depth: &str, profile: &str) -> Output {
    Command::new(ENGINE)
        .args(["solid-polygon", offset, depth, profile])
        .output()
        .unwrap()
}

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
fn polygon_extrusion_preserves_the_plane_and_accepts_both_windings() {
    for profile in [
        "[[-2,-1],[0,-1],[4,-1],[4,1],[1,1],[1,5],[-2,5]]",
        "[[-2,5],[1,5],[1,1],[4,1],[4,-1],[0,-1],[-2,-1]]",
    ] {
        let output = polygon("3", "-2", profile);
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let mesh = output.stdout;
        // The intermediate point on the edge is removed from the mesh.
        assert_eq!(u32::from_le_bytes(mesh[..4].try_into().unwrap()), 12);
        for (index, point) in mesh[8..8 + 12 * 24].chunks_exact(24).enumerate() {
            let z = f64::from_le_bytes(point[16..].try_into().unwrap());
            assert_eq!(z, if index < 6 { 1.0 } else { 3.0 });
        }
        assert_volume("union", &[&mesh], 48.0);
    }
}

#[test]
fn polygon_coordinates_round_trip_through_json() {
    let output = polygon("0", "1", "[[0,0],[0.9999999999999999,0],[0,1]]");
    assert!(output.status.success());
    let expected = 0.9999999999999999_f64;
    let x = f64::from_le_bytes(output.stdout[32..40].try_into().unwrap());
    assert_eq!(x.to_bits(), expected.to_bits());
}

#[test]
fn polygon_contours_fill_by_parity_in_any_order() {
    let profile = "[
        [[2,2],[8,2],[8,8],[2,8]],
        [[3,3],[3,7],[7,7],[7,3]],
        [[4,4],[4,6],[6,6],[6,4]],
        [[0,0],[0,10],[10,10],[10,0]],
        [[20,0],[24,0],[24,4],[20,4]]
    ]";
    let output = polygon("3", "-2", profile);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    // Outer area minus the hole, plus its island minus its hole, plus a disjoint solid.
    assert_volume(
        "union",
        &[&output.stdout],
        (100. - 36. + 16. - 4. + 16.) * 2.,
    );
}

#[test]
fn polygon_curves_extrude_semicircles_and_a_circle_with_a_hole() {
    for bulge in [1, -1] {
        let profile = serde_json::json!({"curves":[{"kind":"path","points":[[-2,0],[2,0]],
            "bulges":[bulge,0]}]});
        let output = polygon("3", "-2", &profile.to_string());
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let sampled_area = 48. * 2. * (std::f64::consts::TAU / 96.).sin();
        assert_volume("union", &[&output.stdout], sampled_area * 2.);
    }

    let profile = r#"{"curves":[{"kind":"circle","center":[0,0],"radius":1},
        {"kind":"path","points":[[-4,0],[4,0]],"bulges":[1,1]}]}"#;
    let output = polygon("0", "1", profile);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let sampled_area = 48. * 15. * (std::f64::consts::TAU / 96.).sin();
    assert_volume("union", &[&output.stdout], sampled_area);

    let profile = r#"{"curves":[{"kind":"path","points":[[-2,0],[2,0]],"bulges":[2,0]}]}"#;
    let output = polygon("0", "1", profile);
    assert!(output.status.success());
    let sweep = 4. * 2.0_f64.atan();
    let steps = (96. * sweep / std::f64::consts::TAU).ceil();
    let sampled_area = 2.5_f64.powi(2) / 2. * (steps * (sweep / steps).sin() - sweep.sin());
    assert_volume("union", &[&output.stdout], sampled_area);
}

#[test]
fn polygon_curves_reject_analytic_tangencies_between_tessellation_points() {
    let angle = -0.371_f64;
    let (y, x) = angle.sin_cos();
    let tangent = |normal: f64, along: f64| [normal * x - along * y, normal * y + along * x];
    let circle = serde_json::json!({"kind":"circle","center":[0,0],"radius":2});
    let arc = serde_json::json!({"kind":"path","points":[[-2,0],[2,0]],"bulges":[1,0]});
    let touching_circle =
        serde_json::json!({"kind":"circle","center":tangent(2.5, 0.),"radius":0.5});
    let touching_line = serde_json::json!({"kind":"path", "points":[tangent(2., -0.3),
        tangent(2., 0.3), tangent(2.5, 0.3), tangent(2.5, -0.3)],"bulges":[0,0,0,0]});
    let touching_arc = serde_json::json!({"kind":"path", "points":[tangent(2.35, 0.5 * 0.91_f64.sqrt()),
        tangent(2.65, -0.5 * 0.91_f64.sqrt())],"bulges":[1,0]});
    for curves in [
        vec![circle.clone(), touching_circle.clone()],
        vec![circle.clone(), touching_line.clone()],
        vec![arc.clone(), touching_circle],
        vec![arc.clone(), touching_line],
        vec![arc, touching_arc],
    ] {
        let json = serde_json::json!({"curves":curves});
        let output = polygon("0", "1", &json.to_string());
        assert!(!output.status.success(), "{json}");
        assert!(output.stdout.is_empty());
        assert!(
            String::from_utf8_lossy(&output.stderr).contains("curves intersect, overlap or touch")
        );
    }
}

#[test]
fn polygon_curves_reject_a_degenerate_path_and_excess_samples() {
    for (profile, cause) in [
        (
            r#"{"curves":[{"kind":"path","points":[[-2,0],[2,0]],"bulges":[1,-1]}]}"#,
            "curves intersect",
        ),
        (
            r#"{"curves":[{"kind":"path","points":[[-2,0],[2,0]],"bulges":[0,0]}]}"#,
            "curves intersect",
        ),
        (
            r#"{"curves":[{"kind":"path","points":[[-2,0],[2,0]],"bulges":[1]}]}"#,
            "one bulge per side",
        ),
    ] {
        let output = polygon("0", "1", profile);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains(cause));
    }
    let curves: Vec<_> = (0..8)
        .map(|index| serde_json::json!({"kind":"circle","center":[0,0],"radius":9_000 + 100 * index}))
        .collect();
    let json = serde_json::json!({"curves":curves});
    let output = polygon("0", "1", &json.to_string());
    assert!(!output.status.success());
    assert!(String::from_utf8_lossy(&output.stderr).contains("8192 sampled points"));
}

#[test]
fn polygon_contours_reject_intersections_touches_and_limits() {
    for profile in [
        "[[[0,0],[10,0],[10,10],[0,10]],[[10,5],[12,3],[12,7]]]",
        "[[[0,0],[10,0],[10,10],[0,10]],[[8,2],[12,2],[12,6],[8,6]]]",
        "[[[0,0],[10,0],[10,10],[0,10]],[[10,2],[12,2],[12,6],[10,6]]]",
    ] {
        let output = polygon("0", "1", profile);
        assert!(!output.status.success());
        assert!(output.stdout.is_empty());
        assert!(String::from_utf8_lossy(&output.stderr).contains("contours intersect or touch"));
    }

    let tiny_rings: Vec<_> = (0..33)
        .map(|x| [[3 * x, 0], [3 * x + 1, 0], [3 * x, 1]])
        .collect();
    let largest_count = volume(polygon(
        "0",
        "1",
        &serde_json::to_string(&tiny_rings[..32]).unwrap(),
    ));
    assert!((largest_count - 16.).abs() < 1e-8);
    let dense_rings: Vec<Vec<_>> = (0..5)
        .map(|ring| (0..256).map(|i| [3_000 * ring + i, 0]).collect())
        .collect();
    for (profile, message) in [
        (serde_json::to_string(&tiny_rings).unwrap(), "32 contours"),
        (serde_json::to_string(&dense_rings).unwrap(), "1024 points"),
    ] {
        let output = polygon("0", "1", &profile);
        assert!(!output.status.success());
        assert!(output.stdout.is_empty());
        assert!(String::from_utf8_lossy(&output.stderr).contains(message));
    }
}

#[test]
fn polygon_stdin_accepts_the_maximum_fractional_profile() {
    let rings: Vec<Vec<_>> = (0..4)
        .map(|ring| {
            (0..256)
                .map(|i| {
                    let angle = std::f64::consts::TAU * (i as f64 + 0.125) / 256.;
                    let (y, x) = angle.sin_cos();
                    [x + 3. * ring as f64, y]
                })
                .collect()
        })
        .collect();
    let profile = serde_json::to_vec(&rings).unwrap();
    assert!(profile.len() > 32767);
    let mut child = Command::new(ENGINE)
        .args(["solid-polygon", "0", "1"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(&profile).unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert_volume(
        "union",
        &[&output.stdout],
        4. * 128. * (std::f64::consts::TAU / 256.).sin(),
    );
}

#[test]
fn direct_polygon_cli_rejects_bad_profiles_and_extrusions() {
    for (offset, depth, profile) in [
        ("0", "1", "[[0,0],[2,2],[0,2],[2,0]]"),
        ("0", "1", "[[0,0],[4,0],[4,4],[2,0],[0,4]]"),
        ("0", "1", "[[0,0],[3,0],[1,0],[1,2],[0,2]]"),
        ("0", "1", "[[0,0],[2,0],[2,2],[0,0]]"),
        ("0", "1", "[[0,0],[10001,0],[0,2]]"),
        ("0", "1", r#"[[0,0],[2,0],[0,"x"]]"#),
        ("0", "0", "[[0,0],[2,0],[0,2]]"),
        ("10000", "1e-14", "[[0,0],[2,0],[0,2]]"),
    ] {
        let output = polygon(offset, depth, profile);
        assert!(!output.status.success(), "{offset} {depth} {profile}");
        assert!(output.stdout.is_empty());
        assert!(!output.stderr.is_empty());
    }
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
