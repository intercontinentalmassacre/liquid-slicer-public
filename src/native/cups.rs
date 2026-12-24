// SPDX-License-Identifier: AGPL-3.0-only
//! Online topology of unexposed voxels. Four neighbours within a layer and exact
//! pixel overlap between layers define connectivity (six neighbours in 3-D).
//! The plate seals the first layer. Only mask edges supply outside connectivity;
//! all previously printed void paths remain connected, even after a split.
//! Memory is two layers of runs plus active candidates and at most 1000 retained
//! merge origins and 1000 completed diagnostics. Transient noise is recycled.
//! Based on Encrust's layer-by-layer exterior connectivity analysis (AGPL-3.0-only,
//! Encrust contributors). See THIRD_PARTY.md for the upstream revision.
use serde::Serialize;

const MIN_PEAK_PIXELS: u64 = 4;
const MAX_DETAILS: usize = 1000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Sealed,
    Vented,
    Closed,
    Merged,
}

#[derive(Debug, Clone, Serialize)]
pub struct Cup {
    pub id: u64,
    pub first_sealed_layer: u32,
    pub last_sealed_layer: u32,
    pub first_vent_layer: Option<u32>,
    /// First layer with no remaining void frontier, not a drainage opening.
    pub closed_layer: Option<u32>,
    pub status: Status,
    pub merged_into: Option<u64>,
    pub peak_layer: u32,
    pub peak_pixels: u64,
    /// Integral of area in pixels over layers, not physical volume. After a
    /// merge new area belongs to the surviving ID; sum histories for totals.
    pub volume_pixels_layers: u64,
    /// Bounding box at the first sealed layer, with exclusive right/bottom.
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
}
#[derive(Debug, Default, Serialize)]
pub struct Report {
    /// Significant origins, including distinct cavities that join later.
    pub count: u64,
    pub cups: Vec<Cup>,
    pub truncated: bool,
}
#[derive(Clone, Copy)]
struct Run {
    y: u32,
    a: u32,
    b: u32,
    component: usize,
}
#[derive(Default)]
struct Component {
    outside: bool,
    histories: Vec<usize>,
}
struct LayerComponent {
    component: Component,
    area: u64,
    bounds: (u32, u32, u32, u32),
}
#[derive(Default)]
pub struct Detector {
    previous: Vec<Run>,
    current: Vec<Run>,
    parent: Vec<usize>,
    components: Vec<Component>,
    layer: u32,
    dimensions: Option<(u32, u32)>,
    pub report: Report,
    records: Vec<Option<Cup>>,
    free: Vec<usize>,
    next_id: u64,
    retained_origins: usize,
}
fn root(p: &mut [usize], mut n: usize) -> usize {
    while p[n] != n {
        p[n] = p[p[n]];
        n = p[n];
    }
    n
}
fn join(p: &mut [usize], a: usize, b: usize) {
    if p[a] == p[b] {
        return;
    }
    let (a, b) = (root(p, a), root(p, b));
    if a != b {
        p[a.max(b)] = a.min(b);
    }
}
/// Join overlapping runs from two sorted row partitions in linear time.
fn overlaps(a: &[Run], b: &[Run], row_offset: u32, mut f: impl FnMut(usize, usize)) {
    let (mut i, mut j) = (0, 0);
    while i < a.len() && j < b.len() {
        if a[i].y + row_offset < b[j].y {
            i += 1;
            continue;
        }
        if b[j].y < a[i].y + row_offset {
            j += 1;
            continue;
        }
        if a[i].a < b[j].b && b[j].a < a[i].b {
            f(i, j);
        }
        let right = a[i].b;
        let other_right = b[j].b;
        // Runs ending at the same coordinate cannot overlap either next run.
        i += usize::from(right <= other_right);
        j += usize::from(other_right <= right);
    }
}
impl Detector {
    /// Sorted, nonoverlapping half-open flat lit spans, seven-bit grey. Runs
    /// may cross rows. Dimensions must remain fixed and offsets fit u32.
    pub fn observe(&mut self, spans: &[(u32, u32, u8)], width: u32, height: u32) {
        assert!(width > 0 && height > 0 && width.checked_mul(height).is_some());
        if let Some(d) = self.dimensions {
            assert_eq!(d, (width, height));
        }
        self.dimensions = Some((width, height));
        self.layer += 1;
        let limit = width * height;
        let runs = &mut self.current;
        runs.clear();
        let mut gap = |mut start: u32, end: u32| {
            while start < end {
                let y = start / width;
                let row_end = end.min((y + 1) * width);
                runs.push(Run {
                    y,
                    a: start % width,
                    b: row_end - y * width,
                    component: 0,
                });
                start = row_end;
            }
        };
        let mut last_lit = 0;
        for &(a, b, grey) in spans {
            if grey >= 64 && a < b {
                debug_assert!(a >= last_lit && b <= limit);
                gap(last_lit, a);
                last_lit = b;
            }
        }
        gap(last_lit, limit);
        let n = runs.len();
        let parent = &mut self.parent;
        parent.clear();
        parent.extend(0..n + self.components.len());
        overlaps(runs, runs, 1, |i, j| join(parent, i, j));
        overlaps(runs, &self.previous, 0, |i, j| {
            join(parent, i, n + self.previous[j].component)
        });
        // Every parent points to a smaller index or to itself. Compact in
        // index order to preserve component order and resolve already mapped
        // parents without walking trees. Roots with current runs come first.
        let mut groups = Vec::new();
        for i in 0..parent.len() {
            let p = parent[i];
            parent[i] = if p == i {
                let id = groups.len();
                groups.push(LayerComponent {
                    component: Component::default(),
                    area: 0,
                    bounds: (u32::MAX, u32::MAX, 0, 0),
                });
                id
            } else {
                parent[p]
            };
        }
        for (i, c) in self.components.iter_mut().enumerate() {
            let component = &mut groups[parent[n + i]].component;
            component.outside |= c.outside;
            component.histories.append(&mut c.histories);
        }
        for (run, &id) in runs.iter_mut().zip(parent.iter()) {
            run.component = id;
            let group = &mut groups[id];
            group.component.outside |=
                run.a == 0 || run.b == width || run.y == 0 || run.y + 1 == height;
            if group.component.outside {
                // For exterior groups, only the presence of a frontier matters.
                group.area = 1;
                continue;
            }
            group.area += u64::from(run.b - run.a);
            let b = &mut group.bounds;
            b.0 = b.0.min(run.a);
            b.1 = b.1.min(run.y);
            b.2 = b.2.max(run.b);
            b.3 = b.3.max(run.y + 1);
        }
        let mut next = Vec::new();
        for LayerComponent {
            component: mut c,
            area,
            bounds,
        } in groups
        {
            c.histories
                .sort_unstable_by_key(|&id| self.records[id].as_ref().unwrap().id);
            c.histories.dedup();
            if area == 0 || c.outside {
                for &id in &c.histories {
                    let cup = self.records[id].as_mut().unwrap();
                    if c.outside {
                        cup.first_vent_layer = Some(self.layer);
                        cup.status = Status::Vented;
                    } else {
                        cup.closed_layer = Some(self.layer);
                        cup.status = Status::Closed;
                    }
                }
                for id in c.histories.drain(..) {
                    self.complete(id);
                }
            } else {
                if c.histories.is_empty() {
                    let id = self.free.pop().unwrap_or_else(|| {
                        self.records.push(None);
                        self.records.len() - 1
                    });
                    let (x, y, right, bottom) = bounds;
                    self.records[id] = Some(Cup {
                        id: self.next_id,
                        first_sealed_layer: self.layer,
                        last_sealed_layer: self.layer,
                        first_vent_layer: None,
                        closed_layer: None,
                        status: Status::Sealed,
                        merged_into: None,
                        peak_layer: self.layer,
                        peak_pixels: 0,
                        volume_pixels_layers: 0,
                        x,
                        y,
                        width: right - x,
                        height: bottom - y,
                    });
                    self.next_id += 1;
                    c.histories.push(id);
                }
                let survivor = c.histories[0];
                let survivor_id = self.records[survivor].as_ref().unwrap().id;
                c.histories.retain(|&id| {
                    if id == survivor || self.records[id].as_ref().unwrap().merged_into.is_some() {
                        return true;
                    }
                    if self.records[id].as_ref().unwrap().peak_pixels < MIN_PEAK_PIXELS
                        || self.retained_origins >= MAX_DETAILS
                    {
                        if self.records[id].as_ref().unwrap().peak_pixels >= MIN_PEAK_PIXELS {
                            self.report.count += 1;
                            self.report.truncated = true;
                        }
                        self.records[id] = None;
                        self.free.push(id);
                        return false;
                    }
                    self.retained_origins += 1;
                    true
                });
                for &id in &c.histories {
                    let cup = self.records[id].as_mut().unwrap();
                    cup.last_sealed_layer = self.layer;
                    if id != survivor && cup.merged_into.is_none() {
                        cup.merged_into = Some(survivor_id);
                        cup.status = Status::Merged;
                    }
                }
                let cup = self.records[survivor].as_mut().unwrap();
                cup.volume_pixels_layers += area;
                if area > cup.peak_pixels {
                    cup.peak_pixels = area;
                    cup.peak_layer = self.layer;
                }
            }
            if area > 0 {
                next.push(c);
            }
        }
        std::mem::swap(&mut self.current, &mut self.previous);
        self.components = next;
    }
    fn complete(&mut self, id: usize) {
        let cup = self.records[id].take().unwrap();
        self.free.push(id);
        if cup.merged_into.is_some() {
            self.retained_origins -= 1;
        }
        if cup.peak_pixels < MIN_PEAK_PIXELS {
            return;
        }
        self.report.count += 1;
        if self.report.cups.len() < MAX_DETAILS {
            self.report.cups.push(cup);
        } else {
            self.report.truncated = true;
        }
    }
    /// End-of-stack leaves active voids sealed. It does not invent a top vent
    /// or mark an unfinished frontier as capped. Only peak >=4px is published;
    /// even one sealed exposure is significant. Count includes all omitted significant origins.
    pub fn finish(mut self) -> Report {
        let components = std::mem::take(&mut self.components);
        for c in components {
            for id in c.histories {
                self.complete(id);
            }
        }
        self.report.cups.sort_unstable_by_key(|c| c.id);
        self.report
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn mask(rows: &[&str]) -> Vec<(u32, u32, u8)> {
        let mut spans = Vec::new();
        let mut i = 0;
        for row in rows {
            for b in row.bytes() {
                if b == b'#' {
                    spans.push((i, i + 1, 127));
                }
                i += 1;
            }
        }
        spans
    }
    fn feed(d: &mut Detector, rows: &[&str]) {
        d.observe(&mask(rows), rows[0].len() as u32, rows.len() as u32);
    }
    const RING: &[&str] = &["#####", "#...#", "#...#", "#...#", "#####"];
    #[test]
    fn plate_seals_first_layer_and_end_is_not_a_vent() {
        let mut d = Detector::default();
        feed(&mut d, RING);
        feed(&mut d, RING);
        let r = d.finish();
        assert_eq!(r.count, 1);
        let c = &r.cups[0];
        assert_eq!((c.first_sealed_layer, c.last_sealed_layer), (1, 2));
        assert_eq!(c.status, Status::Sealed);
        assert_eq!(c.first_vent_layer, None);
        assert_eq!(c.volume_pixels_layers, 18);
        assert_eq!((c.x, c.y, c.width, c.height), (1, 1, 3, 3));
    }
    #[test]
    fn early_vent_stays_open_after_channel_disappears() {
        let mut d = Detector::default();
        feed(&mut d, &["##.##", "#...#", "#...#", "#...#", "#####"]);
        feed(&mut d, RING);
        feed(&mut d, RING);
        assert!(d.finish().cups.is_empty());
    }
    #[test]
    fn late_vent_and_solid_cap_are_distinct() {
        let mut d = Detector::default();
        feed(&mut d, RING);
        feed(&mut d, &["##.##", "#...#", "#...#", "#...#", "#####"]);
        let r = d.finish();
        let c = &r.cups[0];
        assert_eq!(c.first_vent_layer, Some(2));
        assert_eq!(c.last_sealed_layer, 1);
        assert_eq!(c.closed_layer, None);
        assert_eq!(c.status, Status::Vented);
        let mut d = Detector::default();
        feed(&mut d, RING);
        feed(&mut d, &["#####"; 5]);
        let r = d.finish();
        assert_eq!(r.cups[0].closed_layer, Some(2));
        assert_eq!(r.cups[0].status, Status::Closed);
        assert_eq!(r.cups[0].first_vent_layer, None);
    }
    #[test]
    fn solid_floor_starts_a_new_blind_pocket() {
        let mut d = Detector::default();
        feed(&mut d, &["....."; 5]);
        feed(&mut d, &["#####"; 5]);
        feed(&mut d, RING);
        let r = d.finish();
        assert_eq!(r.cups[0].first_sealed_layer, 3);
    }
    #[test]
    fn split_stays_one_connected_cavity_and_vents_both_branches() {
        let mut d = Detector::default();
        feed(&mut d, RING);
        feed(&mut d, &["#####", "#.#.#", "#.#.#", "#.#.#", "#####"]);
        assert_eq!(d.records.iter().flatten().count(), 1);
        feed(&mut d, &["#.###", "#.#.#", "#.#.#", "#.#.#", "#####"]);
        let r = d.finish();
        assert_eq!(r.cups.len(), 1);
        assert_eq!(r.cups[0].first_vent_layer, Some(3));
    }
    #[test]
    fn merge_preserves_origins_and_propagates_later_vent() {
        let mut d = Detector::default();
        feed(
            &mut d,
            &["#######", "#..#..#", "#..#..#", "#..#..#", "#######"],
        );
        assert_eq!(d.records.iter().flatten().count(), 2);
        feed(
            &mut d,
            &["#######", "#.....#", "#.....#", "#.....#", "#######"],
        );
        assert_eq!(d.records[1].as_ref().unwrap().merged_into, Some(0));
        feed(
            &mut d,
            &["###.###", "#.....#", "#.....#", "#.....#", "#######"],
        );
        let r = d.finish();
        assert_eq!(r.count, 2);
        assert!(
            r.cups
                .iter()
                .all(|c| c.first_vent_layer == Some(3) && c.status == Status::Vented)
        );
    }
    #[test]
    fn diagonal_contact_is_not_a_channel_and_single_pixel_noise_is_discarded() {
        let mut d = Detector::default();
        feed(&mut d, &[".##", "#.#", "###"]);
        let r = d.finish();
        assert!(r.cups.is_empty());
        assert_eq!(r.count, 0);
    }
    #[test]
    fn transient_noise_does_not_consume_diagnostic_capacity() {
        let mut d = Detector::default();
        for _ in 0..2000 {
            feed(&mut d, &["#####", "#####", "##.##", "#####", "#####"]);
            feed(&mut d, &["#####"; 5]);
        }
        assert!(d.report.cups.is_empty());
        assert!(d.records.len() <= 1);
        feed(&mut d, RING);
        let r = d.finish();
        assert_eq!(r.count, 1);
        assert_eq!(r.cups.len(), 1);
        assert!(!r.truncated);
        assert_eq!(r.cups[0].first_sealed_layer, 4001);
    }
    #[test]
    fn diagnostic_limit_preserves_total_count() {
        let mut d = Detector::default();
        for _ in 0..1100 {
            feed(&mut d, RING);
            feed(&mut d, &["#####"; 5]);
        }
        assert!(d.records.len() <= 1);
        let r = d.finish();
        assert_eq!(r.count, 1100);
        assert_eq!(r.cups.len(), 1000);
        assert!(r.truncated);
    }
}

#[cfg(test)]
mod oracle_tests {
    use super::*;
    /// Independent dense six-neighbour flood of the entire printed prefix.
    /// Covers historical routes that leave and later re-enter the frontier.
    #[test]
    fn streaming_frontier_matches_dense_prefix_flood() {
        let mut seed = 71u64;
        for _ in 0..40 {
            let mut d = Detector::default();
            let mut solid = Vec::new();
            for z in 0..8usize {
                let mut spans = Vec::new();
                for i in 0..25usize {
                    seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
                    let lit = seed >> 62 != 0;
                    solid.push(lit);
                    if lit {
                        spans.push((i as u32, i as u32 + 1, 127));
                    }
                }
                d.observe(&spans, 5, 5);
                let mut outside = vec![false; solid.len()];
                let mut queue = std::collections::VecDeque::new();
                for i in 0..solid.len() {
                    let (x, y) = (i % 5, (i / 5) % 5);
                    if !solid[i] && (x == 0 || x == 4 || y == 0 || y == 4) {
                        outside[i] = true;
                        queue.push_back(i);
                    }
                }
                while let Some(i) = queue.pop_front() {
                    let (x, y, k) = (i % 5, (i / 5) % 5, i / 25);
                    let neighbours = [
                        (x > 0).then(|| i - 1),
                        (x < 4).then(|| i + 1),
                        (y > 0).then(|| i - 5),
                        (y < 4).then(|| i + 5),
                        (k > 0).then(|| i - 25),
                        (k < z).then(|| i + 25),
                    ];
                    for j in neighbours.into_iter().flatten() {
                        if !solid[j] && !outside[j] {
                            outside[j] = true;
                            queue.push_back(j);
                        }
                    }
                }
                for r in &d.previous {
                    for x in r.a..r.b {
                        let i = z * 25 + r.y as usize * 5 + x as usize;
                        assert_eq!(
                            d.components[r.component].outside, outside[i],
                            "layer {z} at {x},{}",
                            r.y
                        );
                    }
                }
            }
        }
    }
}
