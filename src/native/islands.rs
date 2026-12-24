// SPDX-License-Identifier: AGPL-3.0-only
//! Streaming connected components of thresholded raster spans; no full-frame mask.
use serde::Serialize;
use std::hash::{DefaultHasher, Hash, Hasher};

#[derive(Default, Serialize)]
pub struct Report {
    pub count: u64,
    pub islands: Vec<Island>,
    pub weak_count: u64,
    pub weak_regions: Vec<WeakRegion>,
    pub bounds: Vec<Bounds>,
    pub empty_ranges: Vec<LayerRange>,
    pub layers: Vec<LayerMetrics>,
}
/// Nonzero pixels, including dim antialiasing; equivalent to UVtools' layer
/// NonZeroPixelCount, Area and BoundingRectangle concepts:
/// https://github.com/sn4k3/UVtools/blob/master/UVtools.Core/Layers/Layer.cs
/// Pixel extents are
/// exclusive on the right and bottom. Millimeters use each screen axis pitch.
#[derive(Default, Serialize)]
pub struct LayerMetrics {
    pub sample_z_mm: f64,
    pub elapsed_s: f64,
    pub resin_ml: f64,
    pub pixels: u64,
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
}
#[derive(Serialize)]
pub struct LayerRange {
    pub first: u32,
    pub last: u32,
}
/// Consecutive 1-based layers with the same touching sides in encoded raster space.
/// Bits: left=1 (x=0), right=2 (x=width-1), top=4 (y=0), bottom=8 (y=height-1).
#[derive(Serialize)]
pub struct Bounds {
    pub first: u32,
    pub last: u32,
    pub sides: u8,
}
#[derive(Serialize)]
pub struct Island {
    layer: u32,
    x: u32,
    y: u32,
    width: u32,
    height: u32,
    pixels: u64,
    #[serde(skip_serializing_if = "String::is_empty")]
    signature: String,
}
/// Heuristic warning: exact previous-layer overlap is nonzero but below 20%.
/// Eight-connected regions and both masks use >=64/127; first layer is exempt.
/// This is not UVtools' geometric overhang algorithm or a peel-force prediction.
#[derive(Serialize)]
pub struct WeakRegion {
    #[serde(flatten)]
    region: Island,
    supported_pixels: u64,
}
#[derive(Clone, Copy, Hash, PartialEq, Eq)]
struct Run {
    y: u32,
    a: u32,
    b: u32,
}
#[derive(Default)]
pub struct Detector {
    previous: Vec<Run>,
    current: Vec<Run>,
    layer: u32,
    cups: super::cups::Detector,
    pub report: Report,
}

#[derive(Serialize)]
pub struct SliceAnalysis {
    #[serde(flatten)]
    layers: Report,
    cups: super::cups::Report,
}
fn root(parent: &mut [usize], mut i: usize) -> usize {
    while parent[i] != i {
        parent[i] = parent[parent[i]];
        i = parent[i];
    }
    i
}
fn support_components(runs: &[Run], previous: &[Run]) -> (Vec<usize>, Vec<u64>) {
    let mut parent: Vec<usize> = (0..runs.len()).collect();
    let mut supported = vec![0u64; runs.len()];
    let (mut previous_row, mut row_start, mut prior_pixel) = (0, 0, 0);
    for (i, run) in runs.iter().enumerate() {
        if i > 0 && runs[i - 1].y != run.y {
            previous_row = row_start;
            row_start = i;
        }
        if row_start > 0 && runs[row_start - 1].y + 1 == run.y {
            while previous_row < row_start && runs[previous_row].b < run.a {
                previous_row += 1;
            }
            let mut j = previous_row;
            while j < row_start && runs[j].a <= run.b {
                let a = root(&mut parent, i);
                let b = root(&mut parent, j);
                // Attach larger root to smaller root for deterministic order.
                parent[a.max(b)] = a.min(b);
                j += 1;
            }
        }
        while prior_pixel < previous.len()
            && (previous[prior_pixel].y < run.y
                || (previous[prior_pixel].y == run.y && previous[prior_pixel].b <= run.a))
        {
            prior_pixel += 1;
        }
        let mut j = prior_pixel;
        while let Some(p) = previous.get(j) {
            if p.y != run.y || p.a >= run.b {
                break;
            }
            supported[i] += u64::from(p.b.min(run.b) - p.a.max(run.a));
            j += 1;
        }
    }
    (parent, supported)
}

