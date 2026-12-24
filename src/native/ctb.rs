// SPDX-License-Identifier: AGPL-3.0-only
// Encrypted CTB v4 interoperability. Record layouts and cipher conventions are
// based on UVtools 7.1.2 (see THIRD_PARTY.md). Offsets below are byte offsets.
use super::{
    chitu::{Thumbnail, float, get, offset, put, real},
    raster::Raster,
};
use crate::{Printer, Resin};
use aes::{
    Aes256,
    cipher::{BlockDecryptMut, BlockEncryptMut, KeyIvInit, block_padding::NoPadding},
};
use anyhow::{Context, Result, ensure};
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
    path::Path,
};

#[path = "ctb_classic.rs"]
mod classic;
#[path = "ctb_parameters.rs"]
pub mod parameters;

const MAGIC: u32 = 0x12fd0107;
const SETTINGS: usize = 288;
const TABLE: usize = 88;
const SEED: u32 = 0xefbeadde;
const IV: [u8; 16] = [15, 1, 10, 5, 5, 11, 6, 7, 8, 6, 10, 12, 12, 13, 9, 15];
const FORMAT_NOTICE: &[u8] = include_bytes!("ctb-notice.txt");

fn load_key() -> Result<[u8; 32]> {
    let path = std::env::var_os("LIQUID_SLICER_CTB_KEY_FILE")
        .context("Для Encrypted CTB v4 задайте LIQUID_SLICER_CTB_KEY_FILE")?;
    let mut file = File::open(path).context("Не удалось открыть файл ключа CTB")?;
    let mut key = [0; 32];
    let size_error = "Файл ключа CTB должен содержать ровно 32 байта";
    file.read_exact(&mut key).context(size_error)?;
    ensure!(file.read(&mut [0])? == 0, "{size_error}");
    Ok(key)
}

fn encrypt(key: &[u8; 32], b: &mut [u8]) {
    let len = b.len();
    cbc::Encryptor::<Aes256>::new(key.into(), (&IV).into())
        .encrypt_padded_mut::<NoPadding>(b, len)
        .expect("aligned CTB block");
}
fn decrypt(key: &[u8; 32], b: &mut [u8]) -> Result<()> {
    cbc::Decryptor::<Aes256>::new(key.into(), (&IV).into())
        .decrypt_padded_mut::<NoPadding>(b)
        .map_err(|_| anyhow::anyhow!("Размер блока CTB"))?;
    Ok(())
}
fn xor(b: &mut [u8], index: u32, seed: u32) {
    if seed == 0 {
        return;
    }
    let step = seed.wrapping_mul(0x2d83cdac).wrapping_add(0xd8a83423);
    let mut key = index
        .wrapping_mul(0x1e1530cd)
        .wrapping_add(0xec3d47cd)
        .wrapping_mul(step);
    for chunk in b.chunks_mut(4) {
        for (v, k) in chunk.iter_mut().zip(key.to_le_bytes()) {
            *v ^= k;
        }
        key = key.wrapping_add(step);
    }
}
fn run(out: &mut Vec<u8>, color: u8, n: u32) {
    if n == 0 {
        return;
    }
    if n == 1 {
        out.push(color);
        return;
    }
    out.push(color | 128);
    let (bytes, prefix) = if n < 0x80 {
        (1, 0)
    } else if n < 0x4000 {
        (2, 0x80)
    } else if n < 0x200000 {
        (3, 0xc0)
    } else {
        (4, 0xe0)
    };
    let mut buf = n.to_be_bytes();
    buf[4 - bytes] |= prefix;
    out.extend_from_slice(&buf[4 - bytes..]);
}
fn unpack(data: &[u8], size: usize) -> Result<Vec<u8>> {
    let mut pix = vec![0; size];
    let mut pos = 0usize;
    let mut iter = data.iter().copied();
    while let Some(c) = iter.next() {
        let mut n = 1usize;
        if c & 128 != 0 {
            let head = iter.next().context("Оборванная серия CTB")?;
            let extra = head.leading_ones() as usize;
            ensure!(extra <= 3, "Некорректная серия CTB");
            n = (head & (0x7f >> extra)) as usize;
            for _ in 0..extra {
                n = (n << 8) | iter.next().context("Оборванная длина CTB")? as usize;
            }
            ensure!(n > 0, "Пустая серия CTB");
        }
        let val = c & 127;
        let end = pos.checked_add(n).context("Длина слоя CTB")?;
        if val != 0 {
            ensure!(end <= size, "Маска CTB больше экрана");
            pix[pos..end].fill(val * 2 + 1);
        }
        pos = end;
    }
    ensure!(pos >= size, "Неполная маска CTB");
    Ok(pix)
}
fn encode_layer(
    raster: &mut Raster,
    sample: f64,
    pixels: [u32; 2],
    index: u32,
    thumbnails: &mut [Thumbnail],
    resin: &Resin,
    parameters: impl FnOnce(f64) -> (f64, f64),
) -> Result<(Vec<u8>, u64, f64, f64)> {
    let (spans, exposure, wait) = raster.ctb_spans(sample, index, resin, parameters)?;
    let mut data = Vec::with_capacity(spans.len() * 5 + 8);
    let mut prev = 0;
    for (a, b, grey) in spans {
        run(&mut data, 0, a - prev);
        run(&mut data, grey, b - a);
        prev = b;
        for thumbnail in &mut *thumbnails {
            thumbnail.paint(a, b);
        }
    }
    run(&mut data, 0, pixels[0] * pixels[1] - prev);
    xor(&mut data, index, SEED);
    Ok((data, raster.layer_coverage, exposure, wait))
}

