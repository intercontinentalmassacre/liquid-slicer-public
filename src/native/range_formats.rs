// SPDX-License-Identifier: AGPL-3.0-only
//! Streaming range formats. Raster orientation is preserved; STL uses mm and Y up.
use super::layer_diff::{Reader, open};
use anyhow::{Result, ensure};
use std::{
    borrow::Cow,
    fs::File,
    io::{BufWriter, Seek, SeekFrom, Write},
    path::Path,
};

#[derive(Clone, Copy)]
pub struct Options {
    pub max_size: u32,
    pub delay_ms: u16,
    pub threshold: u8,
    pub xy_step: u32,
}
impl Default for Options {
    fn default() -> Self {
        Self {
            max_size: 1024,
            delay_ms: 100,
            threshold: 128,
            xy_step: 1,
        }
    }
}
const MAX_SAMPLES: u64 = 250_000_000;
const MAX_TRIANGLES: u32 = 10_000_000;

pub fn export(
    path: &Path,
    start: usize,
    end: usize,
    mode: &str,
    output: &Path,
    staging: bool,
    opt: Options,
) -> Result<()> {
    ensure!(
        path.canonicalize()?
            != output
                .canonicalize()
                .unwrap_or_else(|_| output.to_path_buf()),
        "Нельзя перезаписать исходную нарезку"
    );
    ensure!(
        (16..=4096).contains(&opt.max_size)
            && (10..=10000).contains(&opt.delay_ms)
            && (1..=64).contains(&opt.xy_step),
        "Размер 16…4096, интервал 10…10000 мс, шаг XY 1…64"
    );
    let mut reader = open(path)?;
    ensure!(
        start >= 1 && start <= end && end <= reader.len(),
        "Некорректный диапазон слоёв"
    );
    let parent = output
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let temp = if staging {
        None
    } else {
        Some(tempfile::NamedTempFile::new_in(parent)?)
    };
    let mut file = File::create(temp.as_ref().map_or(output, |t| t.path()))?;
    if mode == "stl" {
        mesh(&mut reader, start, end, &mut file, opt)?;
    } else {
        raster(&mut reader, start, end, mode, &mut file, opt)?;
    }
    file.sync_all()?;
    if let Some(temp) = temp {
        temp.persist(output)?;
    }
    Ok(())
}
fn resized(w: u32, h: u32, src: &[u8], limit: u32) -> (u32, u32, Vec<u8>) {
    let scale = (limit as f64 / w.max(h) as f64).min(1.);
    let (nw, nh) = (
        ((w as f64 * scale).round() as u32).max(1),
        ((h as f64 * scale).round() as u32).max(1),
    );
    let mut pixels = vec![0; (nw * nh) as usize];
    // Max coverage pooling: a thin exposure survives even when below output resolution.
    for y in 0..h {
        for x in 0..w {
            let ox = (x as u64 * nw as u64 / w as u64) as usize;
            let oy = (y as u64 * nh as u64 / h as u64) as usize;
            let p = &mut pixels[oy * nw as usize + ox];
            *p = (*p).max(src[(y * w + x) as usize]);
        }
    }
    (nw, nh, pixels)
}
fn raster(
    reader: &mut Reader,
    start: usize,
    end: usize,
    mode: &str,
    file: &mut File,
    opt: Options,
) -> Result<()> {
    ensure!(
        matches!(mode, "gif" | "html"),
        "Неизвестный формат диапазона"
    );
    let (w, h, first) = reader.grayscale(start - 1)?;
    let (nw, nh, first) = resized(w, h, &first, opt.max_size);
    ensure!(
        u64::from(nw) * u64::from(nh) * (end - start + 1) as u64 <= MAX_SAMPLES,
        "Слишком большой диапазон: уменьшите размер или число слоёв (лимит 250 млн пикселей)"
    );
    let palette: Vec<u8> = (0..=255).flat_map(|v| [v, v, v]).collect();
    let mut out = BufWriter::new(file);
    if mode == "gif" {
        let mut encoder = gif::Encoder::new(&mut out, nw as u16, nh as u16, &palette)?;
        encoder.set_repeat(gif::Repeat::Infinite)?;
        let mut pixels = first;
        for index in start - 1..end {
            if index != start - 1 {
                let (lw, lh, p) = reader.grayscale(index)?;
                ensure!((w, h) == (lw, lh), "Размеры слоёв не совпадают");
                pixels = resized(w, h, &p, opt.max_size).2;
            }
            let frame = gif::Frame {
                width: nw as u16,
                height: nh as u16,
                delay: opt.delay_ms.div_ceil(10),
                buffer: Cow::Borrowed(&pixels),
                ..Default::default()
            };
            encoder.write_frame(&frame)?;
        }
    } else {
        write!(
            out,
            "<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content='width=device-width'><meta http-equiv=Content-Security-Policy content=\"default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'\"><title>Диапазон слоёв</title><style>body{{background:#161a22;color:#eee;font:16px system-ui;text-align:center}}img{{max-width:95vw;max-height:80vh;image-rendering:pixelated}}input{{width:70vw}}</style><h1>Слои {start}–{end}</h1><p>Исходные полутона; размер {nw} × {nh}; без изменения файла задания.</p><input id=s type=range min=0 max={} value=0 aria-label='Слой'><output id=n></output><p><img id=p alt='Маска слоя'></p><script>const first={start},frames=[",
            end - start
        )?;
        let mut pixels = first;
        let mut bytes = 0usize;
        for index in start - 1..end {
            if index != start - 1 {
                let (lw, lh, p) = reader.grayscale(index)?;
                ensure!((w, h) == (lw, lh), "Размеры слоёв не совпадают");
                pixels = resized(w, h, &p, opt.max_size).2;
                write!(out, ",")?;
            }
            let mut png = Vec::new();
            let mut enc = png::Encoder::new(&mut png, nw, nh);
            enc.set_color(png::ColorType::Grayscale);
            enc.set_depth(png::BitDepth::Eight);
            enc.write_header()?.write_image_data(&pixels)?;
            bytes += png.len().div_ceil(3) * 4;
            ensure!(
                bytes <= 256 * 1024 * 1024,
                "HTML превышает лимит 256 МиБ; уменьшите диапазон или размер"
            );
            out.write_all(b"'data:image/png;base64,")?;
            base64(&mut out, &png)?;
            out.write_all(b"'")?;
        }
        out.write_all(b"];const s=document.getElementById('s'),p=document.getElementById('p'),n=document.getElementById('n');function show(){p.src=frames[+s.value];n.textContent=' '+(first+(+s.value));}s.oninput=show;show();</script></html>")?;
    }
    out.flush()?;
    Ok(())
}
fn base64(out: &mut impl Write, data: &[u8]) -> Result<()> {
    const TABLE: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    for c in data.chunks(3) {
        let a = c[0] as usize;
        let b = *c.get(1).unwrap_or(&0) as usize;
        let d = *c.get(2).unwrap_or(&0) as usize;
        out.write_all(&[
            TABLE[a >> 2],
            TABLE[(a & 3) * 16 + (b >> 4)],
            if c.len() > 1 {
                TABLE[(b & 15) * 4 + (d >> 6)]
            } else {
                b'='
            },
            if c.len() > 2 { TABLE[d & 63] } else { b'=' },
        ])?;
    }
    Ok(())
}
fn pooled(reader: &mut Reader, index: usize, w: u32, h: u32, opt: Options) -> Result<Vec<u8>> {
    let (lw, lh, pixels) = reader.grayscale(index)?;
    ensure!((w, h) == (lw, lh), "Размеры слоёв не совпадают");
    let (nw, nh) = (w.div_ceil(opt.xy_step), h.div_ceil(opt.xy_step));
    let mut result = vec![0; (nw * nh) as usize];
    for y in 0..h {
        for x in 0..w {
            if pixels[(y * w + x) as usize] >= opt.threshold {
                result[((y / opt.xy_step) * nw + x / opt.xy_step) as usize] = 1;
            }
        }
    }
    Ok(result)
}
fn mesh(
    reader: &mut Reader,
    start: usize,
    end: usize,
    file: &mut File,
    opt: Options,
) -> Result<()> {
    let geo = reader.geometry()?;
    let (w, h) = (geo.width, geo.height);
    let step = opt.xy_step;
    let (nw, nh) = (w.div_ceil(step), h.div_ceil(step));
    let zs: Vec<f64> = reader.layers().iter().map(|v| f64::from(v[0])).collect();
    ensure!(
        zs.iter()
            .enumerate()
            .all(|(i, z)| z.is_finite() && *z > if i == 0 { 0. } else { zs[i - 1] }),
        "STL требует строго возрастающие Z слоёв; повторяющиеся Z не поддерживаются"
    );
    let mut out = BufWriter::new(file);
    let mut header = [0u8; 80];
    let label = format!(
        "Liquid Slicer voxel union; mm; threshold={}; XY step={step}",
        opt.threshold
    );
    header[..label.len()].copy_from_slice(label.as_bytes());
    out.write_all(&header)?;
    out.write_all(&0u32.to_le_bytes())?;
    ensure!(
        u64::from(w) * u64::from(h) + 4 * u64::from(nw) * u64::from(nh) <= 512 * 1024 * 1024,
        "STL: рабочие буферы превышают 512 МиБ; увеличьте шаг XY"
    );
    let mut previous = vec![0; (nw * nh) as usize];
    let mut current = pooled(reader, start - 1, w, h, opt)?;
    let mut count = 0u32;
    for index in start - 1..end {
        let next = if index + 1 < end {
            pooled(reader, index + 1, w, h, opt)?
        } else {
            vec![0; (nw * nh) as usize]
        };
        let z0 = if index == 0 { 0. } else { zs[index - 1] } as f32;
        let z1 = zs[index] as f32;
        let mut bounds = (nw, nh, 0, 0);
        for (i, &v) in current.iter().enumerate() {
            if v != 0 {
                let x = i as u32 % nw;
                let y = i as u32 / nw;
                bounds.0 = bounds.0.min(x);
                bounds.1 = bounds.1.min(y);
                bounds.2 = bounds.2.max(x + 1);
                bounds.3 = bounds.3.max(y + 1);
            }
        }
        for y in bounds.1..bounds.3 {
            for x in bounds.0..bounds.2 {
                let i = (y * nw + x) as usize;
                if current[i] == 0 {
                    continue;
                }
                let x0 = (x * step) as f64 * geo.pixel_x_mm;
                let x1 = ((x + 1) * step).min(w) as f64 * geo.pixel_x_mm;
                let y0 = (h - ((y + 1) * step).min(h)) as f64 * geo.pixel_y_mm;
                let y1 = (h - y * step) as f64 * geo.pixel_y_mm;
                let v = [
                    [x0 as f32, y0 as f32, z0],
                    [x1 as f32, y0 as f32, z0],
                    [x1 as f32, y1 as f32, z0],
                    [x0 as f32, y1 as f32, z0],
                    [x0 as f32, y0 as f32, z1],
                    [x1 as f32, y0 as f32, z1],
                    [x1 as f32, y1 as f32, z1],
                    [x0 as f32, y1 as f32, z1],
                ];
                for (exposed, ids, normal) in [
                    (previous[i] == 0, [0, 3, 2, 1], [0., 0., -1.]),
                    (next[i] == 0, [4, 5, 6, 7], [0., 0., 1.]),
                    (x == 0 || current[i - 1] == 0, [0, 4, 7, 3], [-1., 0., 0.]),
                    (
                        x + 1 == nw || current[i + 1] == 0,
                        [1, 2, 6, 5],
                        [1., 0., 0.],
                    ),
                    (
                        y + 1 == nh || current[i + nw as usize] == 0,
                        [0, 1, 5, 4],
                        [0., -1., 0.],
                    ),
                    (
                        y == 0 || current[i - nw as usize] == 0,
                        [3, 7, 6, 2],
                        [0., 1., 0.],
                    ),
                ] {
                    if exposed {
                        for tri in [[ids[0], ids[1], ids[2]], [ids[0], ids[2], ids[3]]] {
                            ensure!(
                                count < MAX_TRIANGLES,
                                "STL превысил 10 млн треугольников (500 МБ); увеличьте шаг XY или сократите диапазон"
                            );
                            for val in normal.into_iter().chain(tri.into_iter().flat_map(|j| v[j]))
                            {
                                out.write_all(&val.to_le_bytes())?;
                            }
                            out.write_all(&0u16.to_le_bytes())?;
                            count += 1;
                        }
                    }
                }
            }
        }
        previous = current;
        current = next;
    }
    out.flush()?;
    out.seek(SeekFrom::Start(80))?;
    out.write_all(&count.to_le_bytes())?;
    out.flush()?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn embedded_base64_has_standard_padding() {
        let mut out = vec![];
        base64(&mut out, b"foobar").unwrap();
        assert_eq!(out, b"Zm9vYmFy");
        out.clear();
        base64(&mut out, b"f").unwrap();
        assert_eq!(out, b"Zg==");
    }
    #[test]
    fn resize_preserves_aspect_and_original_small_images() {
        assert_eq!(
            resized(4, 2, &[0, 1, 2, 3, 4, 5, 6, 7], 2),
            (2, 1, vec![5, 7])
        );
        assert_eq!(resized(2, 1, &[127, 255], 1024), (2, 1, vec![127, 255]));
    }
}
