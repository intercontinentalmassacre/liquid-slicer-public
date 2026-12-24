// SPDX-License-Identifier: AGPL-3.0-only
//! Little-endian fields and RGB15 preview images shared by CTB and FDG.
use anyhow::{Context, Result};
use std::{
    fs::File,
    io::{Seek, SeekFrom, Write},
};

pub(super) fn put(b: &mut [u8], at: usize, value: u32) {
    b[at..at + 4].copy_from_slice(&value.to_le_bytes());
}
pub(super) fn get(b: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(b[at..at + 4].try_into().unwrap())
}
pub(super) fn float(b: &mut [u8], at: usize, value: f64) {
    put(b, at, (value as f32).to_bits());
}
pub(super) fn real(b: &[u8], at: usize) -> f32 {
    f32::from_bits(get(b, at))
}
pub(super) fn offset(f: &mut File) -> Result<u32> {
    f.stream_position()?
        .try_into()
        .context("Смещение метаданных превышает 4 ГиБ")
}

pub(super) struct Thumbnail {
    pub(super) header: u32,
    start: u32,
    source_width: u32,
    columns: Vec<u32>,
    rows: Vec<u32>,
    image: Vec<u8>,
}

impl Thumbnail {
    pub(super) fn reserve(
        file: &mut File,
        [w, h]: [u32; 2],
        header_size: usize,
        [px, py]: [u32; 2],
    ) -> Result<Self> {
        let header = offset(file)?;
        let mut record = vec![0; header_size];
        let start = header + header_size as u32;
        let image = vec![0; (w * h * 2) as usize];
        for (at, value) in [(0, w), (4, h), (8, start), (12, image.len() as u32)] {
            put(&mut record, at, value);
        }
        file.write_all(&record)?;
        file.write_all(&image)?;
        let (nw, nh) = if w * py <= h * px {
            (w, (py * w / px).max(1))
        } else {
            ((px * h / py).max(1), h)
        };
        // Every layer uses the same centered projection onto the preview.
        let columns = (0..px).map(|x| (w - nw) / 2 + x * nw / px).collect();
        let rows = (0..py).map(|y| ((h - nh) / 2 + y * nh / py) * w).collect();
        Ok(Self {
            header,
            start,
            source_width: px,
            columns,
            rows,
            image,
        })
    }

    pub(super) fn paint(&mut self, a: u32, b: u32) {
        let row = self.rows[(a / self.source_width) as usize];
        let start = row + self.columns[(a % self.source_width) as usize];
        let end = row + self.columns[((b - 1) % self.source_width) as usize];
        for pixel in self.image[(start * 2) as usize..((end + 1) * 2) as usize]
            .as_chunks_mut::<2>()
            .0
        {
            pixel.copy_from_slice(&0xffdfu16.to_le_bytes());
        }
    }

    pub(super) fn finish(self, file: &mut File) -> Result<()> {
        file.seek(SeekFrom::Start(self.start.into()))?;
        file.write_all(&self.image)?;
        Ok(())
    }
}
