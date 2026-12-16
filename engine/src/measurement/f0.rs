//! F0 extraction (PR5, HC-4).
//!
//! Pure DSP, no neural runtime (HC-6). Frame 25 ms, hop 10 ms, YIN-style
//! cumulative-mean-normalised difference with parabolic interpolation.
//!
//! Output is in relative semitones around the median of the voiced frames:
//!
//! ```text
//! st = 12 * log2(f / f_median)
//! ```
//!
//! The first [`TONE_ONSET_SKIP_MS`] of the recording are discarded before
//! measurement (HC-4), and a frame whose aperiodicity is above
//! [`MAX_APERIODICITY`] is reported as `None`. The voiced ratio is
//! measured over the span between the first and last voiced frame, so
//! fixed-length recordings with leading/trailing silence still work.
//! When fewer than [`MIN_VOICED_RATIO`] of that speech span is voiced
//! the whole utterance is unreliable and [`estimate`] returns `None`.

/// Analysis frame length in milliseconds (PR5).
pub const FRAME_MS: f64 = 25.0;
/// Frame hop in milliseconds (PR5).
pub const HOP_MS: f64 = 10.0;
/// The vowel onset that must be skipped (HC-4).
pub const TONE_ONSET_SKIP_MS: f64 = 30.0;
/// Lower F0 bound in Hz.
pub const MIN_F0_HZ: f64 = 60.0;
/// Upper F0 bound in Hz.
pub const MAX_F0_HZ: f64 = 500.0;
/// Yin aperiodicity threshold above which a frame is unvoiced.
pub const MAX_APERIODICITY: f64 = 0.3;
/// Minimum share of voiced frames before the utterance is usable (HC-11).
pub const MIN_VOICED_RATIO: f64 = 0.3;

/// A sample rate that cannot be used for this analysis.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UnsupportedSampleRate(pub u32);

/// One analysed frame.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Frame {
    /// Frame centre in milliseconds from the start of the *original* input.
    pub time_ms: f64,
    /// Relative pitch in semitones, or `None` when unvoiced.
    pub semitones: Option<f64>,
    /// Absolute pitch in Hz, or `None` when unvoiced.
    pub hz: Option<f64>,
}

/// The measured pitch track.
#[derive(Debug, Clone, PartialEq)]
pub struct PitchTrack {
    /// Median F0 in Hz over the voiced frames.
    pub median_hz: f64,
    /// Share of analysed frames that are voiced.
    pub voiced_ratio: f64,
    /// One entry per analysed frame, in time order.
    pub frames: Vec<Frame>,
}

impl PitchTrack {
    /// The semitone curve, one value per frame (`None` = unvoiced).
    #[must_use]
    pub fn semitones(&self) -> Vec<Option<f64>> {
        self.frames.iter().map(|frame| frame.semitones).collect()
    }
}

/// Errors that stop measurement entirely.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum F0Error {
    /// The sample rate is outside what the analyser supports.
    UnsupportedSampleRate(u32),
    /// The input is shorter than one analysis frame.
    TooShort,
}

