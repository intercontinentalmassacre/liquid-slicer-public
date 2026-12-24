// SPDX-License-Identifier: AGPL-3.0-only
//! Voxelab FDG v2. Layout and half-row RLE adapted from UVtools 7.1.2 FDGFile.
use super::{
    LayerPlan,
    chitu::{Thumbnail, float, get, offset, put, real},
    exposure,
    raster::Raster,
};
use crate::{Printer, Resin};
use anyhow::{Context, Result, ensure};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
    path::Path,
};

const MAGIC: u32 = 0xbd3c7ac8;
const HEADER: usize = 216;
const ENTRY: usize = 36;

// Each half of a scanline starts with an explicit 7-bit colour. A repeat
// byte then emits at most 125 more pixels of that colour.
fn encode_span(out: &mut Vec<u8>, start: u32, end: u32, grey: u8, width: u32) {
    encode_level(out, start, end, grey.min(0x7c), width);
}

// Retain all seven-bit levels, including full white from an imported FDG.
fn encode_level(out: &mut Vec<u8>, mut start: u32, end: u32, grey: u8, width: u32) {
    while start < end {
        let x = start % width;
        let boundary = if x < width / 2 { width / 2 } else { width };
        let length = (end - start).min(boundary - x);
        out.push(0x80 | grey);
        let repeats = length - 1;
        out.extend(std::iter::repeat_n(125, (repeats / 125) as usize));
        if !repeats.is_multiple_of(125) {
            out.push((repeats % 125) as u8);
        }
        start += length;
    }
}

fn crypt(data: &mut [u8], index: usize, seed: u32) {
    if seed != 0 {
        let step = seed.wrapping_sub(0x1dcb76c3) ^ 0x257e2431;
        let mut key = step
            .wrapping_mul(0x82391efd)
            .wrapping_mul(index as u32 ^ 0x110bdacd);
        for chunk in data.chunks_mut(4) {
            for (b, k) in chunk.iter_mut().zip(key.to_le_bytes()) {
                *b ^= k;
            }
            key = key.wrapping_add(step);
        }
    }
}

pub fn write(
    file: &mut File,
    printer: Printer,
    r: &Resin,
    raster: &mut Raster,
    floor: f64,
    height: f64,
) -> Result<u32> {
    let (name, [w, h, mz], pixels @ [px, py]) = printer.spec();
    let plan = LayerPlan::new(r, floor, height, mz)?;
    let count = plan.count;
    let bottoms = count.min(u32::from(r.bottom_layers));
    let mut header = [0; HEADER];
    file.write_all(&header)?;
    let mut thumbnails = [
        Thumbnail::reserve(file, [200, 125], 32, pixels)?,
        Thumbnail::reserve(file, [400, 300], 32, pixels)?,
    ];
    let name_at = offset(file)?;
    file.write_all(name.as_bytes())?;
    let table = offset(file)?;
    let mut entries = vec![0; count as usize * ENTRY];
    file.write_all(&entries)?;
    let motions = crate::motion::cycles(r, printer)?;
    let waits = r.waits(printer);
    let travel = motions.map(|m| m.travel());
    let delays = [0, 1].map(|i| {
        if waits[i] > 0. {
            travel[i] + waits[i]
        } else {
            0.
        }
    });
    let mut volume = 0.;
    let mut seconds = 0.;
    let mut previous = Vec::new();
    let mut address = 0;
    let mut data = Vec::new();
    for (i, entry) in entries.as_chunks_mut::<ENTRY>().0.iter_mut().enumerate() {
        let i = i as u32;
        let (z, thickness, sample) = plan.plane(i, floor, height);
        let group = usize::from(i >= bottoms);
        let time = exposure(r, i);
        let mut prev = 0;
        data.clear();
        for (a, b, grey) in raster.spans(sample, i)? {
            encode_span(&mut data, prev, a, 0, px);
            encode_span(&mut data, a, b, grey, px);
            for thumb in &mut thumbnails {
                thumb.paint(a, b);
            }
            prev = b;
        }
        encode_span(&mut data, prev, px * py, 0, px);
        let size = u32::try_from(data.len())?;
        if data != previous {
            address = file.stream_position()?;
            file.write_all(&data)?;
            std::mem::swap(&mut data, &mut previous);
        }
        float(entry, 0, z);
        float(entry, 4, time);
        float(entry, 8, delays[group]);
        put(entry, 12, address as u32);
        put(entry, 16, size);
        put(entry, 20, (address >> 32) as u32);
        put(entry, 24, 84);
        volume += raster.layer_coverage as f64 / 127.
            * thickness
            * (w / f64::from(px))
            * (h / f64::from(py))
            / 1000.;
        seconds += super::estimated_cycle(r, time + travel[group] + waits[group]);
        raster.record_totals(seconds, volume);
    }
    let [b, n] = motions;
    for (at, val) in [
        (0, MAGIC),
        (4, 2),
        (8, count),
        (12, bottoms),
        (16, u32::from(printer.0.mirror[0])),
        (20, bottoms),
        (24, px),
        (28, py),
        (44, thumbnails[1].header),
        (48, thumbnails[0].header),
        (52, table),
        (56, seconds.ceil() as u32),
        (60, 1),
        (64, 0x00ff00ff),
        (96, 8),
        (100, 0x4c),
        (116, name_at),
        (120, name.len() as u32),
        (184, (chrono::Utc::now().timestamp() / 60) as u32),
        (188, 0x01060300),
    ] {
        put(&mut header, at, val);
    }
    for (at, val) in [
        (32, r.layer),
        (36, r.normal),
        (40, r.bottom),
        (76, plan.z(count - 1)),
        (80, w),
        (84, h),
        (88, mz),
        (104, volume),
        (108, volume * r.material_density),
        (112, volume * r.bottle_cost / r.bottle_volume),
        (124, delays[0]),
        (128, delays[1]),
        (136, b.height),
        (140, b.speed),
        (144, n.height),
        (148, n.speed),
        (152, n.retract),
    ] {
        float(&mut header, at, val);
    }
    file.rewind()?;
    file.write_all(&header)?;
    for thumb in thumbnails {
        thumb.finish(file)?;
    }
    file.seek(SeekFrom::Start(table.into()))?;
    file.write_all(&entries)?;
    Ok(count)
}

