//! Range exports are checked against independently decoded original masks.
use std::{
    fs,
    path::Path,
    process::{Command, Output},
};
fn cli(dir: &Path, args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
        .current_dir(dir)
        .args(args)
        .output()
        .unwrap()
}
fn model(path: &Path, thin: bool) {
    let mut triangles = Vec::new();
    for (bottom, top) in if thin {
        vec![(0., 0.5)]
    } else {
        vec![(0., 0.125), (0.375, 0.5)]
    } {
        let x = if thin { 0.000001 } else { 3.027 };
        let points = [
            [0., 0., bottom],
            [x, 0., bottom],
            [x, 1.793, bottom],
            [0., 1.793, bottom],
            [0., 0., top],
            [x, 0., top],
            [x, 1.793, top],
            [0., 1.793, top],
        ];
        let angle = 17.17_f64.to_radians();
        let points = points.map(|[x, y, z]| {
            [
                (x * angle.cos() - y * angle.sin()) as f32,
                (x * angle.sin() + y * angle.cos()) as f32,
                z as f32,
            ]
        });
        for ids in [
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
        ] {
            triangles.push(stl_io::Triangle {
                normal: stl_io::Normal::new([0.; 3]),
                vertices: ids.map(|i| stl_io::Vertex::new(points[i])),
            });
        }
    }
    stl_io::write_stl(&mut fs::File::create(path).unwrap(), triangles.into_iter()).unwrap();
}

