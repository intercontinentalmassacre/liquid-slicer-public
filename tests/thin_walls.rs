//! Verify subpixel walls after CLI export and CTB decoding, including crowded rows.
use std::{fs, path::Path, process::Command};

const PITCH: f64 = 0.018;

fn cuboid(out: &mut Vec<stl_io::Triangle>, x: [f64; 2], y: [f64; 2], slope: f64) {
    let v = [[x[0], y[0]], [x[1], y[0]], [x[1], y[1]], [x[0], y[1]]];
    let vertices: Vec<_> = [0., 0.05]
        .into_iter()
        .flat_map(|z| {
            v.map(|[x, y]| {
                stl_io::Vertex::new([(-x * PITCH) as f32, (-(y + slope * x) * PITCH) as f32, z])
            })
        })
        .collect();
    for face in [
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
        out.push(stl_io::Triangle {
            normal: stl_io::Normal::new([0.; 3]),
            vertices: face.map(|i| vertices[i]),
        });
    }
}

fn run(engine: &Path, dir: &Path, args: &[&str]) -> Vec<u8> {
    let result = Command::new(engine)
        .current_dir(dir)
        .args(args)
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    result.stdout
}

#[test]
fn crowded_rows_preserve_subpixel_wall_in_final_mars5_mask() {
    let engine = std::env::var_os("THIN_WALL_ENGINE")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| env!("CARGO_BIN_EXE_liquid-slicer-engine").into());
    for (case, slope, shift) in [
        ("horizontal", 0., 0.),
        ("shifted", 0., 0.08),
        ("sloped", 0.001, 0.04),
    ] {
        let temp = tempfile::tempdir().unwrap();
        let dir = temp.path();
        let mut triangles = Vec::new();
        // Connected comb: base, twelve teeth, left post, and a 0.2 px roof.
        // The teeth supply >8 distinct section Y endpoints in the roof's row.
        cuboid(&mut triangles, [0., 64.], [-2., 0.], slope);
        for i in 0..12 {
            cuboid(
                &mut triangles,
                [4. + i as f64 * 4., 6. + i as f64 * 4.],
                [-1., 0.02 + i as f64 * 0.02],
                slope,
            );
        }
        cuboid(&mut triangles, [0., 2.], [-1., 0.6], slope);
        cuboid(&mut triangles, [0., 64.], [0.4, 0.6], slope);
        // A separate island fixes the overall bounds symmetrically around Y=0.
        cuboid(&mut triangles, [60., 64.], [1., 2.], slope);
        stl_io::write_stl(
            &mut fs::File::create(dir.join("comb.stl")).unwrap(),
            triangles.into_iter(),
        )
        .unwrap();
        // Bounds center is (32, slope*32) in screen pixels. Offset compensates
        // auto-centering, placing the roof precisely between the old probes.
        let ox = (-32. * PITCH).to_string();
        let oy = (-(slope * 32. + shift) * PITCH).to_string();
        run(
            &engine,
            dir,
            &[
                "slice",
                "comb.stl",
                "comb.ctb",
                "--printer",
                "mars5-ultra",
                "--layer",
                "0.05",
                "--offset-x",
                &ox,
                "--offset-y",
                &oy,
            ],
        );
        let bytes = run(&engine, dir, &["ctb-layer", "comb.ctb", "0"]);
        let mut decoder = png::Decoder::new(bytes.as_slice()).read_info().unwrap();
        let mut pixels = vec![0; decoder.output_buffer_size()];
        let info = decoder.next_frame(&mut pixels).unwrap();
        assert_eq!((info.width, info.height), (8520, 4320));
        assert_eq!(info.color_type, png::ColorType::Grayscale);
        let at = |x: usize, y: usize| pixels[y * 8520 + x];
        let roof: Vec<_> = (8..56).map(|x| at(4260 + x, 2160)).collect();
        assert!(
            roof.iter().all(|&p| p >= 20),
            "{case}: missing 0.2 px roof: {roof:?}"
        );
        // Empty space above the roof, a row below the base, and distant background.
        assert_eq!(at(4263, 2161), 0, "{case}: empty comb slot filled");
        assert_eq!(at(4290, 2157), 0, "{case}: expanded base");
        assert_eq!(at(4400, 2160), 0, "{case}: distant background filled");
        assert!(at(4322, 2161) > 0, "{case}: separate island lost");
    }
}

