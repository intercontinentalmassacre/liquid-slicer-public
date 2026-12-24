use anyhow::{Result, ensure};
use clap::{Parser, Subcommand, ValueEnum};
use std::{
    env,
    io::{self, Read},
    net::Ipv4Addr,
    path::PathBuf,
};

mod native;
mod sdcp;

mod motion;
mod printers;
mod solid_boolean;
mod solid_primitive;
mod solid_wrap;
use printers::Printer;

#[derive(Parser)]
#[command(version, about = "Нарезка STL в CTB, GOO и FDG")]
struct Cli {
    #[command(subcommand)]
    action: Action,
}

#[derive(Subcommand)]
enum Action {
    Slice {
        /// Write a pixel-space island report for the desktop client.
        #[arg(long)]
        island_report: Option<PathBuf>,
        /// Save external supports and cavity infill used for this slice as a new STL.
        #[arg(long)]
        support_mesh: Option<PathBuf>,
        /// Save the inward-facing hollow surfaces used for this slice.
        #[arg(long)]
        cavity_mesh: Option<PathBuf>,
        /// Append signed drain cutters to the cavity mesh and write their face counts and owners.
        #[arg(long, requires = "cavity_mesh")]
        drain_preview: Option<PathBuf>,
        input: PathBuf,
        output: PathBuf,
        #[arg(long, value_parser = printers::parser(), default_value = "mars5-ultra")]
        printer: Printer,
        #[command(flatten)]
        resin: Resin,
    },
    Preview {
        input: PathBuf,
        directory: PathBuf,
        // Older callers also passed the bare mesh before the output directory.
        #[arg(hide = true)]
        legacy_directory: Option<PathBuf>,
        #[arg(long)]
        cavity_mesh: Option<PathBuf>,
        #[arg(long, requires = "cavity_mesh")]
        drain_preview: Option<PathBuf>,
        #[arg(long, value_parser = printers::parser(), default_value = "mars5-ultra")]
        printer: Printer,
        #[command(flatten)]
        resin: Resin,
    },
    /// Build manual drain cutters and, when requested, the inner wall of one part.
    PrepareDrains {
        directory: PathBuf,
        #[arg(long)]
        model: Option<PathBuf>,
        #[command(flatten)]
        resin: Resin,
    },
    /// Find placement planes from packed little-endian f32 vertex triples on stdin.
    PlaceFaces,
    /// Repair an indexed model mesh from stdin.
    RepairMesh {
        #[arg(long, value_enum, default_value = "auto")]
        mode: native::repair::Mode,
    },
    /// Apply a Boolean operation to closed indexed meshes from stdin.
    SolidBoolean {
        #[arg(value_enum)]
        operation: solid_boolean::Operation,
    },
    /// Write a closed indexed primitive mesh to stdout.
    SolidPrimitive {
        kind: String,
        #[arg(allow_negative_numbers = true)]
        x: f64,
        #[arg(allow_negative_numbers = true)]
        y: f64,
        #[arg(allow_negative_numbers = true)]
        z: f64,
    },
    /// Extrude one polygon or several contours to a closed mesh using JSON from stdin or an argument.
    SolidPolygon {
        #[arg(long)]
        validate: bool,
        #[arg(allow_negative_numbers = true)]
        offset: f64,
        #[arg(allow_negative_numbers = true)]
        depth: f64,
        points: Option<String>,
    },
    /// Map an extruded profile onto the facets of a cylindrical surface.
    SolidWrap,
    FdgInfo {
        file: PathBuf,
    },
    FdgLayer {
        file: PathBuf,
        index: usize,
    },
    GooInfo {
        file: PathBuf,
    },
    GooLayer {
        file: PathBuf,
        index: usize,
    },
    /// Pixel dimensions and physical XY pitch recorded in the slice file.
    LayerGeometry {
        file: PathBuf,
    },
    /// Analyze sealed cup candidates from the final saved CTB, GOO or FDG masks.
    LayerCups {
        file: PathBuf,
    },
    LayerAnalysis {
        file: PathBuf,
    },
    CtbParameters {
        file: PathBuf,
        index: usize,
    },
    EditCtbParameters {
        file: PathBuf,
        first: usize,
        last: usize,
        changes: String,
        output: PathBuf,
    },
    CtbInfo {
        file: PathBuf,
    },
    CtbLayer {
        file: PathBuf,
        index: usize,
    },
    /// Save a copy with one layer replaced by a row-major 8-bit grayscale mask.
    EditLayer {
        file: PathBuf,
        index: usize,
        mask: PathBuf,
        output: PathBuf,
    },
    /// Save a copy with unsupported islands removed from every layer.
    RemoveLayerIslands {
        file: PathBuf,
        output: PathBuf,
    },
    /// Save a copy with one island from the current analysis removed.
    RemoveLayerIsland {
        file: PathBuf,
        index: usize,
        signature: String,
        output: PathBuf,
    },
    /// Compare a layer with its predecessor as a four-color indexed PNG.
    LayerDiff {
        file: PathBuf,
        index: usize,
    },
    /// Source histogram, bounds and display PNGs from one current-layer decode.
    LayerPreview {
        file: PathBuf,
        index: usize,
        #[arg(long)]
        difference: bool,
        #[arg(long)]
        threshold: Option<u8>,
    },
    /// Display-only binary threshold of the selected original layer.
    LayerBinary {
        file: PathBuf,
        index: usize,
        threshold: u8,
    },
    /// Export a 1-based inclusive source-layer range as ZIP, PNG, GIF, HTML or STL.
    LayerStack {
        file: PathBuf,
        start: usize,
        end: usize,
        #[arg(value_parser = ["zip", "maximum", "heatmap", "gif", "html", "stl"])]
        mode: String,
        output: PathBuf,
        #[arg(long, hide = true)]
        staging: bool,
        #[arg(long, default_value_t = 1024)]
        max_size: u32,
        #[arg(long, default_value_t = 100)]
        delay_ms: u16,
        #[arg(long, default_value_t = 128)]
        threshold: u8,
        #[arg(long, default_value_t = 1)]
        xy_step: u32,
    },
    Discover {
        #[arg(long, value_parser = printers::parser())]
        printer: Printer,
    },
    VerifyPrint {
        file: PathBuf,
        #[arg(long, value_parser = printers::parser())]
        printer: Printer,
    },
    Upload {
        #[arg(long = "native", hide = true)]
        _native: bool,
        file: PathBuf,
        ip: Ipv4Addr,
        #[arg(long)]
        board_id: Option<String>,
        #[arg(long, value_parser = printers::parser(), default_value = "mars5-ultra")]
        printer: Printer,
    },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, ValueEnum, serde::Deserialize)]
