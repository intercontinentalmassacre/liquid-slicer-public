// SPDX-License-Identifier: AGPL-3.0-only
//! Source histogram and bounds share the current mask's single codec decode.
use super::layer_diff as masks;
use anyhow::{Result, ensure};
use std::{io::Write, path::Path};

fn statistics(w: u32, h: u32, pixels: &[u8]) -> ([u64; 256], Option<[u32; 4]>) {
    let mut histogram = [0u64; 256];
    let (mut min_x, mut min_y, mut max_x, mut max_y) = (w, h, 0, 0);
    for (i, &pixel) in pixels.iter().enumerate() {
        histogram[pixel as usize] += 1;
        if pixel != 0 {
            let (x, y) = (i as u32 % w, i as u32 / w);
            min_x = min_x.min(x);
            min_y = min_y.min(y);
            max_x = max_x.max(x);
            max_y = max_y.max(y);
        }
    }
    (
        histogram,
        (min_x < w).then_some([min_x, min_y, max_x + 1, max_y + 1]),
    )
}

pub fn run(
    path: &Path,
    index: usize,
    difference: bool,
    threshold: Option<u8>,
    mut out: impl Write,
) -> Result<()> {
    let mut reader = masks::open(path)?;
    let previous = if difference && threshold.is_none() && index > 0 {
        let (w, h, pixels) = reader.grayscale(index - 1)?;
        Some((w, h, masks::occupancy(&pixels)))
    } else {
        None
    };
    let (w, h, mut pixels) = reader.grayscale(index)?;
    let (histogram, bounds) = statistics(w, h, &pixels);
    let mut original = Vec::new();
    masks::gray_png(&mut original, w, h, &pixels)?;
    let mut display = Vec::new();
    if let Some(t) = threshold {
        masks::pack_binary(&mut pixels, w as usize, h as usize, t);
        let mut enc = png::Encoder::new(&mut display, w, h);
        enc.set_color(png::ColorType::Grayscale);
        enc.set_depth(png::BitDepth::One);
        enc.write_header()?.write_image_data(&pixels)?;
    } else if difference {
        if let Some((pw, ph, _)) = &previous {
            ensure!((*pw, *ph) == (w, h), "Размеры слоёв не совпадают");
        }
        masks::classify(&mut pixels, previous.as_ref().map(|(_, _, b)| b.as_slice()));
        masks::write_png(&mut display, w, h, &pixels)?;
    }
    let header = serde_json::json!({"width":w,"height":h,"histogram":histogram.as_slice(),"bounds":bounds,"originalBytes":original.len()});
    serde_json::to_writer(&mut out, &header)?;
    out.write_all(b"\n")?;
    out.write_all(&original)?;
    out.write_all(&display)?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn full_resolution_histogram_has_only_256_counters() {
        let (w, h) = (15120, 6230);
        let mut pixels = vec![0; w as usize * h as usize];
        pixels[0] = 1;
        *pixels.last_mut().unwrap() = 255;
        let (hist, bounds) = statistics(w, h, &pixels);
        assert_eq!(hist[0], w as u64 * h as u64 - 2);
        assert_eq!((hist[1], hist[255]), (1, 1));
        assert_eq!(bounds, Some([0, 0, w, h]));
    }
    #[test]
    fn source_histogram_bounds_and_empty() {
        let (hist, bounds) = statistics(3, 2, &[0, 1, 128, 0, 255, 0]);
        assert_eq!((hist[0], hist[1], hist[128], hist[255]), (3, 1, 1, 1));
        assert_eq!(hist.iter().sum::<u64>(), 6);
        assert_eq!(bounds, Some([1, 0, 3, 2]));
        assert_eq!(statistics(2, 2, &[0; 4]).1, None);
    }
}
