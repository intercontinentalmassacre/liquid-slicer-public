use std::{fs, io::BufReader, path::Path, process::Command};
use tempfile::tempdir;

fn box_stl(path: &Path) {
    stacked_boxes(path, &[0.]);
}
fn cube_stl(path: &Path, size: f32, bottom: f64) {
    stl_io::write_stl(
        &mut fs::File::create(path).unwrap(),
        cube_triangles(size, bottom),
    )
    .unwrap();
}
fn cube_triangles(size: f32, bottom: f64) -> impl ExactSizeIterator<Item = stl_io::Triangle> {
    let top = (bottom + f64::from(size)) as f32;
    let bottom = bottom as f32;
    let vertices = [
        [0., 0., bottom],
        [size, 0., bottom],
        [size, size, bottom],
        [0., size, bottom],
        [0., 0., top],
        [size, 0., top],
        [size, size, top],
        [0., size, top],
    ];
    let indices = [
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
    indices.into_iter().map(move |t| stl_io::Triangle {
        normal: stl_io::Normal::new([0.; 3]),
        vertices: t.map(|i| stl_io::Vertex::new(vertices[i])),
    })
}

fn stacked_boxes(path: &Path, heights: &[f32]) {
    let vertices = [
        [-5., -3., 0.],
        [5., -3., 0.],
        [5., 3., 0.],
        [-5., 3., 0.],
        [-5., -3., 1.],
        [5., -3., 1.],
        [5., 3., 1.],
        [-5., 3., 1.],
    ];
    let indices = [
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
    let mut triangles = Vec::new();
    for offset in heights {
        for t in indices {
            triangles.push(stl_io::Triangle {
                normal: stl_io::Normal::new([0.; 3]),
                vertices: t.map(|i| {
                    let [x, y, z] = vertices[i];
                    stl_io::Vertex::new([x, y, z + offset])
                }),
            });
        }
    }
    stl_io::write_stl(&mut fs::File::create(path).unwrap(), triangles.into_iter()).unwrap();
}
fn cmd(dir: &Path, args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
        .current_dir(dir)
        .args(args)
        .output()
        .unwrap()
}

fn covered(mesh: &stl_io::IndexedMesh, x: f32, y: f32, z: f32) -> bool {
    mesh.faces.iter().any(|face| {
        let p = face.vertices.map(|i| mesh.vertices[i].0);
        if !p.iter().all(|v| (v[2] - z).abs() < 1e-4) {
            return false;
        }
        let (a, b, c) = (p[0], p[1], p[2]);
        let d = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
        if d.abs() < 1e-9 {
            return false;
        }
        let u = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / d;
        let v = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / d;
        u >= -1e-4 && v >= -1e-4 && u + v <= 1.0001
    })
}

fn upper_support_faces(dir: &Path, report: &str, count: usize) -> Vec<usize> {
    let report: serde_json::Value =
        serde_json::from_slice(&fs::read(dir.join(report)).unwrap()).unwrap();
    assert_eq!(report["supportExteriorFaces"].as_u64().unwrap() as usize, count);
    let records: Vec<Vec<usize>> = serde_json::from_value(report["supportTopRanges"].clone()).unwrap();
    let mut faces = Vec::new();
    for row in records {
        let (first, end, stride, repeat) = match row[..] {
            [first, end] => (first, end, 0, 1),
            [first, end, stride, repeat] => (first, end, stride, repeat),
            _ => panic!("invalid support face range: {row:?}"),
        };
        for i in 0..repeat {
            let (a, b) = (first + i * stride, end + i * stride);
            assert!(a < b && b <= count);
            assert!(faces.last().is_none_or(|&previous| previous < a));
            faces.extend(a..b);
        }
    }
    faces
}

#[test]
fn support_view_has_built_upper_faces_after_boolean_operations() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("plate.stl"));
    for (style, contacts, diameter, bottom) in [
        ("pillar", "[[0,0,0]]", "8", -1.01),
        ("tree", "[[-3,0,0],[3,0,0]]", "6", -4.5),
    ] {
        fs::write(dir.join("view-points.json"), contacts).unwrap();
        let common = [
            "--supports", "--support-style", style, "--contacts", "view-points.json",
            "--pillar-diameter", diameter, "--base-height", ".7", "--elevation", "48",
            "--hollow-stems", "--stem-min-diameter", "4", "--stem-wall", "1",
            "--stem-drain-size", "2", "--layer", ".2",
        ];
        let outputs = [format!("{style}-old"), format!("{style}-view")];
        let report = format!("{style}-view.json");
        for (i, output) in outputs.iter().enumerate() {
            fs::create_dir(dir.join(output)).unwrap();
            let mut args = vec!["preview", "plate.stl", output];
            args.extend(common);
            if i == 1 {
                args.extend(["--support-view-report", &report]);
            }
            let result = cmd(dir, &args);
            assert!(result.status.success(), "{}", String::from_utf8_lossy(&result.stderr));
        }
        let stl = |output: &str| dir.join(output).join("supports.stl");
        let path = stl(&outputs[1]);
        assert_eq!(fs::read(stl(&outputs[0])).unwrap(), fs::read(&path).unwrap());
        let mesh = stl_io::read_stl(&mut fs::File::open(path).unwrap()).unwrap();
        let upper = upper_support_faces(dir, &report, mesh.faces.len());
        assert!(!upper.is_empty() && upper.len() < mesh.faces.len());
        for (i, face) in mesh.faces.iter().enumerate() {
            let heights = face.vertices.map(|j| mesh.vertices[j][2]);
            let selected = upper.binary_search(&i).is_ok();
            if heights.iter().all(|&z| z > 0.1) {
                assert!(selected, "{style}: missing contact cap triangle");
            }
            if selected {
                assert!(heights.iter().all(|&z| z > bottom), "{style}: selected trunk or foot");
            }
        }
    }
}

#[test]
fn layer_count_at_stl_precision_preserves_real_partial_layers() {
    let dir = tempdir().unwrap();
    for (height, bottom, first, count) in [
        (10.1, 0., "0", 202),
        (10.1, 1000.1, "0", 202), // the two endpoints round independently
        (10.1002, 1000.1, "0", 203),
        (10.100001, 0., "0", 203), // the next distinct f32 above 10.1
        (10.12, 0., "0.12", 201),
        (10.17, 0., "0.12", 202),
        (10.1701, 0., "0.12", 203),
    ] {
        let file = format!("block-{height}-{bottom}.ctb");
        cube_stl(&dir.path().join("block.stl"), height, bottom);
        let export = cmd(
            dir.path(),
            &["slice", "--first-layer", first, "block.stl", &file],
        );
        assert!(
            export.status.success(),
            "{}",
            String::from_utf8_lossy(&export.stderr)
        );
        let info = cmd(dir.path(), &["ctb-info", &file]);
        let layers: Vec<[f64; 2]> = serde_json::from_slice(&info.stdout).unwrap();
        assert_eq!(layers.len(), count, "height={height}, first={first}");
    }
}

#[test]
fn native_masks_use_printer_coordinates_and_exposure_profile() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    let args = [
        "slice",
        "--offset-x",
        "12",
        "--offset-y",
        "-7",
        "--layer",
        "0.1",
        "--first-layer",
        "0.12",
        "--bottom-layers",
        "2",
        "--transition-layers",
        "2",
        "--normal",
        "3",
        "--bottom",
        "15",
        "plate.stl",
        "plate.ctb",
    ];
    let export = cmd(dir, &args);
    assert!(
        export.status.success(),
        "{}",
        String::from_utf8_lossy(&export.stderr)
    );
    let info = cmd(dir, &["ctb-info", "plate.ctb"]);
    let rows: Vec<[f64; 2]> = serde_json::from_slice(&info.stdout).unwrap();
    assert_eq!(rows.len(), 10);
    assert!((rows[0][0] - 0.12).abs() < 1e-5 && (rows[9][0] - 1.02).abs() < 1e-5);
    assert_eq!(
        rows.iter().take(5).map(|v| v[1]).collect::<Vec<_>>(),
        [15., 15., 11., 7., 3.]
    );
    let layer = cmd(dir, &["ctb-layer", "plate.ctb", "5"]);
    let mut reader = png::Decoder::new(BufReader::new(layer.stdout.as_slice()))
        .read_info()
        .unwrap();
    let mut pixels = vec![0; reader.output_buffer_size()];
    let image = reader.next_frame(&mut pixels).unwrap();
    assert_eq!((image.width, image.height), (8520, 4320));
    let at = |x, y| pixels[(y * image.width + x) as usize];
    // Model centre in mm maps to (3593,2549); adjacent white spans have the expected 10 mm width.
    assert_eq!(at(3593, 2549), 255);
    assert_eq!(at(3290, 2549), 0);
    assert_eq!(at(3890, 2549), 0);
    assert_eq!(at(3593, 2720), 0);
    let original = fs::read(dir.join("plate.ctb")).unwrap();
    assert!(!cmd(dir, &args).status.success());
    assert_eq!(fs::read(dir.join("plate.ctb")).unwrap(), original);
}

#[test]
fn native_slice_accepts_stl_precision_at_plate_edges_but_rejects_overflow() {
    let dir = tempdir().unwrap();
    box_stl(&dir.path().join("edge.stl"));
    for (name, x, y, gamma, blur, success) in [
        ("binary", "71.68002", "-35.88002", "0", "0", true),
        ("smooth", "71.68002", "-35.88002", "1", "1", true),
        ("outside-x", "71.681", "-35.88", "1", "0", false),
        ("outside-y", "71.68", "-35.881", "1", "0", false),
    ] {
        let output = cmd(
            dir.path(),
            &[
                "slice", "--layer", "0.2", "--offset-x", x, "--offset-y", y,
                "--gamma-correction", gamma, "--aa-blur", blur, "edge.stl",
                &format!("{name}.ctb"),
            ],
        );
        let stderr = String::from_utf8_lossy(&output.stderr);
        assert_eq!(output.status.success(), success, "{name}: {stderr}");
        if !success {
            assert!(stderr.contains("выходит за печатный объём"), "{stderr}");
            assert!(!dir.path().join(format!("{name}.ctb")).exists());
        }
    }
}

#[test]
fn plate_instances_keep_the_same_cavities_as_individual_exports() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    let left: Vec<_> = cube_triangles(8., 0.).collect();
    let right: Vec<_> = cube_triangles(8., 0.)
        .map(|mut tri| {
            for v in &mut tri.vertices {
                *v = stl_io::Vertex::new([v[0] + 108., v[1], v[2]]);
            }
            tri.vertices.swap(1, 2);
            tri
        })
        .collect();
    let both: Vec<_> = left.iter().chain(&right).cloned().collect();
    let mut masks = Vec::new();
    for (name, triangles, offset) in [
        ("left", &left, "-54"),
        ("right", &right, "54"),
        ("both", &both, "0"),
    ] {
        let source = format!("{name}.stl");
        let output = format!("{name}.ctb");
        stl_io::write_stl(
            &mut fs::File::create(dir.join(&source)).unwrap(),
            triangles.iter(),
        )
        .unwrap();
        let mut args = vec![
            "slice",
            &source,
            &output,
            "--hollow",
            "1.1",
            "--layer",
            ".2",
            "--offset-x",
            offset,
        ];
        if name == "both" {
            args.extend(["--part-faces", "12,12"]);
        }
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let layer = cmd(dir, &["ctb-layer", &output, "6"]);
        assert!(layer.status.success());
        masks.push(
            png::Decoder::new(std::io::Cursor::new(layer.stdout))
                .read_info()
                .unwrap(),
        );
    }
    let [left, right, both] = masks.as_mut_slice() else {
        unreachable!()
    };
    while let Some(row) = both.next_row().unwrap() {
        let a = left.next_row().unwrap().unwrap();
        let b = right.next_row().unwrap().unwrap();
        assert!(
            row.data()
                .iter()
                .zip(a.data().iter().zip(b.data()))
                .all(|(pixel, (a, b))| *pixel == *a.max(b))
        );
    }
    for counts in ["0,24", "12", "12,13", "12,18446744073709551615"] {
        assert!(
            !cmd(
                dir,
                &["slice", "both.stl", "bad.ctb", "--part-faces", counts]
            )
            .status
            .success()
        );
        assert!(!dir.join("bad.ctb").exists());
    }
}

