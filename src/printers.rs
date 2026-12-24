// SPDX-License-Identifier: AGPL-3.0-only
use clap::builder::{PossibleValuesParser, TypedValueParser};
use serde::Deserialize;
use std::{collections::BTreeMap, sync::LazyLock};

#[derive(Debug, Deserialize)]
pub struct Lift {
    // Each pair gives the bottom-layer value followed by the normal-layer value.
    pub height: [f64; 2],
    pub speed: [f64; 2],
    pub retract: f64,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Format {
    #[default]
    Ctb,
    Goo,
    Fdg,
    #[serde(rename = "gktwo.ctb")]
    GkTwo,
}
impl Format {
    pub fn extension(self) -> &'static str {
        match self {
            Self::Ctb => "ctb",
            Self::Goo => "goo",
            Self::Fdg => "fdg",
            Self::GkTwo => "gktwo.ctb",
        }
    }
}

#[derive(Debug, Deserialize)]
pub struct Machine {
    pub name: String,
    #[serde(default)]
    pub format: Format,
    #[serde(default)]
    pub dual_format: bool,
    pub ctb_version: Option<u8>,
    pub bed: [f64; 3],
    pub pixels: [u32; 2],
    pub mirror: [bool; 2],
    pub lift: Option<Lift>,
    pub before: [f64; 2],
    pub after: [f64; 2],
    #[serde(default)]
    pub sdcp: Vec<String>,
    pub sdcp_version: Option<u8>,
}

static MACHINES: LazyLock<BTreeMap<String, Machine>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../desktop/printers.json"))
        .expect("bundled printer profiles")
});

#[derive(Clone, Copy, Debug)]
pub struct Printer(pub &'static Machine);

pub fn parser() -> impl TypedValueParser<Value = Printer> {
    PossibleValuesParser::new(MACHINES.keys().map(String::as_str))
        .map(|name| Printer(&MACHINES[&name]))
}

impl Printer {
    pub fn spec(self) -> (&'static str, [f64; 3], [u32; 2]) {
        (&self.0.name, self.0.bed, self.0.pixels)
    }

    pub fn motion(self, bottom: bool, layer_height: f64) -> (f64, f64, f64) {
        match &self.0.lift {
            Some(lift) => {
                let index = usize::from(!bottom);
                (lift.height[index], lift.speed[index], lift.retract)
            }
            None => (layer_height, 0.05, 0.05),
        }
    }
}

pub(super) fn machine_has_lift(name: &str) -> Option<bool> {
    MACHINES.values().find(|m| m.name.eq_ignore_ascii_case(name)).map(|m| m.lift.is_some())
}
