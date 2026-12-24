//! End-to-end reports compared to decoded CLI masks on a temporary neutral model.
use serde_json::Value;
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
#[test]
fn reports_match_saved_antialiased_masks_and_blank_z_in_every_codec() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("neutral.stl"), false);
    let profiles: Value = serde_json::from_str(include_str!("../desktop/printers.json")).unwrap();
    for (printer, extension) in [
        ("mars5-ultra", "ctb"),
        ("phrozen-sonic-mighty-4k", "ctb"),
        ("elegoo-mars-4", "goo"),
        ("voxelab-polaris-5-5", "fdg"),
        ("nova3d-whale3-pro", "ctb"),
    ] {
        let file = format!("{printer}.{extension}");
        let report = format!("{printer}.json");
        let output = cli(
            dir,
            &[
                "slice",
                "--printer",
                printer,
                "--layer",
                "0.125",
                "--first-layer",
                "0.0625",
                "--bottom-layers",
                "1",
                "--transition-layers",
                "1",
                "--bottom",
                "10",
                "--normal",
                "2",
                "--bottom-rest",
                "7",
                "--rest",
                "3",
                "--offset-x",
                "12",
                "--offset-y",
                "-7",
                "--island-report",
                &report,
                "neutral.stl",
                &file,
            ],
        );
        assert!(
            output.status.success(),
            "{printer}: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let report: Value = serde_json::from_slice(&fs::read(dir.join(report)).unwrap()).unwrap();
        let scanned = cli(dir, &["layer-analysis", &file]);
        assert!(
            scanned.status.success(),
            "{}",
            String::from_utf8_lossy(&scanned.stderr)
        );
        let saved: Value = serde_json::from_slice(&scanned.stdout).unwrap();
        for field in ["islands", "weak_regions", "empty_ranges", "bounds", "cups"] {
            assert_eq!(saved[field], report[field], "{printer}: {field}");
        }
        let metrics = report["layers"].as_array().unwrap();
        assert_eq!(metrics.len(), 5, "{printer}");
        assert_eq!(
            report["empty_ranges"],
            serde_json::json!([{"first":2,"last":3}]),
            "{printer}"
        );
        let info = cli(dir, &[&format!("{extension}-info"), &file]);
        assert!(info.status.success());
        let rows: Vec<[f64; 2]> = serde_json::from_slice(&info.stdout).unwrap();
        assert_eq!(
            rows.iter().map(|r| r[0]).collect::<Vec<_>>(),
            [0.0625, 0.1875, 0.3125, 0.4375, 0.5625],
            "Z shifted: {printer}"
        );
        let mut antialias = false;
        let profile = &profiles[printer];
        let pitch_area = profile["bed"][0].as_f64().unwrap()
            / profile["pixels"][0].as_f64().unwrap()
            * profile["bed"][1].as_f64().unwrap()
            / profile["pixels"][1].as_f64().unwrap();
        let (mut elapsed, mut volume_low, mut volume_high, mut previous_volume) = (0., 0., 0., 0.);
        for (index, m) in metrics.iter().enumerate() {
            let output = cli(
                dir,
                &[&format!("{extension}-layer"), &file, &index.to_string()],
            );
            assert!(output.status.success());
            let mut reader = png::Decoder::new(output.stdout.as_slice())
                .read_info()
                .unwrap();
            let mut pixels = vec![0; reader.output_buffer_size()];
            let frame = reader.next_frame(&mut pixels).unwrap();
            assert_eq!(frame.color_type, png::ColorType::Grayscale);
            let (mut count, mut x0, mut y0, mut x1, mut y1) =
                (0u64, frame.width, frame.height, 0, 0);
            let (mut intensity_low, mut intensity_high) = (0u64, 0u64);
            for (i, &v) in pixels[..frame.buffer_size()].iter().enumerate() {
                if v == 0 {
                    continue;
                }
                antialias |= v < if extension == "fdg" { 248 } else { 255 };
                // CTB/GOO retain all seven intensity bits. FDG clips to 124,
                // so a decoded 248 represents an original intensity 124..127.
                let grey = u64::from(v >> 1);
                intensity_low += grey;
                intensity_high += if extension == "fdg" && grey == 124 {
                    127
                } else {
                    grey
                };
                count += 1;
                let (x, y) = (i as u32 % frame.width, i as u32 / frame.width);
                x0 = x0.min(x);
                y0 = y0.min(y);
                x1 = x1.max(x + 1);
                y1 = y1.max(y + 1);
            }
            let expected = if count == 0 {
                serde_json::json!({"pixels":0,"x":0,"y":0,"width":0,"height":0})
            } else {
                serde_json::json!({"pixels":count,"x":x0,"y":y0,"width":x1-x0,"height":y1-y0})
            };
            for key in ["pixels", "x", "y", "width", "height"] {
                assert_eq!(
                    m[key],
                    expected[key],
                    "{printer}: layer {} {key}",
                    index + 1
                );
            }
            let thickness = if index == 0 { 0.0625 } else { 0.125 };
            volume_low += intensity_low as f64 / 127. * pitch_area * thickness / 1000.;
            volume_high += intensity_high as f64 / 127. * pitch_area * thickness / 1000.;
            let volume = m["resin_ml"].as_f64().unwrap();
            assert!(
                volume >= volume_low - 1e-12 && volume <= volume_high + 1e-12,
                "{printer} layer {} weighted volume {volume} outside PNG interval [{volume_low},{volume_high}]",
                index + 1
            );
            if count == 0 {
                assert_eq!(
                    volume, previous_volume,
                    "blank layer consumes resin: {printer}"
                );
            } else {
                assert!(volume > previous_volume);
                assert!(
                    volume - previous_volume < count as f64 * pitch_area * thickness / 1000.,
                    "AA must be intensity weighted rather than counted fully: {printer}"
                );
            }
            previous_volume = volume;
            // Independent profile-level expectation: bottom -> transition -> normal;
            // blank layers still perform exposure, pauses and motion.
            let group = usize::from(index > 0);
            let exposure = [10., 6., 2., 2., 2.][index];
            assert_eq!(rows[index][1], exposure, "{printer}: exposure schedule");
            let motion = &profile["lift"];
            let travel = if motion.is_null() {
                0.
            } else {
                60. * motion["height"][group].as_f64().unwrap()
                    * (1. / motion["speed"][group].as_f64().unwrap()
                        + 1. / motion["retract"].as_f64().unwrap())
            };
            let after = if extension == "fdg" {
                0.
            } else {
                profile["after"][group].as_f64().unwrap()
            };
            elapsed += exposure + if index == 0 { 7. } else { 3. } + travel + after;
            assert!(
                (m["elapsed_s"].as_f64().unwrap() - elapsed).abs() < 1e-9,
                "{printer} layer {} elapsed",
                index + 1
            );
            if count > 0 {
                let profile = &profiles[printer];
                let mirrored_x = profile["mirror"][0].as_bool().unwrap();
                let mirrored_y = profile["mirror"][1].as_bool().unwrap();
                // The offset and the mask must agree after both printer mirrors.
                assert_eq!(x0 + x1 < frame.width, mirrored_x, "X mirror: {printer}");
                assert_eq!(y0 + y1 < frame.height, mirrored_y, "Y mirror: {printer}");
            }
        }
        // Same cross-section on both blocks: the first layer is half as thick.
        let first_ml = metrics[0]["resin_ml"].as_f64().unwrap();
        let later_ml =
            metrics[3]["resin_ml"].as_f64().unwrap() - metrics[2]["resin_ml"].as_f64().unwrap();
        assert!(
            (later_ml - 2. * first_ml).abs() < 1e-12,
            "{printer}: first-layer thickness weighting"
        );
        // Modern CTB encrypts the settings block; its report is checked above
        // against an independent motion/exposure formula. Read plain headers too.
        if extension == "fdg" || !profile["ctb_version"].is_null() {
            let bytes = fs::read(dir.join(&file)).unwrap();
            let at = if extension == "fdg" { 56 } else { 76 };
            let saved_seconds = u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap());
            assert_eq!(
                saved_seconds,
                elapsed.ceil() as u32,
                "{printer}: header time"
            );
            let volume_at = if extension == "fdg" {
                104
            } else {
                u32::from_le_bytes(bytes[84..88].try_into().unwrap()) as usize + 20
            };
            let saved_ml =
                f32::from_le_bytes(bytes[volume_at..volume_at + 4].try_into().unwrap()) as f64;
            assert!(
                (saved_ml - previous_volume).abs() < 1e-9,
                "{printer}: header resin volume"
            );
        }
        assert!(
            antialias,
            "fixture must exercise partial brightness: {printer}"
        );
    }
}

#[test]
fn entirely_unexposed_jobs_fail_before_publishing_outputs() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("subpixel.stl"), true);
    for (printer, extension) in [
        ("mars5-ultra", "ctb"),
        ("phrozen-sonic-mighty-4k", "ctb"),
        ("elegoo-mars-4", "goo"),
        ("voxelab-polaris-5-5", "fdg"),
    ] {
        let file = format!("{printer}.{extension}");
        let report = format!("{printer}.json");
        let output = cli(
            dir,
            &[
                "slice",
                "--printer",
                printer,
                "--layer",
                "0.125",
                "--island-report",
                &report,
                "subpixel.stl",
                &file,
            ],
        );
        assert!(!output.status.success(), "{printer}");
        assert!(
            String::from_utf8_lossy(&output.stderr)
                .contains("Нарезка не содержит засвеченных пикселей"),
            "{printer}: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert!(!dir.join(&file).exists());
        assert!(!dir.join(&report).exists());
    }
}