fn decode(bytes: &[u8]) -> (u32, u32, Vec<u8>) {
    let mut reader = png::Decoder::new(bytes).read_info().unwrap();
    let mut pixels = vec![0; reader.output_buffer_size()];
    let info = reader.next_frame(&mut pixels).unwrap();
    (info.width, info.height, pixels)
}
#[test]
fn new_formats_stream_all_codecs_and_preserve_outputs_on_error() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("neutral.stl"), false);
    for (printer, ext) in [
        ("mars5-ultra", "ctb"),
        ("phrozen-sonic-mighty-4k", "ctb"),
        ("elegoo-mars-4", "goo"),
        ("voxelab-polaris-5-5", "fdg"),
    ] {
        let name = format!("source.{ext}");
        let _ = fs::remove_file(dir.join(&name));
        let result = cli(
            dir,
            &[
                "slice",
                "neutral.stl",
                &name,
                "--printer",
                printer,
                "--layer",
                "0.125",
            ],
        );
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let source = cli(dir, &[&format!("{ext}-layer"), &name, "0"]);
        assert!(source.status.success());
        for flags in [vec![], vec!["--difference"], vec!["--threshold", "128"]] {
            let mut args = vec!["layer-preview", &name, "0"];
            args.extend(flags);
            let out = cli(dir, &args);
            assert!(
                out.status.success(),
                "{}",
                String::from_utf8_lossy(&out.stderr)
            );
            let split = out.stdout.iter().position(|&b| b == b'\n').unwrap();
            let header: serde_json::Value = serde_json::from_slice(&out.stdout[..split]).unwrap();
            let n = header["originalBytes"].as_u64().unwrap() as usize;
            let original = &out.stdout[split + 1..split + 1 + n];
            assert_eq!(decode(original), decode(&source.stdout));
            let hist = header["histogram"].as_array().unwrap();
            assert_eq!(hist.len(), 256);
            assert_eq!(
                hist.iter().map(|v| v.as_u64().unwrap()).sum::<u64>(),
                header["width"].as_u64().unwrap() * header["height"].as_u64().unwrap()
            );
        }
        let smooth_name = format!("smooth-{printer}.{ext}");
        let result = cli(
            dir,
            &[
                "slice",
                "neutral.stl",
                &smooth_name,
                "--printer",
                printer,
                "--layer",
                "0.125",
                "--smooth-edges",
            ],
        );
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let out = cli(dir, &[&format!("{ext}-layer"), &smooth_name, "0"]);
        assert!(out.status.success());
        let (w, h, baseline) = decode(&source.stdout);
        let (sw, sh, filtered) = decode(&out.stdout);
        assert_eq!((w, h), (sw, sh));
        assert_ne!(
            baseline, filtered,
            "smoothing must change the encoded mask: {printer}"
        );
        let mut expanded = false;
        let mut flat = false;
        for (i, &v) in filtered.iter().enumerate() {
            if v == 0 {
                continue;
            }
            let (x, y) = (i as u32 % w, i as u32 / w);
            let mut nearest = false;
            let mut uniform = true;
            for dy in -1i32..=1 {
                for dx in -1i32..=1 {
                    let (xx, yy) = (x as i32 + dx, y as i32 + dy);
                    let old = if xx >= 0 && yy >= 0 && xx < w as i32 && yy < h as i32 {
                        baseline[(yy as u32 * w + xx as u32) as usize]
                    } else {
                        0
                    };
                    nearest |= old != 0;
                    uniform &= old == baseline[i];
                }
            }
            assert!(nearest, "blur extended more than1 pixel: {printer}");
            expanded |= baseline[i] == 0;
            if uniform {
                assert_eq!(v, baseline[i], "uniform interior changed: {printer}");
                flat = true;
            }
        }
        assert!(
            expanded && flat,
            "fixture must exercise expansion and uniform interior"
        );
        let out = cli(dir, &[&format!("{ext}-layer"), &smooth_name, "1"]);
        assert!(out.status.success());
        assert!(decode(&out.stdout).2.iter().all(|&v| v == 0));
        for (mode, target) in [("gif", "a.gif"), ("html", "a.html"), ("stl", "a.stl")] {
            let result = cli(
                dir,
                &[
                    "layer-stack",
                    &name,
                    "1",
                    "4",
                    mode,
                    target,
                    "--max-size",
                    "128",
                    "--delay-ms",
                    "120",
                    "--xy-step",
                    "16",
                ],
            );
            assert!(
                result.status.success(),
                "{printer} {mode}: {}",
                String::from_utf8_lossy(&result.stderr)
            );
        }
        let bytes = fs::read(dir.join("a.gif")).unwrap();
        let mut gif = gif::DecodeOptions::new().read_info(&bytes[..]).unwrap();
        let mut frames = vec![];
        while let Some(f) = gif.read_next_frame().unwrap() {
            assert_eq!(f.delay, 12);
            assert!(f.width.max(f.height) <= 128);
            frames.push(f.buffer.to_vec());
        }
        assert_eq!(frames.len(), 4);
        assert!(frames[1].iter().all(|&v| v == 0));
        assert!(frames[0].iter().any(|&v| v > 0));
        let html = fs::read_to_string(dir.join("a.html")).unwrap();
        assert_eq!(html.matches("data:image/png;base64,").count(), 4);
        assert!(html.contains("type=range min=0 max=3"));
        assert!(!html.contains("https://"));
        assert!(!html.contains("src=\"/"));
        let mesh = fs::read(dir.join("a.stl")).unwrap();
        let count = u32::from_le_bytes(mesh[80..84].try_into().unwrap());
        assert!(count > 0);
        assert_eq!(mesh.len(), 84 + count as usize * 50);
        // Independent block occupancy reference, with faces only at external boundaries.
        let mut cells = std::collections::HashSet::new();
        let mut dims = (0, 0);
        for layer in 0..4 {
            let out = cli(dir, &[&format!("{ext}-layer"), &name, &layer.to_string()]);
            assert!(out.status.success());
            let (w, h, p) = decode(&out.stdout);
            dims = (w, h);
            for (i, &v) in p.iter().enumerate() {
                if v >= 128 {
                    cells.insert(((i as u32 % w) / 16, (i as u32 / w) / 16, layer));
                }
            }
        }
        let mut faces = 0;
        for &(x, y, z) in &cells {
            for (dx, dy, dz) in [
                (1, 0, 0),
                (-1, 0, 0),
                (0, 1, 0),
                (0, -1, 0),
                (0, 0, 1),
                (0, 0, -1),
            ] {
                let p = (x as i32 + dx, y as i32 + dy, z as i32 + dz);
                if p.0 < 0
                    || p.1 < 0
                    || p.2 < 0
                    || !cells.contains(&(p.0 as u32, p.1 as u32, p.2 as u32))
                {
                    faces += 1;
                }
            }
        }
        assert_eq!(count, faces * 2, "internal faces leaked: {printer}");
        let geom = cli(dir, &["layer-geometry", &name]);
        assert!(geom.status.success());
        let geom: serde_json::Value = serde_json::from_slice(&geom.stdout).unwrap();
        let gx = geom["pixel_x_mm"].as_f64().unwrap();
        let gy = geom["pixel_y_mm"].as_f64().unwrap();
        let mut bounds = ([f32::INFINITY; 3], [f32::NEG_INFINITY; 3]);
        let mut volume = 0f64;
        for t in mesh[84..].chunks_exact(50) {
            let mut v = [[0f64; 3]; 3];
            for j in 0..3 {
                for k in 0..3 {
                    let n = f32::from_le_bytes(
                        t[12 + j * 12 + k * 4..16 + j * 12 + k * 4]
                            .try_into()
                            .unwrap(),
                    );
                    bounds.0[k] = bounds.0[k].min(n);
                    bounds.1[k] = bounds.1[k].max(n);
                    v[j][k] = n as f64;
                }
            }
            volume += (v[0][0] * (v[1][1] * v[2][2] - v[1][2] * v[2][1])
                + v[0][1] * (v[1][2] * v[2][0] - v[1][0] * v[2][2])
                + v[0][2] * (v[1][0] * v[2][1] - v[1][1] * v[2][0]))
                / 6.;
        }
        let expected_volume: f64 = cells
            .iter()
            .map(|&(x, y, _)| {
                ((dims.0.min((x + 1) * 16) - x * 16) as f64 * gx)
                    * ((dims.1.min((y + 1) * 16) - y * 16) as f64 * gy)
                    * 0.125
            })
            .sum();
        assert!(
            (volume - expected_volume).abs() < expected_volume * 0.001,
            "wrong units/winding: {printer}: {volume}/{expected_volume}"
        );
        assert!((bounds.0[2] - 0.).abs() < 1e-5);
        assert!((bounds.1[2] - 0.5).abs() < 1e-5);
        fs::write(dir.join("keep"), b"existing").unwrap();
        for mode in ["gif", "html", "stl"] {
            assert!(
                !cli(dir, &["layer-stack", &name, "0", "4", mode, "keep"])
                    .status
                    .success()
            );
            assert_eq!(fs::read(dir.join("keep")).unwrap(), b"existing");
        }
    }
}