#[test]
fn support_settings_change_native_mesh_and_manual_mode_keeps_contacts() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    let preview = |density: &str, pillar: &str, contact: &str, manual: bool| {
        let name = format!("preview-{density}-{pillar}-{contact}-{manual}");
        fs::create_dir(dir.join(&name)).unwrap();
        let mut args = vec![
            "preview",
            "--supports",
            "--support-density",
            density,
            "--pillar-diameter",
            pillar,
            "--contact-diameter",
            contact,
            "plate.stl",
            &name,
        ];
        if manual {
            args.extend(["--contacts", "points.json"]);
        }
        let res = cmd(dir, &args);
        assert!(
            res.status.success(),
            "{}",
            String::from_utf8_lossy(&res.stderr)
        );
        stl_io::read_stl(&mut fs::File::open(dir.join(&name).join("supports.stl")).unwrap())
            .unwrap()
    };
    let sparse = preview("30", "1", ".4", false);
    let dense = preview("220", "1", ".4", false);
    assert!(dense.faces.len() > sparse.faces.len());
    fs::write(dir.join("points.json"), "[[1,0,0]]").unwrap();
    let thin = preview("100", "1", ".4", true);
    let thick = preview("100", "2", ".8", true);
    let radius = |mesh: &stl_io::IndexedMesh, z: f32| {
        mesh.vertices
            .iter()
            .filter(|v| (v[2] - z).abs() < 1e-4)
            .map(|v| (v[0] - 1.).hypot(v[1]))
            .fold(0., f32::max)
    };
    assert!((radius(&thin, -1.) - 0.5).abs() < 1e-4);
    assert!((radius(&thick, -1.) - 1.).abs() < 1e-4);
    assert!((radius(&thin, 0.12) - 0.2).abs() < 1e-4);
    assert!((radius(&thick, 0.12) - 0.4).abs() < 1e-4);
}

#[test]
fn local_manual_stem_diameter_leaves_tips_and_neighbor_stem_unchanged() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("plate.stl"));
    let preview = |name: &str, points: &str| {
        fs::create_dir(dir.join(name)).unwrap();
        fs::write(dir.join("points.json"), points).unwrap();
        cmd(
            dir,
            &[
                "preview",
                "plate.stl",
                name,
                "--supports",
                "--pillar-diameter",
                "1",
                "--contact-diameter",
                ".4",
                "--contacts",
                "points.json",
            ],
        )
    };
    let baseline = preview("baseline", "[[-3,0,0],[3,0,0,0.6]]");
    let resized = preview("resized", "[[-3,0,0,0,0,0,0,0,2.4],[3,0,0,0.6]]");
    for result in [baseline, resized] {
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
    }
    let read = |name: &str| {
        stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap()).unwrap()
    };
    let radius = |mesh: &stl_io::IndexedMesh, x: f32, z: f32| {
        mesh.vertices
            .iter()
            .filter(|v| (v[2] - z).abs() < 1e-4 && v[0] * x > 0.)
            .map(|v| (v[0] - x).hypot(v[1]))
            .fold(0., f32::max)
    };
    let (baseline, resized) = (read("baseline"), read("resized"));
    for (x, z, before, after) in [
        (-3., -1., 0.5, 1.2),
        (3., -1., 0.5, 0.5),
        (-3., 0.12, 0.2, 0.2),
        (3., 0.12, 0.3, 0.3),
        (-3., -7., 1.35, 2.4),
        (3., -7., 1.35, 1.35),
    ] {
        assert!((radius(&baseline, x, z) - before).abs() < 1e-4, "{x}, {z}");
        assert!((radius(&resized, x, z) - after).abs() < 1e-4, "{x}, {z}");
    }
    let invalid = preview("invalid", "[[-3,0,0,0,0,0,0,0,0.3]]");
    assert!(!invalid.status.success());
    assert!(String::from_utf8_lossy(&invalid.stderr).contains("не больше диаметра стойки"));
}

#[test]
fn ordered_passes_preserve_first_tip_and_merge_contacts_in_preview_and_slice() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    cube_stl(&dir.join("plate.stl"), 12., 0.);
    let islands = r#"{"target":"islands","density":100,"diameter":0.8}"#;
    let overhangs = r#"{"target":"overhangs","density":400,"diameter":0.3}"#;
    let run = |name: &str, action: &str, passes: &str| {
        if action == "preview" {
            fs::create_dir(dir.join(name)).unwrap();
        }
        let report = format!("{name}.json");
        fs::write(dir.join("passes.json"), passes).unwrap();
        let res = cmd(
            dir,
            &[
                action,
                "plate.stl",
                name,
                "--supports",
                "--support-passes",
                "passes.json",
                "--contact-report",
                &report,
                "--layer",
                "0.2",
            ],
        );
        assert!(
            res.status.success(),
            "{}",
            String::from_utf8_lossy(&res.stderr)
        );
        serde_json::from_slice::<Vec<serde_json::Value>>(&fs::read(dir.join(report)).unwrap())
            .unwrap()
    };
    let run_order = format!("[{islands},{overhangs}]");
    let anchors = run("first", "preview", &run_order);
    assert!(anchors.len() > 2);
    assert_eq!(anchors[0][2], 0.8);
    assert!(anchors[1..].iter().all(|row| row[2] == 0.3));
    let reversed = run("second", "preview", &format!("[{overhangs},{islands}]"));
    assert!(reversed.iter().all(|row| row[2] == 0.3));
    assert_eq!(anchors, run("same.ctb", "slice", &run_order));
    assert_eq!(
        anchors,
        run(
            "repeated",
            "preview",
            &format!("[{islands},{overhangs},{overhangs}]")
        )
    );
    assert!(
        run("legacy", "preview", "[]")
            .iter()
            .all(|row| row.as_array().unwrap().len() == 2)
    );
}

#[test]
fn rejected_tree_contact_leaves_the_island_for_the_next_pass() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    cube_stl(&dir.join("plate.stl"), 12., 0.);
    let run = |action: &str, name: &str, base_height: u8, tip: f64| {
        if action == "preview" {
            fs::create_dir(dir.join(name)).unwrap();
        }
        fs::write(
            dir.join("passes.json"),
            format!(
                r#"[
                {{"target":"islands","density":100,"diameter":0.8,"supportStyle":"tree",
                  "penetration":0,"baseHeight":{base_height}}},
                {{"target":"islands","density":100,"diameter":0.3,"supportStyle":"pillar"}}
                ]"#
            ),
        )
        .unwrap();
        let report = format!("{name}.json");
        let mesh = format!("{name}.stl");
        let mut args = vec![
            action,
            "plate.stl",
            name,
            "--supports",
            "--elevation",
            "5",
            "--layer",
            "0.2",
            "--support-passes",
            "passes.json",
            "--contact-report",
            &report,
        ];
        if action == "slice" {
            args.extend(["--support-mesh", &mesh]);
        }
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let contacts: Vec<serde_json::Value> =
            serde_json::from_slice(&fs::read(dir.join(report)).unwrap()).unwrap();
        assert_eq!(contacts.len(), 1);
        assert_eq!(contacts[0][2], tip);
        let mesh = if action == "preview" {
            format!("{name}/supports.stl")
        } else {
            mesh
        };
        (contacts, fs::read(dir.join(mesh)).unwrap())
    };
    assert_eq!(
        run("preview", "fallback", 30, 0.3),
        run("slice", "fallback.ctb", 30, 0.3),
    );
    run("preview", "first", 1, 0.8);
}

#[test]
fn independent_passes_apply_origin_geometry_and_print_the_previewed_mesh() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    stacked_boxes(&dir.join("plate.stl"), &[0., 5.]);
    let passes = r#"[
        {"target":"islands","density":100,"diameter":0.75,"supportStyle":"tree",
         "buildPlateOnly":true,"pillarDiameter":1.5,"baseDiameter":3,"penetration":0.2,
         "headWidth":null},
        {"target":"overhangs","density":200,"diameter":0.3,"supportStyle":"pillar",
         "buildPlateOnly":false,"pillarDiameter":0.6,"angle":10,"penetration":0.4}
    ]"#;
    fs::write(dir.join("passes.json"), passes).unwrap();
    fs::create_dir(dir.join("preview")).unwrap();
    for (args, anchor) in [
        (vec!["preview", "plate.stl", "preview"], "preview.json"),
        (
            vec![
                "slice",
                "plate.stl",
                "print.ctb",
                "--support-mesh",
                "slice.stl",
            ],
            "slice.json",
        ),
    ] {
        let mut args = args;
        args.extend([
            "--supports",
            "--elevation",
            "5",
            "--layer",
            "0.2",
            "--part-faces",
            "12,12",
            "--support-passes",
            "passes.json",
            "--contact-report",
            anchor,
        ]);
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
    }
    assert_eq!(
        fs::read(dir.join("preview/supports.stl")).unwrap(),
        fs::read(dir.join("slice.stl")).unwrap()
    );
    let preview = fs::read(dir.join("preview.json")).unwrap();
    assert_eq!(preview, fs::read(dir.join("slice.json")).unwrap());
    let anchors: Vec<serde_json::Value> = serde_json::from_slice(&preview).unwrap();
    assert!(anchors.iter().any(|row| row[2] == 0.75));
    assert!(
        anchors
            .iter()
            .any(|row| row[0].as_u64().unwrap() >= 12 && row[2] == 0.3)
    );
    assert!(
        anchors
            .iter()
            .filter(|row| row[2] == 0.75)
            .all(|row| row[0].as_u64().unwrap() < 12)
    );
    let mesh = stl_io::read_stl(&mut fs::File::open(dir.join("slice.stl")).unwrap()).unwrap();
    assert!(
        mesh.vertices
            .iter()
            .any(|vertex| (vertex[2] - 0.2).abs() < 1e-4)
    );
    assert!(
        mesh.vertices
            .iter()
            .any(|vertex| (vertex[2] - 5.4).abs() < 1e-4)
    );
}

