// SPDX-License-Identifier: AGPL-3.0-only
//! Pixel occupancy comparison, in the codec's unchanged row-major orientation.
//! Nonzero anti-alias samples count as exposed. Layer zero has an empty predecessor.
use anyhow::{Result, bail, ensure};
use std::{io::Write, path::Path};

/// Raster dimensions in the orientation returned by the format decoder.
#[derive(serde::Serialize)]
pub struct LayerGeometry {
    pub width: u32,
    pub height: u32,
    pub pixel_x_mm: f64,
    pub pixel_y_mm: f64,
}

impl LayerGeometry {
    pub(super) fn new([width, height]: [u32; 2], bed: [f32; 2]) -> Result<Self> {
        ensure!(
            width > 0 && height > 0 && bed.iter().all(|v| v.is_finite() && *v > 0.0),
            "В файле нет достоверного физического размера экрана"
        );
        Ok(Self {
            width,
            height,
            pixel_x_mm: f64::from(bed[0]) / f64::from(width),
            pixel_y_mm: f64::from(bed[1]) / f64::from(height),
        })
    }
}

pub fn geometry(path: &Path) -> Result<LayerGeometry> {
    open(path)?.geometry()
}

/// Scan final saved masks through one reader in layer order. The topology
/// detector shares the slicer's >=64/127 occupancy rule (>=128/255 decoded).
/// This is intentionally an explicit, cancellable CLI process: a full-file scan
/// must never delay the selected-layer preview worker.
pub fn cups(path: &Path) -> Result<super::cups::Report> {
    let mut reader = open(path)?;
    ensure!(reader.len() > 0, "Файл не содержит слоёв для анализа");
    let mut detector = super::cups::Detector::default();
    let mut dimensions = None;
    for index in 0..reader.len() {
        let (width, height, pixels) = reader.grayscale(index)?;
        ensure!(width > 0 && height > 0, "Некорректный размер слоя");
        let size = width
            .checked_mul(height)
            .ok_or_else(|| anyhow::anyhow!("Слишком большой слой"))?;
        ensure!(pixels.len() == size as usize, "Некорректная маска слоя");
        if let Some(expected) = dimensions {
            ensure!(expected == (width, height), "Размеры слоёв не совпадают");
        }
        dimensions = Some((width, height));
        let spans = cup_spans(&pixels);
        detector.observe(&spans, width, height);
    }
    Ok(detector.finish())
}

/// Recompute geometry warnings from decoded masks, including user edits.
pub fn analyze(path: &Path) -> Result<super::islands::SliceAnalysis> {
    let mut reader = open(path)?;
    let geom = reader.geometry()?;
    let mut detector = super::islands::Detector::default();
    let mut volume = 0.;
    let mut last_z = 0.;
    for i in 0..reader.len() {
        let (w, h, pixels) = reader.grayscale(i)?;
        let z = f64::from(reader.layers()[i][0]);
        ensure!(z >= last_z, "Немонотонная высота слоя");
        let mut spans = Vec::new();
        let mut intensity = 0_u64;
        // Merge runs by occupancy class; the detector only distinguishes zero,
        // faint edges and the 50% threshold. Use original brightness for volume.
        let class = |p: u8| {
            if p >= 128 {
                127
            } else if p > 0 {
                1
            } else {
                0
            }
        };
        let mut start = 0_u32;
        for run in pixels.chunk_by(|a, b| class(*a) == class(*b)) {
            let end = start + run.len() as u32;
            if class(run[0]) != 0 {
                spans.push((start, end, class(run[0])));
                intensity += run.iter().map(|&p| u64::from(p)).sum::<u64>();
            }
            start = end;
        }
        detector.observe(&spans, w, h);
        volume +=
            intensity as f64 / 255. * geom.pixel_x_mm * geom.pixel_y_mm * (z - last_z) / 1000.;
        let metric = detector.report.layers.last_mut().unwrap();
        metric.sample_z_mm = (z + last_z) / 2.;
        metric.resin_ml = volume;
        last_z = z;
    }
    Ok(detector.finish())
}

