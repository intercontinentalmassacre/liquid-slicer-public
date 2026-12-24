//! Range exports are checked against independently decoded original masks.
use std::{
    fs,
    io::Read,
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
fn inclusive_ranges_zip_projection_and_counts_match_all_codecs() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("neutral.stl"), false);
    for (printer, ext) in [
        ("phrozen-sonic-mighty-4k", "ctb"),
        ("elegoo-mars-4", "goo"),
        ("voxelab-polaris-5-5", "fdg"),
    ] {
        let file = format!("source.{ext}");
        let output = cli(
            dir,
            &[
                "slice",
                "neutral.stl",
                &file,
                "--printer",
                printer,
                "--layer",
                "0.125",
            ],
        );
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let geometry = cli(dir, &["layer-geometry", &file]);
        assert!(geometry.status.success());
        let actual: serde_json::Value = serde_json::from_slice(&geometry.stdout).unwrap();
        let profiles: serde_json::Value =
            serde_json::from_str(include_str!("../desktop/printers.json")).unwrap();
        for (axis, dimension, pitch) in [(0, "width", "pixel_x_mm"), (1, "height", "pixel_y_mm")] {
            let pixels = profiles[printer]["pixels"][axis].as_u64().unwrap();
            let bed = profiles[printer]["bed"][axis].as_f64().unwrap();
            assert_eq!(actual[dimension], pixels);
            assert!((actual[pitch].as_f64().unwrap() * pixels as f64 - bed).abs() < 0.0001);
        }
        let mut expected_max = Vec::<u8>::new();
        let mut counts = Vec::<u8>::new();
        let mut dimensions = (0, 0);
        let output = cli(dir, &["layer-stack", &file, "2", "4", "zip", "range.zip"]);
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let mut archive =
            zip::ZipArchive::new(fs::File::open(dir.join("range.zip")).unwrap()).unwrap();
        assert_eq!(archive.len(), 3);
        for index in 1..4 {
            let output = cli(dir, &[&format!("{ext}-layer"), &file, &index.to_string()]);
            assert!(output.status.success());
            let mut saved = Vec::new();
            archive
                .by_name(&format!("layer-{:05}.png", index + 1))
                .unwrap()
                .read_to_end(&mut saved)
                .unwrap();
            assert_eq!(saved, output.stdout, "source PNG changed in ZIP: {ext}");
            let (w, h, pixels) = decode(&saved);
            dimensions = (w, h);
            if expected_max.is_empty() {
                expected_max.resize(pixels.len(), 0);
                counts.resize(pixels.len(), 0);
            }
            for ((max, count), pixel) in expected_max.iter_mut().zip(&mut counts).zip(pixels) {
                *max = (*max).max(pixel);
                *count += u8::from(pixel > 0);
            }
        }
        for (mode, expected) in [
            ("maximum", expected_max),
            ("heatmap", counts.into_iter().map(|n| n * 85).collect()),
        ] {
            let output = cli(dir, &["layer-stack", &file, "2", "4", mode, "map.png"]);
            assert!(
                output.status.success(),
                "{}",
                String::from_utf8_lossy(&output.stderr)
            );
            let (w, h, pixels) = decode(&fs::read(dir.join("map.png")).unwrap());
            assert_eq!((w, h), dimensions);
            assert_eq!(pixels, expected, "{ext} {mode}");
        }
        for mode in ["maximum", "heatmap"] {
            let output = cli(dir, &["layer-stack", &file, "2", "2", mode, "single.png"]);
            assert!(output.status.success());
            let (w, h, pixels) = decode(&fs::read(dir.join("single.png")).unwrap());
            assert_eq!((w, h), dimensions);
            assert!(
                pixels.iter().all(|&p| p == 0),
                "blank singleton {ext} {mode}"
            );
        }
        let original = fs::read(dir.join(&file)).unwrap();
        let alias = dir.join("alias.png");
        let _ = fs::remove_file(&alias);
        fs::hard_link(dir.join(&file), &alias).unwrap();
        assert!(
            cli(
                dir,
                &["layer-stack", &file, "1", "1", "maximum", "alias.png"]
            )
            .status
            .success()
        );
        assert_eq!(fs::read(dir.join(&file)).unwrap(), original);
        assert!(fs::read(&alias).unwrap().starts_with(b"\x89PNG"));
        fs::write(dir.join("keep.png"), b"existing").unwrap();
        for (start, end) in [("0", "2"), ("4", "2"), ("1", "999")] {
            assert!(
                !cli(
                    dir,
                    &["layer-stack", &file, start, end, "maximum", "keep.png"]
                )
                .status
                .success()
            );
            assert_eq!(fs::read(dir.join("keep.png")).unwrap(), b"existing");
        }
        // Decode fails after output setup; publication must still preserve the destination.
        let mut bytes = fs::read(dir.join(&file)).unwrap();
        bytes.truncate(bytes.len() / 2);
        fs::write(dir.join("broken.".to_owned() + ext), bytes).unwrap();
        assert!(
            !cli(
                dir,
                &[
                    "layer-stack",
                    &("broken.".to_owned() + ext),
                    "1",
                    "4",
                    "zip",
                    "keep.png"
                ]
            )
            .status
            .success()
        );
        assert_eq!(fs::read(dir.join("keep.png")).unwrap(), b"existing");
    }
}

#[test]
fn print_gamma_changes_the_exported_edge_intensities() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    model(&dir.join("curved-edge.stl"), false);
    let mask = |gamma: &str, blur: bool| {
        let file = format!("edge-{gamma}-{blur}.fdg");
        let mut args = vec![
            "slice",
            "curved-edge.stl",
            &file,
            "--printer",
            "voxelab-polaris-5-5",
            "--layer",
            "0.125",
            "--gamma-correction",
            gamma,
        ];
        if blur {
            args.push("--smooth-edges");
        }
        let result = cli(dir, &args);
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        decode(&cli(dir, &["fdg-layer", &file, "0"]).stdout).2
    };
    let linear = mask("1", false);
    let bright = mask("0.5", false);
    let binary = mask("0", false);
    assert!(mask("0", true).iter().all(|&v| v == 0 || v == 248));
    let mut softened = 0;
    for ((a, b), c) in linear.into_iter().zip(bright).zip(binary) {
        assert_eq!(c, if a >= 128 { 248 } else { 0 });
        if a == 0 || a == 248 {
            assert_eq!(a, b);
        } else {
            assert!(b >= a);
            softened += usize::from(b > a);
        }
    }
    assert!(softened > 10);
}
