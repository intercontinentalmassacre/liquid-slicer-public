// SPDX-License-Identifier: AGPL-3.0-only
//! ELEGOO GOO V3.0. Write and index one layer at a time; all wire fields are big-endian.
use super::{LayerPlan, exposure, raster::Raster};
use crate::{Printer, Resin};
use ::goo::{
    HeaderInfo, LayerEncoder, PreviewImage,
    serde::{Deserializer, DynamicSerializer, SizedString},
};
use anyhow::{Context, Result, ensure};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
    path::Path,
};

const FOOTER: &[u8; 11] = b"\0\0\0\x07\0\0\0DLP\0";
const RECORD: usize = 70; // 64 bytes of parameters, CRLF, then the encoded image length.

fn thumbnail<const N: usize>(image: &mut PreviewImage<N, N>, a: u32, b: u32, [w, h]: [u32; 2]) {
    let dimension = w.max(h) as usize;
    let x_offset = (N - w as usize * N / dimension) / 2;
    let y_offset = (N - h as usize * N / dimension) / 2;
    let y = y_offset + (a / w) as usize * N / dimension;
    let start = x_offset + (a % w) as usize * N / dimension;
    let end = x_offset + ((b - 1) % w) as usize * N / dimension;
    for x in start..=end {
        image.set_pixel(x, y, (0.98, 0.98, 0.94));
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
    let cycles = crate::motion::cycles(r, printer)?;
    let [b, n] = cycles;
    let [bw, nw] = r.waits(printer);

    let bottom_layers = plan.count.min(r.bottom_layers.into());
    let profile = &r.material_name[..r.material_name.floor_char_boundary(32)];
    let date = chrono::Utc::now().format("%Y-%m-%d %H:%M:%S").to_string();
    let mut header = HeaderInfo {
        software_info: SizedString::new(b"Liquid Slicer"),
        software_version: SizedString::new(env!("CARGO_PKG_VERSION").as_bytes()),
        file_time: SizedString::new(date.as_bytes()),
        printer_name: SizedString::new(name.as_bytes()),
        printer_type: SizedString::new(b"DLP"),
        profile_name: SizedString::new(profile.as_bytes()),
        x_resolution: px.try_into()?,
        y_resolution: py.try_into()?,
        x_mirror: printer.0.mirror[0],
        y_mirror: printer.0.mirror[1],
        x_size: w as f32,
        y_size: h as f32,
        z_size: mz as f32,
        layer_count: plan.count,
        layer_thickness: r.layer as f32,
        exposure_time: r.normal as f32,
        bottom_exposure_time: r.bottom as f32,
        bottom_layers,
        transition_layers: u32::from(r.transition_layers).min(plan.count - bottom_layers) as u16,
        before_lift_time: n.after_cure as f32,
        bottom_before_lift_time: b.after_cure as f32,
        after_lift_time: n.after_lift as f32,
        bottom_after_lift_time: b.after_lift as f32,
        after_retract_time: nw as f32,
        bottom_after_retract_time: bw as f32,
        lift_distance: n.height as f32,
        bottom_lift_distance: b.height as f32,
        lift_speed: n.speed as f32,
        bottom_lift_speed: b.speed as f32,
        retract_distance: (n.total() - n.return2) as f32,
        bottom_retract_distance: (b.total() - b.return2) as f32,
        retract_speed: n.retract as f32,
        bottom_retract_speed: b.retract as f32,
        second_lift_distance: n.height2 as f32,
        bottom_second_lift_distance: b.height2 as f32,
        second_lift_speed: n.speed2 as f32,
        bottom_second_lift_speed: b.speed2 as f32,
        second_retract_distance: n.return2 as f32,
        bottom_second_retract_distance: b.return2 as f32,
        second_retract_speed: n.retract2 as f32,
        bottom_second_retract_speed: b.retract2 as f32,
        advance_mode: true,
        anti_aliasing_level: 8,
        price_unit: SizedString::new(b""),
        ..Default::default()
    };
    file.seek(SeekFrom::Start(HeaderInfo::SIZE as u64))?;
    let mut volume = 0.;
    let mut seconds = 0.;
    for i in 0..plan.count {
        let (z, thickness, sample) = plan.plane(i, floor, height);
        let bottom = i < bottom_layers;
        let wait = if bottom { bw } else { nw };
        let time = exposure(r, i);
        let mut encoder = LayerEncoder::new();
        let mut prev = 0;
        for (a, b, grey) in raster.spans(sample, i)? {
            if a > prev {
                encoder.add_run((a - prev).into(), 0);
            }
            encoder.add_run((b - a).into(), grey * 2 + 1);
            thumbnail(&mut header.small_preview, a, b, pixels);
            thumbnail(&mut header.big_preview, a, b, pixels);
            prev = b;
        }
        if prev < px * py {
            encoder.add_run((px * py - prev).into(), 0);
        }
        let (data, checksum) = encoder.finish();
        let m = crate::motion::layer_cycle(
            r,
            cycles[usize::from(!bottom)],
            bottom,
            raster.area_percent,
            z,
            mz,
        );
        let mut rec = [0u8; RECORD];
        for (offset, v) in [
            (2, mz),
            (6, z),
            (10, time),
            (18, m.after_cure),
            (22, m.after_lift),
            (26, wait),
            (30, m.height),
            (34, m.speed),
            (38, m.height2),
            (42, m.speed2),
            (46, m.total() - m.return2),
            (50, m.retract),
            (54, m.return2),
            (58, m.retract2),
        ] {
            rec[offset..offset + 4].copy_from_slice(&(v as f32).to_be_bytes());
        }
        rec[62..64].copy_from_slice(&255u16.to_be_bytes());
        rec[64..66].copy_from_slice(b"\r\n");
        rec[66..70].copy_from_slice(&u32::try_from(data.len() + 2)?.to_be_bytes());
        file.write_all(&rec)?;
        file.write_all(&[0x55])?;
        file.write_all(&data)?;
        file.write_all(&[checksum, 13, 10])?;
        volume += raster.layer_coverage as f64 / 127.
            * thickness
            * (w / f64::from(px))
            * (h / f64::from(py));
        seconds +=
            super::estimated_cycle(r, time + wait + m.after_cure + m.after_lift + m.travel());
        raster.record_totals(seconds, volume / 1000.);
    }
    file.write_all(FOOTER)?;
    header.printing_time = seconds.ceil() as u32;
    header.total_volume = volume as f32; // mm³
    header.total_weight = (volume / 1000. * r.material_density) as f32;
    header.total_price = (volume / 1000. * r.bottle_cost / r.bottle_volume) as f32;
    let mut bytes = DynamicSerializer::new();
    header.serialize(&mut bytes);
    file.rewind()?;
    file.write_all(&bytes.into_inner())?;
    Ok(plan.count)
}

pub struct Reader {
    file: File,
    header: HeaderInfo,
    pub layers: Vec<[f32; 2]>,
    images: Vec<(u64, u32)>,
}
impl Reader {
    pub fn open(path: &Path) -> Result<Self> {
        let mut file = File::open(path)?;
        let len = file.metadata()?.len();
        let mut bytes = vec![0; HeaderInfo::SIZE];
        file.read_exact(&mut bytes)?;
        ensure!(&bytes[..4] == b"V3.0", "Ожидался GOO V3.0");
        let header = HeaderInfo::deserialize(&mut Deserializer::new(&bytes))?;
        let pixels = u64::from(header.x_resolution) * u64::from(header.y_resolution);
        ensure!(
            (1..=128_000_000).contains(&pixels) && (1..=65536).contains(&header.layer_count),
            "Недопустимые размеры GOO"
        );
        let mut layers = Vec::with_capacity(header.layer_count as usize);
        let mut images = Vec::with_capacity(header.layer_count as usize);
        for _ in 0..header.layer_count {
            let mut rec = [0u8; RECORD];
            file.read_exact(&mut rec)?;
            let z = f32::from_be_bytes(rec[6..10].try_into()?);
            let exposure = f32::from_be_bytes(rec[10..14].try_into()?);
            let n = u32::from_be_bytes(rec[66..70].try_into()?);
            let offset = file.stream_position()?;
            ensure!(
                &rec[64..66] == b"\r\n"
                    && n >= 3
                    && u64::from(n) <= pixels * 3 + 2
                    && offset + u64::from(n) + 2 <= len,
                "Некорректная запись слоя GOO"
            );
            ensure!(
                z.is_finite() && z > 0. && exposure.is_finite() && exposure >= 0.,
                "Некорректные параметры слоя GOO"
            );
            file.seek(SeekFrom::Current(n.into()))?;
            let mut end = [0; 2];
            file.read_exact(&mut end)?;
            ensure!(&end == b"\r\n", "Повреждён конец слоя GOO");
            images.push((offset, n));
            layers.push([z, exposure]);
        }
        let mut footer = [0; 11];
        file.read_exact(&mut footer)?;
        ensure!(
            &footer == FOOTER && file.stream_position()? == len,
            "Повреждён конец файла GOO"
        );
        Ok(Self {
            file,
            header,
            layers,
            images,
        })
    }
    pub(super) fn geometry(&self) -> Result<super::layer_diff::LayerGeometry> {
        super::layer_diff::LayerGeometry::new(
            [
                self.header.x_resolution.into(),
                self.header.y_resolution.into(),
            ],
            [self.header.x_size, self.header.y_size],
        )
    }

    pub fn verify(&self, printer: Printer) -> Result<()> {
        let (name, bed, pixels) = printer.spec();
        let h = &self.header;
        ensure!(
            h.printer_name.to_string() == name
                && [u32::from(h.x_resolution), u32::from(h.y_resolution)] == pixels
                && [h.x_size, h.y_size, h.z_size]
                    .into_iter()
                    .zip(bed)
                    .all(|(a, b)| (f64::from(a) - b).abs() < 0.001)
                && f64::from(self.layers.last().unwrap()[0]) <= bed[2] + 0.001,
            "GOO не соответствует профилю принтера"
        );
        Ok(())
    }
    pub fn grayscale(&mut self, index: usize) -> Result<(u32, u32, Vec<u8>)> {
        let &(offset, len) = self.images.get(index).context("Слой вне диапазона GOO")?;
        self.file.seek(SeekFrom::Start(offset))?;
        let mut bytes = vec![0; len as usize];
        self.file.read_exact(&mut bytes)?;
        let payload = &bytes[1..bytes.len() - 1];
        ensure!(
            bytes[0] == 0x55
                && bytes[bytes.len() - 1] == !payload.iter().fold(0u8, |s, b| s.wrapping_add(*b)),
            "Неверная контрольная сумма слоя GOO"
        );
        let (w, h) = (
            u32::from(self.header.x_resolution),
            u32::from(self.header.y_resolution),
        );
        let image = decode(payload, (w * h) as usize)?;
        Ok((w, h, image))
    }
    pub(super) fn replace_image(
        &mut self,
        out: &mut File,
        index: usize,
        pixels: &[u8],
        delta: f64,
    ) -> Result<()> {
        let cursor = self.copy_edited_image(out, 0, index, pixels)?;
        self.finish_edited_copy(out, cursor, delta)
    }

    pub(super) fn copy_edited_image(
        &mut self,
        out: &mut File,
        cursor: u64,
        index: usize,
        pixels: &[u8],
    ) -> Result<u64> {
        let (offset, old_size) = self.images[index];
        self.file.seek(SeekFrom::Start(cursor))?;
        std::io::copy(&mut (&mut self.file).take(offset - 4 - cursor), out)?;
        let mut encoder = LayerEncoder::new();
        for (a, b, level) in super::mask_edit::runs(pixels) {
            encoder.add_run((b - a).into(), level);
        }
        let (data, check) = encoder.finish();
        out.write_all(&u32::try_from(data.len() + 2)?.to_be_bytes())?;
        out.write_all(&[0x55])?;
        out.write_all(&data)?;
        out.write_all(&[check])?;
        Ok(offset + u64::from(old_size))
    }

    pub(super) fn finish_edited_copy(
        &mut self,
        out: &mut File,
        cursor: u64,
        delta: f64,
    ) -> Result<()> {
        self.file.seek(SeekFrom::Start(cursor))?;
        std::io::copy(&mut self.file, out)?;
        let before = self.header.total_volume;
        if before > 0. {
            self.header.total_volume = (before + delta as f32 * 1000.).max(0.);
            let factor = self.header.total_volume / before;
            self.header.total_weight *= factor;
            self.header.total_price *= factor;
            let mut bytes = DynamicSerializer::new();
            self.header.serialize(&mut bytes);
            out.rewind()?;
            out.write_all(&bytes.into_inner())?;
        }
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

fn decode(input: &[u8], size: usize) -> Result<Vec<u8>> {
    let mut data = input.iter().copied();
    let mut image = Vec::with_capacity(size);
    let mut color = 0u8;
    while let Some(code) = data.next() {
        let tag = code >> 6;
        let nibble = code & 15;
        let len = if tag == 2 {
            color = if code & 32 == 0 {
                color.checked_add(nibble)
            } else {
                color.checked_sub(nibble)
            }
            .context("Уровень серого вне диапазона")?;
            if code & 16 == 0 {
                1
            } else {
                usize::from(data.next().context("Оборванная серия GOO")?)
            }
        } else {
            color = match tag {
                0 => 0,
                3 => 255,
                _ => data.next().context("Нет цвета GOO")?,
            };
            let mut high = 0usize;
            for _ in 0..(code >> 4 & 3) {
                high = (high << 8) | usize::from(data.next().context("Оборвана длина серии GOO")?);
            }
            (high << 4) | usize::from(nibble)
        };
        ensure!(
            len > 0 && len <= size - image.len(),
            "Некорректная длина серии GOO"
        );
        image.resize(image.len() + len, color);
    }
    ensure!(image.len() == size, "Неполная маска GOO");
    Ok(image)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn mask_run_lengths_and_grey_deltas_round_trip() {
        let mut encoder = LayerEncoder::new();
        let mut expected = Vec::new();
        for (length, grey) in [(48, 0), (12, 120), (5, 110), (1, 123), (4096, 255), (33, 0)] {
            encoder.add_run(length, grey);
            expected.resize(expected.len() + length as usize, grey);
        }
        let (data, _) = encoder.finish();
        assert_eq!(decode(&data, expected.len()).unwrap(), expected);
        assert!(decode(&data, expected.len() - 1).is_err());
        assert!(decode(&data[..data.len() - 1], expected.len()).is_err());
    }
}