#[serde(rename_all = "lowercase")]
enum SupportStyle {
    Pillar,
    Tree,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, ValueEnum)]
enum RaftStyle {
    None,
    Grid,
    Honeycomb,
    Plate,
    Linear,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, ValueEnum, Default)]
enum LowerContactShape {
    #[default]
    Legacy,
    Cylinder,
    Cone,
    Ball,
}

#[derive(Clone, clap::Args)]
struct LowerContact {
    #[arg(long, value_enum, default_value = "legacy")]
    lower_contact_shape: LowerContactShape,
    #[arg(long, default_value_t = 0.5)]
    lower_contact_diameter: f64,
    #[arg(long, default_value_t = 0.12)]
    lower_contact_depth: f64,
    #[arg(long, default_value_t = 1)]
    lower_contact_count: u8,
}

#[derive(Clone, clap::Args, Default)]
struct StemDimensions {
    /// Minimum outside diameter in mm. Auto uses 6 mm and a minimum resin saving.
    #[arg(long)]
    stem_min_diameter: Option<f64>,
    /// Radial wall thickness in mm. Auto uses one quarter of the outside diameter.
    #[arg(long)]
    stem_wall: Option<f64>,
    /// Clear width and straight height of both side windows in mm.
    #[arg(long)]
    stem_drain_size: Option<f64>,
}

#[derive(Clone, clap::Args)]
struct BraceDimensions {
    /// Outside brace diameter in mm. By default it depends on post diameter.
    #[arg(long)]
    brace_diameter: Option<f64>,
    /// Lowest brace attachment above the build plane in mm.
    #[arg(long)]
    brace_start_height: Option<f64>,
    /// Maximum XY distance between linked post axes in mm.
    #[arg(long)]
    brace_xy_interval: Option<f64>,
    /// Nominal Z spacing between brace joints in mm.
    #[arg(long)]
    brace_z_interval: Option<f64>,
}

