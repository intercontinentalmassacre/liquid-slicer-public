// SPDX-License-Identifier: AGPL-3.0-only

/// Column deltas usually take only a few runs. On a row with many bands,
/// accumulate repeated updates in place once a dense row costs less memory.
pub(super) struct RowCoverage {
    width: u32,
    changes: Vec<(u32, f64)>,
    bins: Vec<f64>,
}

impl RowCoverage {
    pub(super) fn new(width: u32) -> Self {
        Self {
            width,
            changes: Vec::new(),
            bins: Vec::new(),
        }
    }

    fn add(&mut self, x: u32, end: u32, area: f64) {
        if self.bins.is_empty() {
            self.changes.extend([(x, area), (end, -area)]);
            if self.changes.len() * size_of::<(u32, f64)>()
                < (self.width as usize + 1) * size_of::<f64>()
            {
                return;
            }
            self.bins.resize(self.width as usize + 1, 0.);
            for (column, delta) in std::mem::take(&mut self.changes) {
                self.bins[column as usize] += delta;
            }
        } else {
            self.bins[x as usize] += area;
            self.bins[end as usize] -= area;
        }
    }

    pub(super) fn into_changes(mut self) -> impl Iterator<Item = (u32, f64)> {
        self.changes.sort_unstable_by_key(|e| e.0);
        self.changes.into_iter().chain(
            self.bins
                .into_iter()
                .enumerate()
                .filter(|&(_, delta)| delta != 0.)
                .map(|(x, delta)| (x as u32, delta)),
        )
    }
}

/// Reusable sparse accumulator for classifying binary rows. Each set bit
/// marks a column that was touched, even when its changes cancel out.
pub(super) struct BinaryRow {
    bins: Vec<f64>,
    occupied: Vec<u64>,
}

impl BinaryRow {
    pub(super) fn new() -> Self {
        Self {
            bins: Vec::new(),
            occupied: Vec::new(),
        }
    }

    /// Overrides the ordinary prefix sum only when its result is provably
    /// on the same side of the half-pixel threshold.
    pub(super) fn try_spans(&mut self, row: &RowCoverage, mut emit: impl FnMut(u32, u32)) -> bool {
        if row.changes.len() < 32 {
            return false;
        }
        let width = row.width as usize;
        if self.bins.is_empty() {
            self.bins.resize(width + 1, 0.);
            self.occupied.resize(width / 64 + 1, 0);
        }
        let mut magnitude = 0.;
        let mut first = width / 64;
        let mut last = 0;
        for &(x, delta) in &row.changes {
            let x = x as usize;
            let block = x / 64;
            first = first.min(block);
            last = last.max(block);
            self.occupied[block] |= 1 << (x % 64);
            self.bins[x] += delta;
            magnitude += delta.abs();
        }
        // Both the original and grouped evaluation use at most n rounded
        // additions per prefix. The distance between their results is
        // bounded by 2 * gamma(n) * sum(abs(delta)), where gamma(n) bounds
        // cumulative relative rounding error. This uses a looser factor
        // to account for rounding in the magnitude estimate itself. Sparse
        // rows are promoted to dense storage well before n * EPSILON can
        // approach 1.
        let error = 8. * f64::EPSILON * row.changes.len() as f64 * magnitude;
        let mut definite = true;
        let mut prev = 0;
        let mut area = 0.0_f64;
        for block in first..=last {
            let mut bits = std::mem::take(&mut self.occupied[block]);
            while bits != 0 {
                let x = block * 64 + bits.trailing_zeros() as usize;
                bits &= bits - 1;
                if x > prev {
                    definite &= (area - 0.5).abs() > error;
                    if area >= 0.5 {
                        emit(prev as u32, x as u32);
                    }
                }
                area += std::mem::take(&mut self.bins[x]);
                prev = x;
            }
        }
        definite
    }
}

/// Mean fraction of column [x, x+1] to the left of a straight edge.
/// The fraction is a clipped linear ramp as the edge moves from lo to hi.
fn edge_coverage(lo: f64, hi: f64, x: f64) -> f64 {
    let a = lo - x;
    let b = hi - x;
    if b <= 0. {
        return 0.;
    }
    if a >= 1. {
        return 1.;
    }
    if a >= 0. && b <= 1. {
        return (a + b) * 0.5;
    }
    let from = a.max(0.);
    let to = b.min(1.);
    ((to - from) * (to + from) * 0.5 + (b - 1.).max(0.)) / (hi - lo)
}

/// Add pixel areas between two linear boundaries in one horizontal band.
/// Interior columns share a single run, including across a wide solid plate.
pub(super) fn trapezoid(events: &mut RowCoverage, left: [f64; 2], right: [f64; 2], height: f64) {
    let (lmin, lmax) = (left[0].min(left[1]), left[0].max(left[1]));
    let (rmin, rmax) = (right[0].min(right[1]), right[0].max(right[1]));
    let first = lmin.floor() as u32;
    let end = rmax.ceil() as u32;
    let full_start = lmax.ceil() as u32;
    let full_end = rmin.floor() as u32;

    let mut x = first;
    while x < end {
        let (next, area) = if x == full_start && x < full_end {
            (full_end, height)
        } else {
            let column = f64::from(x);
            let fill = edge_coverage(rmin, rmax, column) - edge_coverage(lmin, lmax, column);
            (x + 1, height * fill)
        };
        if area > 0. {
            events.add(x, next, area);
        }
        x = next;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grouped_binary_rows_defer_to_the_original_sum_near_half_coverage() {
        let mut binary = BinaryRow::new();
        for area in [0.5_f64.next_down(), 0.5, 0.5_f64.next_up(), 0.75] {
            let mut row = RowCoverage::new(1024);
            for x in (4..40).rev() {
                row.add(x, x + 1, 0.125);
            }
            row.add(70, 71, area);
            let mut spans = Vec::new();
            let definite = binary.try_spans(&row, |start, end| spans.push((start, end)));
            if area == 0.75 {
                assert!(definite);
                assert_eq!(spans, [(70, 71)]);
            } else {
                assert!(!definite);
            }
        }
    }

    #[test]
    fn shallow_strip_exposes_each_column_in_both_directions() {
        for (left, right) in [([0., 99.], [1., 100.]), ([99., 0.], [100., 1.])] {
            let mut events = RowCoverage::new(100);
            trapezoid(&mut events, left, right, 0.8);
            let mut delta = [0.; 101];
            for (x, area) in events.into_changes() {
                delta[x as usize] += area;
            }
            let mut area = 0.;
            for (x, change) in delta.into_iter().enumerate() {
                area += change;
                let expected = match x {
                    0 | 99 => 0.4 / 99.,
                    100 => 0.,
                    _ => 0.8 / 99.,
                };
                assert!((area - expected).abs() < 1e-12, "column {x}: {area}");
            }
        }
    }
}
