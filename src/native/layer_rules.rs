// SPDX-License-Identifier: AGPL-3.0-only
use super::exposure;
use crate::Resin;
use serde::Deserialize;

#[derive(Clone, Deserialize)]
#[serde(rename_all = "lowercase")]
enum Condition {
    Height,
    Area,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct LayerRule {
    kind: Condition,
    min: f64,
    max: f64,
    exposure: f64,
    rest: f64,
}

#[derive(Clone)]
pub(crate) struct Rules(Vec<LayerRule>);

impl Rules {
    pub(super) fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}

pub(crate) fn parse(json: &str) -> Result<Rules, String> {
    let rules: Vec<LayerRule> = serde_json::from_str(json).map_err(|e| e.to_string())?;
    for r in &rules {
        if r.min < 0.
            || r.min >= r.max
            || (matches!(r.kind, Condition::Area) && r.max > 100.)
            || !(1.0..=120.).contains(&r.exposure)
            || !(0.0..=120.).contains(&r.rest)
        {
            return Err("Проверьте границы диапазона, экспозицию и паузу слоя".into());
        }
    }
    Ok(Rules(rules))
}

pub(super) fn parameters(r: &Resin, index: u32, z: f64, percent: f64, wait: f64) -> (f64, f64) {
    if index >= u32::from(r.bottom_layers) + u32::from(r.transition_layers) {
        for rule in r.layer_rules.iter().flat_map(|list| &list.0) {
            let value = match rule.kind {
                Condition::Height => z,
                Condition::Area => percent,
            };
            if (rule.min..=rule.max).contains(&value) {
                return (rule.exposure, rule.rest);
            }
        }
    }
    (exposure(r, index), wait)
}