#[derive(Clone, clap::Args)]
struct Resin {
    #[arg(long = "native", hide = true)]
    _native: bool,
    #[arg(long)]
    contacts: Option<PathBuf>,
    /// Ordered JSON list of automatic contact passes (target, density and diameter in mm).
    #[arg(long, conflicts_with = "contacts", requires = "supports")]
    support_passes: Option<PathBuf>,
    /// Manual branches and cross braces indexed by straight support contact.
    #[arg(long, requires = "contacts")]
    support_links: Option<PathBuf>,
    /// Write the available manual shaft segments in contact order.
    #[arg(long, requires = "contacts")]
    support_stem_report: Option<PathBuf>,
    /// Write upper support face ranges for the exported support mesh.
    #[arg(long, hide = true)]
    support_view_report: Option<PathBuf>,
    /// JSON array of exposure and rest overrides by Z (mm) or lit screen area (%).
    #[arg(long, value_parser = native::layer_rules::parse)]
    layer_rules: Option<native::layer_rules::Rules>,
    /// Write accepted contact positions with source face IDs (automatic) or contact row indices (manual).
    #[arg(long)]
    contact_report: Option<PathBuf>,
    /// Raft group per input part. Omit to generate one common raft.
    #[arg(long, value_delimiter = ',')]
    raft_units: Vec<usize>,
    /// Raft group per manual support contact.
    #[arg(long, value_delimiter = ',', requires_all = ["contacts", "raft_units"])]
    raft_contact_units: Vec<usize>,
    /// Allow separate raft footprints to intersect.
    #[arg(long)]
    allow_raft_overlap: bool,
    /// Preview the generated rafts as XY bounding boxes, independently of the build volume.
    #[arg(long, requires = "supports")]
    raft_report: Option<PathBuf>,
    /// Triangle counts of the separate parts in a concatenated plate STL, in file order.
    #[arg(long, value_delimiter = ',')]
    part_faces: Vec<usize>,
    /// JSON array of per-model settings, in the same order as --part-faces.
    #[arg(long)]
    part_settings: Option<PathBuf>,
    #[arg(long, default_value_t = 0.0, allow_hyphen_values = true)]
    offset_x: f64,
    #[arg(long, default_value_t = 0.0, allow_hyphen_values = true)]
    offset_y: f64,
    #[arg(long, default_value_t = 0.05)]
    layer: f64,
    /// Coverage gamma for printed antialiased edges; 1 is linear, 0 is binary.
    #[arg(long, default_value_t = 1.0)]
    gamma_correction: f64,
    /// Apply a compact 3x3 XY filter before coverage gamma.
    #[arg(long)]
    smooth_edges: bool,
    /// Number of 3x3 blur passes (0–8). Overrides --smooth-edges.
    #[arg(long, value_parser = clap::value_parser!(u8).range(0..=8))]
    aa_blur: Option<u8>,
    /// Lower bound for nonzero partial-coverage pixels on the 0–255 scale.
    #[arg(long, default_value_t = 0)]
    aa_min: u8,
    /// Upper bound for partial-coverage pixels on the 0–255 scale.
    #[arg(long, default_value_t = 255)]
    aa_max: u8,
    /// Expected linear shrinkage in percent, compensated along all three axes.
    #[arg(long, default_value_t = 0.)]
    shrinkage: f64,
    /// Add this many seconds per layer to the time estimate (can be negative).
    #[arg(long, default_value_t = 0., allow_negative_numbers = true)]
    time_calibration: f64,
    /// Outer XY contour offset in mm per side; positive enlarges the part.
    #[arg(long, default_value_t = 0.0, allow_negative_numbers = true)]
    outer_compensation: f64,
    /// Hole contour offset in mm per side; positive enlarges the opening.
    #[arg(long, default_value_t = 0.0, allow_negative_numbers = true)]
    hole_compensation: f64,
    /// Override the outer offset for bottom layers (defaults to the normal offset).
    #[arg(long, allow_negative_numbers = true)]
    bottom_outer_compensation: Option<f64>,
    /// Override the hole offset for bottom layers (defaults to the normal offset).
    #[arg(long, allow_negative_numbers = true)]
    bottom_hole_compensation: Option<f64>,
    /// Native CTB first-layer height (zero uses the normal layer height).
    #[arg(long, default_value_t = 0.0)]
    first_layer: f64,
    #[arg(long, default_value_t = 2.5)]
    normal: f64,
    #[arg(long, default_value_t = 45.0)]
    bottom: f64,
    #[arg(long, default_value_t = 6, value_parser = clap::value_parser!(u16).range(1..=100))]
    bottom_layers: u16,
    #[arg(long, default_value_t = 6, value_parser = clap::value_parser!(u16).range(0..=100))]
    transition_layers: u16,
    #[arg(long)]
    rest: Option<f64>,
    #[arg(long)]
    bottom_rest: Option<f64>,
    /// Travel and rest settings for bottom and normal layers.
    #[arg(long, value_parser=motion::parse)]
    motion: Option<motion::Cycles>,
    /// Normal-layer motion by lit screen area (JSON).
    #[arg(long, value_parser=motion::parse_adaptive)]
    adaptive_lift: Option<motion::Adaptive>,
    /// Rectangular JSON grid of screen gains (1–100 percent), in mask row order.
    #[arg(long)]
    screen_gain: Option<PathBuf>,
    #[arg(long, default_value = "Conjure Standard")]
    material_name: String,
    #[arg(long)]
    supports: bool,
    /// Override the bed Z coordinate when preparing a subset of a placed plate.
    #[arg(long, hide = true, allow_hyphen_values = true)]
    floor_z: Option<f64>,
    /// Support geometry: independent vertical pillars or a branching tree.
    #[arg(long, value_enum, default_value = "pillar")]
    support_style: SupportStyle,
    /// Raft under support feet: solid plate, parallel strips, grid or honeycomb.
    #[arg(long, value_enum, default_value = "none")]
    raft_style: RaftStyle,
    #[arg(long, default_value_t = 1.0)]
    raft_thickness: f64,
    /// Extra footprint around the support feet, in millimetres.
    #[arg(long, default_value_t = 1.0)]
    raft_margin: f64,
    /// Solid raft area as a percentage of the XY model projection.
    #[arg(long, default_value_t = 100.0)]
    raft_area: f64,
    /// Raft edge slope in degrees; smaller values make a wider pry edge.
    #[arg(long, default_value_t = 45.0)]
    raft_slope: f64,
    #[arg(long, default_value_t = 2.0)]
    grid_opening: f64,
    #[arg(long, default_value_t = 1.0)]
    grid_spacing: f64,
    /// Wall thickness for hollowing; zero leaves the model solid.
    #[arg(long, default_value_t = 0.0)]
    hollow: f64,
    /// Hollowing resolution from 0 (coarse) to 1 (fine).
    #[arg(long, default_value_t = 0.5)]
    hollow_quality: f64,
    /// Maximum narrow cavity diameter to fill, in millimetres.
    #[arg(long, default_value_t = 0.)]
    cavity_close: f64,
    /// Solid blocks as JSON rows of one origin offset and three edge vectors per block.
    #[arg(long, value_parser = native::volume::parse_cavity_blocks)]
    cavity_blocks: Option<native::volume::CavityBlocks>,