pub fn write(
    file: &mut File,
    printer: Printer,
    r: &Resin,
    raster: &mut Raster,
    floor: f64,
    height: f64,
) -> Result<u32> {
    if let Some(version) = printer.0.ctb_version {
        return classic::write(file, printer, r, raster, floor, height, version);
    }
    let key = load_key()?;
    let (machine, [w, h, mz], [px, py]) = printer.spec();
    let plan = super::LayerPlan::new(r, floor, height, mz)?;
    let count = plan.count;
    let print_height = plan.z(count - 1);
    let mut s = [0u8; SETTINGS];
    let mut header = [0u8; 48];
    let checksum = 0xcafebabeu64.to_le_bytes();
    s[..8].copy_from_slice(&checksum);
    for (at, v) in [
        (0, MAGIC),
        (4, SETTINGS as u32),
        (8, 48),
        (16, 4),
        (20, 32),
        (32, 0x10001),
        (40, 42),
    ] {
        put(&mut header, at, v);
    }
    file.write_all(&header)?;
    file.write_all(&s)?;
    let mut thumbnails = [
        Thumbnail::reserve(file, [290, 290], 16, [px, py])?,
        Thumbnail::reserve(file, [116, 116], 16, [px, py])?,
    ];
    put(&mut s, 68, thumbnails[0].header);
    put(&mut s, 72, thumbnails[1].header);
    put(&mut s, 160, offset(file)?);
    put(&mut s, 164, machine.len() as u32);
    file.write_all(machine.as_bytes())?;
    put(&mut s, 264, offset(file)?);
    put(&mut s, 268, FORMAT_NOTICE.len() as u32);
    file.write_all(FORMAT_NOTICE)?;
    let directory = offset(file)?;
    put(&mut s, 8, directory);
    let mut pointers = vec![0u8; count as usize * 16];
    file.write_all(&pointers)?;
    let ml_per_intensity_mm = (w / f64::from(px)) * (h / f64::from(py)) / 127_000.;
    let mut weighted_intensity = 0.;
    let mut seconds = 0.;
    let cycles = crate::motion::cycles(r, printer)?;
    let [bottom_wait, normal_wait] = r.waits(printer);
    for i in 0..count {
        let (layer_z, thickness, sample) = plan.plane(i, floor, height);
        let rest = if i < u32::from(r.bottom_layers) {
            bottom_wait
        } else {
            normal_wait
        };
        let (data, intensity, exposure, rest) =
            encode_layer(raster, sample, [px, py], i, &mut thumbnails, r, |area| {
                super::layer_rules::parameters(r, i, layer_z, area, rest)
            })?;
        weighted_intensity += intensity as f64 * thickness;
        let here = offset(file)?;
        let ptr = i as usize * 16;
        put(&mut pointers, ptr, here);
        put(&mut pointers, ptr + 8, TABLE as u32);
        let mut rec = [0; TABLE];
        put(&mut rec, 0, TABLE as u32);
        put(
            &mut rec,
            16,
            here.checked_add(TABLE as u32).context("CTB больше 4 ГиБ")?,
        );
        put(&mut rec, 24, data.len() as u32);
        let bottom = i < u32::from(r.bottom_layers);
        let m = crate::motion::layer_cycle(
            r,
            cycles[usize::from(!bottom)],
            bottom,
            raster.area_percent,
            layer_z,
            mz,
        );
        for (at, v) in [
            (4, layer_z),
            (8, exposure),
            (40, m.total()),
            (44, m.speed),
            (48, m.height2),
            (52, m.speed2),
            (56, m.retract),
            (60, m.return2),
            (64, m.retract2),
            (68, m.after_cure),
            (72, m.after_lift),
            (76, rest),
            (80, 255.),
        ] {
            float(&mut rec, at, v);
        }
        file.write_all(&rec)?;
        file.write_all(&data)?;
        let travel = if printer.0.lift.is_some() {
            m.travel()
        } else {
            0.
        };
        seconds +=
            super::estimated_cycle(r, exposure + rest + m.after_cure + m.after_lift + travel);
        raster.record_totals(seconds, weighted_intensity * ml_per_intensity_mm);
    }
    put(&mut header, 24, offset(file)?);
    let mut signature = Sha256::digest(checksum);
    encrypt(&key, &mut signature);
    file.write_all(&signature)?;
    file.write_all(&1833054899u32.to_le_bytes())?;
    let ml = weighted_intensity * ml_per_intensity_mm;
    let [b, n] = cycles;
    for (at, v) in [
        (12, w),
        (16, h),
        (20, mz),
        (32, print_height),
        (36, r.layer),
        (40, r.normal),
        (44, r.bottom),
        (84, b.total()),
        (88, b.speed),
        (92, n.total()),
        (96, n.speed),
        (100, n.retract),
        (132, b.height2),
        (136, b.speed2),
        (140, n.height2),
        (144, n.speed2),
        (148, n.return2),
        (152, n.retract2),
        (156, n.after_lift),
        (184, n.after_lift),
        (220, n.after_lift),
        (228, b.return2),
        (104, ml),
        (108, ml * r.material_density),
        (112, ml * r.bottle_cost / r.bottle_volume),
        (180, normal_wait),
        (192, b.retract),
        (196, b.retract2),
        (224, n.after_cure),
        (204, 4.),
        (212, 4.),
        (216, normal_wait),
    ] {
        float(&mut s, at, v);
    }
    for (at, v) in [
        (52, u32::from(r.bottom_layers).min(count)),
        (56, px),
        (60, py),
        (64, count),
        (76, seconds.ceil() as u32),
        (80, 1),
        (120, 1),
        (124, 0xff00ff),
        (128, SEED),
        (168, 0x4000000f),
        (176, 8),
        (
            188,
            u32::from(r.transition_layers).min(count.saturating_sub(u32::from(r.bottom_layers))),
        ),
        (240, 4),
        (244, count - 1),
    ] {
        put(&mut s, at, v);
    }
    encrypt(&key, &mut s);
    file.rewind()?;
    file.write_all(&header)?;
    file.write_all(&s)?;
    file.seek(SeekFrom::Start(directory.into()))?;
    file.write_all(&pointers)?;
    for thumbnail in thumbnails {
        thumbnail.finish(file)?;
    }
    file.flush()?;
    Ok(count)
}