#[test]
fn tree_head_width_rejects_zero_and_too_short_values_before_generating_outputs() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[0,0,0]]").unwrap();
    for action in ["preview", "slice"] {
        for width in ["0", "0.005", "0.01"] {
            let output = if action == "slice" {
                "job.ctb"
            } else {
                "preview"
            };
            let result = cmd(
                dir,
                &[
                    action,
                    "plate.stl",
                    output,
                    "--supports",
                    "--support-style",
                    "tree",
                    "--contacts",
                    "points.json",
                    "--head-width",
                    width,
                ],
            );
            assert!(!result.status.success(), "{action}, head width {width}");
            assert!(
                String::from_utf8_lossy(&result.stderr)
                    .contains("длина наконечника должна быть больше 0,01 мм")
            );
            assert!(!dir.join(output).exists());
        }
    }
    for (name, style, width) in [
        ("automatic-tree", "tree", None),
        ("short-tree", "tree", Some("0.02")),
        ("zero-pillar", "pillar", Some("0")),
    ] {
        fs::create_dir(dir.join(name)).unwrap();
        let mut args = vec![
            "preview",
            "plate.stl",
            name,
            "--supports",
            "--support-style",
            style,
            "--contacts",
            "points.json",
            "--penetration",
            "0",
        ];
        if let Some(width) = width {
            args.extend(["--head-width", width]);
        }
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let mesh =
            stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap())
                .unwrap();
        assert!(!mesh.faces.is_empty());
    }
}

fn right_edge_at_z(tree: &stl_io::IndexedMesh, z: f32) -> f32 {
    let mut right = f32::NEG_INFINITY;
    for face in &tree.faces {
        let v = face.vertices.map(|i| tree.vertices[i]);
        for j in 0..3 {
            let (a, b) = (v[j], v[(j + 1) % 3]);
            if (a[2] <= z) != (b[2] <= z) {
                let t = (z - a[2]) / (b[2] - a[2]);
                right = right.max(a[0] + t * (b[0] - a[0]));
            }
        }
    }
    right
}

#[test]
fn short_fork_under_a_lower_contact_has_no_flange() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    let mut faces = Vec::new();
    for (x, width, bottom) in [(-1.5, 1.2, 2.85), (1.5, 0.6, 0.)] {
        for mut face in cube_triangles(1., 0.) {
            face.vertices = face.vertices.map(|v| {
                stl_io::Vertex::new([
                    x + (v[0] - 0.5) * width,
                    (v[1] - 0.5) * 1.5,
                    bottom + v[2] * (4. - bottom),
                ])
            });
            faces.push(face);
        }
    }
    stl_io::write_stl(
        &mut fs::File::create(dir.join("steps.stl")).unwrap(),
        faces.into_iter(),
    )
    .unwrap();
    fs::write(dir.join("points.json"), "[[-1.5,0,2.85],[1.5,0,0]]").unwrap();
    fs::create_dir(dir.join("preview")).unwrap();
    let result = cmd(
        dir,
        &[
            "preview",
            "--supports",
            "--support-style",
            "tree",
            "--elevation",
            "4",
            "--contacts",
            "points.json",
            "steps.stl",
            "preview",
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let mesh =
        stl_io::read_stl(&mut fs::File::open(dir.join("preview/supports.stl")).unwrap()).unwrap();
    // A 0.106 mm link used to flare by over 0.2 mm on a 1 mm shaft.
    // The merged Y should remain connected and taper gradually into the tip.
    assert_eq!(
        mesh.vertices.len() as isize - mesh.faces.len() as isize / 2,
        2
    );
    let mut prev = right_edge_at_z(&mesh, -1.2);
    for i in 1..=30 {
        let x = right_edge_at_z(&mesh, -1.2 + 0.01 * i as f32);
        assert!(
            (1.9..2.07).contains(&x) && (prev - x).abs() < 0.012,
            "exposed rim at x={x}"
        );
        prev = x;
    }
}

#[test]
fn local_tip_changes_only_the_selected_contact_on_pillars_and_trees() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("contacts.json"), "[[-2,0,0,0.8],[2,0,0]]").unwrap();
    for style in ["pillar", "tree"] {
        fs::create_dir(dir.join(style)).unwrap();
        let result = cmd(
            dir,
            &[
                "preview",
                "--supports",
                "--support-style",
                style,
                "--contacts",
                "contacts.json",
                "--contact-diameter",
                "0.4",
                "--pillar-diameter",
                "1",
                "--elevation",
                "7",
                "plate.stl",
                style,
            ],
        );
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let mesh =
            stl_io::read_stl(&mut fs::File::open(dir.join(style).join("supports.stl")).unwrap())
                .unwrap();
        for (x, expected) in [(-2.0_f32, 0.4), (2., 0.2)] {
            let radius = mesh
                .vertices
                .iter()
                .filter(|p| (p[2] - 0.12).abs() < 1e-4 && (p[0] - x).abs() < 1.)
                .map(|p| (p[0] - x).hypot(p[1]))
                .fold(0., f32::max);
            assert!((radius - expected).abs() < 1e-4, "{style} at {x}: {radius}");
        }
    }
}

#[test]
fn tree_supports_merge_contacts_above_one_base() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[-2,0,0],[2,0,0]]").unwrap();
    let preview = |style: &str, name: &str| {
        fs::create_dir(dir.join(name)).unwrap();
        let res = cmd(
            dir,
            &[
                "preview",
                "--supports",
                "--support-style",
                style,
                "--contacts",
                "points.json",
                "--elevation",
                "7",
                "--base-diameter",
                "4",
                "plate.stl",
                name,
            ],
        );
        assert!(
            res.status.success(),
            "{}",
            String::from_utf8_lossy(&res.stderr)
        );
        stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap()).unwrap()
    };
    let bed = |mesh: &stl_io::IndexedMesh| {
        let z = mesh
            .vertices
            .iter()
            .map(|v| v[2])
            .fold(f32::INFINITY, f32::min);
        mesh.vertices
            .iter()
            .filter(|v| (v[2] - z).abs() < 1e-4)
            .map(|v| v[0])
            .fold((f32::INFINITY, f32::NEG_INFINITY), |(lo, hi), x| {
                (lo.min(x), hi.max(x))
            })
    };
    let pillar = preview("pillar", "pillars");
    let tree = preview("tree", "first-tree");
    // Each fork shares its lower rim with the trunk and its tips with the
    // contact heads. Closed individual cylinders would also pass validate(),
    // so check that the entire Y has the topology of a single closed solid.
    let check_tree = |mesh: &stl_io::IndexedMesh| {
        mesh.validate().unwrap();
        assert_eq!(
            mesh.vertices.len() as isize - mesh.faces.len() as isize / 2,
            2
        );
    };
    check_tree(&tree);
    // Two separate 4 mm feet reach x = -4 and x = 4 in the pillar mode.
    let (lo, hi) = bed(&pillar);
    assert!((lo + 4.).abs() < 1e-4 && (hi - 4.).abs() < 1e-4);
    // The branching tree joins both contacts at x = -2 and 2 into one base at x = 0.
    let (lo, hi) = bed(&tree);
    assert!((lo + 2.).abs() < 1e-4 && (hi - 2.).abs() < 1e-4);
    // Follow the outer silhouette across the trunk fork and contact shoulder.
    // Checking sections also works when the rounded surface has no vertex at
    // the original angular control point.
    let right_edge = |z| right_edge_at_z(&tree, z);
    assert!((0.5..1.).contains(&right_edge(-3.)));
    for z in [-3., -1.] {
        let left_slope = (right_edge(z) - right_edge(z - 0.1)) / 0.1;
        let right_slope = (right_edge(z + 0.1) - right_edge(z)) / 0.1;
        assert!((right_slope.atan() - left_slope.atan()).abs() < 15_f32.to_radians());
    }
    let tip_right = tree
        .vertices
        .iter()
        .filter(|v| (v[2] - 0.12).abs() < 1e-5)
        .map(|v| v[0])
        .fold(f32::NEG_INFINITY, f32::max);
    assert!((tip_right - 2.2).abs() < 1e-5);
    // Probe the actual STL across both arms at the entrance to the fork.
    // A regular 20-sided section retains over 98% of its nominal radius.
    use parry3d_f64::{
        na::{Point3, Vector3},
        query::{Ray, RayCast},
        shape::Triangle,
    };
    let triangles: Vec<_> = tree
        .faces
        .iter()
        .map(|f| {
            let [a, b, c] = f
                .vertices
                .map(|i| Point3::from(tree.vertices[i].0.map(f64::from)));
            Triangle::new(a, b, c)
        })
        .collect();
    for sign in [-1., 1.] {
        for x in [0.5, 0.8, 1.] {
            let center = Point3::new(sign * x, 0., -3. + x);
            for j in 0..32 {
                let angle = std::f64::consts::TAU * j as f64 / 32.;
                let v = angle.cos() * std::f64::consts::FRAC_1_SQRT_2;
                let ray = Ray::new(center, Vector3::new(sign * v, angle.sin(), -v));
                let radius = triangles
                    .iter()
                    .filter_map(|t| t.cast_local_ray(&ray, 10., false))
                    .fold(f64::INFINITY, f64::min);
                assert!(
                    radius.is_finite() && radius >= 0.49,
                    "fork radius {radius} at {center}"
                );
            }
        }
    }
    // Nested forks with oblique split directions must stitch the same way.
    fs::write(
        dir.join("points.json"),
        "[[-3,-2,0],[-1,-1,0],[2,1,0],[4,2.5,0]]",
    )
    .unwrap();
    check_tree(&preview("tree", "nested-tree"));
    // The parent moves away from the routing polyline when these close forks
    // are rounded. A cap sized/centered on that polyline pokes out of its side.
    fs::write(
        dir.join("points.json"),
        "[[3.5,2.3,0],[-1.8,2,0],[2.7,-1.6,0],[0.7,2.6,0],[2.5,-1.3,0]]",
    )
    .unwrap();
    let clustered = preview("tree", "buried-caps");
    let floor = clustered
        .vertices
        .iter()
        .map(|v| v[2])
        .fold(f32::INFINITY, f32::min);
    for face in &clustered.faces {
        let [a, b, c] = face.vertices.map(|i| clustered.vertices[i]);
        if a[2] > floor && a[2] == b[2] && a[2] == c[2] {
            let twice_area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
            assert!(
                twice_area >= -1e-8,
                "exposed lower cap above the foot at z={}",
                a[2]
            );
        }
    }
}

#[test]
fn blocked_tree_trunk_keeps_reachable_subtrees() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    let contacts = [
        [-5., 0., 9.],
        [-3., 0., 10.],
        [3., 0., 10.],
        [5., 0., 9.],
        [30., 0., 11.],
    ];
    let mut faces = Vec::new();
    let mut add_box = |x, z, width, height| {
        for mut face in cube_triangles(1., 0.) {
            face.vertices = face.vertices.map(|v| {
                stl_io::Vertex::new([x + (v[0] - 0.5) * width, 2. * v[1] - 1., z + height * v[2]])
            });
            faces.push(face);
        }
    };
    for &[x, _, z] in &contacts {
        add_box(x, z, 1.5, 1.);
    }
    add_box(0., 0., 2.5, 1.5);
    stl_io::write_stl(
        &mut fs::File::create(dir.join("steps.stl")).unwrap(),
        faces.iter(),
    )
    .unwrap();
    fs::write(
        dir.join("contacts.json"),
        serde_json::to_vec(&contacts).unwrap(),
    )
    .unwrap();

    for (output, plate_only) in [("plate", true), ("anywhere", false)] {
        fs::create_dir(dir.join(output)).unwrap();
        let mut args = vec![
            "preview",
            "--supports",
            "--support-style",
            "tree",
            "--elevation",
            "0",
            "--contacts",
            "contacts.json",
            "steps.stl",
            output,
        ];
        if plate_only {
            args.push("--build-plate-only");
        }
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let mesh =
            stl_io::read_stl(&mut fs::File::open(dir.join(output).join("supports.stl")).unwrap())
                .unwrap();
        // CSG can leave small, nonzero triangles below stl_io's absolute
        // area tolerance. Check their winding and closure at STL precision.
        let mut edges = std::collections::HashMap::new();
        for face in &mesh.faces {
            for i in 0..3 {
                let (a, b) = (face.vertices[i], face.vertices[(i + 1) % 3]);
                let counts = edges.entry((a.min(b), a.max(b))).or_insert([0u32; 2]);
                counts[usize::from(a < b)] += 1;
            }
        }
        assert!(edges.values().all(|v| *v == [1, 1]));
        for &[x, y, z] in &contacts {
            let tip_radius = mesh
                .vertices
                .iter()
                .filter(|v| (v[2] - (z + 0.12)).abs() < 1e-5)
                .map(|v| (v[0] - x).hypot(v[1] - y))
                .filter(|r| *r < 1.)
                .fold(0., f32::max);
            assert!(
                (tip_radius - 0.2).abs() < 1e-5,
                "missing tip at x={x}, z={z} in {output}"
            );
        }
        // The remote contact always stands alone. The other four share one
        // foot on the obstacle, or two feet on the plate on opposite sides.
        let trees = if plate_only { 3 } else { 2 };
        assert_eq!(mesh.vertices.len() - mesh.faces.len() / 2, 2 * trees);
        let on_obstacle = mesh
            .vertices
            .iter()
            .any(|v| v[0].abs() < 0.3 && (v[2] - 1.5).abs() < 1e-5);
        assert_eq!(on_obstacle, !plate_only);
    }
}

