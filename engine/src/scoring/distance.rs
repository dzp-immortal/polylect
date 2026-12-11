//! Distance: DTW and point diagnosis (PR10, HC-3).
//!
//! Two separate jobs, never interchangeable:
//!
//! * [`binary_match`] answers "is this the right category?" with a
//!   dynamic-time-warping distance against the template. It returns only
//!   a `bool`.
//! * [`point_diagnosis`] answers "where and which way?" with a
//!   time-normalised point-by-point difference per syllable. It returns
//!   `position` and `direction`, never a boolean.

/// Direction of a point deviation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Direction {
    /// Observed is above the target.
    Higher,
    /// Observed is below the target.
    Lower,
    /// No meaningful deviation.
    None,
}

/// One syllable's point diagnosis.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PointDiagnosis {
    /// Zero-based syllable index.
    pub position: usize,
    /// Which way the observed curve deviates.
    pub direction: Direction,
    /// Mean absolute deviation in semitones.
    pub magnitude: f64,
}

/// Errors from the distance layer.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DistanceError {
    /// One of the curves is empty.
    EmptyCurve,
    /// The number of syllables is zero.
    ZeroSyllables,
    /// A curve does not have `2 * syllables` points.
    CurveLength { syllables: usize, points: usize },
}

/// Dynamic-time-warping distance between two curves.
///
/// The result is the root-mean-square cell cost, so it is comparable
/// across curve lengths. The function returns only the distance; the
/// caller decides the threshold.
///
/// # Errors
///
/// Returns [`DistanceError::EmptyCurve`] for empty curves.
pub fn dtw_distance(observed: &[f64], expected: &[f64]) -> Result<f64, DistanceError> {
    if observed.is_empty() || expected.is_empty() {
        return Err(DistanceError::EmptyCurve);
    }
    let rows = observed.len() + 1;
    let columns = expected.len() + 1;
    let mut cost = vec![f64::INFINITY; rows * columns];
    cost[0] = 0.0;
    for row in 1..rows {
        for column in 1..columns {
            let difference = observed[row - 1] - expected[column - 1];
            let best = (cost[(row - 1) * columns + column - 1])
                .min(cost[(row - 1) * columns + column])
                .min(cost[row * columns + column - 1]);
            cost[row * columns + column] = difference * difference + best;
        }
    }
    Ok((cost[rows * columns - 1] / (observed.len() + expected.len()) as f64).sqrt())
}

/// Binary decision: does the observed curve match the expected one?
///
/// This is the **only** output allowed from DTW (HC-3). It never reports
/// where or which way.
#[must_use]
pub fn binary_match(observed: &[f64], expected: &[f64], threshold: f64) -> bool {
    match dtw_distance(observed, expected) {
        Ok(distance) => distance <= threshold,
        Err(_) => false,
    }
}

/// Point-by-point diagnosis per syllable.
///
/// Both curves must carry `2 * syllables` points (the template length
/// contract). Each syllable reports the mean signed deviation
/// (`direction`) and the mean absolute deviation (`magnitude`).
///
/// # Errors
///
/// Returns [`DistanceError`] for zero syllables or a wrong point count.
pub fn point_diagnosis(
    observed: &[f64],
    expected: &[f64],
    syllables: usize,
) -> Result<Vec<PointDiagnosis>, DistanceError> {
    if syllables == 0 {
        return Err(DistanceError::ZeroSyllables);
    }
    if observed.len() != syllables * 2 || expected.len() != syllables * 2 {
        return Err(DistanceError::CurveLength {
            syllables,
            points: observed.len().min(expected.len()),
        });
    }
    let mut out = Vec::with_capacity(syllables);
    for position in 0..syllables {
        let start = position * 2;
        let mut signed = 0.0;
        let mut absolute = 0.0;
        for offset in 0..2 {
            let difference = observed[start + offset] - expected[start + offset];
            signed += difference;
            absolute += difference.abs();
        }
        let signed = signed / 2.0;
        let magnitude = absolute / 2.0;
        let direction = if magnitude < 0.5 {
            Direction::None
        } else if signed > 0.0 {
            Direction::Higher
        } else {
            Direction::Lower
        };
        out.push(PointDiagnosis {
            position,
            direction,
            magnitude,
        });
    }
    Ok(out)
}