#[test]
fn edited_copy_changes_only_chosen_mask_in_each_codec() {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path();
    model(&dir.join("shape.stl"), false);
    for (printer, ext, command) in [
        ("mars5-ultra", "ctb", "ctb"),
        ("creality-ld-002r", "ctb", "ctb"),
        ("elegoo-mars-2", "ctb", "ctb"),
        ("uniformation-gktwo", "gktwo.ctb", "ctb"),
        ("voxelab-polaris-5-5", "fdg", "fdg"),
        ("elegoo-mars-4-dlp", "goo", "goo"),
    ] {
        let input = format!("{printer}.{ext}");
        let output = format!("{printer}-edit.{ext}");
        let assert_ok = |result: Output| {
            assert!(
                result.status.success(),
                "{}",
                String::from_utf8_lossy(&result.stderr)
            );
            result.stdout
        };
        assert_ok(cli(
            dir,
            &[
                "slice",
                "shape.stl",
                &input,
                "--printer",
                printer,
                "--layer",
                "0.125",
            ],
        ));
        let command = format!("{command}-layer");
        let before = assert_ok(cli(dir, &[&command, &input, "1"]));
        let (w, _, mut pixels) = decode(&before);
        pixels[(w + 11) as usize] = 255;
        fs::write(dir.join("mask"), &pixels).unwrap();
        assert_ok(cli(dir, &["edit-layer", &input, "1", "mask", &output]));
        assert_ok(cli(dir, &["verify-print", &output, "--printer", printer]));
        let (_, _, after) = decode(&assert_ok(cli(dir, &[&command, &output, "1"])));
        assert_eq!(after[(w + 11) as usize], 255);
        assert_eq!(pixels, after);
        assert_eq!(before, assert_ok(cli(dir, &[&command, &input, "1"])));
        assert_eq!(
            assert_ok(cli(dir, &[&command, &input, "0"])),
            assert_ok(cli(dir, &[&command, &output, "0"]))
        );
        assert!(
            !cli(dir, &["edit-layer", &input, "1", "mask", &output])
                .status
                .success()
        );
    }
}