#[test]
fn hollow_stem_opens_on_its_first_cavity_layer_above_the_raft() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("point.json"), "[[0,0,0]]").unwrap();
    let result = cmd(
        dir,
        &[
            "slice",
            "--supports",
            "--hollow-stems",
            "--pillar-diameter",
            "8",
            "--elevation",
            "40",
            "--base-height",
            ".7",
            "--raft-style",
            "honeycomb",
            "--layer",
            ".1",
            "--contacts",
            "point.json",
            "plate.stl",
            "stem.ctb",
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    for (index, left_wall, core, right_wall) in [
        ("36", true, true, true),    // solid base, before the first hollow layer
        ("37", false, false, true),  // open radial passage from the very first slice
        ("159", true, false, true),  // uninterrupted walls away from the ports
        ("339", true, false, false), // upper window on the opposite side
        ("387", true, true, true),   // closed again below the contact
    ] {
        let image = cmd(dir, &["ctb-layer", "stem.ctb", index]);
        assert!(image.status.success());
        let mut reader = png::Decoder::new(image.stdout.as_slice())
            .read_info()
            .unwrap();
        let mut data = vec![0; reader.output_buffer_size()];
        let info = reader.next_frame(&mut data).unwrap();
        let mid = (info.height as usize / 2) * info.width as usize + info.width as usize / 2;
        assert_eq!(
            [
                data[mid - 166] > 127,
                data[mid] > 127,
                data[mid + 166] > 127
            ],
            [left_wall, core, right_wall],
            "layer {index}"
        );
        // Check the whole escape route through the outer surface.
        if !left_wall {
            assert!(data[mid - 230..=mid].iter().all(|v| *v == 0));
        }
        if !right_wall {
            assert!(data[mid..=mid + 230].iter().all(|v| *v == 0));
        }
    }
}

#[test]
fn hollow_tree_has_measured_wall_windows_and_a_solid_fork_in_ctb() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[-3,0,0],[3,0,0]]").unwrap();
    let result = cmd(
        dir,
        &[
            "slice",
            "--supports",
            "--support-style",
            "tree",
            "--hollow-stems",
            "--pillar-diameter",
            "6",
            "--stem-min-diameter",
            "4",
            "--stem-wall",
            "1",
            "--stem-drain-size",
            "2",
            "--elevation",
            "48",
            "--layer",
            ".1",
            "--base-height",
            ".7",
            "--contacts",
            "points.json",
            "plate.stl",
            "tree.ctb",
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    // Mirrored Mars 5 Ultra mask, 0.018 mm per pixel. Sample across the upper
    // window at x = +2.85 mm, just inside the surface of the merged trunk.
    for (layer, expected_width, solid_center, enclosed_lumen) in [
        (159, None, false, true),        // intact wall between the two drains
        (315, Some(2.), false, false),   // open mouth
        (335, Some(1.24), false, false), // converging lips
        (339, Some(1.08), false, false),
        (355, Some(0.), false, true), // closed groove, lumen still hollow
        (365, Some(0.), true, true),  // enclosed end of the bevel, off axis
        (375, Some(0.), true, false), // solid all the way across
    ] {
        let image = cmd(dir, &["ctb-layer", "tree.ctb", &layer.to_string()]);
        assert!(image.status.success());
        let mut reader = png::Decoder::new(image.stdout.as_slice())
            .read_info()
            .unwrap();
        let mut data = vec![0; reader.output_buffer_size()];
        let info = reader.next_frame(&mut data).unwrap();
        let w = info.width as usize;
        let mid = (info.height as usize / 2) * w + w / 2;
        assert_eq!(data[mid] > 127, solid_center, "center at layer {layer}");
        // Flood the background of a crop surrounding the trunk. A remaining
        // dark pixel proves the exterior groove has closed around the lumen.
        const SIDE: usize = 380;
        let mut mask = Vec::with_capacity(SIDE * SIDE);
        for row in 0..SIDE {
            let start = mid - SIDE / 2 * w - SIDE / 2 + row * w;
            mask.extend(data[start..start + SIDE].iter().map(|&v| v > 127));
        }
        let mut pending = vec![0usize];
        mask[0] = true;
        while let Some(at) = pending.pop() {
            let x = at % SIDE;
            let y = at / SIDE;
            for ny in y.saturating_sub(1)..=(y + 1).min(SIDE - 1) {
                for nx in x.saturating_sub(1)..=(x + 1).min(SIDE - 1) {
                    let next = ny * SIDE + nx;
                    if !mask[next] {
                        mask[next] = true;
                        pending.push(next);
                    }
                }
            }
        }
        assert_eq!(
            mask.contains(&false),
            enclosed_lumen,
            "exterior seal at {layer}"
        );
        if let Some(expected) = expected_width {
            let width = (0..116)
                .filter(|dy| data[mid - 58 * w + dy * w + 158] < 128)
                .count() as f64
                * 0.018;
            assert!((width - expected).abs() < 0.06, "window {width} at {layer}");
        } else {
            let wall = data[mid..mid + 220].iter().filter(|v| **v > 127).count() as f64 * 0.018;
            assert!((wall - 1.).abs() < 0.05, "wall {wall}");
        }
    }
}

fn clustered_tree_slab(dir: &Path) {
    let slab = cube_triangles(1., 0.).map(|mut face| {
        face.vertices = face
            .vertices
            .map(|p| stl_io::Vertex::new([28. * p[0] - 14., 22. * p[1] - 11., p[2]]));
        face
    });
    stl_io::write_stl(&mut fs::File::create(dir.join("slab.stl")).unwrap(), slab).unwrap();
    let points: Vec<_> = (-3..=3)
        .flat_map(|x| (-2..=2).map(move |y| [3 * x, 3 * y, 0]))
        .collect();
    fs::write(
        dir.join("points.json"),
        serde_json::to_vec(&points).unwrap(),
    )
    .unwrap();
}

#[test]
fn compact_merged_trunk_has_two_open_drains_below_its_fork() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    clustered_tree_slab(dir);
    let result = cmd(
        dir,
        &[
            "slice",
            "--supports",
            "--support-style",
            "tree",
            "--elevation",
            "27",
            "--hollow-stems",
            "--stem-min-diameter",
            "1",
            "--stem-wall",
            ".35",
            "--stem-drain-size",
            ".3",
            "--contacts",
            "points.json",
            "--layer",
            ".1",
            "slab.stl",
            "compact.ctb",
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    // The 35 contacts merge into a 5.06 mm trunk with only 6.48 mm
    // between the foot and the reserved part of the junction.
    for (layer, left, core, right) in [
        (8, true, true, true),
        (12, false, false, true),
        (22, true, false, true),
        (38, true, false, false),
        (78, true, true, true),
    ] {
        let image = cmd(dir, &["ctb-layer", "compact.ctb", &layer.to_string()]);
        assert!(image.status.success());
        let mut reader = png::Decoder::new(image.stdout.as_slice())
            .read_info()
            .unwrap();
        let mut data = vec![0; reader.output_buffer_size()];
        let info = reader.next_frame(&mut data).unwrap();
        let w = info.width as usize;
        let center = info.height as usize / 2 * w + w / 2 - 16;
        assert_eq!(
            [
                data[center - 130] > 127,
                data[center] > 127,
                data[center + 130] > 127
            ],
            [left, core, right],
            "layer {layer}"
        );
        if !left {
            assert!(data[center - 155..=center].iter().all(|v| *v == 0));
        }
        if !right {
            assert!(data[center..=center + 155].iter().all(|v| *v == 0));
        }
    }
}

#[test]
fn automatic_tree_foot_scales_with_the_merged_trunk() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    clustered_tree_slab(dir);
    for name in ["auto", "manual"] {
        fs::create_dir(dir.join(name)).unwrap();
        let mut args = vec![
            "preview",
            "--supports",
            "--support-style",
            "tree",
            "--elevation",
            "27",
            "--contacts",
            "points.json",
            "slab.stl",
            name,
        ];
        if name == "manual" {
            args.extend(["--base-diameter", "4"]);
        }
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let mesh =
            stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap())
                .unwrap();
        let diameter_at = |z: f32| {
            let (lo, hi) = mesh
                .vertices
                .iter()
                .filter(|p| (p[2] - z).abs() < 1e-5)
                .map(|p| p[0])
                .fold((f32::INFINITY, f32::NEG_INFINITY), |(lo, hi), x| {
                    (lo.min(x), hi.max(x))
                });
            hi - lo
        };
        let trunk = diameter_at(-26.35);
        assert!(trunk > 4.);
        let expected = if name == "auto" { 2. * trunk } else { 4. };
        assert!((diameter_at(-27.) - expected).abs() < 1e-4);
    }
}

