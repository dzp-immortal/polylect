//! Canvas geometry for the TUI (T24, PR20).
//!
//! The workshop shows three things on one Braille canvas: the pitch
//! curve, the energy envelope and the syllable boundaries. The canvas
//! has a fixed logical size (160x96 cells, 320x384 Braille dots) so a
//! curve that "ends too high" is visible without scrolling, and the
//! rendered picture is identical in tests and on a live terminal.

/// Logical canvas width in terminal cells.
pub const WIDTH: u16 = 160;
/// Logical canvas height in terminal cells.
pub const HEIGHT: u16 = 96;

/// Braille dots per cell, horizontally.
pub const DOTS_X: u16 = 2;
/// Braille dots per cell, vertically.
pub const DOTS_Y: u16 = 4;

/// Lowest pitch shown, in semitones from the speaker median.
pub const PITCH_MIN: f64 = -12.0;
/// Highest pitch shown, in semitones from the speaker median.
pub const PITCH_MAX: f64 = 12.0;

/// A point in canvas space, both axes in cells.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Point {
    /// Horizontal position in cells.
    pub x: f64,
    /// Vertical position in cells.
    pub y: f64,
}

/// Map a duration to a horizontal position.
///
/// `time` and `total` are in seconds. The curve always spans the full
/// width, so a short recording is not squeezed into a corner.
#[must_use]
pub fn x_for(time: f64, total: f64) -> f64 {
    if !total.is_finite() || total <= 0.0 {
        return 0.0;
    }
    (time / total).clamp(0.0, 1.0) * f64::from(WIDTH - 1)
}

/// Map a semitone value to a vertical position (0 is the top).
#[must_use]
pub fn y_for(semitones: f64) -> f64 {
    let clamped = semitones.clamp(PITCH_MIN, PITCH_MAX);
    let ratio = (PITCH_MAX - clamped) / (PITCH_MAX - PITCH_MIN);
    ratio * f64::from(HEIGHT - 1)
}

/// Map an energy value in `0..=1` to a vertical position.
#[must_use]
pub fn y_for_energy(energy: f64) -> f64 {
    let clamped = energy.clamp(0.0, 1.0);
    (1.0 - clamped) * f64::from(HEIGHT - 1)
}

/// Map a syllable boundary in seconds to a vertical line.
#[must_use]
pub fn boundary(time: f64, total: f64) -> f64 {
    x_for(time, total)
}

/// A pitch curve ready for the canvas.
#[derive(Debug, Clone, PartialEq)]
pub struct Curve {
    /// Points in cells, one per semitone sample.
    pub points: Vec<Point>,
    /// Gaps where the pitch was unvoiced.
    pub gaps: Vec<(usize, usize)>,
}

impl Curve {
    /// Build a curve from per-frame semitones.
    ///
    /// `None` frames become gaps; the returned points only cover voiced
    /// frames, so the renderer draws separate strokes instead of a line
    /// jumping over a pause.
    #[must_use]
    pub fn from_semitones(samples: &[Option<f64>], total: f64) -> Self {
        let mut points = Vec::with_capacity(samples.len());
        let mut gaps = Vec::new();
        let mut gap_start: Option<usize> = None;
        for (index, sample) in samples.iter().enumerate() {
            let time = if samples.len() <= 1 {
                0.0
            } else {
                total * index as f64 / (samples.len() - 1) as f64
            };
            match sample {
                Some(value) => {
                    if let Some(start) = gap_start.take() {
                        gaps.push((start, index));
                    }
                    points.push(Point {
                        x: x_for(time, total),
                        y: y_for(*value),
                    });
                }
                None => {
                    if gap_start.is_none() {
                        gap_start = Some(index);
                    }
                }
            }
        }
        if let Some(start) = gap_start {
            gaps.push((start, samples.len()));
        }
        Self { points, gaps }
    }

    /// Number of voiced points.
    #[must_use]
    pub fn len(&self) -> usize {
        self.points.len()
    }

    /// Whether the curve has no voiced points at all.
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.points.is_empty()
    }
}

/// A segment boundary line.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BoundaryLine {
    /// Horizontal position in cells.
    pub x: f64,
}

/// Boundaries from segment end times.
#[must_use]
pub fn boundaries(segments: &[(f64, f64)], total: f64) -> Vec<BoundaryLine> {
    let mut lines: Vec<BoundaryLine> = segments
        .iter()
        .map(|(_, end)| BoundaryLine {
            x: boundary(*end, total),
        })
        .collect();
    lines.sort_by(|left, right| left.x.total_cmp(&right.x));
    lines
}

/// An energy envelope point.
#[must_use]
pub fn energy_points(values: &[f64], total: f64) -> Vec<Point> {
    values
        .iter()
        .enumerate()
        .map(|(index, value)| {
            let time = if values.len() <= 1 {
                0.0
            } else {
                total * index as f64 / (values.len() - 1) as f64
            };
            Point {
                x: x_for(time, total),
                y: y_for_energy(*value),
            }
        })
        .collect()
}
