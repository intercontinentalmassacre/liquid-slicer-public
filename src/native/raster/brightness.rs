// SPDX-License-Identifier: AGPL-3.0-only
use super::{Raster, SHARED, Segment, Span};
use crate::Resin;
use anyhow::{Result, ensure};
use std::collections::BTreeMap;

impl Raster {
    fn transition(&self, layer: u32) -> (u32, u32) {
        let (base, transition) = self.dose_layers;
        let intervals = u32::from(transition) + 1;
        let step = layer.saturating_add(1).saturating_sub(u32::from(base));
        (step.min(intervals), intervals)
    }

    fn brightness(&self, owner: usize, layer: u32) -> u16 {
        self.dose.get(owner).map_or(10_000, |&[bottom, normal]| {
            let (step, intervals) = self.transition(layer);
            ((u32::from(bottom) * (intervals - step) + u32::from(normal) * step + intervals / 2)
                / intervals) as u16
        })
    }

    fn requested_exposure(&self, r: &Resin, owner: usize, layer: u32, nominal: f64) -> f64 {
        let Some(dose) = self.model_doses.get(owner).and_then(Option::as_ref) else {
            return nominal;
        };
        let (step, intervals) = self.transition(layer);
        if step == 0 {
            dose.bottom_exposure.unwrap_or(nominal)
        } else if step == intervals {
            dose.normal_exposure.unwrap_or(nominal)
        } else {
            let bottom = dose.bottom_exposure.unwrap_or(r.bottom);
            let normal = dose.normal_exposure.unwrap_or(r.normal);
            bottom + (normal - bottom) * f64::from(step) / f64::from(intervals)
        }
    }

    pub(super) fn part_masks(
        &mut self,
        segments: Vec<Segment>,
        z: f64,
        layer: u32,
    ) -> Result<Vec<Span>> {
        let mut groups = BTreeMap::<u16, Vec<Segment>>::new();
        let mut shared = Vec::new();
        for segment in segments {
            let owner = self.owners[segment.2];
            if owner == SHARED {
                shared.push(segment);
            } else {
                groups
                    .entry(self.brightness(owner, layer))
                    .or_default()
                    .push(segment);
            }
        }
        let masks = groups
            .into_iter()
            .map(|(brightness, mut group)| {
                group.extend_from_slice(&shared);
                Ok((
                    self.render_mask(group, z, layer, &self.edge_intensity)?,
                    brightness,
                ))
            })
            .collect::<Result<Vec<_>>>()?;
        let (spans, coverage) = merge_masks(
            self.width,
            masks.iter().map(|(mask, shade)| (mask.as_slice(), *shade)),
        );
        self.layer_coverage = coverage;
        Ok(spans)
    }

