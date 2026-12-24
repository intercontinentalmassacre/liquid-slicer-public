// SPDX-License-Identifier: AGPL-3.0-only
mod chitu;
pub mod ctb;
pub mod cups;
pub mod fdg;
pub mod goo;
mod islands;
pub mod layer_diff;
pub(crate) mod layer_rules;
pub mod mask_edit;
mod mesh;
pub mod place_faces;
pub mod range_formats;
mod raster;
pub mod repair;
pub mod volume;
use crate::{Printer, RaftStyle, Resin, SupportStyle, printers::Format};
use anyhow::{Result, ensure};
use std::path::Path;
use tempfile::NamedTempFile;

pub fn verify_print(path: &Path, printer: Printer) -> Result<()> {
    verify_format(path, printer, output_format(path, printer))
}

fn output_format(path: &Path, printer: Printer) -> Format {
    if printer.0.dual_format && path.extension().is_some_and(|ext| ext.eq_ignore_ascii_case("ctb")) {
        Format::Ctb
    } else {
        printer.0.format
    }
}

fn verify_format(path: &Path, printer: Printer, format: Format) -> Result<()> {
    match format {
        Format::Ctb | Format::GkTwo => ctb::Reader::open(path)?.verify(printer),
        Format::Fdg => fdg::Reader::open(path)?.verify(printer),
        Format::Goo => goo::Reader::open(path)?.verify(printer),
    }
}

#[derive(Clone, Default, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct PartSettings {
    brightness: Option<u8>,
    dose: Option<ModelDose>,
    hollow: Option<f64>,
    #[serde(rename = "cavitySpacing")]
    cavity_spacing: Option<f64>,
    #[serde(rename = "cavityBlocks", default)]
    cavity_blocks: volume::CavityBlocks,
    density: Option<i32>,
    diameter: Option<f64>,
}

#[derive(Clone, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct ModelDose {
    name: String,
    bottom: u8,
    normal: u8,
    #[serde(rename = "bottomExposure")]
    bottom_exposure: Option<f64>,
    #[serde(rename = "normalExposure")]
    normal_exposure: Option<f64>,
    gamma: Option<f64>,
}

fn estimated_cycle(r: &Resin, seconds: f64) -> f64 {
    (seconds + r.time_calibration).max(0.)
}

impl PartSettings {
    fn lattice_spacing(&self, resin: &Resin) -> Option<f64> {
        self.cavity_spacing
            .or(resin.cavity_supports.then_some(resin.cavity_spacing))
            .filter(|pitch| *pitch > 0. && self.hollow.unwrap_or(resin.hollow) > 0.)
    }
}

fn exposure(r: &Resin, i: u32) -> f64 {
    let b = u32::from(r.bottom_layers);
    let t = u32::from(r.transition_layers);
    if i < b {
        return r.bottom;
    }
    if i >= b + t {
        return r.normal;
    }
    r.bottom + (r.normal - r.bottom) * f64::from(i - b + 1) / f64::from(t + 1)
}
struct LayerPlan {
    first: f64,
    step: f64,
    count: u32,
}
impl LayerPlan {
    fn new(r: &Resin, floor: f64, height: f64, mz: f64) -> Result<Self> {
        let first = if r.first_layer == 0. {
            r.layer
        } else {
            r.first_layer
        };
        // Both STL endpoints are rounded to f32. At a nominal layer boundary
        // the measured span can be too tall by half a spacing at each end.
        let bottom = (floor + if r.supports { r.elevation } else { 0. }) as f32;
        let top = (floor + height) as f32;
        let rounding = (f64::from(bottom.next_up()) - f64::from(bottom)
            + (f64::from(top) - f64::from(top.next_down())))
            * 0.5;
        let steps = ((height - first) / r.layer).max(0.);
        let complete = steps.floor();
        let remainder = height - (first + complete * r.layer);
        // For coordinates too coarse to resolve a layer, keep the measured
        // extent. Only discard an overrun attributable to rounding.
        let within_rounding = rounding < r.layer * 0.5 && remainder < rounding;
        let partial = !within_rounding && remainder > 4. * f64::EPSILON * height;
        let count = 1 + complete as u32 + u32::from(partial);
        let print_height = first + f64::from(count - 1) * r.layer;
        ensure!(
            print_height <= mz + 0.0001,
            "Модель с опорами выше принтера"
        );
        Ok(Self {
            first,
            step: r.layer,
            count,
        })
    }
    fn z(&self, i: u32) -> f64 {
        self.first + f64::from(i) * self.step
    }
    fn plane(&self, i: u32, floor: f64, height: f64) -> (f64, f64, f64) {
        let z = self.z(i);
        let thickness = if i == 0 { self.first } else { self.step };
        (z, thickness, floor + (z - thickness + z.min(height)) * 0.5)
    }
}

