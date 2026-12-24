// SPDX-License-Identifier: AGPL-3.0-only
use super::mesh::Face;
use anyhow::{Result, ensure};
use std::io::Read;

mod brightness;
mod compensation;
mod coverage;

type Span = (u32, u32, u8);
type Segment = ([f64; 2], [f64; 2], usize);
mod smoothing;

// Older multi-part CLI inputs may specify a drain that affects the whole plate.
pub(super) const SHARED: usize = usize::MAX;

#[derive(Default)]
struct Winding {
    // Separate shell winding from generated additions and subtractions.
    parts: Vec<(i32, i32)>,
    open: usize,
    solid: i32,
    shared: i32,
}

impl Winding {
    fn cross(&mut self, owner: usize, model: bool, delta: i32) {
        if owner == SHARED {
            self.shared += delta;
            return;
        }
        if owner >= self.parts.len() {
            self.parts.resize(owner + 1, (0, 0));
        }
        let part = &mut self.parts[owner];
        self.open -= usize::from(*part != (0, 0));
        self.solid -= (part.0.abs() + part.1).max(0);
        if model {
            part.0 += delta;
        } else {
            part.1 += delta;
        }
        self.open += usize::from(*part != (0, 0));
        self.solid += (part.0.abs() + part.1).max(0);
    }
}

/// Screen-space geometry is indexed by its first active Z plane. Storage is independent of the layer count.
pub struct Raster {
    faces: Vec<Face>,
    model_faces: usize,
    pub(super) owners: Vec<usize>,
    pub(super) dose: Vec<[u16; 2]>,
    pub(super) model_doses: Vec<Option<super::ModelDose>>,
    pub(super) dose_layers: (u16, u16),
    pub(super) subtract_end: usize,
    order: Vec<usize>,
    next: usize,
    active: Vec<usize>,
    width: u32,
    height: u32,
    edge_intensity: [u8; 128],
    pub(super) layer_coverage: u64,
    pub(super) area_percent: f64,
    screen_gain: Vec<u8>,
    blur: u8,
    aa_range: [u8; 2],
    compensation: compensation::Compensation,
    pub islands: Option<super::islands::Detector>,
    pub(super) has_exposure: bool,
}

impl Raster {
    pub fn new(faces: Vec<Face>, model_faces: usize, [width, height]: [u32; 2]) -> Self {
        let mut order: Vec<_> = (0..faces.len()).collect();
        order.sort_unstable_by(|&a, &b| min_z(&faces[a]).total_cmp(&min_z(&faces[b])));
        Self {
            faces,
            model_faces,
            owners: Vec::new(),
            dose: Vec::new(),
            model_doses: Vec::new(),
            dose_layers: (0, 0),
            layer_coverage: 0,
            area_percent: 0.,
            screen_gain: Vec::new(),
            subtract_end: model_faces,
            order,
            next: 0,
            active: Vec::new(),
            width,
            height,
            edge_intensity: std::array::from_fn(|i| i as u8),
            blur: 0,
            aa_range: [0, 255],
            compensation: Default::default(),
            islands: None,
            has_exposure: false,
        }
    }

    pub(super) fn set_blur(&mut self, passes: u8) {
        self.blur = passes;
    }

    pub(super) fn set_aa_range(&mut self, min: u8, max: u8) {
        self.aa_range = [min, max];
    }

    /// Apply the profile to the same 7-bit coverage samples used by all encoders.
    pub(super) fn set_gamma(&mut self, gamma: f64) {
        self.edge_intensity = Self::gamma_table(gamma);
    }

    fn gamma_table(gamma: f64) -> [u8; 128] {
        std::array::from_fn(|level| {
            if gamma == 0.0 {
                if level >= 64 { 127 } else { 0 }
            } else if gamma == 1.0 {
                level as u8
            } else {
                (127.0 * (level as f64 / 127.0).powf(gamma)).round() as u8
            }
        })
    }

    /// Intersections use half-open edges and signed winding. Positive volume is
    /// solid, so holes and reversed drain cylinders remove material.
    /// Keep preview estimates in the same units and on the same layer as the file header.
    pub(super) fn record_totals(&mut self, elapsed_s: f64, resin_ml: f64) {
        if let Some(layer) = self
            .islands
            .as_mut()
            .and_then(|d| d.report.layers.last_mut())
        {
            layer.elapsed_s = elapsed_s;
            layer.resin_ml = resin_ml;
        }
    }

