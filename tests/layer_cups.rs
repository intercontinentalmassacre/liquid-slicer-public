//! Final file scans use the slicing detector on the actual encoded mask threshold.
use serde_json::Value;
use std::{fs, path::Path, process::Command};

fn cli(dir: &Path, args: &[&str]) -> Value {
    let output = Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
        .current_dir(dir)
        .args(args)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    if output.stdout.is_empty() {
        Value::Null
    } else {
        serde_json::from_slice(&output.stdout).unwrap_or(Value::Null)
    }
}
fn box_mesh(triangles: &mut Vec<stl_io::Triangle>, low: [f32; 3], high: [f32; 3]) {
    let [a, b, c] = low;
    let [x, y, z] = high;
    let points = [
        [a, b, c],
        [x, b, c],
        [x, y, c],
        [a, y, c],
        [a, b, z],
        [x, b, z],
        [x, y, z],
        [a, y, z],
    ];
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
fn cup(path: &Path, vented: bool) {
    let mut triangles = Vec::new();
    // A floor and four walls; the front wall acquires an XY opening at layer 4.
    box_mesh(&mut triangles, [0., 0., 0.], [4., 4., 0.125]);
    box_mesh(&mut triangles, [0., 0., 0.125], [0.5, 4., 0.625]);
    box_mesh(&mut triangles, [3.5, 0., 0.125], [4., 4., 0.625]);
    box_mesh(&mut triangles, [0.5, 3.5, 0.125], [3.5, 4., 0.625]);
    if vented {
        box_mesh(&mut triangles, [0.5, 0., 0.125], [3.5, 0.5, 0.375]);
        box_mesh(&mut triangles, [0.5, 0., 0.375], [1.5, 0.5, 0.625]);
        box_mesh(&mut triangles, [2.5, 0., 0.375], [3.5, 0.5, 0.625]);
    } else {
        box_mesh(&mut triangles, [0.5, 0., 0.125], [3.5, 0.5, 0.625]);
    }
    stl_io::write_stl(&mut fs::File::create(path).unwrap(), triangles.into_iter()).unwrap();
}

#[test]
fn final_file_cups_match_slicer_in_classic_modern_ctb_goo_and_fdg() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    for vented in [false, true] {
        cup(&dir.join("cup.stl"), vented);
        for (printer, ext) in [
            ("mars5-ultra", "ctb"),
            ("phrozen-sonic-mighty-4k", "ctb"),
            ("elegoo-mars-4", "goo"),
            ("voxelab-polaris-5-5", "fdg"),
        ] {
            let file = format!("cup-{vented}-{printer}.{ext}");
            let report = format!("report-{vented}-{printer}.json");
            cli(
                dir,
                &[
                    "slice",
                    "--printer",
                    printer,
                    "--layer",
                    "0.125",
                    "--island-report",
                    &report,
                    "cup.stl",
                    &file,
                ],
            );
            let sliced: Value =
                serde_json::from_slice(&fs::read(dir.join(report)).unwrap()).unwrap();
            let scanned = cli(dir, &["layer-cups", &file]);
            assert_eq!(scanned, sliced["cups"], "{printer}, vented={vented}");
            assert_eq!(scanned["count"], 1, "{printer}, vented={vented}: {scanned}");
            let candidates = scanned["cups"].as_array().unwrap();
            assert_eq!(candidates.len(), 1, "{scanned}");
            let candidate = &candidates[0];
            assert_eq!(candidate["first_sealed_layer"], 2);
            assert!(candidate["peak_pixels"].as_u64().unwrap() > 4);
            if vented {
                assert_eq!(candidate["first_vent_layer"], 4);
                assert_eq!(candidate["status"], "vented");
            } else {
                assert!(candidate["first_vent_layer"].is_null());
                assert_eq!(candidate["status"], "sealed");
            }
        }
    }
}

