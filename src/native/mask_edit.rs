// SPDX-License-Identifier: AGPL-3.0-only
use super::{
    chitu::{float, real},
    layer_diff,
};
use anyhow::{Context, Result, ensure};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom},
    path::Path,
};
use tempfile::Builder;

pub(super) fn runs(pixels: &[u8]) -> impl Iterator<Item = (u32, u32, u8)> + '_ {
    let mut start = 0;
    pixels.chunk_by(|a, b| a == b).map(move |span| {
        let end = start + span.len() as u32;
        let run = (start, end, span[0]);
        start = end;
        run
    })
}
pub(super) fn read_at<const N: usize>(file: &mut File, at: u64) -> Result<[u8; N]> {
    let mut bytes = [0; N];
    file.seek(SeekFrom::Start(at))?;
    file.read_exact(&mut bytes)?;
    Ok(bytes)
}
pub(super) fn adjust_volume(fields: &mut [u8], at: usize, delta_ml: f64) {
    let before = f64::from(real(fields, at));
    if before > 0. {
        let after = (before + delta_ml).max(0.);
        for offset in [at + 4, at + 8] {
            float(
                fields,
                offset,
                f64::from(real(fields, offset)) * after / before,
            );
        }
        float(fields, at, after);
    }
}
pub(super) fn check_destination(input: &Path, output: &Path) -> Result<()> {
    ensure!(!output.exists(), "Выберите новое имя для копии нарезки");
    let ext = input
        .extension()
        .and_then(|x| x.to_str())
        .context("У файла нет расширения")?;
    ensure!(
        output
            .extension()
            .and_then(|x| x.to_str())
            .is_some_and(|x| x.eq_ignore_ascii_case(ext)),
        "Расширение копии должно совпадать с исходным файлом"
    );
    let gktwo_suffix = |p: &Path| {
        p.file_name()
            .and_then(|v| v.to_str())
            .is_some_and(|v| v.to_ascii_lowercase().ends_with(".gktwo.ctb"))
    };
    ensure!(
        gktwo_suffix(input) == gktwo_suffix(output),
        "Сохраните исходное расширение файла принтера (.ctb или .gktwo.ctb)"
    );
    Ok(())
}

pub fn save(input: &Path, index: usize, raw: &Path, output: &Path) -> Result<()> {
    check_destination(input, output)?;
    let mut reader = layer_diff::open(input)?;
    let (w, h, old) = reader.grayscale(index)?;
    ensure!(
        raw.metadata()?.len() == u64::from(w) * u64::from(h),
        "Размер новой маски отличается от экрана"
    );
    let pixels = std::fs::read(raw)?;
    ensure!(
        pixels.len() == old.len(),
        "Размер маски изменился во время чтения"
    );
    write_mask(reader, input, output, index, &old, &pixels, 2)
}

pub fn remove_selected_island(
    input: &Path,
    index: usize,
    signature: &str,
    output: &Path,
) -> Result<IslandRemoval> {
    check_destination(input, output)?;
    ensure!(index > 0, "Первый слой не проверяется на острова");
    let mut reader = layer_diff::open(input)?;
    let (w, h, old) = reader.grayscale(index)?;
    let (below_w, below_h, below) = reader.grayscale(index - 1)?;
    ensure!(
        (w, h) == (below_w, below_h),
        "Размеры масок соседних слоёв различаются"
    );
    let mut pixels = old.clone();
    let removed_pixels =
        super::islands::erase_selected(&mut pixels, &below, w as usize, signature)?;
    write_mask(reader, input, output, index, &old, &pixels, 0)?;
    Ok(IslandRemoval {
        changed_layers: 1,
        removed_pixels,
    })
}