#[test]
fn shared_tree_checks_the_width_of_the_trunk_and_foot() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    fs::write(dir.join("points.json"), "[[-3,0,10],[3,0,10]]").unwrap();
    for (case, offset, size, feet) in [
        ("shaft", [0.39, 0.21, 2.50], [0.14, 0.12, 0.12], 2),
        ("foot", [1.06, 0.14, 0.00], [0.12, 0.13, 0.09], 2),
        // At this height the bevel has already narrowed.
        ("beside-bevel", [1.10, 0.14, 0.51], [0.12, 0.13, 0.08], 1),
        // This corner overlaps the trunk's bounding box but clears the shaft.
        ("beside-shaft", [0.50, 0.48, 2.50], [0.12, 0.12, 0.12], 1),
        // A wall crosses the shaft, with all of its vertices outside it.
        ("thin-wall", [0.25, -2.00, 2.500], [0.02, 4., 0.015], 2),
        // A small obstacle clips the flank of the inclined right branch.
        ("branch-flank", [1.50, 0.31, 7.50], [0.08, 0.06, 0.05], 2),
        ("wide-branch", [1.48, 0.533033, 7.49], [0.04, 0.04, 0.02], 2),
        ("tapered-branch", [1.98, 0.515355, 7.99], [0.04, 0.04, 0.02], 2),
        ("beside-branch", [1.50, 0.56, 7.50], [0.08, 0.06, 0.05], 1),
    ] {
        let mut faces = Vec::new();
        for (origin, dimensions) in [
            ([-3.6, -0.75, 10.], [1.2, 1.5, 1.]),
            ([2.4, -0.75, 10.], [1.2, 1.5, 1.]),
            ([14., 0., 0.], [1., 1., 1.]),
            (offset, size),
        ] {
            faces.extend(cube_triangles(1., 0.).map(|mut face| {
                face.vertices = face.vertices.map(|p| {
                    stl_io::Vertex::new(std::array::from_fn(|k| origin[k] + p[k] * dimensions[k]))
                });
                face
            }));
        }
        stl_io::write_stl(
            &mut fs::File::create(dir.join("ledges.stl")).unwrap(),
            faces.iter(),
        )
        .unwrap();
        fs::create_dir(dir.join(case)).unwrap();
        let result = cmd(
            dir,
            &[
                "preview",
                "--supports",
                "--support-style",
                "tree",
                "--build-plate-only",
                "--elevation",
                "0",
                "--contacts",
                "points.json",
                "ledges.stl",
                case,
            ],
        );
        assert!(
            result.status.success(),
            "{case}: {}",
            String::from_utf8_lossy(&result.stderr)
        );
        let mesh =
            stl_io::read_stl(&mut fs::File::open(dir.join(case).join("supports.stl")).unwrap())
                .unwrap();
        assert_eq!(covered(&mesh, 0., 0., 0.), feet == 1, "{case}: shared foot");
        for x in [-3., 3.] {
            assert_eq!(covered(&mesh, x, 0., 0.), feet == 2, "{case}: foot at {x}");
            assert!(
                covered(&mesh, x, 0., 10.12),
                "{case}: missing contact at {x}"
            );
        }
        if case == "wide-branch" {
            let result = cmd(
                dir,
                &[
                    "slice",
                    "--supports",
                    "--support-style",
                    "tree",
                    "--build-plate-only",
                    "--elevation",
                    "0",
                    // Offset the bounds midpoint so (0, 0) maps to the mask centre.
                    "--offset-x",
                    "5.7",
                    "--offset-y",
                    "0.125",
                    "--contacts",
                    "points.json",
                    "ledges.stl",
                    "wide-branch.ctb",
                ],
            );
            assert!(
                result.status.success(),
                "{}",
                String::from_utf8_lossy(&result.stderr)
            );
            let image = cmd(dir, &["ctb-layer", "wide-branch.ctb", "0"]);
            assert!(image.status.success());
            let mut reader = png::Decoder::new(image.stdout.as_slice())
                .read_info()
                .unwrap();
            let mut data = vec![0; reader.output_buffer_size()];
            let info = reader.next_frame(&mut data).unwrap();
            let width = info.width as usize;
            let center = info.height as usize / 2 * width + width / 2;
            // The default Mars 5 Ultra has 0.018 mm pixels.
            let dx = (3.0_f64 / 0.018).round() as usize;
            assert!(data[center] < 128, "unexpected shared foot in slice");
            assert!(data[center - dx] > 127 && data[center + dx] > 127);
        }
    }
}

#[test]
fn clustered_tree_shoulders_have_no_inclined_ledges() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(
        dir.join("points.json"),
        "[[-2.3,-0.6,0],[-2.1,2.5,0],[1.8,-1.3,0],[-2.1,0.1,0],[0.8,-2.2,0]]",
    )
    .unwrap();
    let result = cmd(
        dir,
        &[
            "preview",
            "--supports",
            "--support-style",
            "tree",
            "--elevation",
            "9",
            "--contacts",
            "points.json",
            "plate.stl",
            ".",
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let mesh = stl_io::read_stl(&mut fs::File::open(dir.join("supports.stl")).unwrap()).unwrap();
    // Between the foot and tips, the old elbow had a 0.060 mm² shelf.
    // Include tilted facets on either side of the branch, even with buried caps.
    let mut ledge_area = 0.;
    for face in &mesh.faces {
        let [a, b, c] = face
            .vertices
            .map(|i| parry3d_f64::na::Point3::from(mesh.vertices[i].0.map(f64::from)));
        let z = (a.z + b.z + c.z) / 3.;
        if (-8.2..0.10).contains(&z) {
            let cross = (b - a).cross(&(c - a));
            let twice_area = cross.norm();
            if cross.z.abs() > 0.93 * twice_area {
                ledge_area += 0.5 * twice_area;
            }
        }
    }
    assert!(ledge_area < 1e-5, "exposed shelf area {ledge_area} mm²");
}

#[test]
fn grid_raft_builds_cross_bars_under_support_feet() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[-2,0,0],[2,0,0]]").unwrap();
    fs::create_dir(dir.join("raft")).unwrap();
    let args = [
        "preview",
        "--supports",
        "--support-style",
        "tree",
        "--contacts",
        "points.json",
        "--elevation",
        "7",
        "--base-diameter",
        "4",
        "--raft-style",
        "grid",
        "--raft-thickness",
        "1.2",
        "--raft-margin",
        "4",
        "--grid-opening",
        "2",
        "--grid-spacing",
        "1",
        "plate.stl",
        "raft",
    ];
    let res = cmd(dir, &args);
    assert!(
        res.status.success(),
        "{}",
        String::from_utf8_lossy(&res.stderr)
    );
    let mesh =
        stl_io::read_stl(&mut fs::File::open(dir.join("raft").join("supports.stl")).unwrap())
            .unwrap();
    // A scraper can enter the gap under the upper perimeter.
    assert!(!covered(&mesh, 0., 5.5, -7.));
    assert!(covered(&mesh, 0., 5.5, -5.8));
    assert!(covered(&mesh, 0.5, 0.5, -7.));
    assert!(!covered(&mesh, 0., 3., -7.));
    // The raft spans support feet plus margin, and supports start at its top.
    let x = mesh
        .vertices
        .iter()
        .map(|v| v[0])
        .fold((f32::INFINITY, f32::NEG_INFINITY), |(lo, hi), v| {
            (lo.min(v), hi.max(v))
        });
    assert!((x.0 + 6.).abs() < 1e-4 && (x.1 - 6.).abs() < 1e-4);
    assert!(mesh.vertices.iter().any(|v| (v[2] + 5.8).abs() < 1e-4));
}

#[test]
fn grid_raft_joins_foot_in_a_large_opening_to_the_lattice() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[0,0,0]]").unwrap();
    for (opening, lattice_x) in [("20", 9.9), ("10", 10.9)] {
        let output = format!("grid-{opening}.ctb");
        let result = cmd(
            dir,
            &[
                "slice",
                "--supports",
                "--contacts",
                "points.json",
                "--elevation",
                "7",
                "--base-diameter",
                "2",
                "--raft-style",
                "grid",
                "--raft-thickness",
                "1.2",
                "--raft-margin",
                "12",
                "--grid-opening",
                opening,
                "--grid-spacing",
                "1",
                "--layer",
                "0.2",
                "plate.stl",
                &output,
            ],
        );
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        for layer in ["0", "5"] {
            let mask = cmd(dir, &["ctb-layer", &output, layer]);
            assert!(mask.status.success());
            let mut reader = png::Decoder::new(BufReader::new(mask.stdout.as_slice()))
                .read_info()
                .unwrap();
            let mut pixels = vec![0; reader.output_buffer_size()];
            let image = reader.next_frame(&mut pixels).unwrap();
            let (width, height) = (image.width as usize, image.height as usize);
            let at = |x: f64, y: f64| {
                let col = (width as f64 / 2. - x / 0.018).round() as usize;
                let row = (height as f64 / 2. - y / 0.018).round() as usize;
                row * width + col
            };
            let foot = at(0., 0.);
            let lattice = at(lattice_x, 3.);
            assert_eq!(pixels[foot], 255);
            assert_eq!(pixels[lattice], 255);
            assert_eq!(pixels[at(-4., -4.)], 0);
            // A 10 mm opening puts the foot at the intersection of two bars.
            let opposite = if opening == "10" { 255 } else { 0 };
            assert_eq!(pixels[at(-4., 0.)], opposite);
            assert_eq!(pixels[at(0., -4.)], opposite);
            let mut queue = std::collections::VecDeque::from([foot]);
            pixels[foot] = 0;
            while let Some(index) = queue.pop_front() {
                for neighbour in [index - 1, index + 1, index - width, index + width] {
                    if pixels[neighbour] > 127 {
                        pixels[neighbour] = 0;
                        queue.push_back(neighbour);
                    }
                }
            }
            assert_eq!(
                pixels[lattice], 0,
                "pad and lattice must be connected at layer {layer}, opening {opening}"
            );
        }
    }
}

#[test]
fn honeycomb_raft_leaves_hex_cells_open() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[-2,0,0],[2,0,0]]").unwrap();
    fs::create_dir(dir.join("honey")).unwrap();
    let options = [
        "--supports",
        "--support-style",
        "tree",
        "--contacts",
        "points.json",
        "--elevation",
        "7",
        "--base-diameter",
        "4",
        "--raft-style",
        "honeycomb",
        "--raft-thickness",
        "1.2",
        "--raft-slope",
        "45",
        "--grid-opening",
        "2",
        "--grid-spacing",
        "0.8",
    ];
    let run = |action: &str, output: &str, margin: &str| {
        let mut args = vec![action];
        args.extend(options);
        args.extend(["--raft-margin", margin, "plate.stl", output]);
        cmd(dir, &args)
    };
    let res = run("preview", "honey", "7");
    assert!(
        res.status.success(),
        "{}",
        String::from_utf8_lossy(&res.stderr)
    );
    let mesh =
        stl_io::read_stl(&mut fs::File::open(dir.join("honey").join("supports.stl")).unwrap())
            .unwrap();
    // One complete open perimeter cell; its raised lip overhangs a recessed base.
    assert!(!covered(&mesh, 6.928, 0., -7.));
    assert!(!covered(&mesh, 9.65, 0., -7.));
    assert!(covered(&mesh, 9.65, 0., -5.8));
    assert!(!covered(&mesh, 9.65, 6., -5.8));

    let result = run("slice", "honey.ctb", "7");
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let layer = cmd(dir, &["ctb-layer", "honey.ctb", "0"]);
    assert!(layer.status.success());
    let mut reader = png::Decoder::new(BufReader::new(layer.stdout.as_slice()))
        .read_info()
        .unwrap();
    let mut pixels = vec![0; reader.output_buffer_size()];
    let image = reader.next_frame(&mut pixels).unwrap();
    // A central square inside the tree foot crosses several honeycomb walls.
    // Their winding must add to the disk rather than cut channels through it.
    let cx = image.width as usize / 2;
    let cy = image.height as usize / 2;
    for y in cy - 50..=cy + 50 {
        let center = y * image.width as usize + cx;
        assert!(pixels[center - 50..=center + 50].iter().all(|p| *p == 255));
    }
    let at = |pixels: &[u8], x: f64, y: f64| {
        let col = (cx as f64 - x / 0.018).round() as usize;
        let row = (cy as f64 - y / 0.018).round() as usize;
        pixels[row * image.width as usize + col]
    };
    assert_eq!(at(&pixels, 6.928, 0.), 0);
    assert_eq!(at(&pixels, 9.65, 0.), 0);
    // Last layer of the raft: the hole stays open and the outside follows
    // the cell edges. A surrounding rectangle would span the same X at every Y.
    let last = cmd(dir, &["ctb-layer", "honey.ctb", "23"]);
    assert!(last.status.success());
    png::Decoder::new(BufReader::new(last.stdout.as_slice()))
        .read_info()
        .unwrap()
        .next_frame(&mut pixels)
        .unwrap();
    assert_eq!(at(&pixels, 9.65, 0.), 255);
    assert_eq!(at(&pixels, 9.65, 6.), 0);
    assert_eq!(at(&pixels, 6.928, 0.), 0);
    // A 4 mm tree foot with zero requested margin should fit on one cell.
    // Keep the pad solid even where its edge extends beyond the lower wall.
    fs::create_dir(dir.join("compact")).unwrap();
    let compact = run("preview", "compact", "0");
    assert!(
        compact.status.success(),
        "{}",
        String::from_utf8_lossy(&compact.stderr)
    );
    let compact_mesh =
        stl_io::read_stl(&mut fs::File::open(dir.join("compact/supports.stl")).unwrap()).unwrap();
    assert!(covered(&compact_mesh, 2.25, 0., -7.));
    assert!(compact_mesh.vertices.iter().all(|v| v[0].abs() < 4.));
}