fn cup_spans(pixels: &[u8]) -> Vec<(u32, u32, u8)> {
    let mut spans = Vec::new();
    let mut start = None;
    for (index, &value) in pixels.iter().enumerate() {
        if value >= 128 {
            start.get_or_insert(index as u32);
        } else if let Some(first) = start.take() {
            spans.push((first, index as u32, 127));
        }
    }
    if let Some(first) = start {
        spans.push((first, pixels.len() as u32, 127));
    }
    spans
}

// background, new exposure, removed exposure, overlap
const PALETTE: [u8; 12] = [20, 25, 34, 52, 211, 153, 248, 113, 113, 148, 163, 184];

pub(super) enum Reader {
    Ctb(super::ctb::Reader),
    Goo(Box<super::goo::Reader>),
    Fdg(super::fdg::Reader),
}
impl Reader {
    pub(super) fn geometry(&self) -> Result<LayerGeometry> {
        match self {
            Self::Ctb(r) => r.geometry(),
            Self::Goo(r) => r.geometry(),
            Self::Fdg(r) => r.geometry(),
        }
    }

    pub(super) fn layers(&self) -> &[[f32; 2]] {
        match self {
            Self::Ctb(r) => &r.layers,
            Self::Goo(r) => &r.layers,
            Self::Fdg(r) => &r.layers,
        }
    }
    pub(super) fn len(&self) -> usize {
        match self {
            Self::Ctb(r) => r.layers.len(),
            Self::Goo(r) => r.layers.len(),
            Self::Fdg(r) => r.layers.len(),
        }
    }
    pub(super) fn grayscale(&mut self, index: usize) -> Result<(u32, u32, Vec<u8>)> {
        match self {
            Self::Ctb(r) => r.grayscale(index),
            Self::Goo(r) => r.grayscale(index),
            Self::Fdg(r) => r.grayscale(index),
        }
    }
}

pub(super) fn open(path: &Path) -> Result<Reader> {
    Ok(
        match path
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase()
            .as_str()
        {
            "ctb" => Reader::Ctb(super::ctb::Reader::open(path)?),
            "goo" => Reader::Goo(Box::new(super::goo::Reader::open(path)?)),
            "fdg" => Reader::Fdg(super::fdg::Reader::open(path)?),
            _ => bail!("Сравнение слоёв поддерживает CTB, GOO и FDG"),
        },
    )
}

/// Threshold a single grayscale mask in place and pack each PNG row to one bit.
/// Memory scales with one layer's gray bytes, never browser RGBA canvas size.
pub fn binary(path: &Path, index: usize, threshold: u8, out: impl Write) -> Result<()> {
    let (w, h, mut pixels) = open(path)?.grayscale(index)?;
    pack_binary(&mut pixels, w as usize, h as usize, threshold);
    let mut enc = png::Encoder::new(out, w, h);
    enc.set_color(png::ColorType::Grayscale);
    enc.set_depth(png::BitDepth::One);
    enc.write_header()?.write_image_data(&pixels)?;
    Ok(())
}

pub(super) fn pack_binary(pixels: &mut Vec<u8>, w: usize, h: usize, threshold: u8) {
    let stride = w.div_ceil(8);
    for y in 0..h {
        for byte in 0..stride {
            let mut value = 0;
            for bit in 0..8 {
                let x = byte * 8 + bit;
                if x < w && pixels[y * w + x] >= threshold {
                    value |= 1 << (7 - bit);
                }
            }
            pixels[y * stride + byte] = value;
        }
    }
    pixels.truncate(stride * h);
}

pub fn run(path: &Path, index: usize, out: impl Write) -> Result<()> {
    let mut reader = open(path)?;
    // Retain only one bit per predecessor pixel before decoding the current layer.
    let previous = if index > 0 {
        let (w, h, pixels) = reader.grayscale(index - 1)?;
        Some((w, h, occupancy(&pixels)))
    } else {
        None
    };
    let (w, h, mut pixels) = reader.grayscale(index)?;
    if let Some((pw, ph, _)) = &previous {
        ensure!((*pw, *ph) == (w, h), "Размеры слоёв не совпадают");
    }
    classify(
        &mut pixels,
        previous.as_ref().map(|(_, _, bits)| bits.as_slice()),
    );
    write_png(out, w, h, &pixels)
}

