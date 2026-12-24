//! End-to-end drain ownership: inspect the encoded CTB, not intermediate meshes.
use std::{fs, io::BufReader, path::Path, process::Command};

fn plate(path: &Path) {
    let vertices = [
        [0., 0., 0.],
        [10., 0., 0.],
        [10., 10., 0.],
        [0., 10., 0.],
        [0., 0., 10.],
        [10., 0., 10.],
        [10., 10., 10.],
        [0., 10., 10.],
    ];
    let faces = [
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
    let triangles: Vec<_> = [0., 12.]
        .into_iter()
        .flat_map(|offset| {
            faces.into_iter().map(move |face| stl_io::Triangle {
                normal: stl_io::Normal::new([0.; 3]),
                vertices: face.map(|i| {
                    let [x, y, z] = vertices[i];
                    stl_io::Vertex::new([x + offset, y, z])
                }),
            })
        })
        .collect();
    stl_io::write_stl(&mut fs::File::create(path).unwrap(), triangles.into_iter()).unwrap();
}

fn slice(dir: &Path, name: &str, depth: Option<&str>, wall: &str) -> (String, u32, u32, Vec<u8>) {
    let output = dir.join(format!("{name}.ctb"));
    let mut command = Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"));
    command.current_dir(dir).args([
        "slice",
        "two.stl",
        output.to_str().unwrap(),
        "--part-faces",
        "12,12",
        "--printer",
        "creality-ld-002h",
        "--hollow",
        wall,
        "--hollow-quality",
        "0.5",
        "--layer",
        "0.2",
    ]);
    if let Some(depth) = depth {
        command.args([
            "--drains",
            "drains.json",
            "--drain-diameter",
            "2",
            "--drain-depth",
            depth,
        ]);
    }
    let result = command.output().unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let log = String::from_utf8(result.stdout).unwrap();
    let layer = Command::new(env!("CARGO_BIN_EXE_liquid-slicer-engine"))
        .args(["ctb-layer", output.to_str().unwrap(), "24"])
        .output()
        .unwrap();
    assert!(
        layer.status.success(),
        "{}",
        String::from_utf8_lossy(&layer.stderr)
    );
    let mut png = png::Decoder::new(BufReader::new(layer.stdout.as_slice()))
        .read_info()
        .unwrap();
    let mut pixels = vec![0; png.output_buffer_size()];
    let info = png.next_frame(&mut pixels).unwrap();
    assert_eq!(info.color_type, png::ColorType::Grayscale);
    pixels.truncate(info.buffer_size());
    (log, info.width, info.height, pixels)
}

#[test]
fn scoped_long_drain_does_not_cut_or_claim_the_neighbor() {
    let temporary = tempfile::tempdir().unwrap();
    let dir = temporary.path();
    plate(&dir.join("two.stl"));
    fs::write(
        dir.join("drains.json"),
        r#"[{"point":[0,5,5],"normal":[1,0,0],"part":0}]"#,
    )
    .unwrap();
    let (_, width, height, baseline) = slice(dir, "none", None, "1");
    let (short_log, sw, sh, short) = slice(dir, "short", Some("3"), "1");
    let (long_log, lw, lh, long) = slice(dir, "long", Some("25"), "1");
    assert_eq!((width, height), (sw, sh));
    assert_eq!((width, height), (lw, lh));
    // Find occupied X intervals without depending on the printer's mirror convention.
    let mut runs: Vec<Vec<usize>> = Vec::new();
    for x in 0..width as usize {
        if (0..height as usize).any(|y| baseline[y * width as usize + x] != 0) {
            if runs.last().is_none_or(|run| run.last().unwrap() + 1 != x) {
                runs.push(Vec::new());
            }
            runs.last_mut().unwrap().push(x);
        }
    }
    assert_eq!(runs.len(), 2);
    let changes = |pixels: &[u8], run: &[usize]| -> usize {
        (0..height as usize)
            .map(|y| {
                run.iter()
                    .filter(|&&x| {
                        let i = y * width as usize + x;
                        pixels[i] != baseline[i]
                    })
                    .count()
            })
            .sum()
    };
    let owner = runs
        .iter()
        .position(|run| changes(&short, run) > 0)
        .expect("short drain must open its owner");
    let neighbor = 1 - owner;
    assert_eq!(changes(&short, &runs[neighbor]), 0);
    assert_eq!(
        changes(&long, &runs[neighbor]),
        0,
        "long drain cut a different part in the final CTB"
    );
    assert!(changes(&long, &runs[owner]) >= changes(&short, &runs[owner]));
    for log in [short_log, long_log] {
        assert!(
            log.contains("дренаж есть в 1 из 2 полостей"),
            "wrong drainage accounting: {log}"
        );
    }
}

#[test]
fn through_tapered_drain_cuts_solid_only_in_its_owner() {
    let temporary = tempfile::tempdir().unwrap();
    let dir = temporary.path();
    plate(&dir.join("two.stl"));
    fs::write(
        dir.join("drains.json"),
        r#"[{"point":[0,5,5],"normal":[1,0,0],"part":0,"through":true,"sides":4,"rotation":30,"tip_diameter":4}]"#,
    )
    .unwrap();
    let (_, width, height, baseline) = slice(dir, "solid", None, "0");
    let (_, _, _, cut) = slice(dir, "tapered", Some("0.1"), "0");
    let w = width as usize;
    let changed_in_column = |x| {
        (0..height as usize)
            .filter(|&y| baseline[y * w + x] != cut[y * w + x])
            .count()
    };
    let changed: Vec<_> = (0..w).filter(|&x| changed_in_column(x) > 0).collect();
    // A through cut crosses roughly 200 pixels of its owner and never reaches
    // the separate cube. Taper changes the wall cut width along the drill.
    assert!((180..230).contains(&changed.len()));
    assert!(changed.windows(2).all(|pair| pair[1] == pair[0] + 1));
    let ends = [changed[4], changed[changed.len() - 5]].map(changed_in_column);
    assert!(ends[0].abs_diff(ends[1]) > 10);
}

#[test]
fn limited_through_drain_stops_at_depth_or_the_end_of_its_part() {
    let temporary = tempfile::tempdir().unwrap();
    let dir = temporary.path();
    plate(&dir.join("two.stl"));
    let marks = dir.join("drains.json");
    fs::write(
        &marks,
        r#"[{"point":[0,5,5],"normal":[1,0,0],"part":0,"through":true,"limit_depth":true}]"#,
    )
    .unwrap();
    let (_, width, height, baseline) = slice(dir, "solid", None, "0");
    let (_, _, _, short) = slice(dir, "limited", Some("4"), "0");
    let (_, _, _, exact) = slice(dir, "limited-exact", Some("10"), "0");
    let (_, _, _, long) = slice(dir, "limited-through", Some("25"), "0");
    fs::write(
        &marks,
        r#"[{"point":[0,5,5],"normal":[1,0,0],"part":0,"through":true}]"#,
    )
    .unwrap();
    let (_, _, _, through) = slice(dir, "through", Some("0.1"), "0");
    assert_eq!(long, through);
    assert_eq!(exact, through);

    let changed_columns = |pixels: &[u8]| -> Vec<_> {
        let w = width as usize;
        (0..w)
            .filter(|&x| (0..height as usize).any(|y| pixels[y * w + x] != baseline[y * w + x]))
            .collect()
    };
    let short_columns = changed_columns(&short);
    let through_columns = changed_columns(&through);
    assert!((70..90).contains(&short_columns.len()));
    assert!((180..230).contains(&through_columns.len()));
    assert!(short_columns.iter().all(|x| through_columns.contains(x)));
}