// Independent oracle: Sutherland–Hodgman convex clipping and the shoelace
// formula. No scanline sampling or raster implementation is used here.
type Point = [f64; 2];
fn cross(a: Point, b: Point, p: Point) -> f64 {
    (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
}
fn intersect(mut subject: Vec<Point>, clip: &[Point]) -> Vec<Point> {
    for i in 0..clip.len() {
        let (a, b) = (clip[i], clip[(i + 1) % clip.len()]);
        let input = std::mem::take(&mut subject);
        if input.is_empty() {
            break;
        }
        let mut previous = *input.last().unwrap();
        for current in input {
            let (dp, dc) = (cross(a, b, previous), cross(a, b, current));
            if (dp >= 0.) != (dc >= 0.) {
                let t = dp / (dp - dc);
                subject.push([
                    previous[0] + t * (current[0] - previous[0]),
                    previous[1] + t * (current[1] - previous[1]),
                ]);
            }
            if dc >= 0. {
                subject.push(current);
            }
            previous = current;
        }
    }
    subject
}
fn area(poly: &[Point]) -> f64 {
    (0..poly.len())
        .map(|i| {
            let (a, b) = (poly[i], poly[(i + 1) % poly.len()]);
            a[0] * b[1] - b[0] * a[1]
        })
        .sum::<f64>()
        .abs()
        * 0.5
}
fn union_in_pixel(polygons: &[Vec<Point>], x: f64, y: f64) -> f64 {
    let pixel = vec![[x, y], [x + 1., y], [x + 1., y + 1.], [x, y + 1.]];
    (1usize..1 << polygons.len())
        .map(|subset| {
            let mut clipped = pixel.clone();
            for (i, polygon) in polygons.iter().enumerate() {
                if subset & (1 << i) != 0 {
                    clipped = intersect(clipped, polygon);
                }
            }
            area(&clipped)
                * if subset.count_ones() % 2 == 1 {
                    1.
                } else {
                    -1.
                }
        })
        .sum()
}

#[test]
fn intersecting_shallow_strips_match_exact_union_area_in_decoded_ctb() {
    let engine = std::env::var_os("THIN_WALL_ENGINE")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| env!("CARGO_BIN_EXE_liquid-slicer-engine").into());
    for count in [2, 3] {
        let temporary = tempfile::tempdir().unwrap();
        let dir = temporary.path();
        // Slopes move by +0.8, -0.8 and +0.64 px over 80 columns.
        // Their lower edges cross successively at x=37.78, 40 and 60,
        // all inside the same row; upper/lower edge crossings add more events.
        let strips = [(0.02, 0.16, 0.01), (0.82, 0.16, -0.01), (0.14, 0.12, 0.008)];
        let mut triangles = Vec::new();
        let mut polygons = Vec::new();
        for &(bottom, thickness, slope) in &strips[..count] {
            cuboid(
                &mut triangles,
                [0., 80.],
                [bottom, bottom + thickness],
                slope,
            );
            polygons.push(vec![
                [0., bottom],
                [80., bottom + 80. * slope],
                [80., bottom + thickness + 80. * slope],
                [0., bottom + thickness],
            ]);
        }
        stl_io::write_stl(
            &mut fs::File::create(dir.join("strips.stl")).unwrap(),
            triangles.into_iter(),
        )
        .unwrap();
        // Symmetric bounds [0,80] × [0.02,0.98]. Preserve screen placement
        // through the CLI's automatic model centering.
        run(
            &engine,
            dir,
            &[
                "slice",
                "strips.stl",
                "strips.ctb",
                "--printer",
                "mars5-ultra",
                "--layer",
                "0.05",
                "--offset-x",
                "-0.72",
                "--offset-y",
                "-0.009",
            ],
        );
        let bytes = run(&engine, dir, &["ctb-layer", "strips.ctb", "0"]);
        let mut decoder = png::Decoder::new(bytes.as_slice()).read_info().unwrap();
        let mut pixels = vec![0; decoder.output_buffer_size()];
        let info = decoder.next_frame(&mut pixels).unwrap();
        assert_eq!((info.width, info.height), (8520, 4320));
        assert_eq!(info.color_type, png::ColorType::Grayscale);
        let mut max_error = 0.;
        let mut total_error = 0.;
        for y in -1..=1 {
            for x in -1..=80 {
                let expected = union_in_pixel(&polygons, x as f64, y as f64) * 255.;
                let actual = pixels[((2160 + y) * 8520 + 4260 + x) as usize] as f64;
                let error = (actual - expected).abs();
                max_error = f64::max(max_error, error);
                total_error += error;
                // CTB stores 7-bit coverage; decoded 8-bit values may differ
                // by up to ~1.5 levels, plus STL f32 coordinate roundoff.
                assert!(
                    error <= 2.,
                    "{count} strips, pixel ({x},{y}): actual={actual}, exact={expected}, error={error}"
                );
                if expected > 20. {
                    assert!(actual > 0., "dotted strip at {x},{y}");
                }
            }
        }
        assert!(max_error <= 2. && total_error <= 150.);
        // In the central crossing, union coverage must be below additive dose.
        let union = union_in_pixel(&polygons, 40., 0.);
        let summed: f64 = polygons
            .iter()
            .map(|p| union_in_pixel(std::slice::from_ref(p), 40., 0.))
            .sum();
        assert!(summed - union > 0.1);
    }
}
