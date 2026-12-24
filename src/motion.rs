// SPDX-License-Identifier: AGPL-3.0-only
use crate::{Printer, printers::Format};
use anyhow::{Result, ensure};
use serde::Deserialize;

#[derive(Clone, Copy, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Cycle {
    pub height: f64,
    pub speed: f64,
    pub retract: f64,
    #[serde(default)]
    pub height2: f64,
    #[serde(default)]
    pub speed2: f64,
    #[serde(default)]
    pub return2: f64,
    #[serde(default)]
    pub retract2: f64,
    #[serde(default)]
    pub after_cure: f64,
    #[serde(default)]
    pub after_lift: f64,
}

impl Cycle {
    pub fn total(self) -> f64 {
        self.height + self.height2
    }
    pub fn travel(self) -> f64 {
        let seconds = |distance, speed| {
            if distance > 0. {
                60. * distance / speed
            } else {
                0.
            }
        };
        seconds(self.height, self.speed)
            + seconds(self.height2, self.speed2)
            + seconds(self.total() - self.return2, self.retract)
            + seconds(self.return2, self.retract2)
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct Cycles([Cycle; 2]); // bottom, normal

pub fn parse(s: &str) -> Result<Cycles, String> {
    let c: Cycles = serde_json::from_str(s).map_err(|e| e.to_string())?;
    for v in c.0 {
        if !(0.01..=100.).contains(&v.height)
            || !(0.01..=2000.).contains(&v.speed)
            || !(0.01..=2000.).contains(&v.retract)
            || !(0.0..=100.).contains(&v.height2)
            || !(0.0..=v.total()).contains(&v.return2)
            || [(v.height2, v.speed2), (v.return2, v.retract2)]
                .iter()
                .any(|&(d, s)| !(0.0..=2000.).contains(&s) || (d > 0. && s < 0.01))
            || [v.after_cure, v.after_lift]
                .iter()
                .any(|x| !(0.0..=120.).contains(x))
        {
            return Err("Проверьте ход, скорости и паузы платформы".into());
        }
    }
    Ok(c)
}

pub fn cycles(r: &crate::Resin, printer: Printer) -> Result<[Cycle; 2]> {
    if let Some(c) = &r.motion {
        ensure!(
            printer.0.lift.is_some(),
            "Движением этого принтера управляет прошивка"
        );
        if printer.0.format == Format::Fdg || printer.0.ctb_version == Some(3) {
            ensure!(
                c.0.iter().all(|v| v.height2 == 0.
                    && v.return2 == 0.
                    && v.after_lift == 0.
                    && v.after_cure == 0.),
                "Формат поддерживает одноэтапный ход с суммарной паузой"
            );
        }
        if printer.0.format == Format::Fdg {
            ensure!(
                c.0[0].retract == c.0[1].retract,
                "FDG использует общую скорость возврата"
            );
        }
        return Ok(c.0);
    }
    Ok([true, false].map(|bottom| {
        let (height, speed, retract) = printer.motion(bottom, r.layer);
        Cycle {
            height,
            speed,
            retract,
            height2: 0.,
            speed2: 0.,
            return2: 0.,
            retract2: 0.,
            after_cure: printer.0.after[usize::from(!bottom)],
            after_lift: 0.,
        }
    }))
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Adaptive {
    area: f64,
    extra_height: f64,
    speed_percent: f64,
}

pub fn parse_adaptive(s: &str) -> Result<Adaptive, String> {
    let v: Adaptive = serde_json::from_str(s).map_err(|e| e.to_string())?;
    if !(0.01..=100.).contains(&v.area)
        || !(0.01..=100.).contains(&v.extra_height)
        || !(1.0..=100.).contains(&v.speed_percent)
    {
        return Err("Проверьте площадь, дополнительный подъём и коэффициент скорости".into());
    }
    Ok(v)
}

pub fn validate_adaptive(r: &crate::Resin, printer: Printer) -> Result<()> {
    if let Some(a) = &r.adaptive_lift {
        ensure!(
            printer.0.lift.is_some()
                && printer.0.format != Format::Fdg
                && printer.0.ctb_version != Some(3),
            "Адаптивный подъём требует управления платформой и послойных параметров CTB v4 / GOO"
        );
        let base = cycles(r, printer)?[1];
        ensure!(
            base.height + a.extra_height <= 100. && base.speed * a.speed_percent / 100. >= 0.01,
            "Адаптивный цикл выходит за диапазон хода или скорости"
        );
    }
    Ok(())
}

pub fn layer_cycle(
    r: &crate::Resin,
    base: Cycle,
    bottom: bool,
    area: f64,
    z: f64,
    max_z: f64,
) -> Cycle {
    let mut cycle = base;
    if let Some(a) = &r.adaptive_lift
        && !bottom
    {
        let weight = (area / a.area).min(1.);
        // Limit the added lift to the remaining build height. Keep the machine's baseline cycle.
        cycle.height += (weight * a.extra_height).min((max_z - z - base.total()).max(0.));
        cycle.speed *= 1. - weight * (1. - a.speed_percent / 100.);
    }
    cycle
}