    fn section_segments(&mut self, z: f64) -> Result<Vec<Segment>> {
        while self.next < self.order.len() && min_z(&self.faces[self.order[self.next]]) <= z {
            self.active.push(self.order[self.next]);
            self.next += 1;
        }
        self.active
            .retain(|&i| self.faces[i].iter().any(|p| p[2] > z));
        let mut segments = Vec::new();
        for &i in &self.active {
            let f = &self.faces[i];
            let mut pos = [[0.; 2]; 2];
            let mut crosses = 0;
            for k in 0..3 {
                let (a, b) = (f[k], f[(k + 1) % 3]);
                if (a[2] > z) == (b[2] > z) {
                    continue;
                }
                // Shared STL edges must produce bit-identical endpoints even
                // when neighboring triangles traverse them in opposite ways.
                let (lo, hi) = if a[2] < b[2] { (a, b) } else { (b, a) };
                let t = (z - lo[2]) / (hi[2] - lo[2]);
                pos[usize::from(a[2] > z)] =
                    [lo[0] + t * (hi[0] - lo[0]), lo[1] + t * (hi[1] - lo[1])];
                crosses += 1;
            }
            if crosses != 2 {
                continue;
            }
            let [a, b] = pos;
            let subtractive = i >= self.model_faces && i < self.subtract_end;
            if !subtractive {
                ensure!(
                    a[1].min(b[1]) >= 0. && a[1].max(b[1]) <= f64::from(self.height),
                    "Сечение выходит за границы Y"
                );
            }
            // Horizontal edges connect the two sides of a closed contour and
            // therefore must participate in component discovery too.
            segments.push((a, b, i));
        }
        Ok(segments)
    }

    pub fn spans(&mut self, z: f64, layer: u32) -> Result<Vec<Span>> {
        let segments = self.section_segments(z)?;
        let result = if self.dose.is_empty() {
            let spans = self.render_mask(segments, z, layer, &self.edge_intensity)?;
            self.layer_coverage = intensity_sum(&spans);
            spans
        } else {
            self.part_masks(segments, z, layer)?
        };
        Ok(self.finish_mask(result, z))
    }

    pub(super) fn set_screen_gain(&mut self, path: &std::path::Path) -> Result<()> {
        let mut bytes = Vec::new();
        std::fs::File::open(path)?
            .take(100_001)
            .read_to_end(&mut bytes)?;
        ensure!(bytes.len() <= 100_000, "Карта экрана слишком велика");
        let grid: Vec<Vec<u8>> = serde_json::from_slice(&bytes)?;
        let cols = grid.first().map_or(0, Vec::len);
        ensure!(
            (1..=64).contains(&grid.len())
                && (1..=64).contains(&cols)
                && grid
                    .iter()
                    .all(|row| row.len() == cols && row.iter().all(|v| (1..=100).contains(v))),
            "Карта экрана должна быть прямоугольной матрицей до 64×64 со значениями 1–100 %"
        );
        if grid.iter().flatten().all(|&v| v == 100) {
            return Ok(());
        }
        let coord = |p, extent, n: usize| {
            let t = (f64::from(p) + 0.5) * (n - 1) as f64 / f64::from(extent);
            let i = t as usize;
            (i, (i + 1).min(n - 1), t.fract())
        };
        self.screen_gain
            .reserve((self.width * self.height) as usize);
        let lerp = |a: f64, b: f64, t| a * (1. - t) + b * t;
        for y in 0..self.height {
            let (y0, y1, v) = coord(y, self.height, grid.len());
            for x in 0..self.width {
                let (x0, x1, u) = coord(x, self.width, cols);
                let a = lerp(grid[y0][x0].into(), grid[y0][x1].into(), u);
                let b = lerp(grid[y1][x0].into(), grid[y1][x1].into(), u);
                self.screen_gain
                    .push((lerp(a, b, v) * (255. / 100.)).round() as u8);
            }
        }
        Ok(())
    }

    fn measure_area(&self, spans: &[Span]) -> f64 {
        let pixels: u32 = spans.iter().map(|(a, b, _)| b - a).sum();
        100. * f64::from(pixels) / f64::from(self.width * self.height)
    }

    fn finish_mask(&mut self, spans: Vec<Span>, z: f64) -> Vec<Span> {
        self.area_percent = self.measure_area(&spans);
        let result = if self.screen_gain.is_empty() {
            spans
        } else {
            let mut corrected: Vec<Span> = Vec::new();
            for (a, b, grey) in spans {
                for p in a..b {
                    let level = ((u16::from(grey) * u16::from(self.screen_gain[p as usize]) + 127)
                        / 255) as u8;
                    if level == 0 {
                        continue;
                    }
                    if let Some(last) = corrected
                        .last_mut()
                        .filter(|s| s.1 == p && s.2 == level && !p.is_multiple_of(self.width))
                    {
                        last.1 += 1;
                    } else {
                        corrected.push((p, p + 1, level));
                    }
                }
            }
            corrected
        };
        self.observe(&result, z);
        result
    }