    /// JSON array of {point:[x,y,z], normal:[nx,ny,nz]} drain holes.
    #[arg(long)]
    drains: Option<PathBuf>,
    #[arg(long, default_value_t = 2.0)]
    drain_diameter: f64,
    #[arg(long, default_value_t = 6.0)]
    drain_depth: f64,
    /// Drill every hollow cavity at its lowest point.
    #[arg(long)]
    auto_drain: bool,
    #[arg(long, default_value_t = 100, value_parser = clap::value_parser!(i32).range(1..))]
    support_density: i32,
    /// Connect neighboring support posts with alternating diagonal braces.
    #[arg(long)]
    bracing: bool,
    #[command(flatten)]
    brace_dimensions: BraceDimensions,
    /// Hollow eligible straight support trunks and cut two automatic side drains.
    #[arg(long)]
    hollow_stems: bool,
    #[command(flatten)]
    stem_dimensions: StemDimensions,
    #[arg(long, default_value_t = 1.0)]
    pillar_diameter: f64,
    /// Minimum distance in mm from a straight support stem to the model.
    #[arg(long, default_value_t = 0.0)]
    support_clearance: f64,
    /// Maximum horizontal distance in mm between a straight stem and its upper contact.
    #[arg(long, default_value_t = 0.0)]
    max_tip_offset: f64,
    #[arg(long, default_value_t = 0.4)]
    contact_diameter: f64,
    #[arg(long, default_value_t = 7.0)]
    elevation: f64,
    #[arg(long, default_value_t = 0.12)]
    penetration: f64,
    #[command(flatten)]
    lower_contact: LowerContact,
    #[arg(long, default_value_t = 0.0)]
    base_diameter: f64,
    #[arg(long)]
    base_height: Option<f64>,
    #[arg(long)]
    head_width: Option<f64>,
    #[arg(long)]
    build_plate_only: bool,
    /// Fill hollowed models with a crossed diagonal scaffold.
    #[arg(long)]
    cavity_supports: bool,
    /// Distance in mm between neighboring lattice nodes.
    #[arg(long, default_value_t = 4.0)]
    cavity_spacing: f64,
    #[arg(long, default_value_t = 1.1)]
    material_density: f64,
    #[arg(long, default_value_t = 1000.)]
    bottle_volume: f64,
    #[arg(long, default_value_t = 0.)]
    bottle_cost: f64,
}

