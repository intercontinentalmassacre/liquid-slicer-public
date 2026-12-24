// SPDX-License-Identifier: AGPL-3.0-only
use super::{Raster, Segment};
use anyhow::{Result, ensure};
use i_overlay::{
    core::fill_rule::FillRule,
    float::simplify::SimplifyShape,
    mesh::float::{
        outline::offset::OutlineOffset,
        style::{LineJoin, OutlineStyle},
    },
};

#[derive(Default)]
pub(super) struct Compensation {
    normal: [f64; 2],
    bottom: [f64; 2],
    bottom_layers: u32,
    pixel_mm: [f64; 2],
}

impl Compensation {
    pub(super) fn offsets(&self, layer: u32) -> [f64; 2] {
        if layer < self.bottom_layers {
            self.bottom
        } else {
            self.normal
        }
    }
}

impl Raster {
    pub(in crate::native) fn set_compensation(
        &mut self,
        normal: [f64; 2],
        bottom: [Option<f64>; 2],
        bottom_layers: u32,
        pixel_mm: [f64; 2],
    ) -> Result<()> {
        let bottom = [
            bottom[0].unwrap_or(normal[0]),
            bottom[1].unwrap_or(normal[1]),
        ];
        ensure!(
            normal
                .iter()
                .chain(&bottom)
                .all(|v| (-5.0..=5.0).contains(v)),
            "Компенсация XY должна быть от −5 до 5 мм на сторону"
        );
        self.compensation = Compensation {
            normal,
            bottom,
            bottom_layers,
            pixel_mm,
        };
        Ok(())
    }

    pub(super) fn compensate(
        &self,
        source: &[Segment],
        [outer, hole]: [f64; 2],
        z: f64,
    ) -> Result<Vec<Segment>> {
        let [dx, dy] = self.compensation.pixel_mm;
        let mut tiles = Vec::new();
        self.scan_section(source, z, false, |left, right, low, high| {
            tiles.push(vec![
                [left[0] * dx, low * dy],
                [right[0] * dx, low * dy],
                [right[1] * dx, high * dy],
                [left[1] * dx, high * dy],
            ]);
        })?;
        if tiles.is_empty() {
            return Ok(Vec::new());
        }
        let style = OutlineStyle::new(outer)
            .inner_offset(-hole)
            .line_join(LineJoin::Round(0.1));
        let mut segments = Vec::new();
        for shape in tiles.simplify_shape(FillRule::NonZero) {
            // Offset each connected solid separately. A growing hole must not cut an island inside it.
            for contour in shape.outline(&style).into_iter().flatten() {
                let mut path = Vec::with_capacity(contour.len());
                for [x, y] in contour {
                    let (x, y) = (x / dx, y / dy);
                    let (w, h) = (f64::from(self.width), f64::from(self.height));
                    // Float-to-integer polygon conversion may shift an exact screen edge by microunits of a pixel.
                    ensure!(
                        x >= -1e-4 && x <= w + 1e-4 && y >= -1e-4 && y <= h + 1e-4,
                        "Компенсация XY выводит сечение за пределы экрана на Z {z:.3} мм"
                    );
                    path.push([x.clamp(0., w), y.clamp(0., h)]);
                }
                for (&a, &b) in path.iter().zip(path.iter().cycle().skip(1)) {
                    // Resolved contours share one model winding in the coverage sweep.
                    segments.push((a, b, 0));
                }
            }
        }
        Ok(segments)
    }
}