fn mask_runs(pixels: &[u8], width: usize) -> anyhow::Result<Vec<Run>> {
    let mut runs = Vec::new();
    for (y, row) in pixels.chunks_exact(width).enumerate() {
        let mut start = 0;
        for span in row.chunk_by(|a, b| (*a >= 128) == (*b >= 128)) {
            let end = start + span.len();
            if span[0] >= 128 {
                anyhow::ensure!(
                    runs.len() < 2_000_000,
                    "Маска слишком неоднородна для удаления островов"
                );
                runs.push(Run {
                    y: y as u32,
                    a: start as u32,
                    b: end as u32,
                });
            }
            start = end;
        }
    }
    Ok(runs)
}

/// Remove exact unsupported 8-connected components using the cleaned previous layer.
pub(super) fn erase(
    current: &mut [u8],
    previous: &[u8],
    width: usize,
) -> anyhow::Result<(u64, u64)> {
    let runs = mask_runs(current, width)?;
    let below = mask_runs(previous, width)?;
    let (mut parent, overlap) = support_components(&runs, &below);
    let mut supported = vec![false; runs.len()];
    for (i, count) in overlap.into_iter().enumerate() {
        supported[root(&mut parent, i)] |= count > 0;
    }
    let mut count = 0;
    let mut removed_exposure = 0;
    for (i, run) in runs.iter().enumerate() {
        if supported[root(&mut parent, i)] {
            continue;
        }
        let start = run.y as usize * width + run.a as usize;
        let pixels = &mut current[start..start + (run.b - run.a) as usize];
        count += pixels.len() as u64;
        removed_exposure += pixels.iter().map(|&p| u64::from(p)).sum::<u64>();
        pixels.fill(0);
    }
    Ok((count, removed_exposure))
}

type Components = Vec<(Island, u64, u64)>;

fn describe_components(runs: &[Run], previous: &[Run], layer: u32) -> (Vec<usize>, Components) {
    let (mut parent, supported) = support_components(runs, previous);
    let mut components = Components::new();
    for (i, run) in runs.iter().enumerate() {
        // Roots are the earliest run in each component, so the parent of
        // each later run already holds a compact component index.
        let p = parent[i];
        let component = if p == i {
            let id = components.len();
            components.push((
                Island {
                    layer,
                    x: run.a,
                    y: run.y,
                    width: run.b - run.a,
                    height: 1,
                    pixels: 0,
                    signature: String::new(),
                },
                0,
                0u64,
            ));
            id
        } else {
            parent[p]
        };
        parent[i] = component;
        let (island, support, _) = &mut components[component];
        let right = (island.x + island.width).max(run.b);
        island.x = island.x.min(run.a);
        island.width = right - island.x;
        island.height = run.y - island.y + 1;
        island.pixels += u64::from(run.b - run.a);
        *support += supported[i];
    }
    // Only unsupported islands expose a signature. Hash their exact
    // thresholded runs in row order, including XY.
    if components.iter().any(|(_, support, _)| *support == 0) {
        for (run, &component) in runs.iter().zip(&parent) {
            let (_, support, digest) = &mut components[component];
            if *support == 0 {
                let mut hash = DefaultHasher::new();
                digest.hash(&mut hash);
                run.hash(&mut hash);
                *digest = hash.finish();
            }
        }
    }
    (parent, components)
}