/// Analyse `samples` (mono, in `sample_rate` Hz).
///
/// Returns `None` when the utterance is not usable: too few voiced
/// frames, or every frame below the aperiodicity threshold is unvoiced.
///
/// # Errors
///
/// Returns [`F0Error`] when the input cannot be analysed at all.
pub fn estimate(samples: &[f32], sample_rate: u32) -> Result<Option<PitchTrack>, F0Error> {
    if !(4_000..=96_000).contains(&sample_rate) {
        return Err(F0Error::UnsupportedSampleRate(sample_rate));
    }
    let rate = f64::from(sample_rate);
    let frame_len = ms_to_samples(FRAME_MS, rate);
    let hop = ms_to_samples(HOP_MS, rate);
    let skip = ms_to_samples(TONE_ONSET_SKIP_MS, rate);
    if samples.len() < skip + frame_len {
        return Err(F0Error::TooShort);
    }
    let min_lag = (rate / MAX_F0_HZ).floor().max(2.0) as usize;
    let max_lag = (rate / MIN_F0_HZ).ceil() as usize;
    let mut raw: Vec<Option<(f64, f64)>> = Vec::new();
    let mut start = skip;
    while start + frame_len <= samples.len() {
        let window = &samples[start..start + frame_len];
        raw.push(yin(window, rate, min_lag, max_lag));
        start += hop;
    }
    let good: Vec<(usize, f64)> = raw
        .iter()
        .enumerate()
        .filter_map(|(index, item)| match item {
            Some((hz, aper)) if *aper <= MAX_APERIODICITY => Some((index, *hz)),
            _ => None,
        })
        .collect();
    if good.len() < 2 {
        return Ok(None);
    }
    let first = good.first().map_or(0, |(index, _)| *index);
    let last = good.last().map_or(first, |(index, _)| *index);
    let span = last.saturating_sub(first) + 1;
    let voiced_ratio = ratio(good.len(), span.max(1));
    if voiced_ratio < MIN_VOICED_RATIO {
        return Ok(None);
    }
    let voiced: Vec<f64> = good.iter().map(|(_, hz)| *hz).collect();
    let median = median_hz(&voiced);
    if !median.is_finite() || median <= 0.0 {
        return Ok(None);
    }
    let frames = raw
        .iter()
        .enumerate()
        .map(|(index, item)| {
            let time_ms = (skip + index * hop) as f64 / rate * 1000.0;
            match item {
                Some((hz, aper)) if *aper <= MAX_APERIODICITY => Frame {
                    time_ms,
                    semitones: Some(12.0 * (hz / median).log2()),
                    hz: Some(*hz),
                },
                _ => Frame {
                    time_ms,
                    semitones: None,
                    hz: None,
                },
            }
        })
        .collect();
    Ok(Some(PitchTrack {
        median_hz: median,
        voiced_ratio,
        frames,
    }))
}

fn ms_to_samples(ms: f64, rate: f64) -> usize {
    (ms / 1000.0 * rate).round() as usize
}

fn ratio(part: usize, whole: usize) -> f64 {
    if whole == 0 {
        0.0
    } else {
        part as f64 / whole as f64
    }
}

fn median_hz(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let mid = sorted.len() / 2;
    if sorted.len() % 2 == 0 {
        (sorted[mid - 1] + sorted[mid]) / 2.0
    } else {
        sorted[mid]
    }
}

/// YIN on one window: returns `(f0_hz, aperiodicity)`.
fn yin(window: &[f32], sample_rate: f64, min_lag: usize, max_lag: usize) -> Option<(f64, f64)> {
    let len = window.len();
    let lag_max = max_lag.min(len / 2);
    if lag_max <= min_lag + 1 {
        return None;
    }
    let mut diff = vec![0.0f64; lag_max + 1];
    for lag in 1..=lag_max {
        let mut sum = 0.0f64;
        for index in 0..(len - lag) {
            let delta = f64::from(window[index]) - f64::from(window[index + lag]);
            sum += delta * delta;
        }
        diff[lag] = sum;
    }
    let mut cmnd = vec![1.0f64; lag_max + 1];
    let mut running = 0.0f64;
    for lag in 1..=lag_max {
        running += diff[lag];
        if running > 0.0 {
            cmnd[lag] = diff[lag] * lag as f64 / running;
        }
    }
    let threshold = 0.15;
    let mut candidate = None;
    let mut lag = min_lag;
    while lag <= lag_max {
        if cmnd[lag] < threshold {
            while lag < lag_max && cmnd[lag + 1] < cmnd[lag] {
                lag += 1;
            }
            candidate = Some(lag);
            break;
        }
        lag += 1;
    }
    let lag = candidate.unwrap_or_else(|| {
        let mut best = min_lag;
        for index in (min_lag + 1)..=lag_max {
            if cmnd[index] < cmnd[best] {
                best = index;
            }
        }
        best
    });
    let refined = parabolic(
        cmnd.get(lag - 1).copied().unwrap_or(1.0),
        cmnd[lag],
        cmnd.get(lag + 1).copied().unwrap_or(1.0),
    );
    let lag_f = lag as f64 + refined;
    if lag_f <= 0.0 {
        return None;
    }
    Some((sample_rate / lag_f, cmnd[lag]))
}

/// Parabolic interpolation offset in `[-0.5, 0.5]`.
fn parabolic(left: f64, middle: f64, right: f64) -> f64 {
    let denominator = left - 2.0 * middle + right;
    if denominator.abs() < f64::EPSILON {
        0.0
    } else {
        (0.5 * (left - right) / denominator).clamp(-0.5, 0.5)
    }
}
