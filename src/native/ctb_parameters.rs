// SPDX-License-Identifier: AGPL-3.0-only
//! Change per-layer fields in a separate CTB while preserving compressed rasters.
use super::*;
use crate::native::mask_edit::{check_destination, read_at};
use serde::{Deserialize, Serialize};

#[derive(Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Parameters {
    exposure: Option<f64>,
    rest: Option<f64>,
    lift_speed: Option<f64>,
    retract_speed: Option<f64>,
}

impl Reader {
    fn mechanical(&self) -> bool {
        crate::printers::machine_has_lift(&self.machine).unwrap_or(false)
    }
    fn read_parameters(&mut self, i: usize) -> Result<([u8; 84], u64)> {
        let image = self.images.get(i).context("Слой вне диапазона")?;
        let record_at = if self.magic == MAGIC {
            image.start - TABLE as u64
        } else {
            image.start - 84
        };
        let rec = read_at::<84>(&mut self.file, record_at)?;
        if self.magic != MAGIC {
            ensure!(
                get(&rec, 24) == 84
                    && u64::from(get(&rec, 12)) + (u64::from(get(&rec, 20)) << 32) == image.start
                    && get(&rec, 16) == image.size,
                "У CTB нет поддерживаемой расширенной записи слоя"
            );
        }
        Ok((rec, record_at))
    }
}

fn travel(rec: &[u8], v4: bool) -> f64 {
    let val = |at| f64::from(real(rec, at)).max(0.);
    let time = |distance, speed| {
        if speed > 0. && distance > 0. {
            60. * distance / speed
        } else {
            0.
        }
    };
    let total = val(40);
    let up2 = if v4 { val(48).min(total) } else { 0. };
    let down2 = if v4 { val(60).min(total) } else { 0. };
    time(total - up2, val(44))
        + time(up2, val(52))
        + time(total - down2, val(56))
        + time(down2, val(64))
}
pub fn inspect(path: &Path, index: usize) -> Result<Parameters> {
    let mut r = Reader::open(path)?;
    let (rec, _) = r.read_parameters(index)?;
    let v4 = r.magic != classic::V3_MAGIC;
    let read = |at| f64::from(real(&rec, at));
    let rest = if v4 {
        read(76)
    } else {
        (read(8) - travel(&rec, false)).max(0.)
    };
    Ok(Parameters {
        exposure: Some(read(if r.magic == MAGIC { 8 } else { 4 })),
        rest: Some(rest),
        lift_speed: r.mechanical().then(|| read(44)),
        retract_speed: r.mechanical().then(|| read(56)),
    })
}

fn patch_float(f: &mut File, at: u64, value: Option<f64>) -> Result<()> {
    if let Some(v) = value {
        f.seek(SeekFrom::Start(at))?;
        f.write_all(&(v as f32).to_le_bytes())?;
    }
    Ok(())
}