pub(super) fn erase_selected(
    pixels: &mut [u8],
    previous: &[u8],
    width: usize,
    signature: &str,
) -> anyhow::Result<u64> {
    let runs = mask_runs(pixels, width)?;
    let below = mask_runs(previous, width)?;
    let digest = u64::from_str_radix(signature, 16)?;
    let (component_ids, components) = describe_components(&runs, &below, 0);
    let mut found = components
        .iter()
        .enumerate()
        .filter_map(|(id, (island, support, hash))| {
            (*support == 0 && *hash == digest).then_some((id, island.pixels))
        });
    let (selected, count) = found.next().ok_or_else(|| {
        anyhow::anyhow!("Выбранный остров изменился. Выполните проверку слоёв ещё раз.")
    })?;
    anyhow::ensure!(
        found.next().is_none(),
        "Не удалось однозначно определить выбранный остров."
    );
    for (run, id) in runs.iter().zip(component_ids) {
        if id == selected {
            let row = run.y as usize * width;
            pixels[row + run.a as usize..row + run.b as usize].fill(0);
        }
    }
    Ok(count)
}

impl Detector {
    pub fn finish(self) -> SliceAnalysis {
        SliceAnalysis {
            layers: self.report,
            cups: self.cups.finish(),
        }
    }

    pub fn observe(&mut self, spans: &[(u32, u32, u8)], width: u32, height: u32) {
        self.cups.observe(spans, width, height);
        self.layer += 1;
        let mut metrics = LayerMetrics::default();
        let (mut left, mut top, mut right, mut bottom) = (width, height, 0, 0);
        let mut sides = 0u8;
        let runs = &mut self.current;
        runs.clear();
        for &(mut a, b, grey) in spans {
            if grey == 0 {
                continue;
            }
            while a < b {
                let y = a / width;
                let row_start = y * width;
                let end = b.min(row_start + width);
                let x = a - row_start;
                let row_right = end - row_start;
                left = left.min(x);
                top = top.min(y);
                right = right.max(row_right);
                bottom = bottom.max(y + 1);
                metrics.pixels += u64::from(end - a);
                // Seven-bit grey >=64 is the half-brightness threshold in
                // CTB, FDG, and GOO. These spans use the writer's coordinates.
                if grey >= 64 {
                    if let Some(last) = runs.last_mut().filter(|r| r.y == y && r.b == x) {
                        last.b = row_right;
                    } else {
                        runs.push(Run {
                            y,
                            a: x,
                            b: row_right,
                        });
                    }
                    if x == 0 {
                        sides |= 1;
                    }
                    if row_right == width {
                        sides |= 2;
                    }
                    if y == 0 {
                        sides |= 4;
                    }
                    if y + 1 == height {
                        sides |= 8;
                    }
                }
                a = end;
            }
        }
        if metrics.pixels > 0 {
            metrics.x = left;
            metrics.y = top;
            metrics.width = right - left;
            metrics.height = bottom - top;
        }
        if metrics.pixels == 0 {
            if let Some(last) = self
                .report
                .empty_ranges
                .last_mut()
                .filter(|last| last.last + 1 == self.layer)
            {
                last.last = self.layer;
            } else {
                self.report.empty_ranges.push(LayerRange {
                    first: self.layer,
                    last: self.layer,
                });
            }
        }
        self.report.layers.push(metrics);
        if sides != 0 {
            if let Some(last) = self
                .report
                .bounds
                .last_mut()
                .filter(|last| last.last + 1 == self.layer && last.sides == sides)
            {
                last.last = self.layer;
            } else {
                self.report.bounds.push(Bounds {
                    first: self.layer,
                    last: self.layer,
                    sides,
                });
            }
        }
        // Every lit pixel on an unchanged thresholded layer is supported.
        if self.layer > 1 && *runs != self.previous {
            let (_, components) = describe_components(runs, &self.previous, self.layer);
            for (mut island, supported, digest) in components {
                if supported == 0 {
                    self.report.count += 1;
                    if self.report.islands.len() < 1000 {
                        island.signature = format!("{digest:016x}");
                        self.report.islands.push(island);
                    }
                } else if supported * 5 < island.pixels {
                    self.report.weak_count += 1;
                    if self.report.weak_regions.len() < 1000 {
                        self.report.weak_regions.push(WeakRegion {
                            region: island,
                            supported_pixels: supported,
                        });
                    }
                }
            }
        }
        std::mem::swap(&mut self.current, &mut self.previous);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn weak_support_counts_all_intersections_and_excludes_islands_and_threshold() {
        let mut d = Detector::default();
        // Three separate prior runs intersect one current component (3/20).
        d.observe(
            &[(1, 2, 64), (4, 5, 127), (7, 8, 127), (31, 32, 127)],
            100,
            1,
        );
        d.observe(&[(0, 20, 127), (30, 35, 127), (50, 60, 127)], 100, 1);
        assert_eq!(d.report.count, 1); // 0/10 is only an island
        assert_eq!(d.report.weak_count, 1); // 1/5 is exactly 20%, excluded
        let weak = &d.report.weak_regions[0];
        assert_eq!(weak.supported_pixels, 3);
        assert_eq!(weak.region.pixels, 20);
        assert_eq!(weak.region.layer, 2);
        assert_eq!(weak.region.x, 0);
    }
    #[test]
    fn empty_ranges_and_nonzero_metrics_include_dim_pixels() {
        let mut d = Detector::default();
        d.observe(&[], 5, 4);
        d.observe(&[(0, 20, 0)], 5, 4);
        // Dim antialiasing counts for area/extent, and crossing a row wraps X.
        d.observe(&[(4, 6, 1), (11, 13, 127)], 5, 4);
        d.observe(&[], 5, 4);
        d.observe(&[(7, 8, 63)], 5, 4);
        d.observe(&[], 5, 4);
        let ranges: Vec<_> = d
            .report
            .empty_ranges
            .iter()
            .map(|r| (r.first, r.last))
            .collect();
        assert_eq!(ranges, [(1, 2), (4, 4), (6, 6)]);
        let m = &d.report.layers[2];
        assert_eq!((m.pixels, m.x, m.y, m.width, m.height), (4, 0, 0, 5, 3));
        let m = &d.report.layers[4];
        assert_eq!((m.pixels, m.x, m.y, m.width, m.height), (1, 2, 1, 1, 1));
        let m = &d.report.layers[0];
        assert_eq!((m.pixels, m.width, m.height), (0, 0, 0));
        // Ensure the metrics survive the actual report transport.
        let json = serde_json::to_value(&d.report).unwrap();
        assert_eq!(json["layers"][2]["pixels"], 4);
        assert_eq!(json["empty_ranges"][0]["last"], 2);
    }
    #[test]
    fn boundary_threshold_sides_and_consecutive_ranges() {
        let mut d = Detector::default();
        // Dim antialiasing at every edge is ignored; the interior is active.
        d.observe(&[(0, 1, 63), (4, 5, 63), (6, 7, 127), (15, 20, 63)], 5, 4);
        d.observe(&[(0, 1, 64)], 5, 4); // left + top, including layer 1 if present
        d.observe(&[(0, 1, 127)], 5, 4);
        d.observe(&[(19, 20, 64)], 5, 4); // right + bottom
        d.observe(&[], 5, 4); // breaks the range even when sides recur
        d.observe(&[(19, 20, 127)], 5, 4);
        let ranges: Vec<_> = d
            .report
            .bounds
            .iter()
            .map(|b| (b.first, b.last, b.sides))
            .collect();
        assert_eq!(ranges, [(2, 3, 5), (4, 4, 10), (6, 6, 10)]);
    }
    #[test]
    fn boundary_wrapped_runs_first_layer_and_single_pixel_screen() {
        let mut d = Detector::default();
        d.observe(&[(4, 6, 127)], 5, 4); // crosses right to left; touches top only
        assert_eq!(d.report.bounds[0].sides, 7);
        assert_eq!(d.report.bounds[0].first, 1);
        let mut single = Detector::default();
        single.observe(&[(0, 1, 64)], 1, 1);
        assert_eq!(single.report.bounds[0].sides, 15);
    }
    #[test]
    fn diagonal_connectivity_but_support_requires_overlap() {
        let mut d = Detector::default();
        d.observe(&[(11, 12, 127)], 10, 10);
        d.observe(&[(22, 23, 127), (33, 34, 64), (55, 56, 63)], 10, 10);
        assert_eq!(d.report.count, 1);
        let i = &d.report.islands[0];
        assert_eq!(
            (i.layer, i.x, i.y, i.width, i.height, i.pixels),
            (2, 2, 2, 2, 2, 2)
        );
        d.observe(&[(23, 24, 127), (33, 34, 127)], 10, 10);
        assert_eq!(d.report.count, 1);
    }
    #[test]
    fn split_spans_rows_and_bridge_components() {
        let mut d = Detector::default();
        d.observe(&[], 10, 10);
        d.observe(
            &[(11, 12, 64), (14, 15, 127), (21, 23, 127), (23, 25, 127)],
            10,
            10,
        );
        assert_eq!(d.report.count, 1);
        assert_eq!(d.report.islands[0].pixels, 6);
        d.observe(&[(9, 11, 127)], 10, 10);
        assert_eq!(d.report.count, 3); // row wrap is not horizontal adjacency
    }
    #[test]
    fn matches_independent_pixel_flood_fill() {
        let (w, h) = (13usize, 11usize);
        let mut seed = 47u64;
        let mut previous = vec![false; w * h];
        let mut detector = Detector::default();
        let mut expected = Vec::new();
        for layer in 1..=40u32 {
            let mut mask = vec![false; w * h];
            let mut spans = Vec::new();
            for (i, pixel) in mask.iter_mut().enumerate() {
                seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
                let grey = [0, 63, 64, 127][(seed >> 32) as usize % 4];
                *pixel = grey >= 64;
                if grey > 0 {
                    spans.push((i as u32, i as u32 + 1, grey));
                }
            }
            let mut visited = vec![false; w * h];
            for start in 0..mask.len() {
                if !mask[start] || visited[start] {
                    continue;
                }
                visited[start] = true;
                let mut queue = vec![start];
                let (mut x0, mut y0, mut x1, mut y1, mut support) = (w, h, 0, 0, false);
                let mut cursor = 0;
                while cursor < queue.len() {
                    let p = queue[cursor];
                    cursor += 1;
                    let (x, y) = (p % w, p / w);
                    x0 = x0.min(x);
                    y0 = y0.min(y);
                    x1 = x1.max(x);
                    y1 = y1.max(y);
                    support |= previous[p];
                    for yy in y.saturating_sub(1)..=(y + 1).min(h - 1) {
                        for xx in x.saturating_sub(1)..=(x + 1).min(w - 1) {
                            let n = yy * w + xx;
                            if mask[n] && !visited[n] {
                                visited[n] = true;
                                queue.push(n);
                            }
                        }
                    }
                }
                if layer > 1 && !support {
                    expected.push((
                        layer,
                        x0 as u32,
                        y0 as u32,
                        (x1 - x0 + 1) as u32,
                        (y1 - y0 + 1) as u32,
                        queue.len() as u64,
                    ));
                }
            }
            detector.observe(&spans, w as u32, h as u32);
            previous = mask;
        }
        let actual: Vec<_> = detector
            .report
            .islands
            .iter()
            .map(|i| (i.layer, i.x, i.y, i.width, i.height, i.pixels))
            .collect();
        assert_eq!(actual, expected);
        assert_eq!(detector.report.count, expected.len() as u64);
    }
    #[test]
    fn count_is_not_capped_with_records() {
        let mut d = Detector::default();
        d.observe(&[], 4000, 1);
        let spans: Vec<_> = (0..1100).map(|x| (x * 3, x * 3 + 1, 127)).collect();
        d.observe(&spans, 4000, 1);
        assert_eq!(d.report.count, 1100);
        assert_eq!(d.report.islands.len(), 1000);
    }
}