struct ImageRecord {
    start: u64,
    size: u32,
    encrypted_start: u32,
    encrypted_len: u32,
}

pub struct Reader {
    file: File,
    key: Option<[u8; 32]>,
    bed: [f32; 3],
    pixels: [u32; 2],
    magic: u32,
    seed: u32,
    pub machine: String,
    pub layers: Vec<[f32; 2]>,
    images: Vec<ImageRecord>,
}
impl Reader {
    pub fn open(path: &Path) -> Result<Self> {
        let mut file = File::open(path)?;
        let len = file.metadata()?.len();
        let mut head = [0; 48];
        file.read_exact(&mut head)?;
        if classic::is_classic(get(&head, 0)) {
            return classic::open(file);
        }
        ensure!(
            get(&head, 0) == MAGIC && get(&head, 16) == 4 && get(&head, 4) == SETTINGS as u32,
            "Неизвестный заголовок CTB"
        );
        let key = load_key()?;
        let mut s = [0; SETTINGS];
        file.seek(SeekFrom::Start(get(&head, 8).into()))?;
        file.read_exact(&mut s)?;
        decrypt(&key, &mut s)?;
        ensure!(get(&head, 20) == 32, "Некорректная контрольная сумма CTB");
        let mut sig = [0; 32];
        file.seek(SeekFrom::Start(get(&head, 24).into()))?;
        file.read_exact(&mut sig)?;
        decrypt(&key, &mut sig)?;
        ensure!(
            sig[..] == Sha256::digest(&s[..8])[..],
            "Контрольная сумма CTB не совпала"
        );
        let count = get(&s, 64) as usize;
        let px = get(&s, 56);
        let py = get(&s, 60);
        ensure!(
            count > 0
                && count <= 65536
                && px > 0
                && py > 0
                && u64::from(px) * u64::from(py) <= 128_000_000,
            "Некорректный размер CTB"
        );
        ensure!(get(&s, 164) <= 1024, "Недопустимое имя принтера");
        let mut name = vec![0; get(&s, 164) as usize];
        file.seek(SeekFrom::Start(get(&s, 160).into()))?;
        file.read_exact(&mut name)?;
        let machine = String::from_utf8(name)?.trim_end_matches('\0').to_owned();
        file.seek(SeekFrom::Start(get(&s, 8).into()))?;
        let mut buf = vec![0; count * 16];
        file.read_exact(&mut buf)?;
        let mut images = Vec::with_capacity(count);
        let mut layers = Vec::with_capacity(count);
        for ptr in buf.as_chunks::<16>().0 {
            let pos = u64::from(get(ptr, 0)) + (u64::from(get(ptr, 4)) << 32);
            file.seek(SeekFrom::Start(pos))?;
            let mut rec = [0; TABLE];
            file.read_exact(&mut rec)?;
            ensure!(
                get(&rec, 0) == TABLE as u32
                    && len - pos >= TABLE as u64 + u64::from(get(&rec, 24)),
                "Повреждённая таблица слоёв CTB"
            );
            let row = [real(&rec, 4), real(&rec, 8)];
            ensure!(
                row.iter().all(|x| x.is_finite() && *x > 0.),
                "Параметры слоя CTB"
            );
            images.push(ImageRecord {
                start: pos + TABLE as u64,
                size: get(&rec, 24),
                encrypted_start: get(&rec, 32),
                encrypted_len: get(&rec, 36),
            });
            layers.push(row);
        }
        Ok(Self {
            file,
            key: Some(key),
            bed: [real(&s, 12), real(&s, 16), real(&s, 20)],
            pixels: [px, py],
            seed: get(&s, 128),
            magic: MAGIC,
            machine,
            layers,
            images,
        })
    }
    pub(super) fn geometry(&self) -> Result<super::layer_diff::LayerGeometry> {
        super::layer_diff::LayerGeometry::new(self.pixels, [self.bed[0], self.bed[1]])
    }