#[test]
fn grid_raft_must_fit_below_model_lift() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[0,0,0]]").unwrap();
    fs::create_dir(dir.join("bad")).unwrap();
    let res = cmd(
        dir,
        &[
            "preview",
            "--supports",
            "--contacts",
            "points.json",
            "--elevation",
            "0.5",
            "--raft-style",
            "grid",
            "--raft-thickness",
            "1",
            "plate.stl",
            "bad",
        ],
    );
    assert!(!res.status.success());
    assert!(String::from_utf8_lossy(&res.stderr).contains("ниже подъёма модели"));
}

#[test]
fn slice_writes_a_hollow_model() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    let res = cmd(
        dir,
        &[
            "slice",
            "--hollow",
            "0.2",
            "--hollow-quality",
            "0.3",
            "--cavity-mesh",
            "inner.stl",
            "--auto-drain",
            "--layer",
            "0.1",
            "plate.stl",
            "hollow.ctb",
        ],
    );
    assert!(
        res.status.success(),
        "{}",
        String::from_utf8_lossy(&res.stderr)
    );
    assert!(cmd(dir, &["ctb-info", "hollow.ctb"]).status.success());
    let shell = stl_io::read_stl(&mut fs::File::open(dir.join("inner.stl")).unwrap()).unwrap();
    let (bottom, top) = shell
        .vertices
        .iter()
        .fold((f32::INFINITY, f32::NEG_INFINITY), |(lo, hi), p| {
            (lo.min(p[2]), hi.max(p[2]))
        });
    assert!((bottom - 0.2).abs() < 0.01 && (top - 0.8).abs() < 0.01);
}

#[test]
fn model_lattice_pitch_overrides_the_print_profile() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    let triangles: Vec<_> = [0., 12., 24.]
        .into_iter()
        .flat_map(|z| cube_triangles(10., z))
        .collect();
    stl_io::write_stl(
        &mut fs::File::create(dir.join("parts.stl")).unwrap(),
        triangles.into_iter(),
    )
    .unwrap();
    fs::write(
        dir.join("settings.json"),
        r#"[{"cavitySpacing":0},{"cavitySpacing":2},{}]"#,
    )
    .unwrap();
    for profile in [false, true] {
        let name = if profile { "on" } else { "off" };
        fs::create_dir(dir.join(name)).unwrap();
        let mut args = vec![
            "preview",
            "parts.stl",
            name,
            "--hollow",
            "1.5",
            "--part-faces",
            "12,12,12",
            "--part-settings",
            "settings.json",
        ];
        if profile {
            args.push("--cavity-supports");
        }
        let run = cmd(dir, &args);
        assert!(
            run.status.success(),
            "{}",
            String::from_utf8_lossy(&run.stderr)
        );
        let mesh =
            stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap())
                .unwrap();
        let mut counts = [0; 3];
        for tri in mesh.faces {
            let z = mesh.vertices[tri.vertices[0]][2];
            counts[(z / 12.) as usize] += 1;
        }
        assert_eq!(counts[0], 0);
        assert!(counts[1] > 0 && counts[1] > counts[2]);
        assert_eq!(counts[2] > 0, profile);
    }
}

#[test]
fn crossed_infill_matches_preview_layers_and_leaves_drain_clear() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    cube_stl(&dir.join("cube.stl"), 10., 0.);
    let run = |action: &str, output: &str, options: &[&str]| {
        let mut args = vec![
            action,
            "cube.stl",
            output,
            "--hollow",
            "1.5",
            "--cavity-supports",
            "--layer",
            "0.2",
        ];
        args.extend(options);
        let res = cmd(dir, &args);
        assert!(
            res.status.success(),
            "{}",
            String::from_utf8_lossy(&res.stderr)
        );
    };
    // Infill must work with external supports turned off. At the node all
    // four rods meet. Higher up the two X and two Y arms separate.
    run("preview", ".", &[]);
    run("slice", "job.ctb", &["--support-mesh", "sliced.stl"]);
    assert_eq!(
        fs::read(dir.join("supports.stl")).unwrap(),
        fs::read(dir.join("sliced.stl")).unwrap()
    );
    let check = |file, index, points: &[(f64, f64, u8)]| {
        let layer = cmd(dir, &["ctb-layer", file, index]);
        assert!(layer.status.success());
        let mut reader = png::Decoder::new(layer.stdout.as_slice())
            .read_info()
            .unwrap();
        let mut pixels = vec![0; reader.output_buffer_size()];
        let frame = reader.next_frame(&mut pixels).unwrap();
        for &(x, y, value) in points {
            let col = (f64::from(frame.width) / 2. - x / 0.018).round() as usize;
            let row = (f64::from(frame.height) / 2. - y / 0.018).round() as usize;
            assert_eq!(
                pixels[row * frame.width as usize + col],
                value,
                "{file} layer {index} at {x},{y}"
            );
        }
    };
    check("job.ctb", "24", &[(0., 0., 255), (1., 0., 0)]);
    check(
        "job.ctb",
        "30",
        &[
            (0., 0., 0),
            (-1.1, 0., 255),
            (1.1, 0., 255),
            (0., -1.1, 255),
            (0., 1.1, 255),
            (1.1, 1.1, 0),
        ],
    );
    fs::write(
        dir.join("marks.json"),
        r#"[{"point":[2.5,5,0],"normal":[0,0,1]}]"#,
    )
    .unwrap();
    run(
        "slice",
        "drained.ctb",
        &["--drains", "marks.json", "--drain-depth", "3"],
    );
    let live = cmd(
        dir,
        &[
            "prepare-drains",
            ".",
            "--model",
            "cube.stl",
            "--hollow",
            "1.5",
            "--cavity-supports",
            "--drains",
            "marks.json",
            "--drain-depth",
            "3",
            "--auto-drain",
        ],
    );
    assert!(
        live.status.success(),
        "{}",
        String::from_utf8_lossy(&live.stderr)
    );
    run(
        "slice",
        "automatic.ctb",
        &[
            "--support-mesh",
            "automatic.stl",
            "--drains",
            "marks.json",
            "--drain-depth",
            "3",
            "--auto-drain",
        ],
    );
    assert_eq!(
        fs::read(dir.join("automatic.stl")).unwrap(),
        fs::read(dir.join("lattice.stl")).unwrap()
    );
    check("drained.ctb", "12", &[(-2.5, 0., 0)]);
    check("job.ctb", "12", &[(-2.5, 0., 255)]);
    fs::write(dir.join("part.json"), r#"[{"brightness":50}]"#).unwrap();
    run(
        "slice",
        "dense.ctb",
        &["--cavity-spacing", "2", "--part-settings", "part.json"],
    );
    check("dense.ctb", "24", &[(2., 0., 129), (4.5, 0., 129)]);
    check("job.ctb", "24", &[(2., 0., 0)]);
}

#[test]
fn drain_hole_opens_the_hollow_shell() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    cube_stl(&dir.join("cube.stl"), 10., 0.);
    fs::write(
        dir.join("drains.json"),
        r#"[{"point":[5,5,10],"normal":[0,0,-1],"sides":5}]"#,
    )
    .unwrap();
    let res = cmd(
        dir,
        &[
            "slice",
            "--printer",
            "saturn4-ultra16k",
            "--hollow",
            "1",
            "--hollow-quality",
            "0.5",
            "--cavity-mesh",
            "geometry.stl",
            "--drain-preview",
            "geometry.json",
            "--drains",
            "drains.json",
            "--drain-diameter",
            "2",
            "--drain-depth",
            "3",
            "--layer",
            "0.1",
            "cube.stl",
            "drain.ctb",
        ],
    );
    assert!(
        res.status.success(),
        "{}",
        String::from_utf8_lossy(&res.stderr)
    );
    let layout: serde_json::Value =
        serde_json::from_slice(&fs::read(dir.join("geometry.json")).unwrap()).unwrap();
    let geometry =
        stl_io::read_stl(&mut fs::File::open(dir.join("geometry.stl")).unwrap()).unwrap();
    let shells = layout["shells"][0].as_u64().unwrap() as usize;
    let cutter = layout["cutters"][0][1].as_u64().unwrap() as usize;
    assert!(shells > 0 && layout["cutters"][0][0].is_null());
    assert_eq!(cutter, 20); // Five sides yield ten wall triangles and ten cap triangles.
    assert_eq!(geometry.faces.len(), shells + cutter);
    let live = cmd(
        dir,
        &[
            "prepare-drains",
            ".",
            "--model",
            "cube.stl",
            "--drains",
            "drains.json",
            "--hollow",
            "1",
            "--hollow-quality",
            "0.5",
            "--drain-diameter",
            "2",
            "--drain-depth",
            "3",
        ],
    );
    assert!(
        live.status.success(),
        "{}",
        String::from_utf8_lossy(&live.stderr)
    );
    let counts: Vec<usize> = serde_json::from_slice(&live.stdout).unwrap();
    assert_eq!(counts, [cutter]);
    // Binary STL has an 84-byte header followed by the triangle records.
    let sliced = fs::read(dir.join("geometry.stl")).unwrap();
    let shell = fs::read(dir.join("shell.stl")).unwrap();
    let tools = fs::read(dir.join("cutters.stl")).unwrap();
    assert_eq!(sliced[84..], [&shell[84..], &tools[84..]].concat());
    let layer = cmd(dir, &["ctb-layer", "drain.ctb", "95"]);
    let mut png = png::Decoder::new(BufReader::new(layer.stdout.as_slice()))
        .read_info()
        .unwrap();
    let mut pixels = vec![0; png.output_buffer_size()];
    let image = png.next_frame(&mut pixels).unwrap();
    let at = |x: u32, y: u32| pixels[(y * image.width + x) as usize];
    // The camera looks at the plate centre; the 2 mm hole is black inside a white wall.
    assert_eq!(at(7560, 3115), 0);
    assert_eq!(at(7860, 3115), 255);
}