    fn observe(&mut self, result: &[Span], z: f64) {
        // Blank planes retain their original Z and are encoded by each writer.
        // The complete job must still contain exposure before publication.
        self.has_exposure |= !result.is_empty();
        if let Some(detector) = &mut self.islands {
            detector.observe(result, self.width, self.height);
            detector.report.layers.last_mut().unwrap().sample_z_mm = z;
        }
    }

    fn render_mask(
        &self,
        mut segments: Vec<Segment>,
        z: f64,
        layer: u32,
        edge_intensity: &[u8; 128],
    ) -> Result<Vec<Span>> {
        let offsets = self.compensation.offsets(layer);
        if offsets != [0., 0.] && !segments.is_empty() {
            segments = self.compensate(&segments, offsets, z)?;
        }
        let mut all_events: Vec<_> = (0..self.height)
            .map(|_| coverage::RowCoverage::new(self.width))
            .collect();
        self.scan_section(&segments, z, true, |left, right, low, high| {
            coverage::trapezoid(
                &mut all_events[low.floor() as usize],
                left,
                right,
                high - low,
            );
        })?;
        let mut levels = *edge_intensity;
        if self.aa_range != [0, 255] {
            let [min, max] = self.aa_range;
            for grey in &mut levels {
                if (1..127).contains(grey) {
                    let mapped = u32::from(min) * 127 + u32::from(max - min) * u32::from(*grey);
                    *grey = ((mapped + 127) / 255) as u8;
                }
            }
        }
        if self.blur == 0 {
            if levels[..64].iter().all(|&grey| grey == 0)
                && levels[64..].iter().all(|&grey| grey == 127)
            {
                // Rounding coverage to 7 bits reaches 64 exactly at 50%.
                return Ok(binary_coverage_spans(all_events, self.width));
            }
            return Ok(coverage_spans(all_events, self.width, |area| {
                levels[coverage_level(area) as usize]
            }));
        }
        let mut result = coverage_spans(all_events, self.width, coverage_level);
        for _ in 0..self.blur {
            result = smoothing::blur(&result, self.width, self.height);
        }
        // Gamma acts on actual filtered coverage, then adjacent equal values merge.
        let mut written = 0;
        for i in 0..result.len() {
            let (a, b, level) = result[i];
            let grey = levels[level as usize];
            if grey == 0 {
                continue;
            }
            if written > 0
                && result[written - 1].1 == a
                && result[written - 1].0 / self.width == a / self.width
                && result[written - 1].2 == grey
            {
                result[written - 1].1 = b;
            } else {
                result[written] = (a, b, grey);
                written += 1;
            }
        }
        result.truncate(written);
        Ok(result)
    }

    /// Report non-overlapping filled trapezoids after shell, drain and support winding.
    fn scan_section(
        &self,
        segments: &[Segment],
        z: f64,
        split_rows: bool,
        mut emit: impl FnMut([f64; 2], [f64; 2], f64, f64),
    ) -> Result<()> {
        let (order, groups) = section_groups(segments);
        let mut sweep = Sweep::default();
        for group in groups {
            self.integrate_group(
                segments,
                &order[group],
                &mut sweep,
                z,
                split_rows,
                &mut emit,
            )?;
        }
        Ok(())
    }