    pub fn verify(&self, printer: Printer) -> Result<()> {
        let (name, bed, pixels) = printer.spec();
        ensure!(
            self.machine.eq_ignore_ascii_case(name)
                && self.magic == classic::printer_magic(printer)
                && self.pixels == pixels
                && self
                    .bed
                    .iter()
                    .zip(bed)
                    .all(|(a, b)| (f64::from(*a) - b).abs() < 0.001)
                && f64::from(self.layers.last().unwrap()[0]) <= bed[2] + 0.001,
            "Профиль CTB не совпадает с принтером"
        );
        Ok(())
    }
    pub fn grayscale(&mut self, index: usize) -> Result<(u32, u32, Vec<u8>)> {
        let image = self.images.get(index).context("Слой вне диапазона")?;
        self.file.seek(SeekFrom::Start(image.start))?;
        let count = image.size as usize;
        let [w, h] = self.pixels;
        ensure!(
            count <= 2 * (w * h) as usize + 512,
            "Размер растровых данных CTB"
        );
        let mut data = vec![0; count];
        self.file.read_exact(&mut data)?;
        let start = image.encrypted_start as usize;
        let n = image.encrypted_len as usize;
        if n > 0 {
            let slice = data
                .get_mut(start..start + n)
                .context("Блок вне слоя CTB")?;
            let key = self.key.as_ref().context("Отсутствует ключ CTB")?;
            decrypt(key, slice)?;
        }
        xor(&mut data, index as u32, self.seed);
        let pixels = unpack(&data, (w * h) as usize)?;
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
        let mut data = Vec::new();
        for (start, end, level) in runs(pixels) {
            run(&mut data, level >> 1, end - start);
        }
        xor(&mut data, index as u32, self.seed);
        let image = &self.images[index];
        if self.magic == MAGIC {
            let key = self.key.as_ref().context("Отсутствует ключ CTB")?;
            let mut head = read_at::<48>(out, 0)?;
            let settings_at = u64::from(get(&head, 8));
            let mut settings = read_at::<SETTINGS>(out, settings_at)?;
            decrypt(key, &mut settings)?;
            let directory = u64::from(get(&settings, 8));
            let mut record = read_at::<TABLE>(out, image.start - TABLE as u64)?;
            let tail = u64::from(get(&head, 24));
            let file_len = out.metadata()?.len();
            ensure!(tail + 36 == file_len, "Неизвестное окончание CTB");
            let signature = read_at::<36>(out, tail)?;
            out.seek(SeekFrom::Start(tail))?;
            put(&mut record, 16, u32::try_from(tail + TABLE as u64)?);
            put(&mut record, 24, data.len() as u32);
            let start = image.encrypted_start as usize;
            let size =
                (image.encrypted_len as usize).min(data.len().saturating_sub(start)) / 16 * 16;
            put(&mut record, 32, if size > 0 { start as u32 } else { 0 });
            put(&mut record, 36, size as u32);
            if size > 0 {
                encrypt(key, &mut data[start..start + size]);
            }
            out.write_all(&record)?;
            out.write_all(&data)?;
            put(&mut head, 24, offset(out)?);
            out.write_all(&signature)?;
            out.seek(SeekFrom::Start(directory + 16 * index as u64))?;
            out.write_all(&tail.to_le_bytes())?;
            adjust_volume(&mut settings, 104, delta);
            encrypt(key, &mut settings);
            out.seek(SeekFrom::Start(settings_at))?;
            out.write_all(&settings)?;
            out.rewind()?;
            out.write_all(&head)?;
        } else {
            let header = read_at::<112>(out, 0)?;
            let entry_at = u64::from(get(&header, 64)) + 36 * index as u64;
            let mut entry = read_at::<36>(out, entry_at)?;
            ensure!(get(&entry, 24) == 84, "Неизвестная расширенная запись CTB");
            let mut rec = read_at::<84>(out, image.start - 84)?;
            let address = out.seek(SeekFrom::End(0))? + 84;
            put(&mut entry, 12, address as u32);
            put(&mut entry, 20, (address >> 32) as u32);
            put(&mut entry, 16, data.len() as u32);
            rec[..36].copy_from_slice(&entry);
            put(&mut rec, 36, data.len() as u32 + 84);
            out.write_all(&rec)?;
            out.write_all(&data)?;
            out.seek(SeekFrom::Start(entry_at))?;
            out.write_all(&entry)?;
            let at = u64::from(get(&header, 84));
            if at > 0 && get(&header, 88) >= 32 {
                let mut values = read_at::<12>(out, at + 20)?;
                adjust_volume(&mut values, 0, delta);
                out.seek(SeekFrom::Start(at + 20))?;
                out.write_all(&values)?;
            }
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Action, Cli};
    use clap::Parser;

    #[test]
    fn mars3_uses_z_lift_and_its_own_layer_delays() {
        let cli = Cli::parse_from([
            "liquid-slicer-engine",
            "slice",
            "--printer",
            "elegoo-mars-3",
            "--bottom-layers",
            "1",
            "input.stl",
            "output.ctb",
        ]);
        let Action::Slice { printer, resin, .. } = cli.action else {
            unreachable!()
        };
        let tmp = tempfile::NamedTempFile::new().unwrap();
        let mut file = tmp.reopen().unwrap();
        let (a, b, c, tip) = (
            [20., 20., 0.],
            [30., 20., 0.],
            [20., 30., 0.],
            [20., 20., 1.],
        );
        let mut raster = Raster::new(
            vec![[a, c, b], [a, b, tip], [b, c, tip], [c, a, tip]],
            4,
            printer.0.pixels,
        );
        write(&mut file, printer, &resin, &mut raster, 0., 0.1).unwrap();
        let reader = Reader::open(tmp.path()).unwrap();
        for (i, expected) in [[7., 80., 150., 3., 3.], [5., 100., 150., 1., 2.5]]
            .iter()
            .enumerate()
        {
            file.seek(SeekFrom::Start(reader.images[i].start - TABLE as u64))
                .unwrap();
            let mut record = [0u8; TABLE];
            file.read_exact(&mut record).unwrap();
            assert_eq!(
                [40, 44, 56, 68, 76].map(|offset| real(&record, offset)),
                *expected
            );
        }
    }
}