pub fn process(
    input: &Path,
    output: &Path,
    printer: Printer,
    r: &Resin,
    preview: bool,
    island_report: Option<&Path>,
    support_mesh: Option<&Path>,
    cavity_mesh: Option<&Path>,
    drain_preview: Option<&Path>,
) -> Result<()> {
    let format = output_format(output, printer);
    let preview_supports = preview.then(|| output.join("supports.stl"));
    let support_view = r.support_view_report.as_deref();
    if let Some(path) = support_view {
        ensure!(
            (preview || support_mesh.is_some())
                && r.raft_report.is_none()
                && path != input
                && path != output
                && ![
                    preview_supports.as_deref(),
                    support_mesh,
                    cavity_mesh,
                    drain_preview,
                    island_report,
                    r.contact_report.as_deref(),
                    r.support_stem_report.as_deref(),
                ]
                .contains(&Some(path)),
            "Для карты верхних сегментов нужна отдельная сетка опор и отдельный файл отчёта"
        );
    }
    if let Some(path) = cavity_mesh {
        ensure!(
            path != output && Some(path) != support_mesh && Some(path) != island_report,
            "Для сетки полостей нужен отдельный файл"
        );
    }
    if let Some(path) = drain_preview {
        ensure!(
            path != input
                && path != output
                && ![support_mesh, cavity_mesh, island_report].contains(&Some(path)),
            "Для карты дренажей нужен отдельный файл"
        );
    }
    let (machine, [w, h, max_z], [px, py]) = printer.spec();
    ensure!(
        (0.0..=1.0).contains(&r.gamma_correction),
        "Гамма сглаживания должна быть от 0 до 1"
    );
    ensure!(
        r.aa_min <= r.aa_max,
        "Нижняя граница полутонов выше верхней"
    );
    ensure!(
        (0.0..=20.).contains(&r.shrinkage),
        "Усадка должна быть от 0 до 20 %"
    );
    ensure!(
        (-300.0..=300.).contains(&r.time_calibration),
        "Поправка времени должна быть от −300 до 300 с на слой"
    );
    ensure!(
        (0.01..=0.2).contains(&r.layer)
            && (r.first_layer == 0. || (0.01..=0.2).contains(&r.first_layer))
            && (1.0..=120.0).contains(&r.normal)
            && (1.0..=300.).contains(&r.bottom)
            && r.waits(printer).iter().all(|x| (0.0..=120.).contains(x)),
        "Проверьте высоту слоя, паузы и экспозицию"
    );
    ensure!(
        (0.01..=10.).contains(&r.material_density)
            && (1.0..=100000.).contains(&r.bottle_volume)
            && (0.0..=10000000.).contains(&r.bottle_cost),
        "Проверьте плотность, объём и стоимость смолы"
    );
    ensure!(
        r.hollow == 0.
            || ((0.1..=20.).contains(&r.hollow) && (0.0..=1.).contains(&r.hollow_quality)),
        "Проверьте толщину и качество полости"
    );
    let (mut faces, parts) = mesh::load(input, &r.part_faces)?;
    let mut settings: Vec<PartSettings> = if let Some(path) = &r.part_settings {
        serde_json::from_reader(std::io::BufReader::new(std::fs::File::open(path)?))?
    } else {
        vec![PartSettings::default(); parts.len()]
    };
    ensure!(
        settings.len() == parts.len(),
        "Число наборов настроек не совпадает с числом деталей"
    );
    if let Some(blocks) = &r.cavity_blocks {
        ensure!(
            parts.len() == 1 && settings[0].cavity_blocks.is_empty(),
            "Для нескольких деталей задайте сплошные блоки в настройках деталей"
        );
        settings[0].cavity_blocks.clone_from(blocks);
    }
    for (i, s) in settings.iter().enumerate() {
        ensure!(
            s.brightness.is_none_or(|v| (1..=100).contains(&v))
                && volume::valid_cavity_blocks(&s.cavity_blocks)
                && s.hollow.is_none_or(|v| v == 0. || (0.1..=20.).contains(&v))
                && s.cavity_spacing
                    .is_none_or(|v| v == 0. || (1.0..=30.).contains(&v))
                && s.density.is_none_or(|v| (1..=10000).contains(&v))
                && s.diameter.is_none_or(
                    |v| (0.1..=2.).contains(&v) && (!r.supports || v <= r.pillar_diameter)
                ),
            "Проверьте яркость, стенку, шаг решётки и параметры опор детали {}",
            i + 1
        );
    }
    for dose in settings.iter().filter_map(|s| s.dose.as_ref()) {
        ensure!(
            matches!(format, Format::Ctb | Format::GkTwo)
                && !dose.name.trim().is_empty()
                && dose.name.chars().count() <= 80
                && dose.name.chars().all(|c| !c.is_control())
                && (1..=100).contains(&dose.bottom)
                && (1..=100).contains(&dose.normal)
                && dose
                    .bottom_exposure
                    .is_none_or(|v| (1.0..=300.).contains(&v))
                && dose
                    .normal_exposure
                    .is_none_or(|v| (1.0..=120.).contains(&v))
                && dose.gamma.is_none_or(|v| (0.0..=1.).contains(&v)),
            "Проверьте имя, яркость, экспозицию и гамму профиля модели CTB"
        );
    }
    ensure!(
        r.raft_units.is_empty() || r.raft_units.len() == parts.len(),
        "Число групп подложек не совпадает с числом деталей"
    );
    ensure!(
        r.raft_report.is_none() || preview,
        "Отчёт подложки доступен в предпросмотре"
    );
    let [lo, hi] = mesh::bounds(&faces);
    let center = [
        (lo[0] + hi[0]) / 2. - r.offset_x,
        (lo[1] + hi[1]) / 2. - r.offset_y,
    ];
    let lift = if r.supports { r.elevation } else { 0. };
    let floor = r.floor_z.unwrap_or(lo[2] - lift);
    ensure!(
        floor.is_finite() && floor <= lo[2],
        "Некорректная высота стола"
    );
    // The plate coordinates come from STL vertices stored at f32 precision.
    const XY_TOLERANCE_MM: f64 = 0.0001;
    let fits = |[a, b]: [mesh::Point; 2]| {
        [w, h].iter().enumerate().all(|(k, d)| {
            a[k] - center[k] >= -d / 2. - XY_TOLERANCE_MM
                && b[k] - center[k] <= d / 2. + XY_TOLERANCE_MM
        }) && b[2] - floor <= max_z
            && a[2] >= floor - 0.0001
    };
    ensure!(
        r.raft_report.is_some() || fits([lo, hi]),
        "Модель с текущим размещением выходит за печатный объём"
    );
    let cavity_supports = settings.iter().any(|s| s.lattice_spacing(r).is_some());
    ensure!(
        !r.cavity_supports || (1.0..=30.).contains(&r.cavity_spacing),
        "Шаг решётки должен быть от 1 до 30 мм"
    );
    ensure!(
        support_mesh.is_none() || r.supports || cavity_supports,
        "Включите опоры или заполнение полости"
    );
    let mut support_faces = Vec::new();
    if r.supports {
        ensure!(
            (0.1..=15.).contains(&r.pillar_diameter)
                && (0.1..=2.).contains(&r.contact_diameter)
                && r.contact_diameter <= r.pillar_diameter
                && (0.0..=100.).contains(&r.elevation)
                && (0.0..=5.).contains(&r.penetration)
                && (0.0..=30.).contains(&r.base_diameter)
                && (0.0..=30.).contains(&r.support_clearance)
                && (0.0..=30.).contains(&r.max_tip_offset)
                && r.base_height.is_none_or(|v| (0.0..=30.).contains(&v))
                && r.head_width.is_none_or(|v| (0.0..=20.).contains(&v)),
            "Проверьте размеры стойки, наконечника и основания"
        );
        ensure!(
            r.lower_contact.valid(),
            "Проверьте размеры нижнего контакта"
        );
        ensure!(
            r.support_style != SupportStyle::Tree || r.head_width.is_none_or(|v| v > 0.01),
            "Для дерева длина наконечника должна быть больше 0,01 мм. Уберите --head-width для автоматического расчёта."
        );
        ensure!(
            r.raft_style == RaftStyle::None
                || ((0.1..=10.).contains(&r.raft_thickness)
                    && (0.0..=50.).contains(&r.raft_margin)
                    && (1.0..=500.).contains(&r.raft_area)
                    && (10.0..=80.).contains(&r.raft_slope)
                    && (0.1..=20.).contains(&r.grid_opening)
                    && (0.1..=10.).contains(&r.grid_spacing)),
            "Проверьте толщину, скос и сетку подложки"
        );
        ensure!(
            r.raft_style == RaftStyle::None || r.elevation > r.raft_thickness,
            "Подложка должна быть ниже подъёма модели"
        );
        ensure!(
            !r.hollow_stems
                || (r
                    .stem_dimensions
                    .stem_min_diameter
                    .is_none_or(|v| (0.2..=100.).contains(&v))
                    && r.stem_dimensions
                        .stem_wall
                        .is_none_or(|v| (0.1..=50.).contains(&v))
                    && r.stem_dimensions
                        .stem_drain_size
                        .is_none_or(|v| (0.2..=50.).contains(&v))),
            "Проверьте порог диаметра, толщину стенки и размер дренажа полых стволов"
        );
        let braces = &r.brace_dimensions;
        ensure!(
            braces.brace_diameter.is_none_or(|v| (0.1..=15.).contains(&v))
                && braces.brace_start_height.is_none_or(|v| (0.0..=300.).contains(&v))
                && braces.brace_xy_interval.is_none_or(|v| (0.5..=100.).contains(&v))
                && braces.brace_z_interval.is_none_or(|v| (0.5..=100.).contains(&v)),
            "Проверьте диаметр, начальную высоту и интервалы раскосов"
        );
        let support = mesh::supports(&faces, floor, r, &parts, &settings)?;
        if r.raft_report.is_some() {
            return Ok(());
        }
        ensure!(
            support.faces.is_empty() || fits(mesh::bounds(&support.faces)),
            "Опоры выходят за печатный объём"
        );
        if let Some(path) = support_view {
            support.write_view_report(path)?;
        }
        if let Some(path) = preview_supports
            .as_deref()
            .filter(|_| !cavity_supports && cavity_mesh.is_none())
        {
            return mesh::save(path, &support.faces);
        }
        support_faces = support.faces;
    }
    ensure!(
        !preview || r.supports || cavity_supports || cavity_mesh.is_some(),
        "Выберите режим поддержек"
    );
    if !r.supports && let Some(path) = support_view {
        mesh::SupportMesh::new(true).write_view_report(path)?;
    }
    let model_faces = faces.len();
    let mut owners = Vec::new();
    let external_support_count = support_faces.len();
    let mut infill_ends = Vec::new();
    let height = support_faces
        .iter()
        .flatten()
        .map(|p| p[2])
        .fold(hi[2], f64::max)
        - floor;
    let dimmed = settings
        .iter()
        .any(|s| s.brightness.unwrap_or(100) < 100 || s.dose.is_some());
    if dimmed {
        for (owner, range) in parts.iter().enumerate() {
            owners.resize(range.end, owner);
        }
    }
    ensure!((0. ..=20.).contains(&r.cavity_close), "Порог закрытия полостей должен быть от 0 до 20 мм");
    let hollowed = settings.iter().any(|s| s.hollow.unwrap_or(r.hollow) > 0.);
    ensure!(!r.auto_drain || hollowed, "Сначала включите полость");
    if hollowed || r.drains.is_some() {
        println!("Построение полостей и дренажа…");
        let mut drains = if let Some(path) = &r.drains {
            volume::read_drains(path, r.drain_diameter, r.drain_depth)?
        } else {
            Vec::new()
        };
        let manual_count = drains.len();
        ensure!(
            drains
                .iter()
                .all(|d| d.part.is_none_or(|i| i < parts.len())),
            "Номер детали дренажа выходит за границы списка деталей"
        );
        for d in &mut drains {
            let range = d.part.map_or(0..model_faces, |i| parts[i].clone());
            d.extend_through(&faces[range]);
            for (i, s) in settings
                .iter()
                .enumerate()
                .filter(|(i, _)| d.part.is_none_or(|p| p == *i))
            {
                let wall = s.hollow.unwrap_or(r.hollow);
                ensure!(
                    d.depth > wall,
                    "Проверьте полость и глубину дренажа детали {}",
                    i + 1
                );
            }
        }
        let scoped = dimmed
            || settings.iter().any(|s| s.hollow.is_some() || !s.cavity_blocks.is_empty())
            || (parts.len() > 1 || !support_faces.is_empty() || cavity_supports)
                && (r.auto_drain || drains.iter().any(|d| d.part.is_some() || parts.len() == 1));
        if scoped && owners.is_empty() {
            for (owner, range) in parts.iter().enumerate() {
                owners.resize(range.end, owner);
            }
        }
        let mut shell_counts = vec![0; parts.len()];
        let (mut cavities, mut drained) = (0, 0);
        for (owner, range) in parts.iter().enumerate() {
            let wall = settings[owner].hollow.unwrap_or(r.hollow);
            if wall == 0. {
                continue;
            }
            let part = &faces[range.clone()];
            let shell = volume::inner_shell_with_options(
                part, wall, r.hollow_quality, r.cavity_close, &settings[owner].cavity_blocks,
            )?;
            if r.auto_drain && !shell.is_empty() {
                let mut generated = volume::auto_drains(part, &shell, r.drain_diameter)?;
                for drain in &mut generated {
                    drain.part = Some(owner);
                }
                drains.extend(generated);
            }
            let groups = volume::cavity_groups(&shell);
            if let Some(pitch) = settings[owner].lattice_spacing(r)
                && !shell.is_empty()
            {
                support_faces.extend(mesh::cavity_lattice(
                    &shell, part, wall, pitch, &drains, owner,
                ));
                infill_ends.push((owner, support_faces.len()));
            }
            let (count, reached) = volume::drainage(&groups, &drains, owner);
            cavities += count;
            drained += reached;
            shell_counts[owner] = shell.len();
            faces.extend(shell);
            if scoped {
                owners.resize(faces.len(), owner);
            }
        }
        ensure!(
            !hollowed || faces.len() > model_faces || r.cavity_close > 0.
                || settings.iter().any(|s| !s.cavity_blocks.is_empty()),
            "Модель слишком тонкая для заданной толщины стенки"
        );
        let shell_end = faces.len();
        if r.auto_drain {
            println!("Автоматических дренажей: {}", drains.len() - manual_count);
        }
        if cavities > 0 && drained < cavities {
            println!("Внимание: дренаж есть в {drained} из {cavities} полостей");
        }
        let mut cutters = Vec::new();
        for drain in &drains {
            let first = faces.len();
            volume::append_drain(&mut faces, drain);
            if drain_preview.is_some() {
                cutters.push((drain.part, faces.len() - first));
            }
            if scoped {
                let owner = drain
                    .part
                    .unwrap_or(if parts.len() == 1 { 0 } else { raster::SHARED });
                owners.resize(faces.len(), owner);
            }
        }
        if let Some(path) = cavity_mesh {
            let end = if let Some(map) = drain_preview {
                serde_json::to_writer(
                    std::fs::File::create_new(map)?,
                    &serde_json::json!({
                        "shells": shell_counts, "cutters": cutters
                    }),
                )?;
                faces.len()
            } else {
                shell_end
            };
            mesh::save(path, &faces[model_faces..end])?;
        }
    }
    if let Some(path) = preview_supports {
        return mesh::save(&path, &support_faces);
    }
    if let Some(path) = support_mesh {
        ensure!(
            path != output && Some(path) != island_report,
            "Для сетки опор нужен отдельный файл"
        );
        mesh::save(path, &support_faces)?;
    }
    let subtract_end = faces.len();
    faces.extend(support_faces);
    if !owners.is_empty() {
        owners.resize(subtract_end + external_support_count, parts.len());
        for (owner, end) in infill_ends {
            owners.resize(subtract_end + end, owner);
        }
    }
    let gktwo = output
        .file_stem()
        .and_then(|stem| Path::new(stem).extension())
        .is_some_and(|ext| ext.eq_ignore_ascii_case("gktwo"));
    ensure!(
        r.layer_rules
            .as_ref()
            .is_none_or(layer_rules::Rules::is_empty)
            || matches!(format, Format::Ctb | Format::GkTwo),
        "Диапазоны экспозиции и паузы доступны для CTB"
    );
    crate::motion::validate_adaptive(r, printer)?;
    let extension = output.extension().unwrap_or_default();
    ensure!(
        match format {
            Format::GkTwo => extension.eq_ignore_ascii_case("ctb") && gktwo,
            Format::Ctb => extension.eq_ignore_ascii_case("ctb") && !gktwo,
            format => extension.eq_ignore_ascii_case(format.extension()),
        },
        "Для этого принтера нужен файл .{}",
        format.extension()
    );
    let scale = 1. / (1. - r.shrinkage / 100.);
    let height = height * scale;
    if r.shrinkage != 0. {
        for p in faces.iter_mut().flatten() {
            p[0] = center[0] + (p[0] - center[0]) * scale;
            p[1] = center[1] + (p[1] - center[1]) * scale;
            p[2] = floor + (p[2] - floor) * scale;
        }
        ensure!(
            fits(mesh::bounds(&faces)),
            "После компенсации усадки геометрия выходит за печатный объём"
        );
    }
    // Screen rows start at +Y before applying the two mirror flags.
    let x_sign = if printer.0.mirror[0] { -1. } else { 1. };
    let y_sign = if printer.0.mirror[1] { 1. } else { -1. };
    for (i, face) in faces.iter_mut().enumerate() {
        let additive = i < model_faces || i >= subtract_end;
        for p in face {
            for (axis, (size, pixels, sign)) in
                [(w, px, x_sign), (h, py, y_sign)].into_iter().enumerate()
            {
                let offset = p[axis] - center[axis];
                let screen = (0.5 + sign * offset / size) * f64::from(pixels);
                // Honor the same tolerance as the volume check before the
                // rasterizer tests slice intersections in pixel coordinates.
                p[axis] = if additive && offset.abs() <= size / 2. + XY_TOLERANCE_MM {
                    screen.clamp(0., f64::from(pixels))
                } else {
                    screen
                };
            }
        }
    }
    let mut slicer = raster::Raster::new(faces, model_faces, [px, py]);
    if let Some(path) = &r.screen_gain {
        slicer.set_screen_gain(path)?;
    }
    slicer.set_compensation(
        [r.outer_compensation, r.hole_compensation],
        [r.bottom_outer_compensation, r.bottom_hole_compensation],
        u32::from(r.bottom_layers),
        [w / f64::from(px), h / f64::from(py)],
    )?;
    slicer.set_blur(r.aa_blur.unwrap_or(u8::from(r.smooth_edges)));
    slicer.set_aa_range(r.aa_min, r.aa_max);
    slicer.set_gamma(r.gamma_correction);
    slicer.subtract_end = subtract_end;
    slicer.owners = owners;
    slicer.dose_layers = (r.bottom_layers, r.transition_layers);
    if dimmed {
        slicer.dose = settings
            .iter()
            .map(|s| {
                let brightness = u16::from(s.brightness.unwrap_or(100));
                s.dose.as_ref().map_or([brightness * 100; 2], |dose| {
                    [
                        brightness * u16::from(dose.bottom),
                        brightness * u16::from(dose.normal),
                    ]
                })
            })
            .collect();
    }
    if settings.iter().any(|s| {
        s.dose.as_ref().is_some_and(|d| {
            d.gamma.is_some() || d.bottom_exposure.is_some() || d.normal_exposure.is_some()
        })
    }) {
        slicer.model_doses = settings.into_iter().map(|s| s.dose).collect();
    }
    if island_report.is_some() {
        slicer.islands = Some(islands::Detector::default());
    }
    let parent = output
        .parent()
        .filter(|x| !x.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let mut temp = NamedTempFile::new_in(parent)?;
    println!("Нарезка для {machine}…");
    let count = match format {
        Format::Ctb | Format::GkTwo => {
            ctb::write(temp.as_file_mut(), printer, r, &mut slicer, floor, height)?
        }
        Format::Fdg => fdg::write(temp.as_file_mut(), printer, r, &mut slicer, floor, height)?,
        Format::Goo => goo::write(temp.as_file_mut(), printer, r, &mut slicer, floor, height)?,
    };
    verify_format(temp.path(), printer, format)?;
    ensure!(
        slicer.has_exposure,
        "Нарезка не содержит засвеченных пикселей"
    );
    if let (Some(path), Some(detector)) = (island_report, slicer.islands.take()) {
        ensure!(
            path != output && path != input,
            "Отчёт островов должен иметь отдельный путь"
        );
        let parent = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let mut report = NamedTempFile::new_in(parent)?;
        serde_json::to_writer(report.as_file_mut(), &detector.finish())?;
        // The report and printer file are both new outputs. Discard the
        // report if another writer claimed the destination during the slice.
        report.persist_noclobber(path)?;
        if let Err(error) = temp.persist_noclobber(output) {
            std::fs::remove_file(path)?;
            return Err(error.into());
        }
    } else {
        temp.persist_noclobber(output)?;
    }
    println!("Готово · {count} слоёв · {}", output.display());
    Ok(())
}

pub mod layer_inspect;