pub fn save(path: &Path, first: usize, last: usize, changes: &str, out: &Path) -> Result<()> {
    check_destination(path, out)?;
    let p: Parameters = serde_json::from_str(changes)?;
    ensure!(
        [p.exposure, p.rest, p.lift_speed, p.retract_speed]
            .iter()
            .any(Option::is_some),
        "Укажите хотя бы один параметр"
    );
    for (value, min, max) in [
        (p.exposure, 0.01, 300.),
        (p.rest, 0., 120.),
        (p.lift_speed, 0.01, 2000.),
        (p.retract_speed, 0.01, 2000.),
    ] {
        ensure!(
            value.is_none_or(|n| (min..=max).contains(&n)),
            "Значение параметра вне диапазона"
        );
    }
    let mut r = Reader::open(path)?;
    ensure!(
        first <= last && last < r.layers.len(),
        "Недопустимый диапазон слоёв"
    );
    let mechanical = r.mechanical();
    ensure!(
        mechanical || p.lift_speed.is_none() && p.retract_speed.is_none(),
        "Нет ручного управления платформой для этого принтера"
    );
    let encrypted = r.magic == MAGIC;
    let v4 = r.magic != classic::V3_MAGIC;
    // Some third-party writers deduplicate layers. An in-place edit of shared
    // parameter records would unexpectedly modify a layer outside the range.
    let mut addresses = std::collections::HashSet::new();
    ensure!(
        r.images.iter().all(|image| addresses.insert(image.start)),
        "В CTB имеются общие записи слоёв, которые нельзя править по отдельности"
    );
    let mut tmp = tempfile::Builder::new().suffix(".ctb").tempfile_in(
        out.parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new(".")),
    )?;
    let f = tmp.as_file_mut();
    r.file.rewind()?;
    std::io::copy(&mut r.file, f)?;
    let header = read_at::<112>(f, 0)?;
    let exposure_at = if encrypted { 8 } else { 4 };
    let mut delta = 0.;
    for i in first..=last {
        let (mut rec, at) = r.read_parameters(i)?;
        let before_travel = if mechanical { travel(&rec, v4) } else { 0. };
        let before_exp = f64::from(real(&rec, exposure_at));
        let old_delay = f64::from(real(&rec, if encrypted { 12 } else { 8 }));
        let before_rest = if v4 {
            f64::from(real(&rec, 76))
        } else {
            (old_delay - before_travel).max(0.)
        };
        for (value, field) in [
            (p.exposure, exposure_at),
            (p.lift_speed, 44),
            (p.retract_speed, 56),
        ] {
            if let Some(value) = value {
                float(&mut rec, field, value);
            }
        }
        let after_travel = if mechanical { travel(&rec, v4) } else { 0. };
        let rest = p.rest.unwrap_or(before_rest);
        if v4 {
            if p.rest.is_some() {
                // A legacy Light-Off Delay and separate rest timers are mutually exclusive.
                float(&mut rec, if encrypted { 12 } else { 8 }, 0.);
                float(&mut rec, 76, rest);
            }
        } else if p.rest.is_some()
            || old_delay > 0. && (p.lift_speed.is_some() || p.retract_speed.is_some())
        {
            float(
                &mut rec,
                8,
                if rest == 0. { 0. } else { after_travel + rest },
            );
        }
        f.seek(SeekFrom::Start(at))?;
        f.write_all(&rec)?;
        if !encrypted {
            f.seek(SeekFrom::Start(u64::from(get(&header, 64)) + 36 * i as u64))?;
            f.write_all(&rec[..36])?;
        }
        delta += p.exposure.unwrap_or(before_exp) - before_exp + rest - before_rest + after_travel
            - before_travel;
    }
    // Header presets describe a whole layer group. Update them only when all
    // layers in that group have received the same override.
    let adjust =
        |buf: &mut [u8], eta: usize, bottoms: usize, normal_at: usize, bottom_at: usize| {
            let count = get(buf, bottoms) as usize;
            put(
                buf,
                eta,
                (f64::from(get(buf, eta)) + delta).max(0.).round() as u32,
            );
            if let Some(exp) = p.exposure {
                if count > 0 && first == 0 && last >= count - 1 {
                    float(buf, bottom_at, exp);
                }
                if count < r.layers.len() && first <= count && last + 1 == r.layers.len() {
                    float(buf, normal_at, exp);
                }
            }
        };
    if encrypted {
        let key = r.key.as_ref().context("Отсутствует ключ CTB")?;
        let at = u64::from(get(&header, 8));
        let mut s = read_at::<SETTINGS>(f, at)?;
        decrypt(key, &mut s)?;
        adjust(&mut s, 76, 52, 40, 44);
        s[171] = 0x40;
        let bottoms = get(&s, 52) as usize;
        if bottoms > 0 && first == 0 && last + 1 >= bottoms {
            if let Some(v) = p.lift_speed {
                float(&mut s, 88, v);
            }
            if let Some(v) = p.retract_speed {
                float(&mut s, 192, v);
            }
        }
        if bottoms < r.layers.len() && first <= bottoms && last + 1 == r.layers.len() {
            if let Some(v) = p.lift_speed {
                float(&mut s, 96, v);
            }
            if let Some(v) = p.retract_speed {
                float(&mut s, 100, v);
            }
            if let Some(v) = p.rest {
                float(&mut s, 180, v);
                float(&mut s, 216, v);
            }
        }
        encrypt(key, &mut s);
        f.seek(SeekFrom::Start(at))?;
        f.write_all(&s)?;
    } else {
        let mut h = header;
        adjust(&mut h, 76, 48, 36, 40);
        f.rewind()?;
        f.write_all(&h)?;
        let flag_at = u64::from(get(&h, 104)) + 39;
        ensure!(
            get(&h, 108) >= 40,
            "В CTB отсутствует флаг послойных параметров"
        );
        f.seek(SeekFrom::Start(flag_at))?;
        f.write_all(&[if v4 { 0x40 } else { 0x30 }])?;
        let bottoms = get(&h, 48) as usize;
        let bottom_group = bottoms > 0 && first == 0 && last + 1 >= bottoms;
        let normal_group =
            bottoms < r.layers.len() && first <= bottoms && last + 1 == r.layers.len();
        let params = u64::from(get(&h, 84));
        if params > 0 && get(&h, 88) >= 20 {
            if bottom_group {
                patch_float(f, params + 4, p.lift_speed)?;
            }
            if normal_group {
                patch_float(f, params + 12, p.lift_speed)?;
                patch_float(f, params + 16, p.retract_speed)?;
            }
        }
        if v4 {
            let slicer_at = u64::from(get(&h, 104));
            let extra_at = u64::from(u32::from_le_bytes(read_at::<4>(f, slicer_at + 64)?));
            if bottom_group {
                patch_float(f, extra_at, p.retract_speed)?;
            }
            if normal_group {
                patch_float(f, slicer_at + 52, p.rest)?;
                patch_float(f, extra_at + 24, p.rest)?;
            }
        }
    }
    f.sync_all()?;
    let verified = Reader::open(tmp.path())?;
    ensure!(
        verified.layers.len() == r.layers.len(),
        "Ошибка проверки копии CTB"
    );
    tmp.persist_noclobber(out)?;
    Ok(())
}