    pub(in crate::native) fn ctb_spans(
        &mut self,
        z: f64,
        layer: u32,
        r: &Resin,
        parameters: impl FnOnce(f64) -> (f64, f64),
    ) -> Result<(Vec<Span>, f64, f64)> {
        if self.model_doses.is_empty() {
            let spans = self.spans(z, layer)?;
            let (exposure, wait) = parameters(self.area_percent);
            return Ok((spans, exposure, wait));
        }
        // Identical optical parameters can share one raster pass. Requesting
        // distinct exposures or gamma requires separate masks up to the merge.
        let mut groups = BTreeMap::<[u64; 4], (usize, Vec<Segment>)>::new();
        let mut shared = Vec::new();
        for segment in self.section_segments(z)? {
            let owner = self.owners[segment.2];
            if owner == SHARED {
                shared.push(segment);
            } else {
                let encode = |value: Option<f64>| value.map_or(u64::MAX, f64::to_bits);
                let dose = self.model_doses.get(owner).and_then(Option::as_ref);
                let key = [
                    u64::from(self.brightness(owner, layer)),
                    encode(dose.and_then(|d| d.bottom_exposure)),
                    encode(dose.and_then(|d| d.normal_exposure)),
                    encode(dose.and_then(|d| d.gamma)),
                ];
                groups
                    .entry(key)
                    .or_insert_with(|| (owner, Vec::new()))
                    .1
                    .push(segment);
            }
        }
        let mut masks = Vec::new();
        for (owner, mut group) in groups.into_values() {
            group.extend_from_slice(&shared);
            let local_gamma = self
                .model_doses
                .get(owner)
                .and_then(Option::as_ref)
                .and_then(|dose| dose.gamma)
                .map(Self::gamma_table);
            let mask = self.render_mask(
                group,
                z,
                layer,
                local_gamma.as_ref().unwrap_or(&self.edge_intensity),
            )?;
            if !mask.is_empty() {
                masks.push((owner, mask, self.brightness(owner, layer)));
            }
        }
        let percent = if r
            .layer_rules
            .as_ref()
            .is_some_and(|rules| !rules.is_empty())
        {
            let (union, _) = merge_masks(
                self.width,
                masks
                    .iter()
                    .map(|(_, mask, shade)| (mask.as_slice(), *shade)),
            );
            self.measure_area(&union)
        } else {
            0.
        };
        let (nominal, wait) = parameters(percent);
        let doses: Vec<_> = masks
            .iter()
            .map(|(owner, _, _)| self.requested_exposure(r, *owner, layer, nominal))
            .collect();
        let exposure = doses.iter().copied().reduce(f64::max).unwrap_or(nominal);
        let mut scaled = Vec::with_capacity(masks.len());
        for ((_, mask, brightness), dose) in masks.iter().zip(doses) {
            let scaled_brightness = (f64::from(*brightness) * (dose / exposure)).round() as u16;
            ensure!(
                mask.iter()
                    .any(|&(_, _, gray)| shade(gray, scaled_brightness) != 0),
                "Доза одной из моделей на слое {} ниже минимальной яркости CTB",
                layer + 1
            );
            scaled.push((mask.as_slice(), scaled_brightness));
        }
        let (spans, coverage) = merge_masks(self.width, scaled.into_iter());
        self.layer_coverage = coverage;
        Ok((self.finish_mask(spans, z), exposure, wait))
    }
}

fn shade(grey: u8, brightness: u16) -> u8 {
    ((u32::from(grey) * u32::from(brightness) + 5000) / 10_000) as u8
}

fn merge_masks<'a>(
    width: u32,
    mut masks: impl ExactSizeIterator<Item = (&'a [Span], u16)>,
) -> (Vec<Span>, u64) {
    if masks.len() == 1 {
        let (mask, brightness) = masks.next().unwrap();
        let spans = mask
            .iter()
            .filter_map(|&(a, b, grey)| {
                let grey = shade(grey, brightness);
                (grey > 0).then_some((a, b, grey))
            })
            .collect();
        return (spans, super::intensity_sum(mask));
    }
    let mut events = Vec::new();
    for (mask, brightness) in masks {
        for &(start, end, grey) in mask {
            let levels = [grey, shade(grey, brightness)];
            events.push((start, levels, true));
            events.push((end, levels, false));
        }
    }
    // At overlapping pixels the brighter exposed mask wins.
    events.sort_unstable_by_key(|event| event.0);
    let mut result: Vec<Span> = Vec::new();
    let mut coverage = 0;
    let mut active = [[0usize; 128]; 2];
    let mut highest = [0u8; 2];
    let mut previous = 0;
    for (x, levels, entering) in events {
        coverage += u64::from(x - previous) * u64::from(highest[0]);
        let level = highest[1];
        if x > previous && level > 0 {
            if let Some(last) = result
                .last_mut()
                .filter(|s| s.1 == previous && s.2 == level && s.0 / width == previous / width)
            {
                last.1 = x;
            } else {
                result.push((previous, x, level));
            }
        }
        previous = x;
        for (i, grey) in levels.into_iter().enumerate() {
            if entering {
                active[i][grey as usize] += 1;
                highest[i] = highest[i].max(grey);
            } else {
                active[i][grey as usize] -= 1;
                while highest[i] > 0 && active[i][highest[i] as usize] == 0 {
                    highest[i] -= 1;
                }
            }
        }
    }
    (result, coverage)
}
