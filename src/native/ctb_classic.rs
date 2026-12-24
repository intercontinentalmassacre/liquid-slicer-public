// SPDX-License-Identifier: AGPL-3.0-only
//! Classic CTB versions 3 and 4, adapted from UVtools 7.1.2 ChituboxFile (see THIRD_PARTY.md).
use super::{ImageRecord, Reader, SEED, Thumbnail, encode_layer, float, get, offset, put, real};
use crate::{
    Printer, Resin,
    native::{LayerPlan, raster::Raster},
};
use anyhow::{Context, Result, ensure};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
};

pub(super) const V3_MAGIC: u32 = 0x12fd0086;
const V4_MAGIC: u32 = 0x12fd0106;
const GKTWO_MAGIC: u32 = 0xff220810;
const V4_PARAMETERS: usize = 464;
const GKTWO_NOTICE: &[u8] = include_bytes!("ctb-gktwo-notice.txt");

const HEADER: usize = 112;
const PRINT_PARAMETERS: usize = 60;
const SLICER_INFO: usize = 76;
const ENTRY: usize = 36;
const EXTENDED: usize = 84;

pub(super) fn is_classic(magic: u32) -> bool {
    matches!(magic, V3_MAGIC | V4_MAGIC | GKTWO_MAGIC)
}