#[test]
fn exposure_ranges_respect_bottom_layers_area_height_and_order() {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path();
    model(&dir.join("shape.stl"), false);
    let rules = r#"[{"kind":"area","min":0,"max":0.00001,"exposure":3,"rest":2},{"kind":"height","min":0.2,"max":0.5,"exposure":8,"rest":1}]"#;
    for printer in ["mars5-ultra", "elegoo-mars-2", "creality-ld-002r"] {
        let input = format!("{printer}.ctb");
        let result = cli(
            dir,
            &[
                "slice",
                "shape.stl",
                &input,
                "--printer",
                printer,
                "--layer",
                "0.125",
                "--bottom-layers",
                "1",
                "--transition-layers",
                "0",
                "--layer-rules",
                rules,
            ],
        );
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let values: Vec<[f64; 2]> =
            serde_json::from_slice(&cli(dir, &["ctb-info", &input]).stdout).unwrap();
        assert_eq!(
            values.iter().map(|row| row[1]).collect::<Vec<_>>(),
            vec![45., 3., 3., 8.]
        );
    }
}

#[test]
fn removes_islands_and_their_unanchored_upper_layers_without_touching_the_source() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("bridge.stl"), false);
    for (printer, ext) in [
        ("mars5-ultra", "ctb"),
        ("phrozen-sonic-mighty-4k", "ctb"),
        ("elegoo-mars-4", "goo"),
        ("voxelab-polaris-5-5", "fdg"),
    ] {
        let input = format!("source-{printer}.{ext}");
        let output = format!("clean-{printer}.{ext}");
        let result = cli(
            dir,
            &[
                "slice",
                "bridge.stl",
                &input,
                "--printer",
                printer,
                "--layer",
                "0.125",
            ],
        );
        assert!(
            result.status.success(),
            "{printer}: {}",
            String::from_utf8_lossy(&result.stderr)
        );
        let before = fs::read(dir.join(&input)).unwrap();
        let result = cli(dir, &["remove-layer-islands", &input, &output]);
        assert!(
            result.status.success(),
            "{printer}: {}",
            String::from_utf8_lossy(&result.stderr)
        );
        let report: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
        assert!(report["changed_layers"].as_u64().unwrap() >= 1, "{printer}");
        assert!(report["removed_pixels"].as_u64().unwrap() > 0, "{printer}");
        assert_eq!(fs::read(dir.join(&input)).unwrap(), before);
        let layer = format!("{ext}-layer");
        let source_first = cli(dir, &[&layer, &input, "0"]);
        let dest_first = cli(dir, &[&layer, &output, "0"]);
        assert_eq!(decode(&source_first.stdout), decode(&dest_first.stdout));
        let source_last = cli(dir, &[&layer, &input, "3"]);
        let dest_last = cli(dir, &[&layer, &output, "3"]);
        assert!(decode(&source_last.stdout).2.iter().any(|&p| p >= 128));
        assert!(decode(&dest_last.stdout).2.iter().all(|&p| p < 128));
        let edited = fs::read(dir.join(&output)).unwrap();
        assert!(
            !cli(dir, &["remove-layer-islands", &input, &output])
                .status
                .success()
        );
        assert_eq!(fs::read(dir.join(&output)).unwrap(), edited);
    }
}