pub struct Reader {
    file: File,
    machine: String,
    pixels: [u32; 2],
    bed: [f32; 3],
    seed: u32,
    pub layers: Vec<[f32; 2]>,
    images: Vec<(u64, u32)>,
}
impl Reader {
    pub fn open(path: &Path) -> Result<Self> {
        let mut file = File::open(path)?;
        let len = file.metadata()?.len();
        let mut header = [0; HEADER];
        file.read_exact(&mut header)?;
        ensure!(
            get(&header, 0) == MAGIC && get(&header, 4) == 2,
            "Ожидался файл FDG v2"
        );
        let count = get(&header, 8) as usize;
        let pixels = [get(&header, 24), get(&header, 28)];
        let area = u64::from(pixels[0]) * u64::from(pixels[1]);
        ensure!(
            (1..=65536).contains(&count) && (1..=128_000_000).contains(&area),
            "Недопустимые размеры FDG"
        );
        let n = get(&header, 120) as usize;
        ensure!(n <= 1024, "Недопустимая длина имени принтера FDG");
        let mut name = vec![0; n];
        file.seek(SeekFrom::Start(get(&header, 116).into()))?;
        file.read_exact(&mut name)?;
        let machine = String::from_utf8(name)?.trim_end_matches('\0').to_owned();
        let table = u64::from(get(&header, 52));
        let mut entries = vec![0; count * ENTRY];
        file.seek(SeekFrom::Start(table))?;
        file.read_exact(&mut entries)?;
        let mut images = Vec::with_capacity(count);
        let mut layers = Vec::with_capacity(count);
        for entry in entries.as_chunks::<ENTRY>().0 {
            let start = u64::from(get(entry, 12)) | (u64::from(get(entry, 20)) << 32);
            let size = get(entry, 16);
            ensure!(
                size > 0
                    && u64::from(size) <= area * 2
                    && start >= table + entries.len() as u64
                    && start.checked_add(size.into()).is_some_and(|end| end <= len),
                "Повреждён адрес маски FDG"
            );
            let row = [real(entry, 0), real(entry, 4)];
            ensure!(
                row.iter().all(|x| x.is_finite() && *x > 0.),
                "Повреждена таблица слоёв FDG"
            );
            layers.push(row);
            images.push((start, size));
        }
        Ok(Self {
            file,
            machine,
            pixels,
            bed: [real(&header, 80), real(&header, 84), real(&header, 88)],
            seed: get(&header, 92),
            images,
            layers,
        })
    }
    pub(super) fn geometry(&self) -> Result<super::layer_diff::LayerGeometry> {
        super::layer_diff::LayerGeometry::new(self.pixels, [self.bed[0], self.bed[1]])
    }