pub(super) fn printer_magic(printer: Printer) -> u32 {
    match (printer.0.format, printer.0.ctb_version) {
        (crate::printers::Format::GkTwo, _) => GKTWO_MAGIC,
        (_, Some(3)) => V3_MAGIC,
        (_, Some(4)) => V4_MAGIC,
        _ => super::MAGIC,
    }
}
pub(super) fn write(
    file: &mut File,
    printer: Printer,
    r: &Resin,
    raster: &mut Raster,
    floor: f64,
    height: f64,
    version: u8,
) -> Result<u32> {
    ensure!(matches!(version, 3 | 4), "Неизвестная версия CTB");
    let magic = printer_magic(printer);
    let (machine, [w, h, mz], pixels @ [px, py]) = printer.spec();
    let plan = LayerPlan::new(r, floor, height, mz)?;
    let count = plan.count;
    let bottom_layers = count.min(u32::from(r.bottom_layers));
    let mut header = [0; HEADER];
    file.write_all(&header)?;
    let mut thumbnails = [
        Thumbnail::reserve(file, [400, 300], 32, pixels)?,
        Thumbnail::reserve(file, [200, 125], 32, pixels)?,
    ];
    let parameters_at = offset(file)?;
    let mut params = [0; PRINT_PARAMETERS];
    file.write_all(&params)?;
    let slicer_at = offset(file)?;
    let motions = crate::motion::cycles(r, printer)?;
    let [b, n] = motions;
    let waits = r.waits(printer);
    let travel = motions.map(|m| m.travel());
    // V3 uses total light-off time including motor travel. Zero selects firmware timing.
    let delays = [0, 1].map(|i| {
        if version == 4 || waits[i] == 0. {
            0.
        } else {
            travel[i] + waits[i]
        }
    });
    let mut slicer = [0; SLICER_INFO];
    for (at, value) in [
        (28, slicer_at + SLICER_INFO as u32),
        (32, machine.len() as u32),
        (36, (u32::from(version) << 28) | 0x0f), // Per-layer settings and AA
        (40, (chrono::Utc::now().timestamp() / 60) as u32),
        (44, 8),
        (48, if version == 4 { 0x01090000 } else { 0x01060300 }),
        (
            60,
            u32::from(r.transition_layers).min(count - bottom_layers),
        ),
    ] {
        put(&mut slicer, at, value);
    }
    let notice = if magic == GKTWO_MAGIC {
        GKTWO_NOTICE
    } else {
        super::FORMAT_NOTICE
    };
    let notice_at = slicer_at + SLICER_INFO as u32 + machine.len() as u32;
    if version == 4 {
        for (at, v) in [
            (0, b.height2),
            (4, b.speed2),
            (8, n.height2),
            (12, n.speed2),
            (16, n.return2),
            (20, n.retract2),
            (24, n.after_lift),
            (52, waits[1]),
            (56, n.after_lift),
        ] {
            float(&mut slicer, at, v);
        }
        put(&mut slicer, 64, notice_at + notice.len() as u32);
    }
    file.write_all(&slicer)?;
    file.write_all(machine.as_bytes())?;
    if version == 4 {
        file.write_all(notice)?;
        let mut extra = [0; V4_PARAMETERS];
        for (at, value) in [
            (0, b.retract),
            (4, b.retract2),
            (36, b.return2),
            (28, n.after_lift),
            (12, 4.),
            (20, 4.),
            (24, waits[1]),
            (32, n.after_cure),
        ] {
            float(&mut extra, at, value);
        }
        for (at, value) in [
            (48, 5),
            (52, count - 1),
            (72, notice_at),
            (76, notice.len() as u32),
        ] {
            put(&mut extra, at, value);
        }
        file.write_all(&extra)?;
    }
    let directory = offset(file)?;
    let mut entries = vec![0; count as usize * ENTRY];
    file.write_all(&entries)?;
    let mut seconds = 0.;
    let mut volume = 0.;
    for (i, entry) in entries.as_chunks_mut::<ENTRY>().0.iter_mut().enumerate() {
        let i = i as u32;
        let group = usize::from(i >= bottom_layers);
        let (z, thickness, sample) = plan.plane(i, floor, height);
        let (data, intensity, time, wait) =
            encode_layer(raster, sample, pixels, i, &mut thumbnails, r, |area| {
                crate::native::layer_rules::parameters(r, i, z, area, waits[group])
            })?;
        let address = file
            .stream_position()?
            .checked_add(EXTENDED as u64)
            .context("Длина CTB")?;
        let size = u32::try_from(data.len())?;
        let delay = if version == 3 && wait > 0. {
            travel[group] + wait
        } else {
            0.
        };
        float(entry, 0, z);
        float(entry, 4, time);
        float(entry, 8, delay);
        put(entry, 12, address as u32);
        put(entry, 16, size);
        put(entry, 20, (address >> 32) as u32);
        put(entry, 24, EXTENDED as u32);
        let mut extended = [0; EXTENDED];
        extended[..ENTRY].copy_from_slice(entry);
        put(&mut extended, 36, size + EXTENDED as u32);
        let m =
            crate::motion::layer_cycle(r, motions[group], group == 0, raster.area_percent, z, mz);
        for (at, value) in [(40, m.total()), (44, m.speed), (56, m.retract), (80, 255.)] {
            float(&mut extended, at, value);
        }
        if version == 4 {
            for (at, v) in [
                (48, m.height2),
                (52, m.speed2),
                (60, m.return2),
                (64, m.retract2),
                (68, m.after_cure),
                (72, m.after_lift),
            ] {
                float(&mut extended, at, v);
            }
            float(&mut extended, 76, wait);
        }
        file.write_all(&extended)?;
        file.write_all(&data)?;
        seconds += crate::native::estimated_cycle(
            r,
            time + m.travel() + wait + m.after_cure + m.after_lift,
        );
        volume +=
            intensity as f64 / 127. * thickness * w / f64::from(px) * h / f64::from(py) / 1000.;
        raster.record_totals(seconds, volume);
    }
    for (at, value) in [
        (0, magic),
        (4, u32::from(version)),
        (48, bottom_layers),
        (52, px),
        (56, py),
        (60, thumbnails[0].header),
        (64, directory),
        (68, count),
        (72, thumbnails[1].header),
        (76, seconds.ceil() as u32),
        (80, u32::from(printer.0.mirror[0])),
        (84, parameters_at),
        (88, PRINT_PARAMETERS as u32),
        (92, 1),
        (96, 0x00ff00ff),
        (100, SEED),
        (104, slicer_at),
        (108, SLICER_INFO as u32),
    ] {
        put(&mut header, at, value);
    }
    for (at, value) in [
        (8, w),
        (12, h),
        (16, mz),
        (28, plan.z(count - 1)),
        (32, r.layer),
        (36, r.normal),
        (40, r.bottom),
        (44, delays[1]),
    ] {
        float(&mut header, at, value);
    }

    for (at, value) in [
        (0, b.total()),
        (4, b.speed),
        (8, n.total()),
        (12, n.speed),
        (16, n.retract),
        (20, volume),
        (24, volume * r.material_density),
        (28, volume * r.bottle_cost / r.bottle_volume),
        (32, delays[0]),
        (36, delays[1]),
    ] {
        float(&mut params, at, value);
    }
    put(&mut params, 40, bottom_layers);
    file.rewind()?;
    file.write_all(&header)?;
    for thumb in thumbnails {
        thumb.finish(file)?;
    }
    file.seek(SeekFrom::Start(parameters_at.into()))?;
    file.write_all(&params)?;
    file.seek(SeekFrom::Start(directory.into()))?;
    file.write_all(&entries)?;
    Ok(count)
}