#[test]
fn removes_only_the_selected_report_island_in_each_codec() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    let mesh = dir.join("bridge.stl");
    model(&mesh, false);
    let stl = stl_io::read_stl(&mut fs::File::open(&mesh).unwrap()).unwrap();
    let mut triangles: Vec<_> = stl
        .faces
        .iter()
        .map(|face| stl_io::Triangle {
            normal: face.normal,
            vertices: face.vertices.map(|i| stl.vertices[i]),
        })
        .collect();
    let second_island: Vec<_> = triangles
        .iter()
        .filter(|triangle| triangle.vertices.iter().all(|v| v[2] >= 0.375))
        .map(|triangle| stl_io::Triangle {
            normal: triangle.normal,
            vertices: triangle
                .vertices
                .map(|v| stl_io::Vertex::new([v[0] + 5.0, v[1], v[2]])),
        })
        .collect();
    triangles.extend(second_island);
    stl_io::write_stl(&mut fs::File::create(&mesh).unwrap(), triangles.into_iter()).unwrap();

    for (printer, ext) in [
        ("mars5-ultra", "ctb"),
        ("phrozen-sonic-mighty-4k", "ctb"),
        ("elegoo-mars-4", "goo"),
        ("voxelab-polaris-5-5", "fdg"),
    ] {
        let input = format!("selected-{printer}.{ext}");
        let output = format!("selected-clean-{printer}.{ext}");
        let sliced_report = format!("selected-{printer}.analysis.json");
        let stale = format!("selected-stale-{printer}.{ext}");
        let layer = format!("{ext}-layer");
        let run = |args: &[&str]| {
            let result = cli(dir, args);
            assert!(
                result.status.success(),
                "{printer}: {}",
                String::from_utf8_lossy(&result.stderr)
            );
            result.stdout
        };
        run(&[
            "slice",
            "bridge.stl",
            &input,
            "--printer",
            printer,
            "--layer",
            "0.125",
            "--island-report",
            &sliced_report,
        ]);
        let before = fs::read(dir.join(&input)).unwrap();
        let analyse = |file: &str| -> serde_json::Value {
            serde_json::from_slice(&run(&["layer-analysis", file])).unwrap()
        };
        let report: serde_json::Value =
            serde_json::from_slice(&fs::read(dir.join(sliced_report)).unwrap()).unwrap();
        assert_eq!(analyse(&input)["islands"], report["islands"], "{printer}");
        let islands = report["islands"].as_array().unwrap();
        assert_eq!(islands.len(), 2, "{printer}: {islands:?}");
        let selected = &islands[0];
        let index = (selected["layer"].as_u64().unwrap() - 1).to_string();
        let signature = selected["signature"].as_str().unwrap();
        run(&["remove-layer-island", &input, &index, signature, &output]);
        assert_eq!(fs::read(dir.join(&input)).unwrap(), before);
        assert_eq!(
            analyse(&output)["islands"],
            serde_json::json!([islands[1].clone()])
        );
        let (width, _, mut expected) = decode(&run(&[&layer, &input, &index]));
        let (x, y, w, h) = ("x", "y", "width", "height");
        let field = |key| selected[key].as_u64().unwrap() as usize;
        for row in field(y)..field(y) + field(h) {
            for col in field(x)..field(x) + field(w) {
                let pixel = &mut expected[row * width as usize + col];
                if *pixel >= 128 {
                    *pixel = 0;
                }
            }
        }
        assert_eq!(
            decode(&run(&[&layer, &output, &index])).2,
            expected,
            "{printer}"
        );
        assert_eq!(
            decode(&run(&[&layer, &input, "0"])),
            decode(&run(&[&layer, &output, "0"]))
        );
        assert!(
            !cli(
                dir,
                &["remove-layer-island", &output, &index, signature, &stale]
            )
            .status
            .success()
        );
        assert!(!dir.join(stale).exists());
    }
}