    fn integrate_group(
        &self,
        segments: &[Segment],
        group: &[usize],
        sweep: &mut Sweep,
        z: f64,
        split_rows: bool,
        emit: &mut impl FnMut([f64; 2], [f64; 2], f64, f64),
    ) -> Result<()> {
        let Sweep {
            cuts,
            edges,
            active,
            row,
            pending,
            winding,
        } = sweep;
        cuts.clear();
        edges.clear();
        active.clear();
        let mut first_row = self.height as usize;
        let mut end_row = 0;
        for &index in group {
            let (a, b, i) = segments[index];
            if a[1] == b[1] {
                continue;
            }
            let low = a[1].min(b[1]).max(0.);
            let high = a[1].max(b[1]).min(f64::from(self.height));
            if high <= low {
                continue;
            }
            cuts.extend([low, high]);
            first_row = first_row.min(low.floor() as usize);
            end_row = end_row.max(high.ceil() as usize);
            edges.push(SectionEdge {
                origin: a,
                slope: (b[0] - a[0]) / (b[1] - a[1]),
                low,
                high,
                delta: if b[1] > a[1] { 1 } else { -1 },
                model: i < self.model_faces,
                owner: self.owners.get(i).copied().unwrap_or(0),
            });
        }
        if split_rows {
            cuts.extend((first_row..=end_row).map(|y| y as f64));
        }
        cuts.sort_unstable_by(f64::total_cmp);
        cuts.dedup();
        edges.sort_unstable_by(|a, b| a.low.total_cmp(&b.low));
        let mut next = 0;
        for band in cuts.windows(2) {
            let middle = band[0] + (band[1] - band[0]) * 0.5;
            // Two adjacent f64 coordinates can enclose no representable
            // sample. In particular their midpoint can round to screen height.
            if middle <= band[0] || middle >= band[1] {
                continue;
            }
            while next < edges.len() && edges[next].low <= middle {
                active.push(next);
                next += 1;
            }
            active.retain(|&index| edges[index].high > middle);
            if active.is_empty() {
                continue;
            }
            // A pair of shell edges from one owner closes with either winding
            // orientation. Coincident or crossing edges still need the sweep.
            if let &[a, b] = active.as_slice() {
                let (a, b) = (&edges[a], &edges[b]);
                if a.model
                    && b.model
                    && a.owner == b.owner
                    && a.owner != SHARED
                    && a.delta == -b.delta
                {
                    let (x, y) = (a.at(middle), b.at(middle));
                    if (x - y).abs() >= 1e-8 {
                        let (left, right) = if x < y { (a, b) } else { (b, a) };
                        let [low, high] = [band[0], band[1]];
                        if left.order_change(right, low, high).is_none() {
                            self.emit_trapezoid(
                                [left.at(low), left.at(high)],
                                [right.at(low), right.at(high)],
                                low,
                                high,
                                emit,
                            )?;
                            continue;
                        }
                    }
                }
            }
            pending.push((band[0], band[1]));
            while let Some((low, high)) = pending.pop() {
                let middle = low + (high - low) * 0.5;
                row.clear();
                row.extend(active.iter().map(|&index| Crossing {
                    edge: index,
                    x: edges[index].at(middle),
                }));
                row.sort_unstable_by(|a, b| a.x.total_cmp(&b.x));
                // In midpoint order, the first order change in either Y
                // direction involves adjacent edges. Split there and recompute
                // both subbands; event-boundary rounding cannot hide a pair.
                let mut split: Option<f64> = None;
                for pair in row.windows(2) {
                    let (a, b) = (&edges[pair[0].edge], &edges[pair[1].edge]);
                    if let Some(crossing) = a.order_change(b, low, high)
                        && split.is_none_or(|old| (crossing - middle).abs() < (old - middle).abs())
                    {
                        split = Some(crossing);
                    }
                }
                if let Some(split) = split {
                    pending.push((split, high));
                    pending.push((low, split));
                    continue;
                }
                let (mut start, mut i) = ([0.; 2], 0);
                while i < row.len() {
                    let crossing = row[i];
                    let edge = &edges[crossing.edge];
                    let before = winding.solid + winding.shared;
                    while i < row.len() && (row[i].x - crossing.x).abs() < 1e-8 {
                        let edge = &edges[row[i].edge];
                        winding.cross(edge.owner, edge.model, edge.delta);
                        i += 1;
                    }
                    let after = winding.solid + winding.shared;
                    let boundary = [edge.at(low), edge.at(high)];
                    if before <= 0 && after > 0 {
                        start = boundary;
                    }
                    if before > 0 && after <= 0 {
                        self.emit_trapezoid(start, boundary, low, high, emit)?;
                    }
                }
                ensure!(
                    winding.open == 0 && winding.shared == 0,
                    "Незамкнутое сечение модели на Z {z:.3}"
                );
            }
        }
        Ok(())
    }

    fn emit_trapezoid(
        &self,
        left: [f64; 2],
        right: [f64; 2],
        low: f64,
        high: f64,
        emit: &mut impl FnMut([f64; 2], [f64; 2], f64, f64),
    ) -> Result<()> {
        let width = f64::from(self.width);
        ensure!(
            left.iter().all(|&x| x >= -1e-9) && right.iter().all(|&x| x <= width + 1e-9),
            "Сечение выходит за границы X"
        );
        emit(
            left.map(|x| x.clamp(0., width)),
            right.map(|x| x.clamp(0., width)),
            low,
            high,
        );
        Ok(())
    }
}

struct SectionEdge {
    origin: [f64; 2],
    slope: f64,
    low: f64,
    high: f64,
    delta: i32,
    model: bool,
    owner: usize,
}

impl SectionEdge {
    fn at(&self, y: f64) -> f64 {
        self.origin[0] + (y - self.origin[1]) * self.slope
    }