pub(super) fn open(mut file: File) -> Result<Reader> {
    file.rewind()?;
    let mut header = [0; HEADER];
    file.read_exact(&mut header)?;
    let magic = get(&header, 0);
    let version = get(&header, 4);
    ensure!(
        matches!(
            (magic, version),
            (V3_MAGIC, 3) | (V4_MAGIC | GKTWO_MAGIC, 4)
        ) && get(&header, 92) == 1,
        "Неподдерживаемая версия классического CTB"
    );
    let pixels = [get(&header, 52), get(&header, 56)];
    let area = u64::from(pixels[0]) * u64::from(pixels[1]);
    let count = get(&header, 68) as usize;
    ensure!(
        (1..=65536).contains(&count) && (1..=128_000_000).contains(&area),
        "Недопустимые размеры CTB"
    );
    let len = file.metadata()?.len();
    let mut slicer = [0; 68]; // through the pointer to the version 4 print parameters
    let required = if version == 4 { 68 } else { 36 };
    ensure!(
        get(&header, 108) >= required as u32,
        "Неполная запись слайсера CTB"
    );
    file.seek(SeekFrom::Start(get(&header, 104).into()))?;
    file.read_exact(&mut slicer[..required])?;
    if version == 4 {
        let extra_at = u64::from(get(&slicer, 64));
        ensure!(
            extra_at > 0 && extra_at + V4_PARAMETERS as u64 <= len,
            "Неполный блок параметров CTB v4"
        );
    }
    let name_len = get(&slicer, 32) as usize;
    ensure!(name_len <= 1024, "Недопустимое имя принтера");
    let mut name = vec![0; name_len];
    file.seek(SeekFrom::Start(get(&slicer, 28).into()))?;
    file.read_exact(&mut name)?;
    let machine = String::from_utf8(name)?.trim_end_matches('\0').to_owned();
    let mut images = Vec::with_capacity(count);
    let mut layers = Vec::with_capacity(count);
    let mut entries = vec![0; count * ENTRY];
    file.seek(SeekFrom::Start(get(&header, 64).into()))?;
    file.read_exact(&mut entries)?;
    for entry in entries.as_chunks::<ENTRY>().0 {
        let start = u64::from(get(entry, 12)) | (u64::from(get(entry, 20)) << 32);
        let size = get(entry, 16);
        ensure!(
            start >= EXTENDED as u64
                && size > 0
                && u64::from(size) <= area * 2 + 512
                && start.checked_add(size.into()).is_some_and(|end| end <= len),
            "Повреждённая запись слоя CTB"
        );
        let row = [real(entry, 0), real(entry, 4)];
        ensure!(
            row.iter().all(|v| v.is_finite() && *v > 0.),
            "Параметры слоя CTB"
        );
        layers.push(row);
        images.push(ImageRecord {
            start,
            size,
            encrypted_start: 0,
            encrypted_len: 0,
        });
    }
    Ok(Reader {
        file,
        key: None,
        bed: [real(&header, 8), real(&header, 12), real(&header, 16)],
        pixels,
        magic,
        seed: get(&header, 100),
        machine,
        images,
        layers,
    })
}