#[test]
fn sliced_and_saved_analysis_preserve_island_signatures_and_merged_cups() {
    let temp = tempfile::tempdir().unwrap();
    let dir = temp.path();
    let mut triangles = Vec::new();
    for (low, high) in [
        ([0., 0., 0.], [9., 4., 0.125]),
        ([0., 0., 0.125], [0.5, 4., 0.75]),
        ([8.5, 0., 0.125], [9., 4., 0.75]),
        ([0.5, 3.5, 0.125], [8.5, 4., 0.75]),
        ([0.5, 0., 0.125], [8.5, 0.5, 0.625]),
        ([0.5, 0., 0.625], [3.5, 0.5, 0.75]),
        ([5.5, 0., 0.625], [8.5, 0.5, 0.75]),
        // The partition ends on layer 3. Both cavities vent on layer 6.
        ([4.25, 0.5, 0.125], [4.75, 3.5, 0.375]),
        // Two separate starts at the same XY, with layer 7 empty.
        ([11., 1., 0.375], [12., 2., 0.625]),
        ([11., 1., 0.875], [12., 2., 1.]),
    ] {
        box_mesh(&mut triangles, low, high);
    }
    stl_io::write_stl(
        &mut fs::File::create(dir.join("fixture.stl")).unwrap(),
        triangles.into_iter(),
    )
    .unwrap();
    cli(
        dir,
        &[
            "slice",
            "fixture.stl",
            "fixture.ctb",
            "--printer",
            "mars5-ultra",
            "--layer",
            "0.125",
            "--aa-blur",
            "0",
            "--island-report",
            "analysis.json",
        ],
    );
    let sliced: Value =
        serde_json::from_slice(&fs::read(dir.join("analysis.json")).unwrap()).unwrap();
    let scanned = cli(dir, &["layer-analysis", "fixture.ctb"]);
    for key in [
        "count",
        "islands",
        "weak_count",
        "weak_regions",
        "bounds",
        "empty_ranges",
        "cups",
    ] {
        assert_eq!(sliced[key], scanned[key], "{key}");
    }

    // Recorded with the original analysis implementation.
    let signature = "23895ddea9d245e5";
    assert_eq!(scanned["count"], 2);
    assert_eq!(scanned["islands"][0]["layer"], 4);
    assert_eq!(scanned["islands"][1]["layer"], 8);
    assert_eq!(scanned["islands"][0]["signature"], signature);
    assert_eq!(scanned["islands"][1]["signature"], signature);
    assert_eq!(
        scanned["empty_ranges"],
        serde_json::json!([{"first": 7, "last": 7}])
    );
    assert_eq!(scanned["layers"][6]["pixels"], 0);

    let cups = cli(dir, &["layer-cups", "fixture.ctb"]);
    assert_eq!(cups, scanned["cups"]);
    assert_eq!(cups["count"], 2);
    assert_eq!(cups["cups"][0]["id"], 0);
    assert_eq!(cups["cups"][0]["peak_layer"], 4);
    assert_eq!(cups["cups"][1]["id"], 1);
    assert_eq!(cups["cups"][1]["merged_into"], 0);
    for cup in cups["cups"].as_array().unwrap() {
        assert_eq!(cup["status"], "vented");
        assert_eq!(cup["first_vent_layer"], 6);
    }

    let removed = cli(
        dir,
        &[
            "remove-layer-island",
            "fixture.ctb",
            "3",
            signature,
            "edited.ctb",
        ],
    );
    assert_eq!(removed["changed_layers"], 1);
    assert_eq!(removed["removed_pixels"], scanned["islands"][0]["pixels"]);
}

#[test]
fn final_file_cup_scan_rejects_corrupt_files_without_a_partial_report() {
    let temp = tempfile::tempdir().unwrap();
    for ext in ["ctb", "goo", "fdg"] {
        let path = temp.path().join(format!("corrupt.{ext}"));
        fs::write(&path, b"invalid layer file").unwrap();
        let output = Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
            .args(["layer-cups", path.to_str().unwrap()])
            .output()
            .unwrap();
        assert!(!output.status.success());
        assert!(output.stdout.is_empty());
        assert!(!output.stderr.is_empty());
    }
}