impl Resin {
    fn waits(&self, printer: Printer) -> [f64; 2] {
        let [bottom, normal] = printer.0.before;
        [
            self.bottom_rest.unwrap_or(bottom),
            self.rest.unwrap_or(normal),
        ]
    }
}

fn main() -> Result<()> {
    // Accept queued jobs from earlier desktop releases.
    let argv: Vec<_> = env::args_os().collect();
    let cli = if argv.len() == 3 && argv[2] == "--job-stdin" {
        ensure!(
            ["preview", "slice", "upload"]
                .iter()
                .any(|op| argv[1] == *op),
            "Неизвестная операция"
        );
        let params: Vec<String> = serde_json::from_reader(io::stdin().lock().take(65536))?;
        Cli::try_parse_from(
            argv[..2]
                .iter()
                .cloned()
                .chain(params.into_iter().map(Into::into)),
        )?
    } else {
        Cli::parse_from(argv)
    };
    match cli.action {
        Action::Slice {
            island_report,
            support_mesh,
            cavity_mesh,
            drain_preview,
            input,
            output,
            printer,
            resin,
        } => native::process(
            &input,
            &output,
            printer,
            &resin,
            false,
            island_report.as_deref(),
            support_mesh.as_deref(),
            cavity_mesh.as_deref(),
            drain_preview.as_deref(),
        ),
        Action::Preview {
            input,
            directory,
            legacy_directory,
            cavity_mesh,
            drain_preview,
            printer,
            resin,
        } => native::process(
            &input,
            &legacy_directory.unwrap_or(directory),
            printer,
            &resin,
            true,
            None,
            None,
            cavity_mesh.as_deref(),
            drain_preview.as_deref(),
        ),
        Action::PrepareDrains {
            directory,
            model,
            resin,
        } => native::volume::prepare_drains(&directory, model.as_deref(), &resin),
        Action::RepairMesh { mode } => native::repair::run(
            mode,
            io::stdin().lock(),
            io::BufWriter::new(io::stdout().lock()),
        ),
        Action::SolidBoolean { operation } => {
            solid_boolean::run(operation, io::stdin().lock(), io::stdout().lock())
        }
        Action::SolidPrimitive { kind, x, y, z } => solid_primitive::run(&kind, [x, y, z]),
        Action::SolidWrap => solid_wrap::run(),
        Action::SolidPolygon {
            offset,
            depth,
            points,
            validate,
        } => solid_primitive::run_polygon(offset, depth, points.as_deref(), validate),
        Action::PlaceFaces => native::place_faces::run(io::stdin().lock(), io::stdout().lock()),
        Action::FdgInfo { file } => {
            println!(
                "{}",
                serde_json::to_string(&native::fdg::Reader::open(&file)?.layers)?
            );
            Ok(())
        }
        Action::FdgLayer { file, index } => {
            native::fdg::Reader::open(&file)?.png(index, io::stdout().lock())
        }
        Action::GooInfo { file } => {
            println!(
                "{}",
                serde_json::to_string(&native::goo::Reader::open(&file)?.layers)?
            );
            Ok(())
        }
        Action::GooLayer { file, index } => {
            native::goo::Reader::open(&file)?.png(index, io::stdout().lock())
        }
        Action::LayerGeometry { file } => {
            println!(
                "{}",
                serde_json::to_string(&native::layer_diff::geometry(&file)?)?
            );
            Ok(())
        }
        Action::LayerCups { file } => {
            serde_json::to_writer(io::stdout().lock(), &native::layer_diff::cups(&file)?)?;
            Ok(())
        }
        Action::LayerAnalysis { file } => {
            serde_json::to_writer(io::stdout().lock(), &native::layer_diff::analyze(&file)?)?;
            Ok(())
        }
        Action::CtbParameters { file, index } => {
            serde_json::to_writer(
                io::stdout().lock(),
                &native::ctb::parameters::inspect(&file, index)?,
            )?;
            Ok(())
        }
        Action::EditCtbParameters {
            file,
            first,
            last,
            changes,
            output,
        } => native::ctb::parameters::save(&file, first, last, &changes, &output),
        Action::CtbInfo { file } => {
            println!(
                "{}",
                serde_json::to_string(&native::ctb::Reader::open(&file)?.layers)?
            );
            Ok(())
        }
        Action::EditLayer {
            file,
            index,
            mask,
            output,
        } => native::mask_edit::save(&file, index, &mask, &output),
        Action::RemoveLayerIslands { file, output } => {
            let report = native::mask_edit::remove_islands(&file, &output)?;
            serde_json::to_writer(io::stdout().lock(), &report)?;
            Ok(())
        }
        Action::RemoveLayerIsland { file, index, signature, output } => {
            let report = native::mask_edit::remove_selected_island(&file, index, &signature, &output)?;
            serde_json::to_writer(io::stdout().lock(), &report)?;
            Ok(())
        }
        Action::CtbLayer { file, index } => {
            native::ctb::Reader::open(&file)?.png(index, io::stdout().lock())
        }
        Action::LayerDiff { file, index } => {
            native::layer_diff::run(&file, index, io::stdout().lock())
        }
        Action::LayerPreview {
            file,
            index,
            difference,
            threshold,
        } => native::layer_inspect::run(&file, index, difference, threshold, io::stdout().lock()),
        Action::LayerBinary {
            file,
            index,
            threshold,
        } => native::layer_diff::binary(&file, index, threshold, io::stdout().lock()),
        Action::LayerStack {
            file,
            start,
            end,
            mode,
            output,
            staging,
            max_size,
            delay_ms,
            threshold,
            xy_step,
        } => {
            if matches!(mode.as_str(), "gif" | "html" | "stl") {
                native::range_formats::export(
                    &file,
                    start,
                    end,
                    &mode,
                    &output,
                    staging,
                    native::range_formats::Options {
                        max_size,
                        delay_ms,
                        threshold,
                        xy_step,
                    },
                )
            } else if staging {
                native::layer_diff::stack_staged(&file, start, end, &mode, &output)
            } else {
                native::layer_diff::stack(&file, start, end, &mode, &output)
            }
        }
        Action::Discover { printer } => {
            serde_json::to_writer(io::stdout().lock(), &sdcp::discover(printer)?)?;
            Ok(())
        }
        Action::VerifyPrint { file, printer } => native::verify_print(&file, printer),
        Action::Upload {
            file,
            ip,
            printer,
            board_id,
            ..
        } => {
            ensure!(
                !printer.0.sdcp.is_empty(),
                "Для этой модели перенесите файл на принтер вручную"
            );
            native::verify_print(&file, printer)?;
            sdcp::transfer(&file, ip, printer, board_id.as_deref())
        }
    }
}