#[test]
fn bracing_ties_nearby_pillars_together() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    fs::write(dir.join("points.json"), "[[-2,0,0],[2,0,0]]").unwrap();
    let preview = |name: &str, bracing: bool, elevation: &str, dimensions: &[&str]| {
        fs::create_dir(dir.join(name)).unwrap();
        let mut args = vec![
            "preview",
            "--supports",
            "--contacts",
            "points.json",
            "--elevation",
            elevation,
            "plate.stl",
            name,
        ];
        if bracing {
            args.push("--bracing");
        }
        args.extend_from_slice(dimensions);
        let res = cmd(dir, &args);
        assert!(
            res.status.success(),
            "{}",
            String::from_utf8_lossy(&res.stderr)
        );
        stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap()).unwrap()
    };
    let plain = preview("plain", false, "7", &[]);
    let braced = preview("braced", true, "7", &[]);
    assert!(braced.faces.len() > plain.faces.len());
    // Probe the diagonal at quarter span on either side of its midpoint.
    // These rays miss both posts and would miss the old horizontal rail.
    let hits = |mesh: &stl_io::IndexedMesh, x, z| {
        use parry3d_f64::{
            na::{Point3, Vector3},
            query::{Ray, RayCast},
            shape::Triangle,
        };
        let ray = Ray::new(Point3::new(x, -1., z), Vector3::y());
        mesh.faces.iter().any(|f| {
            let [a, b, c] = f
                .vertices
                .map(|i| Point3::from(mesh.vertices[i].0.map(f64::from)));
            Triangle::new(a, b, c)
                .cast_local_ray(&ray, 2., false)
                .is_some()
        })
    };
    for (x, z) in [(-1., -4.86), (1., -2.49)] {
        assert!(hits(&braced, x, z));
        assert!(!hits(&plain, x, z));
        assert!(!hits(&braced, -x, z));
    }
    // Two diagonals meet at the first interior node. In the transverse
    // direction its outline must fit inside the 1 mm post.
    let tall = preview("tall", true, "16", &[]);
    assert!(hits(&tall, 1., -11.4) && hits(&tall, 1., -8.7));
    let width = tall
        .vertices
        .iter()
        .filter(|v| (v[2] + 10.05).abs() < 0.8)
        .map(|v| v[1].abs())
        .fold(0., f32::max);
    assert!(
        width <= 0.50001,
        "joint protrudes from the post by {} mm",
        width - 0.5
    );
    let short_span = preview("short_span", true, "7", &["--brace-xy-interval", "3"]);
    let high_start = preview("high_start", true, "7", &["--brace-start-height", "5"]);
    assert_eq!(short_span.faces.len(), plain.faces.len());
    assert_eq!(high_start.faces.len(), plain.faces.len());
    let wide = preview("wide", true, "16", &["--brace-diameter", "0.9"]);
    assert_ne!(wide.vertices, tall.vertices);
    let wide_pitch = preview("wide_pitch", true, "16", &["--brace-z-interval", "9"]);
    assert!(wide_pitch.faces.len() < tall.faces.len());

}

#[test]
fn print_profile_changes_foot_head_and_allowed_support_origins() {
    let tmp = tempdir().unwrap();
    let dir = tmp.path();
    stacked_boxes(&dir.join("stack.stl"), &[0., 4.]);
    let preview = |name: &str, options: &[&str]| {
        fs::create_dir(dir.join(name)).unwrap();
        let mut args = vec![
            "preview",
            "--supports",
            "--base-height",
            "1.4",
            "--head-width",
            "3",
            "--penetration",
            "0.4",
            "stack.stl",
            name,
        ];
        args.extend_from_slice(options);
        cmd(dir, &args)
    };
    let read = |name: &str| {
        stl_io::read_stl(&mut fs::File::open(dir.join(name).join("supports.stl")).unwrap()).unwrap()
    };
    assert!(preview("all", &[]).status.success());
    assert!(preview("bed", &["--build-plate-only"]).status.success());
    let all = read("all");
    let bed = read("bed");
    assert!(all.vertices.iter().any(|v| v[2] > 4.));
    assert!(bed.vertices.iter().all(|v| v[2] < 1.));
    // Floor at -7, contact surface at zero. End of the foot and shoulder of the head.
    for z in [-5.6, -2.6] {
        assert!(bed.vertices.iter().any(|v| (v[2] - z).abs() < 0.0001));
    }
    fs::write(dir.join("point.json"), "[[0,0,4]]").unwrap();
    let blocked = preview(
        "manual",
        &["--contacts", "point.json", "--build-plate-only"],
    );
    assert!(!blocked.status.success());
    assert!(String::from_utf8_lossy(&blocked.stderr).contains("Под ручной точкой"));
}

#[test]
fn goo_export_keeps_profile_exposures_and_pixel_position() {
    let dir = tempdir().unwrap();
    let dir = dir.path();
    box_stl(&dir.join("plate.stl"));
    let args = [
        "slice",
        "--printer",
        "elegoo-mars-4",
        "--offset-x",
        "12",
        "--offset-y",
        "-7",
        "--layer",
        "0.1",
        "--first-layer",
        "0.12",
        "--bottom-layers",
        "2",
        "--transition-layers",
        "2",
        "--bottom",
        "15",
        "--normal",
        "3",
        "plate.stl",
        "plate.goo",
    ];
    let export = cmd(dir, &args);
    assert!(
        export.status.success(),
        "{}",
        String::from_utf8_lossy(&export.stderr)
    );
    let info = cmd(dir, &["goo-info", "plate.goo"]);
    let rows: Vec<[f64; 2]> = serde_json::from_slice(&info.stdout).unwrap();
    assert_eq!(rows.len(), 10);
    assert!((rows[0][0] - 0.12).abs() < 1e-5);
    assert_eq!(
        rows[..5].iter().map(|r| r[1]).collect::<Vec<_>>(),
        [15., 15., 11., 7., 3.]
    );
    let layer = cmd(dir, &["goo-layer", "plate.goo", "5"]);
    let mut picture = png::Decoder::new(BufReader::new(layer.stdout.as_slice()))
        .read_info()
        .unwrap();
    let mut pixels = vec![0; picture.output_buffer_size()];
    let image = picture.next_frame(&mut pixels).unwrap();
    assert_eq!((image.width, image.height), (8520, 4320));
    assert_eq!(pixels[2549 * 8520 + 3593], 255);
    assert_eq!(pixels[2549 * 8520 + 3890], 0);
    let mut wrong_extension = args;
    *wrong_extension.last_mut().unwrap() = "wrong.ctb";
    assert!(!cmd(dir, &wrong_extension).status.success());
    assert!(!dir.join("wrong.ctb").exists());
}

#[test]
fn classic_ctb_encodes_motor_time_in_light_off_delay_and_opens_in_preview() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("plate.stl"));
    let result = cmd(
        dir,
        &[
            "slice",
            "--printer",
            "phrozen-sonic-mighty-4k",
            "--bottom-layers",
            "1",
            "--transition-layers",
            "0",
            "--bottom-rest",
            "3",
            "--rest",
            "2",
            "plate.stl",
            "classic.ctb",
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let bytes = fs::read(dir.join("classic.ctb")).unwrap();
    let word = |at: usize| u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap());
    let real = |at| f32::from_bits(word(at));
    assert_eq!((word(0), word(4)), (0x12fd0086, 3));
    let params = word(84) as usize;
    let directory = word(64) as usize;
    // 8/6 mm at 60 mm/min up and 150 mm/min down, plus the requested rest.
    for (i, expected) in [14.2, 10.4].into_iter().enumerate() {
        assert!((real(params + 32 + i * 4) - expected).abs() < 0.001);
        assert!((real(directory + 36 * i + 8) - expected).abs() < 0.001);
    }
    let info = cmd(dir, &["ctb-info", "classic.ctb"]);
    let rows: Vec<[f32; 2]> = serde_json::from_slice(&info.stdout).unwrap();
    assert_eq!(
        (rows.len(), rows[0], rows[1]),
        (20, [0.05, 45.], [0.1, 2.5])
    );
    let mask = cmd(dir, &["ctb-layer", "classic.ctb", "1"]);
    let mut png = png::Decoder::new(mask.stdout.as_slice())
        .read_info()
        .unwrap();
    let mut pixels = vec![0; png.output_buffer_size()];
    let size = png.next_frame(&mut pixels).unwrap();
    assert_eq!((size.width, size.height), (3840, 2400));
    assert_eq!(pixels[1200 * 3840 + 1920], 255);
    assert_eq!(pixels[0], 0);
    fs::write(dir.join("truncated.ctb"), &bytes[..bytes.len() - 1]).unwrap();
    assert!(!cmd(dir, &["ctb-info", "truncated.ctb"]).status.success());
}

#[test]
fn classic_v4_flavours_keep_their_headers_and_layer_waits() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    box_stl(&dir.join("input.stl"));
    for (model, file, magic, after) in [
        ("elegoo-mars-2", "mars.ctb", 0x12fd0106, [0., 0.]),
        ("uniformation-gktwo", "test.gktwo.ctb", 0xff220810, [3., 1.]),
    ] {
        let slice = cmd(
            dir,
            &[
                "slice",
                "--printer",
                model,
                "--bottom-layers",
                "1",
                "--bottom-rest",
                "4.5",
                "--rest",
                "2.25",
                "input.stl",
                file,
            ],
        );
        assert!(
            slice.status.success(),
            "{}",
            String::from_utf8_lossy(&slice.stderr)
        );
        let mut bytes = fs::read(dir.join(file)).unwrap();
        let word = |at| u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap());
        assert_eq!((word(0), word(4)), (magic, 4));
        let slicer = word(104) as usize;
        let table = word(64) as usize;
        let extra = word(slicer + 64) as usize;
        assert_eq!(f32::from_bits(word(extra + 24)), 2.25);
        for (i, wait) in [4.5, 2.25].into_iter().enumerate() {
            let entry = table + 36 * i;
            let extended = word(entry + 12) as usize - 84;
            assert_eq!(f32::from_bits(word(entry + 8)), 0.);
            assert_eq!(f32::from_bits(word(extended + 68)), after[i]);
            assert_eq!(f32::from_bits(word(extended + 76)), wait);
        }
        assert!(cmd(dir, &["ctb-info", file]).status.success());
        bytes[slicer + 64..slicer + 68].fill(0);
        fs::write(dir.join("bad.ctb"), bytes).unwrap();
        assert!(!cmd(dir, &["ctb-info", "bad.ctb"]).status.success());
    }
    assert!(
        !cmd(
            dir,
            &[
                "slice",
                "--printer",
                "elegoo-mars-2",
                "input.stl",
                "wrong.gktwo.ctb"
            ]
        )
        .status
        .success()
    );
}

