use std::{collections::BTreeMap, fs::File, ops::Range};

use anyhow::{Result, ensure};

use super::{Face, Point, Resin, bounds, raft_mesh};

pub(super) type Root = (usize, (f64, f64, f64));

pub(super) fn unit(opts: &Resin, owner: usize) -> usize {
    opts.raft_units.get(owner).copied().unwrap_or(0)
}

pub(super) fn support_origin(opts: &Resin, faces: &[Face]) -> Point {
    // Raft measurement and final slicing must sample the same support roots
    // even when the model moves from the preview origin to a packed position.
    if opts.raft_units.is_empty() {
        [0.; 3]
    } else {
        bounds(faces)[0]
    }
}

pub(super) fn build(
    floor: f64,
    opts: &Resin,
    roots: &[Root],
    model: &[Face],
    parts: &[Range<usize>],
) -> Result<Vec<Face>> {
    let mut grouped = BTreeMap::<usize, Vec<_>>::new();
    for &(unit, root) in roots {
        grouped.entry(unit).or_default().push(root);
    }
    let mut footprints = Vec::<[[f64; 2]; 2]>::new();
    let mut faces = Vec::new();
    for (group, roots) in grouped {
        let group_model;
        let geometry = if opts.raft_units.is_empty() {
            model
        } else {
            group_model = parts
                .iter()
                .enumerate()
                .filter(|(owner, _)| unit(opts, *owner) == group)
                .flat_map(|(_, range)| model[range.clone()].iter().copied())
                .collect::<Vec<_>>();
            ensure!(!group_model.is_empty(), "Неизвестная группа подложки");
            group_model.as_slice()
        };
        let raft = raft_mesh(floor, opts, &roots, geometry);
        if !raft.is_empty() {
            let [[x0, y0, _], [x1, y1, _]] = bounds(&raft);
            let footprint = [[x0, y0], [x1, y1]];
            ensure!(
                opts.allow_raft_overlap
                    || opts.raft_report.is_some()
                    || footprints.iter().all(|other| (0..2)
                        .any(|i| footprint[1][i] <= other[0][i] + 0.0001
                            || other[1][i] <= footprint[0][i] + 0.0001)),
                "Пересекаются габариты подложек. Повторите раскладку или разрешите их пересечение."
            );
            footprints.push(footprint);
        }
        faces.extend(raft);
    }
    if let Some(path) = &opts.raft_report {
        serde_json::to_writer(File::create_new(path)?, &footprints)?;
    }
    Ok(faces)
}