    fn order_change(&self, other: &Self, low: f64, high: f64) -> Option<f64> {
        if self.slope == other.slope {
            return None;
        }
        let (x0, x1) = (self.at(low), self.at(high));
        let (d0, d1) = (x0 - other.at(low), x1 - other.at(high));
        // Almost collinear edges can round to the same X throughout a band.
        // Splitting midpoint ties would recursively bisect the entire band.
        let tol = 8. * f64::EPSILON * x0.abs().max(x1.abs()).max(1.);
        if !(d0 > tol && d1 < -tol || d0 < -tol && d1 > tol) {
            return None;
        }
        let y = low + (high - low) * (d0 / (d0 - d1));
        let y_tol = 8. * f64::EPSILON * high.max(1.);
        (y > low + y_tol && y < high - y_tol).then_some(y)
    }
}

#[derive(Clone, Copy)]
struct Crossing {
    edge: usize,
    x: f64,
}

#[derive(Default)]
struct Sweep {
    cuts: Vec<f64>,
    edges: Vec<SectionEdge>,
    active: Vec<usize>,
    row: Vec<Crossing>,
    pending: Vec<(f64, f64)>,
    winding: Winding,
}

/// A closed contour has a continuous X projection. Horizontal edges must
/// participate too: they connect both vertical sides of a rectangle. Merge
/// touching projections so no winding interaction straddles two groups.
fn section_groups(segments: &[Segment]) -> (Vec<usize>, Vec<std::ops::Range<usize>>) {
    let mut order: Vec<_> = (0..segments.len()).collect();
    order.sort_unstable_by(|&a, &b| {
        segments[a].0[0]
            .min(segments[a].1[0])
            .total_cmp(&segments[b].0[0].min(segments[b].1[0]))
    });
    let mut groups: Vec<std::ops::Range<usize>> = Vec::new();
    let mut end = f64::NEG_INFINITY;
    for (pos, &index) in order.iter().enumerate() {
        let (a, b, _) = segments[index];
        let (lo, hi) = (a[0].min(b[0]), a[0].max(b[0]));
        if !groups.is_empty() && lo <= end + 1e-8 {
            groups.last_mut().unwrap().end = pos + 1;
            end = end.max(hi);
        } else {
            groups.push(pos..pos + 1);
            end = hi;
        }
    }
    (order, groups)
}

fn intensity_sum(spans: &[(u32, u32, u8)]) -> u64 {
    spans
        .iter()
        .map(|&(a, b, g)| u64::from(b - a) * u64::from(g))
        .sum()
}

fn coverage_level(area: f64) -> u8 {
    (area.clamp(0., 1.) * 127.).round() as u8
}

fn append_span(result: &mut Vec<Span>, base: u32, start: u32, end: u32, grey: u8) {
    let (start, end) = (base + start, base + end);
    if let Some(last) = result
        .last_mut()
        .filter(|last| last.0 >= base && last.1 == start && last.2 == grey)
    {
        last.1 = end;
    } else {
        result.push((start, end, grey));
    }
}

fn append_coverage_row(
    result: &mut Vec<Span>,
    events: coverage::RowCoverage,
    base: u32,
    level: impl Fn(f64) -> u8,
) {
    let (mut prev, mut area) = (0, 0.0_f64);
    for (x, delta) in events.into_changes() {
        if x > prev {
            let grey = level(area);
            if grey > 0 {
                append_span(result, base, prev, x, grey);
            }
        }
        area += delta;
        prev = x;
    }
}

fn binary_coverage_spans(rows: Vec<coverage::RowCoverage>, width: u32) -> Vec<Span> {
    let mut result = Vec::new();
    let mut binary = coverage::BinaryRow::new();
    for (y, events) in rows.into_iter().enumerate() {
        let base = y as u32 * width;
        let first = result.len();
        if !binary.try_spans(&events, |start, end| {
            append_span(&mut result, base, start, end, 127);
        }) {
            result.truncate(first);
            append_coverage_row(
                &mut result,
                events,
                base,
                |area| {
                    if area >= 0.5 { 127 } else { 0 }
                },
            );
        }
    }
    result
}

fn coverage_spans(
    rows: Vec<coverage::RowCoverage>,
    width: u32,
    level: impl Fn(f64) -> u8,
) -> Vec<Span> {
    let mut result = Vec::new();
    for (y, events) in rows.into_iter().enumerate() {
        append_coverage_row(&mut result, events, y as u32 * width, &level);
    }
    result
}