pub(super) fn write_png(out: impl Write, w: u32, h: u32, pixels: &[u8]) -> Result<()> {
    let mut enc = png::Encoder::new(out, w, h);
    enc.set_color(png::ColorType::Indexed);
    enc.set_depth(png::BitDepth::Eight);
    enc.set_palette(PALETTE.as_slice());
    enc.write_header()?.write_image_data(pixels)?;
    Ok(())
}

pub(super) fn occupancy(pixels: &[u8]) -> Vec<u8> {
    let mut bits = vec![0; pixels.len().div_ceil(8)];
    for (i, &pixel) in pixels.iter().enumerate() {
        if pixel > 0 {
            bits[i / 8] |= 1 << (i % 8);
        }
    }
    bits
}

pub(super) fn classify(pixels: &mut [u8], previous: Option<&[u8]>) {
    for (i, pixel) in pixels.iter_mut().enumerate() {
        let before = previous.is_some_and(|bits| bits[i / 8] & (1 << (i % 8)) != 0);
        *pixel = u8::from(*pixel > 0) | (u8::from(before) << 1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn binary_threshold_edges_and_row_padding() {
        for (threshold, expected) in [
            (0, [0xf8, 0xf8]),
            (127, [0x78, 0x78]),
            (128, [0x38, 0x38]),
            (255, [0x08, 0x08]),
        ] {
            let mut pixels = vec![0, 127, 128, 254, 255, 0, 127, 128, 254, 255];
            pack_binary(&mut pixels, 5, 2, threshold);
            assert_eq!(pixels, expected);
        }
    }

    #[test]
    fn binary_full_resolution_stays_in_one_gray_allocation() {
        for (w, h) in [(8520, 4320), (15120, 6230)] {
            let mut pixels = vec![128; w * h];
            pixels[0] = 127;
            pixels[w * h - 1] = 0;
            let pointer = pixels.as_ptr();
            pack_binary(&mut pixels, w, h, 128);
            assert_eq!(pixels.as_ptr(), pointer);
            assert_eq!(pixels.len(), w.div_ceil(8) * h);
            assert_eq!(pixels[0], 0x7f);
            assert_eq!(*pixels.last().unwrap(), 0xfe);
        }
    }

    #[test]
    fn synthetic_motion_has_all_categories_and_preserves_order() {
        let previous = occupancy(&[0, 0, 1, 255, 0, 128, 0, 0, 1]);
        let mut current = [0, 1, 0, 128, 255, 0, 0, 0, 255];
        classify(&mut current, Some(&previous));
        assert_eq!(current, [0, 1, 2, 3, 1, 2, 0, 0, 3]);
    }
    #[test]
    fn indexed_png_round_trip_keeps_palette_dimensions_and_pixel_order() {
        let mut pixels = [0, 1, 0, 255, 1, 0];
        classify(&mut pixels, Some(&occupancy(&[0, 0, 255, 1, 0, 1])));
        let mut png = Vec::new();
        write_png(&mut png, 3, 2, &pixels).unwrap();
        let mut decoder = png::Decoder::new(std::io::Cursor::new(png))
            .read_info()
            .unwrap();
        assert_eq!((decoder.info().width, decoder.info().height), (3, 2));
        assert_eq!(decoder.info().color_type, png::ColorType::Indexed);
        assert_eq!(decoder.info().palette.as_deref().unwrap(), PALETTE);
        let mut result = vec![0; decoder.output_buffer_size()];
        decoder.next_frame(&mut result).unwrap();
        assert_eq!(result, [0, 1, 2, 3, 1, 2]);
    }
    #[test]
    fn first_layer_and_low_aa_are_new_exposure() {
        let mut pixels = [0, 1, 127, 255];
        classify(&mut pixels, None);
        assert_eq!(pixels, [0, 1, 1, 1]);
    }
}

/// One reader per operation; one source layer and one accumulator are resident.
pub fn stack(path: &Path, start: usize, end: usize, mode: &str, output: &Path) -> Result<()> {
    ensure!(
        path.canonicalize()?
            != output
                .canonicalize()
                .unwrap_or_else(|_| output.to_path_buf()),
        "Нельзя перезаписать исходную нарезку"
    );
    let parent = output
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let temporary = tempfile::NamedTempFile::new_in(parent)?;
    stack_staged(path, start, end, mode, temporary.path())?;
    temporary.persist(output)?;
    Ok(())
}

/// Internal desktop staging mode: Python publishes this unique temporary path.
pub fn stack_staged(
    path: &Path,
    start: usize,
    end: usize,
    mode: &str,
    output: &Path,
) -> Result<()> {
    ensure!(
        matches!(mode, "zip" | "maximum" | "heatmap"),
        "Неизвестная операция"
    );
    ensure!(
        path.canonicalize()?
            != output
                .canonicalize()
                .unwrap_or_else(|_| output.to_path_buf()),
        "Нельзя перезаписать исходную нарезку"
    );
    let mut reader = open(path)?;
    ensure!(
        start >= 1 && start <= end && end <= reader.len(),
        "Диапазон слоёв должен быть от 1 до {}",
        reader.len()
    );
    ensure!(end - start < u32::MAX as usize, "Слишком много слоёв");
    let file = std::fs::File::create(output)?;
    if mode == "zip" {
        let mut archive = zip::ZipWriter::new(file);
        for index in start - 1..end {
            let (w, h, pixels) = reader.grayscale(index)?;
            archive.start_file(
                format!("layer-{:05}.png", index + 1),
                zip::write::SimpleFileOptions::default()
                    .compression_method(zip::CompressionMethod::Stored),
            )?;
            gray_png(&mut archive, w, h, &pixels)?;
        }
        archive.finish()?.sync_all()?;
        return Ok(());
    }
    if mode == "heatmap" {
        if end - start < u16::MAX as usize {
            heatmap::<u16>(&mut reader, start, end, &file)?;
        } else {
            heatmap::<u32>(&mut reader, start, end, &file)?;
        }
    } else {
        let (w, h, mut pixels) = reader.grayscale(start - 1)?;
        for index in start..end {
            let (lw, lh, layer) = reader.grayscale(index)?;
            ensure!((w, h) == (lw, lh), "Размеры слоёв не совпадают");
            for (a, &b) in pixels.iter_mut().zip(&layer) {
                *a = (*a).max(b);
            }
        }
        gray_png(&file, w, h, &pixels)?;
    }
    file.sync_all()?;
    Ok(())
}
fn heatmap<T>(reader: &mut Reader, start: usize, end: usize, out: impl Write) -> Result<()>
where
    T: Copy + Default + From<u8> + std::ops::AddAssign + Into<u64>,
{
    let (w, h, first) = reader.grayscale(start - 1)?;
    let mut counts: Vec<T> = first.iter().map(|&p| T::from(u8::from(p > 0))).collect();
    drop(first);
    for index in start..end {
        let (lw, lh, layer) = reader.grayscale(index)?;
        ensure!((w, h) == (lw, lh), "Размеры слоёв не совпадают");
        for (a, &b) in counts.iter_mut().zip(&layer) {
            *a += T::from(u8::from(b > 0));
        }
    }
    let total = (end - start + 1) as u32;
    let pixels: Vec<u8> = counts
        .into_iter()
        .map(|count| heat_index(count.into() as u32, total))
        .collect();
    let palette: Vec<u8> = (0..=255u8).flat_map(|v| [v, v, 0]).collect();
    let mut enc = png::Encoder::new(out, w, h);
    enc.set_color(png::ColorType::Indexed);
    enc.set_depth(png::BitDepth::Eight);
    enc.set_palette(palette);
    enc.add_text_chunk("Description".into(), format!("Nonzero source pixels per XY; layers {start}..{end}; linear black=0, yellow={total}; 256 color bins"))?;
    enc.write_header()?.write_image_data(&pixels)?;
    Ok(())
}
fn heat_index(count: u32, total: u32) -> u8 {
    ((u64::from(count) * 255 + u64::from(total) / 2) / u64::from(total)) as u8
}
pub(super) fn gray_png(out: impl Write, w: u32, h: u32, pixels: &[u8]) -> Result<()> {
    let mut enc = png::Encoder::new(out, w, h);
    enc.set_color(png::ColorType::Grayscale);
    enc.set_depth(png::BitDepth::Eight);
    enc.write_header()?.write_image_data(pixels)?;
    Ok(())
}