#[test]
fn manual_branches_and_braces_build_and_slice_from_shaft_positions() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    cube_stl(&dir.join("cube.stl"), 12., 0.);
    fs::write(dir.join("contacts.json"), "[[3,3,0],[9,3,0]]").unwrap();
    fs::write(
        dir.join("links.json"),
        r#"[{"kind":"branch","source":[2,3,0],"target":[0,0.65]},
             {"kind":"brace","source":[0,0.35],"target":[1,0.65]}]"#,
    )
    .unwrap();
    let shared = [
        "--supports",
        "--contacts",
        "contacts.json",
        "--layer",
        "0.2",
    ];
    let run = |arguments: &[&str]| {
        let mut args = arguments.to_vec();
        args.extend(shared);
        let res = cmd(dir, &args);
        assert!(
            res.status.success(),
            "{}",
            String::from_utf8_lossy(&res.stderr)
        );
    };
    fs::create_dir(dir.join("plain")).unwrap();
    fs::create_dir(dir.join("connected")).unwrap();
    run(&[
        "preview",
        "cube.stl",
        "plain",
        "--support-stem-report",
        "stems.json",
    ]);
    run(&[
        "preview",
        "cube.stl",
        "connected",
        "--support-links",
        "links.json",
    ]);
    run(&[
        "slice",
        "cube.stl",
        "result.ctb",
        "--support-links",
        "links.json",
        "--support-mesh",
        "sliced.stl",
        "--support-view-report",
        "view.json",
    ]);
    let stems: Vec<[[f64; 3]; 2]> =
        serde_json::from_slice(&fs::read(dir.join("stems.json")).unwrap()).unwrap();
    assert_eq!(stems.len(), 2);
    assert_eq!(stems[0][0][..2], [3., 3.]);
    assert!(stems[0][1][2] > stems[0][0][2]);
    let plain = fs::read(dir.join("plain/supports.stl")).unwrap();
    let connected = fs::read(dir.join("connected/supports.stl")).unwrap();
    assert!(connected.len() > plain.len());
    assert_eq!(connected, fs::read(dir.join("sliced.stl")).unwrap());
    let plain_faces = (plain.len() - 84) / 50;
    let connected_faces = (connected.len() - 84) / 50;
    let upper = upper_support_faces(dir, "view.json", connected_faces);
    // Branch and diagonal brace have the same number of faces. Only the
    // branch reaches the model and belongs in the upper view.
    let branch_end = (plain_faces + connected_faces) / 2;
    assert_eq!(
        upper.into_iter().skip_while(|&i| i < plain_faces).collect::<Vec<_>>(),
        (plain_faces..branch_end).collect::<Vec<_>>()
    );
    let shaft_z = |i: usize, t| stems[i][0][2] + t * (stems[i][1][2] - stems[i][0][2]);
    for (a, b) in [
        ([2., 0.], [3., shaft_z(0, 0.65)]),
        ([3., shaft_z(0, 0.35)], [9., shaft_z(1, 0.65)]),
    ] {
        let layer = ((7. + (a[1] + b[1]) / 2.) / 0.2 - 0.5).round();
        let z = -7. + (layer + 0.5) * 0.2;
        let x = a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1]);
        let image = cmd(dir, &["ctb-layer", "result.ctb", &layer.to_string()]);
        assert!(image.status.success());
        let mut reader = png::Decoder::new(image.stdout.as_slice())
            .read_info()
            .unwrap();
        let mut data = vec![0; reader.output_buffer_size()];
        let info = reader.next_frame(&mut data).unwrap();
        // The default Mars 5 Ultra mirrors X and uses 0.018 mm pixels.
        let col = (f64::from(info.width) / 2. + (6. - x) / 0.018) as usize;
        let row = (f64::from(info.height) / 2. + 3. / 0.018) as usize;
        assert!(
            data[row * info.width as usize + col] > 127,
            "link at layer {layer}"
        );
    }
}

#[test]
fn manual_branch_uses_its_source_parts_contact_diameter_in_ctb() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    let target = cube_triangles(12., 0.).map(|mut face| {
        face.vertices = face
            .vertices
            .map(|p| stl_io::Vertex::new([p[0] + 14., p[1], p[2]]));
        face
    });
    let faces: Vec<_> = cube_triangles(12., 0.).chain(target).collect();
    stl_io::write_stl(
        &mut fs::File::create(dir.join("model.stl")).unwrap(),
        faces.into_iter(),
    )
    .unwrap();
    fs::write(dir.join("contacts.json"), "[[16,3,0]]").unwrap();
    fs::write(dir.join("parts.json"), r#"[{"diameter":0.9},{}]"#).unwrap();
    let layer = |file: &str, diameter: Option<f64>| {
        let mut link =
            serde_json::json!({"kind":"branch","source":[11,3,0],"target":[0,0.2]});
        if let Some(diameter) = diameter {
            link["contact_diameter"] = diameter.into();
        }
        fs::write(
            dir.join("links.json"),
            serde_json::to_vec(&[link]).unwrap(),
        )
        .unwrap();
        let result = cmd(
            dir,
            &[
                "slice",
                "model.stl",
                file,
                "--supports",
                "--contacts",
                "contacts.json",
                "--support-links",
                "links.json",
                "--layer",
                "0.2",
                "--part-faces",
                "12,12",
                "--part-settings",
                "parts.json",
                "--contact-diameter",
                "0.2",
            ],
        );
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let image = cmd(dir, &["ctb-layer", file, "34"]);
        assert!(image.status.success());
        let mut reader = png::Decoder::new(image.stdout.as_slice())
            .read_info()
            .unwrap();
        let mut data = vec![0; reader.output_buffer_size()];
        let info = reader.next_frame(&mut data).unwrap();
        let coverage = |[x, y]: [f64; 2]| {
            let col = (f64::from(info.width) / 2. + (13. - x) / 0.018) as usize;
            let row = (f64::from(info.height) / 2. + (6. - y) / 0.018) as usize;
            data[row * info.width as usize + col]
        };
        (coverage([11.1, 3.3]), coverage([16., 3.]))
    };
    let (old_branch, old_shaft) = layer("standard.ctb", None);
    let (wide_branch, wide_shaft) = layer("wide.ctb", Some(0.9));
    assert_eq!(old_branch, 0);
    assert_eq!(wide_branch, 255);
    assert!(old_shaft > 127);
    assert_eq!(wide_shaft, old_shaft);
}

#[test]
fn manual_branch_rejects_an_obstacle_next_to_its_contact() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    let obstruction = cube_triangles(0.06, -0.14).map(|mut face| {
        face.vertices = face
            .vertices
            .map(|p| stl_io::Vertex::new([p[0] + 3.05, p[1] + 2.97, p[2]]));
        face
    });
    let faces: Vec<_> = cube_triangles(12., 0.).chain(obstruction).collect();
    stl_io::write_stl(
        &mut fs::File::create(dir.join("model.stl")).unwrap(),
        faces.into_iter(),
    )
    .unwrap();
    fs::write(dir.join("contacts.json"), "[[6,3,0]]").unwrap();
    fs::write(
        dir.join("links.json"),
        r#"[{"kind":"branch","source":[3,3,0],"target":[0,0.65]}]"#,
    )
    .unwrap();
    fs::create_dir(dir.join("preview")).unwrap();
    for (mode, output) in [("preview", "preview"), ("slice", "result.ctb")] {
        let result = cmd(
            dir,
            &[
                mode,
                "model.stl",
                output,
                "--supports",
                "--contacts",
                "contacts.json",
                "--support-links",
                "links.json",
                "--layer",
                "0.2",
            ],
        );
        let error = String::from_utf8_lossy(&result.stderr);
        assert!(
            !result.status.success() && error.contains("Связь проходит через модель"),
            "{mode}: {error}"
        );
    }
}

#[test]
fn travel_profiles_and_ctb_parameter_copies_preserve_masks() {
    let dir = tempdir().unwrap();
    box_stl(&dir.path().join("part.stl"));
    for (printer, suffix, advanced) in [
        ("elegoo-mars-3", "ctb", true),
        ("elegoo-mars-2", "ctb", true),
        ("uniformation-gktwo", "gktwo.ctb", true),
        ("elegoo-saturn", "ctb", false),
    ] {
        let cycle = |speed| {
            if advanced {
                serde_json::json!({"height":2.,"speed":speed,"retract":150.,
            "height2":3.,"speed2":140.,"return2":1.,"retract2":90.,"after_cure":1.25,"after_lift":0.5})
            } else {
                serde_json::json!({"height":5.,"speed":speed,"retract":150.})
            }
        };
        let motion = serde_json::json!([cycle(71.), cycle(83.)]).to_string();
        let input = format!("{printer}.{suffix}");
        let output = format!("{printer}-copy.{suffix}");
        let run = |args: &[&str]| {
            let p = cmd(dir.path(), args);
            assert!(
                p.status.success(),
                "{printer}: {}",
                String::from_utf8_lossy(&p.stderr)
            );
            p.stdout
        };
        run(&[
            "slice",
            "part.stl",
            &input,
            "--printer",
            printer,
            "--motion",
            &motion,
            "--layer",
            "0.2",
            "--bottom-layers",
            "1",
            "--transition-layers",
            "0",
        ]);
        let original = fs::read(dir.path().join(&input)).unwrap();
        let inspect = |path: &str, i: &str| -> serde_json::Value {
            serde_json::from_slice(&run(&["ctb-parameters", path, i])).unwrap()
        };
        assert_eq!(inspect(&input, "0")["lift_speed"], 71.);
        assert_eq!(inspect(&input, "1")["lift_speed"], 83.);
        run(&[
            "edit-ctb-parameters",
            &input,
            "1",
            "2",
            r#"{"exposure":7.25,"rest":3.5,"lift_speed":95}"#,
            &output,
        ]);
        assert_eq!(fs::read(dir.path().join(&input)).unwrap(), original);
        for i in 0..5 {
            let s = i.to_string();
            let values = inspect(&output, &s);
            if (1..=2).contains(&i) {
                assert_eq!(values["exposure"], 7.25);
                assert_eq!(values["lift_speed"], 95.);
                assert!((values["rest"].as_f64().unwrap() - 3.5).abs() < 1e-4);
            } else {
                assert_eq!(values, inspect(&input, &s));
            }
            assert_eq!(
                run(&["ctb-layer", &input, &s]),
                run(&["ctb-layer", &output, &s])
            );
        }
        run(&["verify-print", &output, "--printer", printer]);
    }
}

#[test]
fn support_round_raft_styles_and_lower_contact_use_shared_slice_geometry() {
    let temp = tempdir().unwrap();
    let dir = temp.path();
    stacked_boxes(&dir.join("stack.stl"), &[0., 4.]);
    fs::write(dir.join("points.json"), "[[0,0,0],[0,0,4,0,2,0.6,0.35,3]]").unwrap();
    let read = |path: &Path| stl_io::read_stl(&mut fs::File::open(path).unwrap()).unwrap();
    for raft in ["plate", "linear"] {
        fs::create_dir(dir.join(raft)).unwrap();
        let common = [
            "--supports",
            "--contacts",
            "points.json",
            "--raft-style",
            raft,
            "--raft-area",
            "125",
            "--raft-margin",
            if raft == "plate" { "2" } else { "4" },
            "--layer",
            "0.2",
        ];
        let args: Vec<_> = ["preview", "stack.stl", raft]
            .into_iter()
            .chain(common)
            .collect();
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let preview = dir.join(raft).join("supports.stl");
        let mesh = read(&preview);
        let caps: Vec<_> = mesh
            .vertices
            .iter()
            .filter(|v| (v[2] - 0.65).abs() < 1e-4)
            .collect();
        assert_eq!(
            caps.len(),
            3 * (20 + 1),
            "three distinct lower cone caps at the given depth"
        );
        if raft == "plate" {
            let span = |axis| {
                mesh.vertices
                    .iter()
                    .filter(|v| (v[2] + 6.).abs() < 1e-4)
                    .map(|v| v[axis].abs())
                    .fold(0., f32::max)
                    * 2.
            };
            assert!(
                (span(0) * span(1) - 75.).abs() < 1e-3,
                "125% of the overlapping boxes' 60 mm² union"
            );
        } else {
            assert!(covered(&mesh, 3.9, 1.5, -6.));
            assert!(!covered(&mesh, 3.9, 3., -6.));
        }
        let print = format!("{raft}.ctb");
        let stl = format!("{raft}.stl");
        let args: Vec<_> = ["slice", "stack.stl", &print, "--support-mesh", &stl]
            .into_iter()
            .chain(common)
            .collect();
        let result = cmd(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        assert_eq!(fs::read(preview).unwrap(), fs::read(dir.join(stl)).unwrap());
    }
}