    pub fn verify(&self, printer: Printer) -> Result<()> {
        let (name, bed, pixels) = printer.spec();
        ensure!(
            self.machine == name
                && self.pixels == pixels
                && self
                    .bed
                    .iter()
                    .zip(bed)
                    .all(|(a, b)| (f64::from(*a) - b).abs() < 0.001)
                && f64::from(self.layers.last().unwrap()[0]) <= bed[2] + 0.001,
            "FDG не соответствует профилю принтера"
        );
        Ok(())
    }
    pub fn grayscale(&mut self, index: usize) -> Result<(u32, u32, Vec<u8>)> {
        let &(at, size) = self.images.get(index).context("Слой вне диапазона FDG")?;
        let mut data = vec![0; size as usize];
        self.file.seek(SeekFrom::Start(at))?;
        self.file.read_exact(&mut data)?;
        crypt(&mut data, index, self.seed);
        let [w, h] = self.pixels;
        let pixels = decode(&data, (w * h) as usize)?;
        Ok((w, h, pixels))
    }
    pub(super) fn replace_image(
        &mut self,
        out: &mut File,
        index: usize,
        pixels: &[u8],
        delta: f64,
    ) -> Result<()> {
        self.copy_for_edit(out)?;
        self.append_image(out, index, pixels, delta)
    }

    pub(super) fn copy_for_edit(&mut self, out: &mut File) -> Result<()> {
        self.file.rewind()?;
        std::io::copy(&mut self.file, out)?;
        Ok(())
    }

    pub(super) fn append_image(
        &mut self,
        out: &mut File,
        index: usize,
        pixels: &[u8],
        delta: f64,
    ) -> Result<()> {
        use super::mask_edit::{adjust_volume, read_at, runs};
        let mut header = read_at::<HEADER>(out, 0)?;
        let at = u64::from(get(&header, 52)) + ENTRY as u64 * index as u64;
        let mut entry = read_at::<ENTRY>(out, at)?;
        let address = out.seek(SeekFrom::End(0))?;
        let mut data = Vec::new();
        for (start, end, level) in runs(pixels) {
            // Codes 126 and 127 both decode as white. Code 125 decodes as 251.
            let grey = if level >= 254 {
                126
            } else {
                (level >> 1).min(125)
            };
            encode_level(&mut data, start, end, grey, self.pixels[0]);
        }
        crypt(&mut data, index, self.seed);
        out.write_all(&data)?;
        put(&mut entry, 12, address as u32);
        put(&mut entry, 20, (address >> 32) as u32);
        put(&mut entry, 16, data.len() as u32);
        out.seek(SeekFrom::Start(at))?;
        out.write_all(&entry)?;
        adjust_volume(&mut header, 104, delta);
        out.rewind()?;
        out.write_all(&header)?;
        Ok(())
    }
    pub fn png(&mut self, index: usize, out: impl Write) -> Result<()> {
        let (w, h, pixels) = self.grayscale(index)?;
        let mut enc = png::Encoder::new(out, w, h);
        enc.set_color(png::ColorType::Grayscale);
        enc.set_depth(png::BitDepth::Eight);
        enc.write_header()?.write_image_data(&pixels)?;
        Ok(())
    }
}

fn decode(data: &[u8], size: usize) -> Result<Vec<u8>> {
    let mut image = Vec::with_capacity(size);
    let mut color = 0;
    for &code in data {
        let len = if code & 0x80 != 0 {
            let grey = code & 127;
            color = if grey >= 126 {
                255
            } else {
                (grey << 1) | (grey & 1)
            };
            1
        } else {
            usize::from(code)
        };
        ensure!(len <= size - image.len(), "Маска FDG больше экрана");
        image.resize(image.len() + len, color);
    }
    ensure!(image.len() == size, "Неполная маска FDG");
    Ok(image)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fdg_restarts_at_half_rows_and_splits_long_runs() {
        let mut bytes = Vec::new();
        // Two odd-width scanlines, 127 then 128 pixels per half.
        encode_span(&mut bytes, 0, 510, 127, 255);
        assert_eq!(bytes, [0xfc, 125, 1, 0xfc, 125, 2].repeat(2));
        assert_eq!(decode(&bytes, 510).unwrap(), vec![248; 510]);
        assert_eq!(decode(&[0x81, 2, 0xfe], 4).unwrap(), [3, 3, 3, 255]);
        assert!(decode(&bytes, 509).is_err());
        assert!(decode(&bytes, 511).is_err());
    }
}