#[test]
fn model_dose_is_encoded_as_distinct_grayscale_on_shared_ctb_layers() {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path();
    let source = dir.join("cube.stl");
    model(&source, false);
    let mut triangles = stl_io::read_stl(&mut fs::File::open(&source).unwrap())
        .unwrap()
        .into_triangle_vec();
    triangles.truncate(12);
    for face in &mut triangles {
        for point in &mut face.vertices {
            *point = stl_io::Vertex::new([point[0], point[1], point[2] * 4.]);
        }
    }
    let mut other = triangles.clone();
    for face in &mut other {
        for point in &mut face.vertices {
            *point = stl_io::Vertex::new([point[0] + 5., point[1], point[2]]);
        }
    }
    triangles.extend(other);
    stl_io::write_stl(&mut fs::File::create(&source).unwrap(), triangles.iter()).unwrap();
    fs::write(
        dir.join("dose.json"),
        r#"[{"dose":{"name":"Мягкий","bottom":60,"normal":40,"bottomExposure":90,"normalExposure":10,"gamma":0}},{}]"#,
    )
    .unwrap();
    for (printer, name) in [
        ("creality-ld-002r", "v3.ctb"),
        ("elegoo-mars-2", "v4.ctb"),
        ("uniformation-gktwo", "job.gktwo.ctb"),
        ("mars5-ultra", "modern.ctb"),
    ] {
        let run = cli(
            dir,
            &[
                "slice",
                "cube.stl",
                name,
                "--printer",
                printer,
                "--layer",
                "0.125",
                "--part-faces",
                "12,12",
                "--part-settings",
                "dose.json",
                "--bottom-layers",
                "1",
                "--transition-layers",
                "1",
            ],
        );
        assert!(
            run.status.success(),
            "{printer}: {}",
            String::from_utf8_lossy(&run.stderr)
        );
        let values: Vec<[f64; 2]> =
            serde_json::from_slice(&cli(dir, &["ctb-info", name]).stdout).unwrap();
        assert_eq!(
            values,
            vec![[0.125, 90.], [0.25, 50.], [0.375, 10.], [0.5, 10.]]
        );
        for (layer, profiled, inherited) in [("0", 153, 129), ("1", 129, 121), ("3", 103, 65)] {
            let (width, _, pixels) = decode(&cli(dir, &["ctb-layer", name, layer]).stdout);
            assert!(
                pixels.iter().filter(|p| **p == profiled).count() > 50,
                "{printer}, layer {layer}"
            );
            assert!(
                pixels.iter().filter(|p| **p == inherited).count() > 50,
                "{printer}, layer {layer}"
            );
            let width = width as usize;
            // Local gamma 0 makes one half binary before its exposure/brightness scaling.
            assert!(
                (0..2).any(|side| pixels.chunks_exact(width).all(|row| {
                    row[side * width / 2..(side + 1) * width / 2]
                        .iter()
                        .all(|p| *p == 0 || *p == profiled)
                })),
                "{printer}, layer {layer}"
            );
        }
    }
    let unsupported = cli(
        dir,
        &[
            "slice",
            "cube.stl",
            "job.goo",
            "--printer",
            "elegoo-mars-4-dlp",
            "--part-faces",
            "12,12",
            "--part-settings",
            "dose.json",
        ],
    );
    assert!(!unsupported.status.success());
    assert!(!dir.join("job.goo").exists());
}

