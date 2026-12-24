// SPDX-License-Identifier: AGPL-3.0-only
//! Sparse separable [1,2,1]² / 16 convolution with zero outside the screen.
//! Each pass merges the start and end events of three ordered run streams.
use std::ops::Range;
type Run = (u32, u32, u16);

fn combine(streams: [(&[Run], i64, i32); 3], width: u32, mut emit: impl FnMut(Run)) {
    let mut cursor = [0usize; 3];
    let event = |j: usize, k: usize| {
        let (runs, shift, weight) = streams[j];
        runs.get(k / 2).map_or((i64::MAX, 0), |&(a, b, v)| {
            if k % 2 == 0 {
                (i64::from(a) + shift, i32::from(v) * weight)
            } else {
                (i64::from(b) + shift, -i32::from(v) * weight)
            }
        })
    };
    let mut events = [event(0, 0), event(1, 0), event(2, 0)];
    let mut pending: Option<Run> = None;
    let (mut previous, mut level) = (0i64, 0i32);
    loop {
        let x = events[0].0.min(events[1].0).min(events[2].0);
        if x == i64::MAX {
            break;
        }
        let (lo, hi) = (
            previous.max(0).min(width as i64) as u32,
            x.max(0).min(width as i64) as u32,
        );
        if hi > lo && level > 0 {
            let v = level as u16;
            if let Some(last) = pending.as_mut().filter(|r| r.1 == lo && r.2 == v) {
                last.1 = hi;
            } else if let Some(run) = pending.replace((lo, hi, v)) {
                emit(run);
            }
        }
        for (j, current) in events.iter_mut().enumerate() {
            while current.0 == x {
                level += current.1;
                cursor[j] += 1;
                *current = event(j, cursor[j]);
            }
        }
        previous = x;
    }
    if let Some(run) = pending {
        emit(run);
    }
}

pub(super) fn blur(spans: &[(u32, u32, u8)], width: u32, height: u32) -> Vec<(u32, u32, u8)> {
    let (Some(first), Some(last)) = (spans.first(), spans.last()) else {
        return Vec::new();
    };
    let first_y = first.0 / width;
    let last_y = last.0 / width;
    // Keep all filtered rows in one buffer for the vertical pass.
    let mut rows: Vec<Range<usize>> = vec![0..0; (last_y - first_y + 1) as usize];
    let mut horizontal = Vec::with_capacity(spans.len());
    let mut row = Vec::new();
    for spans in spans.chunk_by(|a, b| a.0 / width == b.0 / width) {
        let y = spans[0].0 / width;
        let base = y * width;
        row.clear();
        row.extend(
            spans
                .iter()
                .map(|&(a, b, v)| (a - base, b - base, u16::from(v))),
        );
        let start = horizontal.len();
        combine(
            [
                (row.as_slice(), -1, 1),
                (row.as_slice(), 0, 2),
                (row.as_slice(), 1, 1),
            ],
            width,
            |run| horizontal.push(run),
        );
        rows[(y - first_y) as usize] = start..horizontal.len();
    }
    let empty: &[Run] = &[];
    let row = |y: u32| {
        rows.get(y.wrapping_sub(first_y) as usize)
            .map_or(empty, |r| &horizontal[r.clone()])
    };
    let mut result = Vec::with_capacity(horizontal.len());
    for y in first_y.saturating_sub(1)..(last_y + 2).min(height) {
        combine(
            [
                (row(y.wrapping_sub(1)), 0, 1),
                (row(y), 0, 2),
                (row(y + 1), 0, 1),
            ],
            width,
            |(a, b, v)| {
                let grey = ((v + 8) / 16) as u8;
                if grey > 0 {
                    result.push((y * width + a, y * width + b, grey));
                }
            },
        );
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    fn dense(spans: &[(u32, u32, u8)], w: u32, h: u32) -> Vec<u8> {
        let mut p = vec![0; (w * h) as usize];
        for &(a, b, v) in spans {
            p[a as usize..b as usize].fill(v);
        }
        p
    }
    #[test]
    fn sparse_matches_independent_dense_kernel_at_edges_and_holes() {
        let (w, h) = (9, 19);
        let mut spans = vec![
            (0, 3, 127),
            (4, 7, 19),
            (9, 14, 83),
            (18, 20, 127),
            (22, 25, 127),
            ((h - 1) * w, h * w, 127),
        ];
        let mut pixels = dense(&spans, w, h);
        for pass in 1..=3 {
            spans = blur(&spans, w, h);
            let got = dense(&spans, w, h);
            let mut expected = Vec::new();
            for y in 0..h {
                for x in 0..w {
                    let mut sum = 0;
                    for dy in -1i32..=1 {
                        for dx in -1i32..=1 {
                            let (xx, yy) = (x as i32 + dx, y as i32 + dy);
                            if xx >= 0 && yy >= 0 && xx < w as i32 && yy < h as i32 {
                                sum += u32::from(pixels[(yy as u32 * w + xx as u32) as usize])
                                    * if dx == 0 { 2 } else { 1 }
                                    * if dy == 0 { 2 } else { 1 };
                            }
                        }
                    }
                    expected.push(((sum + 8) / 16) as u8);
                }
            }
            assert_eq!(got, expected, "pass {pass}");
            pixels = expected;
        }
    }
    #[test]
    fn sparse_16k_rectangle_keeps_interior_and_extends_only_one_pixel() {
        let w = 16000;
        let spans = vec![
            (w + 2, w + 10, 127),
            (2 * w + 2, 2 * w + 10, 127),
            (3 * w + 2, 3 * w + 10, 127),
        ];
        let result = blur(&spans, w, w);
        assert!(result.len() < 50);
        assert!(
            result
                .iter()
                .any(|&(a, b, v)| a <= 2 * w + 4 && b > 2 * w + 4 && v == 127)
        );
        assert!(
            result
                .iter()
                .all(|&(a, b, _)| a / w <= 4 && a % w >= 1 && (b - 1) % w <= 10)
        );
        assert!(blur(&[], w, w).is_empty());
    }
}