fn write_mask(
    reader: layer_diff::Reader,
    input: &Path,
    output: &Path,
    index: usize,
    old: &[u8],
    pixels: &[u8],
    tolerance: u8,
) -> Result<()> {
    let ext = input.extension().unwrap().to_str().unwrap();
    let g = reader.geometry()?;
    let layers = reader.layers();
    let thickness = layers[index][0] - if index > 0 { layers[index - 1][0] } else { 0. };
    let sum = |v: &[u8]| v.iter().map(|&n| i64::from(n)).sum::<i64>();
    let delta =
        (sum(pixels) - sum(old)) as f64 / 255. * g.pixel_x_mm * g.pixel_y_mm * f64::from(thickness)
            / 1000.;
    let mut tmp = Builder::new().suffix(&format!(".{ext}")).tempfile_in(
        output
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new(".")),
    )?;
    match reader {
        layer_diff::Reader::Ctb(mut r) => {
            r.replace_image(tmp.as_file_mut(), index, pixels, delta)?
        }
        layer_diff::Reader::Fdg(mut r) => {
            r.replace_image(tmp.as_file_mut(), index, pixels, delta)?
        }
        layer_diff::Reader::Goo(mut r) => {
            r.replace_image(tmp.as_file_mut(), index, pixels, delta)?
        }
    }
    tmp.as_file().sync_all()?;
    let (_, _, decoded) = layer_diff::open(tmp.path())?.grayscale(index)?;
    ensure!(
        pixels.len() == decoded.len()
            && pixels
                .iter()
                .zip(decoded)
                .all(|(a, b)| a.abs_diff(b) <= tolerance),
        "Проверка записанной маски не прошла"
    );
    tmp.persist_noclobber(output)?;
    Ok(())
}

#[derive(Default, serde::Serialize)]
pub struct IslandRemoval {
    pub changed_layers: usize,
    pub removed_pixels: u64,
}

pub fn remove_islands(input: &Path, output: &Path) -> Result<IslandRemoval> {
    check_destination(input, output)?;
    let ext = input.extension().unwrap().to_str().unwrap();
    let mut reader = layer_diff::open(input)?;
    let g = reader.geometry()?;
    let layers = reader.layers().to_vec();
    let (_, _, mut previous) = reader.grayscale(0)?;
    let mut tmp = Builder::new().suffix(&format!(".{ext}")).tempfile_in(
        output
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new(".")),
    )?;
    let file = tmp.as_file_mut();
    match &mut reader {
        layer_diff::Reader::Ctb(r) => r.copy_for_edit(file)?,
        layer_diff::Reader::Fdg(r) => r.copy_for_edit(file)?,
        layer_diff::Reader::Goo(_) => {}
    }
    let mut report = IslandRemoval::default();
    let mut goo_cursor = 0;
    let mut total_delta = 0.;
    let mut verification = Vec::new();
    for index in 1..layers.len() {
        let (width, _, mut current) = reader.grayscale(index)?;
        let (count, exposure) = super::islands::erase(&mut current, &previous, width as usize)?;
        if count > 0 {
            let thickness = f64::from(layers[index][0] - layers[index - 1][0]);
            let delta = -(exposure as f64) / 255. * thickness * g.pixel_x_mm * g.pixel_y_mm / 1000.;
            match &mut reader {
                layer_diff::Reader::Ctb(r) => r.append_image(file, index, &current, delta)?,
                layer_diff::Reader::Fdg(r) => r.append_image(file, index, &current, delta)?,
                layer_diff::Reader::Goo(r) => {
                    goo_cursor = r.copy_edited_image(file, goo_cursor, index, &current)?;
                    total_delta += delta;
                }
            }
            verification.push((index, mask_digest(&current)));
            report.changed_layers += 1;
            report.removed_pixels += count;
        }
        previous = current;
    }
    if let layer_diff::Reader::Goo(r) = &mut reader {
        r.finish_edited_copy(file, goo_cursor, total_delta)?;
    }
    file.sync_all()?;
    let mut copy = layer_diff::open(tmp.path())?;
    ensure!(
        layers == copy.layers(),
        "Проверка записанных слоёв не прошла"
    );
    for (index, digest) in verification {
        ensure!(
            mask_digest(&copy.grayscale(index)?.2) == digest,
            "Проверка записанной маски слоя {} не прошла",
            index + 1
        );
    }
    tmp.persist_noclobber(output)?;
    Ok(report)
}

fn mask_digest(pixels: &[u8]) -> u64 {
    use std::hash::{DefaultHasher, Hash, Hasher};
    let mut digest = DefaultHasher::new();
    pixels.hash(&mut digest);
    digest.finish()
}