#[test]
fn shrinkage_and_time_calibration_are_written_into_ctb_geometry_and_estimate() {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path();
    model(&dir.join("cube.stl"), false);
    for (output, settings) in [
        ("base", vec![]),
        ("calibrated", vec!["--time-calibration", "2"]),
        (
            "compensated",
            vec!["--shrinkage", "20", "--aa-min", "64", "--aa-max", "64"],
        ),
    ] {
        let name = format!("{output}.ctb");
        let report = format!("{output}.json");
        let mut args = vec![
            "slice",
            "cube.stl",
            &name,
            "--island-report",
            &report,
            "--printer",
            "creality-ld-002r",
            "--layer",
            "0.125",
        ];
        args.extend(settings);
        let result = cli(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
    }
    let estimate = |name: &str| {
        let data = fs::read(dir.join(format!("{name}.ctb"))).unwrap();
        let header = u32::from_le_bytes(data[76..80].try_into().unwrap());
        let report: serde_json::Value =
            serde_json::from_slice(&fs::read(dir.join(format!("{name}.json"))).unwrap()).unwrap();
        let layers = report["layers"].as_array().unwrap();
        let elapsed = layers.last().unwrap()["elapsed_s"].as_f64().unwrap();
        assert_eq!(header, elapsed.ceil() as u32);
        (elapsed, layers.len())
    };
    let (baseline, count) = estimate("base");
    let (adjusted, adjusted_count) = estimate("calibrated");
    assert_eq!(
        (adjusted - baseline, adjusted_count),
        (2. * count as f64, count)
    );
    assert_eq!(estimate("compensated").1, 5);
    let (_, _, base) = decode(&cli(dir, &["ctb-layer", "base.ctb", "0"]).stdout);
    let (_, _, compensated) = decode(&cli(dir, &["ctb-layer", "compensated.ctb", "0"]).stdout);
    assert!(compensated.iter().all(|p| [0, 65, 255].contains(p)));
    assert!(compensated.iter().filter(|p| **p == 65).count() > 50);
    assert!(
        compensated.iter().filter(|p| **p == 255).count()
            > base.iter().filter(|p| **p == 255).count()
    );
}

#[test]
fn saved_ctb_contains_spatial_gain_and_area_dependent_motion() {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path();
    model(&dir.join("steps.stl"), false);
    fs::write(dir.join("screen.json"), "[[100,10]]").unwrap();
    let adaptive = r#"{"area":0.01,"extra_height":2,"speed_percent":60}"#;
    let result = cli(
        dir,
        &[
            "slice",
            "steps.stl",
            "corrected.ctb",
            "--printer",
            "elegoo-mars-2",
            "--layer",
            "0.125",
            "--bottom-layers",
            "1",
            "--screen-gain",
            "screen.json",
            "--adaptive-lift",
            adaptive,
        ],
    );
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let pixels = cli(dir, &["ctb-layer", "corrected.ctb", "0"]);
    assert!(pixels.status.success());
    let (width, _, data) = decode(&pixels.stdout);
    let mut peaks = [0; 2];
    for row in data.chunks_exact(width as usize) {
        for (x, &pixel) in row.iter().enumerate() {
            let half = usize::from(x >= width as usize / 2);
            peaks[half] = peaks[half].max(pixel);
        }
    }
    assert!(peaks[0] > peaks[1] && peaks[1] > 0 && peaks[0] < 255);
    let output = fs::read(dir.join("corrected.ctb")).unwrap();
    let uint = |offset| u32::from_le_bytes(output[offset..offset + 4].try_into().unwrap());
    let directory = uint(64) as usize;
    let layer_motion = |index: usize| {
        let address = uint(directory + index * 36 + 12) as usize;
        let start = address - 84;
        [40, 44].map(|offset| f32::from_bits(uint(start + offset)))
    };
    let blank = layer_motion(1);
    let solid = layer_motion(3);
    assert_eq!(layer_motion(0), [5., 60.]);
    assert_eq!(solid, [blank[0] + 2., blank[1] * 0.6]);
    let unsupported = cli(
        dir,
        &[
            "slice",
            "steps.stl",
            "unsupported.fdg",
            "--printer",
            "voxelab-polaris-5-5",
            "--adaptive-lift",
            adaptive,
        ],
    );
    assert!(!unsupported.status.success());
    assert!(!dir.join("unsupported.fdg").exists());
}
