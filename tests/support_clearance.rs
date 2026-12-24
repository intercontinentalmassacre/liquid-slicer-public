use std::{fs, path::Path, process::Command};

fn block(
    min: [f32; 3],
    max: [f32; 3],
    transform: impl Fn([f32; 3]) -> [f32; 3],
) -> Vec<stl_io::Triangle> {
    let [x, y, z] = min;
    let [a, b, c] = max;
    let vertices = [
        [x, y, z],
        [a, y, z],
        [a, b, z],
        [x, b, z],
        [x, y, c],
        [a, y, c],
        [a, b, c],
        [x, b, c],
    ]
    .map(transform);
    [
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
    ]
    .map(|tri| stl_io::Triangle {
        normal: stl_io::Normal::new([0.; 3]),
        vertices: tri.map(|i| stl_io::Vertex::new(vertices[i])),
    })
    .to_vec()
}

fn model(path: &Path, blocked_tip: bool) {
    let mut faces = block([-3., -3., 8.], [3., 3., 9.], |[x, y, z]| {
        [x, y, z + 0.35 * x]
    });
    faces.extend(block([0.65, -2., 0.], [2., 2., 6.7], |[x, y, z]| {
        [x + 0.85 * (1. - z / 6.7), y, z]
    }));
    if blocked_tip {
        faces.extend(block([0.15, -0.02, 7.95], [0.24, 0.02, 8.01], |p| p));
    }
    stl_io::write_stl(&mut fs::File::create(path).unwrap(), faces.into_iter()).unwrap();
}

#[test]
fn pillar_clears_a_slanted_neighbor_without_moving_the_contact() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("walls.stl"), false);
    fs::write(dir.join("contacts.json"), "[[0,0,8]]").unwrap();
    let run = |operation: &[&str], extra: &[&str]| {
        Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
            .current_dir(dir)
            .args(operation)
            .args([
                "--supports",
                "--contacts",
                "contacts.json",
                "--floor-z",
                "0",
                "--layer",
                "0.2",
            ])
            .args(extra)
            .output()
            .unwrap()
    };
    for folder in ["centered", "shifted", "blocked"] {
        fs::create_dir(dir.join(folder)).unwrap();
    }
    let centered = run(
        &["preview", "walls.stl", "centered"],
        &["--support-stem-report", "centered/stems.json"],
    );
    assert!(
        centered.status.success(),
        "{}",
        String::from_utf8_lossy(&centered.stderr)
    );
    let shifted = run(
        &["preview", "walls.stl", "shifted"],
        &[
            "--support-clearance",
            "0.4",
            "--max-tip-offset",
            "0.7",
            "--support-stem-report",
            "shifted/stems.json",
            "--contact-report",
            "contacts-used.json",
        ],
    );
    assert!(
        shifted.status.success(),
        "{}",
        String::from_utf8_lossy(&shifted.stderr)
    );
    let stem = |folder: &str| {
        let shafts: Vec<[[f64; 3]; 2]> =
            serde_json::from_slice(&fs::read(dir.join(folder).join("stems.json")).unwrap())
                .unwrap();
        let [stem] = shafts.as_slice() else {
            panic!("expected exactly one stem")
        };
        *stem
    };
    assert_eq!(stem("centered")[0][..2], [0., 0.]);
    let [base, shoulder] = stem("shifted");
    assert_eq!(base[..2], shoulder[..2]);
    assert!((0.25..=0.7).contains(&base[0].hypot(base[1])));
    assert!(base[0] + 0.5 + 0.4 <= 0.65 + 1e-5);
    assert_eq!(
        fs::read_to_string(dir.join("contacts-used.json")).unwrap(),
        "[[0,[0.0,0.0,8.0]]]"
    );
    let mesh =
        stl_io::read_stl(&mut fs::File::open(dir.join("shifted/supports.stl")).unwrap()).unwrap();
    assert!(mesh.vertices.iter().any(|v| v.0 == [0., 0., 8.12]));
    assert!(mesh.vertices.iter().any(|v| v[2] == 0.));
    let sliced = run(
        &["slice", "walls.stl", "job.ctb"],
        &[
            "--support-clearance",
            "0.4",
            "--max-tip-offset",
            "0.7",
            "--support-mesh",
            "sliced.stl",
        ],
    );
    assert!(
        sliced.status.success(),
        "{}",
        String::from_utf8_lossy(&sliced.stderr)
    );
    assert_eq!(
        fs::read(dir.join("shifted/supports.stl")).unwrap(),
        fs::read(dir.join("sliced.stl")).unwrap()
    );
    let blocked = run(
        &["preview", "walls.stl", "blocked"],
        &["--support-clearance", "0.4", "--max-tip-offset", "0.2"],
    );
    assert!(!blocked.status.success());
    assert!(String::from_utf8_lossy(&blocked.stderr).contains("Ручная опора №1"));
    assert!(!dir.join("blocked/supports.stl").exists());
    model(&dir.join("obstructed-tip.stl"), true);
    let blocked_tip = run(
        &["preview", "obstructed-tip.stl", "blocked"],
        &["--support-clearance", "0.4", "--max-tip-offset", "0.7"],
    );
    assert!(!blocked_tip.status.success());
    assert!(String::from_utf8_lossy(&blocked_tip.stderr).contains("Ручная опора №1"));
}

#[test]
fn rejected_pillar_route_leaves_the_contact_for_a_later_automatic_pass() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("walls.stl"), false);
    fs::create_dir(dir.join("preview")).unwrap();
    fs::write(
        dir.join("passes.json"),
        r#"[
            {"target":"overhangs","density":100,"diameter":0.4,"supportClearance":0.4,"maxTipOffset":0.2},
            {"target":"overhangs","density":100,"diameter":0.3,"supportClearance":0.4,"maxTipOffset":0.7}
        ]"#,
    )
    .unwrap();
    let result = Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
        .current_dir(dir)
        .args([
            "preview",
            "walls.stl",
            "preview",
            "--supports",
            "--floor-z",
            "0",
            "--support-passes",
            "passes.json",
            "--contact-report",
            "used.json",
        ])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let used: Vec<(usize, [f64; 3], f64)> =
        serde_json::from_slice(&fs::read(dir.join("used.json")).unwrap()).unwrap();
    assert_eq!(used.len(), 1);
    assert_eq!(used[0].1[..2], [0., 0.]);
    assert!((used[0].1[2] - 8.).abs() < 1e-6);
    assert_eq!(used[0].2, 0.3);
}