fn min_z(f: &Face) -> f64 {
    f.iter().map(|p| p[2]).fold(f64::INFINITY, f64::min)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn binary_coverage_switches_at_half_a_pixel() {
        let raster = Raster::new(Vec::new(), 4, [1, 1]);
        for (height, expected) in [
            (0.5_f64.next_down(), 0),
            (0.5, 127),
            (0.5_f64.next_up(), 127),
        ] {
            let segments = vec![
                ([0., 0.], [1., 0.], 0),
                ([1., 0.], [1., height], 1),
                ([1., height], [0., height], 2),
                ([0., height], [0., 0.], 3),
            ];
            let spans = raster
                .render_mask(segments, 0.5, 0, &Raster::gamma_table(0.))
                .unwrap();
            assert_eq!(spans.first().map_or(0, |span| span.2), expected);
        }
    }

    #[test]
    fn model_masks_use_the_brighter_overlap_and_keep_supports_at_full_brightness() {
        let mut faces = walls(1., 5., false);
        faces.extend(walls(3., 7., false));
        faces.extend(walls(4., 6., false));
        let mut raster = Raster::new(faces, 16, [8, 8]);
        raster.owners = [vec![0; 8], vec![1; 8], vec![2; 8]].concat();
        raster.dose = vec![[2500; 2], [7500; 2]];
        let mut pixels = [0; 64];
        for (a, b, v) in raster.spans(0.5, 0).unwrap() {
            pixels[a as usize..b as usize].fill(v);
        }
        assert_eq!(raster.layer_coverage, 28 * 127);
        assert_eq!(pixels[2 * 8 + 2], 32);
        assert_eq!(pixels[3 * 8 + 3], 95);
        assert_eq!(pixels[4 * 8 + 4], 127);
        assert_eq!(pixels[6 * 8 + 6], 95);
    }
    #[test]
    fn optional_blur_is_real_and_gamma_zero_thresholds_after_filtering() {
        let faces = walls(2., 6., false);
        let mut smoothed = Raster::new(faces.clone(), 8, [8, 8]);
        smoothed.set_blur(1);
        let spans = smoothed.spans(0.5, 0).unwrap();
        let mut pixels = [0u8; 64];
        for &(a, b, v) in &spans {
            pixels[a as usize..b as usize].fill(v);
        }
        assert_eq!(pixels[3 * 8 + 3], 127);
        assert_eq!(pixels[0], 0);
        assert!(pixels[3 * 8 + 1] > 0);
        assert_eq!(pixels[3 * 8], 0);
        let mut wider = Raster::new(faces.clone(), 8, [8, 8]);
        wider.set_blur(2);
        assert!(
            wider
                .spans(0.5, 0)
                .unwrap()
                .iter()
                .any(|&(a, _, v)| a == 3 * 8 && v > 0)
        );
        let mut binary = Raster::new(faces, 8, [8, 8]);
        binary.set_blur(1);
        binary.set_gamma(0.);
        for (a, b, v) in binary.spans(0.5, 0).unwrap() {
            assert_eq!(v, 127);
            for i in a..b {
                assert!(pixels[i as usize] >= 64);
            }
        }
        let mut empty = Raster::new(vec![], 0, [16000, 16000]);
        empty.set_blur(1);
        assert!(empty.spans(0.5, 0).unwrap().is_empty());
    }

    #[test]
    fn almost_coincident_edges_on_a_brace_do_not_split_the_band() {
        let edge = |x, slope| SectionEdge {
            origin: [x, 0.],
            slope,
            low: 0.,
            high: 1.,
            delta: 1,
            model: false,
            owner: 0,
        };
        let straight = edge(4000., 0.);
        assert_eq!(
            straight.order_change(&edge(4000., f64::EPSILON), 0., 1.),
            None
        );
        assert_eq!(straight.order_change(&edge(3999., 2.), 0., 1.), Some(0.5));
    }

    #[test]
    fn horizontal_edges_keep_rectangle_crossings_in_one_group() {
        let segments = [
            ([1., 1.], [1., 2.], 0),
            ([5., 1.], [5., 2.], 1),
            ([1., 1.], [5., 1.], 2),
            ([1., 2.], [5., 2.], 3),
            ([8., 1.], [9., 1.], 4),
        ];
        let (order, groups) = section_groups(&segments);
        assert_eq!(groups.len(), 2);
        assert_eq!(groups[0].len(), 4);
        assert_eq!(order[groups[1].clone()], [4]);
    }

    fn polygon_walls(xy: &[[f64; 2]]) -> Vec<Face> {
        let mut faces = Vec::new();
        for i in 0..xy.len() {
            let [x, y] = xy[i];
            let [xx, yy] = xy[(i + 1) % xy.len()];
            let (a, b, c, d) = ([x, y, 0.], [xx, yy, 0.], [xx, yy, 1.], [x, y, 1.]);
            faces.extend([[a, b, c], [a, c, d]]);
        }
        faces
    }

    #[test]
    fn thin_horizontal_and_sloped_walls_survive_translation_and_rotation() {
        let horizontal = [[1., 1.4], [7., 1.4], [7., 1.6], [1., 1.6]];
        let vertical = horizontal.map(|[x, y]| [y, x]);
        let shifted = horizontal.map(|[x, y]| [x, y - 0.2]);
        let sloped = horizontal.map(|[x, y]| [x, y + 0.01 * (x - 1.)]);
        for polygon in [horizontal, vertical, shifted, sloped] {
            let spans = Raster::new(polygon_walls(&polygon), 8, [8, 8])
                .spans(0.5, 0)
                .unwrap();
            let dose: u32 = spans.iter().map(|&(a, b, g)| (b - a) * u32::from(g)).sum();
            // Area is 1.2 px². Allow quantization and bounded midpoint error.
            assert!((dose as f64 - 1.2 * 127.).abs() <= 8., "dose={dose}");
        }
    }
    fn walls(lo: f64, hi: f64, hole: bool) -> Vec<Face> {
        let xy = [[lo, lo], [hi, lo], [hi, hi], [lo, hi]];
        let mut faces = Vec::new();
        for i in 0..4 {
            let [x, y] = xy[i];
            let [xx, yy] = xy[(i + 1) % 4];
            let (a, b, c, d) = ([x, y, 0.], [xx, yy, 0.], [xx, yy, 1.], [x, y, 1.]);
            for mut tri in [[a, b, c], [a, c, d]] {
                if hole {
                    tri.swap(1, 2);
                }
                faces.push(tri);
            }
        }
        faces
    }
    #[test]
    fn compensated_ring_uses_physical_pitch_and_independent_bottom_offsets() {
        let mut faces = walls(10., 70., false);
        faces.extend(walls(30., 50., true));
        faces.extend(walls(38., 42., false));
        let mut raster = Raster::new(faces, 24, [80, 80]);
        raster
            .set_compensation([0.1, 0.2], [Some(-0.05), Some(0.)], 1, [0.05, 0.1])
            .unwrap();
        let pixel = |spans: &[(u32, u32, u8)], x: u32, y: u32| {
            let index = 80 * y + x;
            spans
                .iter()
                .find(|&&(a, b, _)| (a..b).contains(&index))
                .map_or(0, |s| s.2)
        };
        let base = raster.spans(0.2, 0).unwrap();
        assert_eq!(pixel(&base, 10, 35), 0);
        assert_eq!(pixel(&base, 11, 35), 127);
        assert_eq!(pixel(&base, 35, 10), 64); // Half a pixel per side on Y.
        assert_eq!(pixel(&base, 29, 35), 127);
        assert_eq!(pixel(&base, 30, 35), 0);
        let regular = raster.spans(0.7, 1).unwrap();
        assert_eq!(pixel(&regular, 7, 35), 0);
        assert_eq!(pixel(&regular, 8, 35), 127);
        assert_eq!(pixel(&regular, 35, 9), 127);
        assert_eq!(pixel(&regular, 25, 35), 127);
        assert_eq!(pixel(&regular, 26, 35), 0);
        assert_eq!(pixel(&regular, 35, 28), 0);
        assert_eq!(pixel(&regular, 36, 40), 127); // Solid island inside the enlarged hole.
    }

    #[test]
    fn offsets_can_close_a_hole_remove_a_wall_and_report_bed_overflow() {
        let mut faces = walls(4., 14., false);
        faces.extend(walls(8., 10., true));
        let mut raster = Raster::new(faces.clone(), 16, [20, 20]);
        raster
            .set_compensation([0., -1.1], [None; 2], 3, [1.; 2])
            .unwrap();
        assert!(raster.spans(0.3, 0).unwrap().contains(&(184, 194, 127)));
        let mut raster = Raster::new(faces, 16, [20, 20]);
        raster
            .set_compensation([-4., 3.], [None; 2], 1, [1.; 2])
            .unwrap();
        assert!(raster.spans(0.3, 0).unwrap().is_empty());
        let mut raster = Raster::new(walls(0., 10., false), 8, [20, 20]);
        raster
            .set_compensation([0.2, 0.], [None; 2], 1, [1.; 2])
            .unwrap();
        assert!(
            raster
                .spans(0.3, 0)
                .unwrap_err()
                .to_string()
                .contains("за пределы экрана")
        );
    }
    #[test]
    fn solid_plate_uses_one_run_per_row_without_changing_coverage() {
        let size = 1024;
        let spans = Raster::new(walls(0., f64::from(size), false), 8, [size, size])
            .spans(0.5, 0)
            .unwrap();
        assert_eq!(
            spans
                .iter()
                .map(|&(a, b, g)| u64::from(b - a) * u64::from(g))
                .sum::<u64>(),
            u64::from(size) * u64::from(size) * 127
        );
        assert_eq!(
            spans.len(),
            size as usize,
            "uniform rows should not fragment their RLE"
        );
        for (y, span) in spans.iter().enumerate() {
            assert_eq!(*span, (y as u32 * size, (y as u32 + 1) * size, 127));
        }
    }
    #[test]
    fn coalescing_preserves_aa_gaps_and_row_boundaries() {
        let mut faces = walls(0.25, 3.75, false);
        faces.extend(walls(5.25, 8.75, false));
        let spans = Raster::new(faces, 16, [10, 10]).spans(0.5, 0).unwrap();
        let mut mask = [0; 100];
        for &(a, b, grey) in &spans {
            assert_eq!(a / 10, (b - 1) / 10);
            mask[a as usize..b as usize].fill(grey);
        }
        for y in 0..10 {
            for x in 0..10 {
                let mut expected = 0;
                for (lo, hi) in [(0.25_f64, 3.75_f64), (5.25, 8.75)] {
                    let coverage_x = ((x as f64 + 1.).min(hi) - (x as f64).max(lo)).max(0.);
                    let coverage_y = ((y as f64 + 1.).min(hi) - (y as f64).max(lo)).max(0.);
                    expected += (coverage_x * coverage_y * 127.).round() as u8;
                }
                assert_eq!(mask[y * 10 + x], expected, "pixel {x},{y}");
            }
        }
        assert!(spans.windows(2).all(|pair| {
            pair[0].1 != pair[1].0 || pair[0].2 != pair[1].2 || pair[0].0 / 10 != pair[1].0 / 10
        }));
    }
    #[test]
    fn touching_screen_succeeds_but_subpixel_crossing_fails_on_both_axes() {
        let mut raster = Raster::new(walls(0., 16., false), 8, [16, 16]);
        raster.islands = Some(super::super::islands::Detector::default());
        raster.spans(0.5, 0).unwrap();
        assert_eq!(raster.islands.unwrap().report.bounds[0].sides, 15);
        for axis in 0..2 {
            for offset in [-0.01, 0.01] {
                let mut faces = walls(0., 16., false);
                for p in faces.iter_mut().flatten() {
                    p[axis] += offset;
                }
                // 0.01px overflow is smaller than the sub-row sampling step.
                assert!(Raster::new(faces, 8, [16, 16]).spans(0.5, 0).is_err());
            }
        }
    }
    #[test]
    fn holes_overlaps_and_subpixel_boundaries() {
        let mut faces = walls(2.25, 14., false);
        faces.extend(walls(5., 10., true));
        faces.extend(walls(8., 12., false));
        let spans = Raster::new(faces, 8, [16, 16]).spans(0.5, 0).unwrap();
        let mut mask = [0; 256];
        for (a, b, col) in spans {
            mask[a as usize..b as usize].fill(col);
        }
        assert_eq!(mask[6 * 16 + 6], 0);
        assert_eq!(mask[9 * 16 + 9], 127);
        assert_eq!(mask[7 * 16 + 3], 127);
        assert_eq!(mask[7 * 16 + 2], 95);
    }
    #[test]
    fn reversed_part_is_solid_and_exterior_drain_is_empty() {
        let mut faces = walls(2., 6., false);
        faces.extend(walls(8., 14., true));
        let model_faces = faces.len();
        faces.extend(walls(10., 12., true));
        faces.extend(walls(16., 18., true));
        let spans = Raster::new(faces, model_faces, [20, 20])
            .spans(0.5, 0)
            .unwrap();
        let solid = |x, y| {
            spans
                .iter()
                .any(|&(a, b, _)| (a..b).contains(&(y * 20u32 + x)))
        };
        assert!(solid(4, 4) && solid(9, 9));
        assert!(!solid(11, 11) && !solid(17, 17));
    }
    #[test]
    fn scoped_drain_leaves_overlapping_solids_and_supports_intact() {
        let mut faces = walls(2., 8., false);
        faces.extend(walls(4., 9., false));
        let model_faces = faces.len();
        faces.extend(walls(-2., 12., true));
        let subtract_end = faces.len();
        faces.extend(walls(1., 4., false));
        let mut raster = Raster::new(faces, model_faces, [10, 10]);
        raster.owners = [0, 1, 0, 2].into_iter().flat_map(|id| [id; 8]).collect();
        raster.subtract_end = subtract_end;
        let mut mask = [0; 100];
        for (a, b, grey) in raster.spans(0.5, 0).unwrap() {
            mask[a as usize..b as usize].fill(grey);
        }
        for y in 0..10 {
            for x in 0..10 {
                let solid = ((4..9).contains(&x) && (4..9).contains(&y))
                    || ((1..4).contains(&x) && (1..4).contains(&y));
                assert_eq!(mask[y * 10 + x], if solid { 127 } else { 0 });
            }
        }
    }
}
