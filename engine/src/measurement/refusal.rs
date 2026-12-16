//! Refusal gate (PR9, HC-11).
//!
//! When the signal cannot be judged, return `NotEvaluable` with a reason
//! and a concrete suggestion, and never emit another diagnosis.
//!
//! Four thresholds:
//!
//! * SNR below 15 dB;
//! * voiced frames below 30%;
//! * clipping above 1% of samples;
//! * duration off the expected value by more than 2.5x.
//!
//! A refusal is not a failure: it does not count toward mastery and does
//! not count toward the consecutive-failure counter (the caller checks
//! [`Refusal::counts_as_failure`]).

/// Minimum acceptable signal-to-noise ratio in dB (HC-11).
pub const MIN_SNR_DB: f64 = 15.0;
/// Minimum share of voiced frames (HC-11).
pub const MIN_VOICED_RATIO: f64 = 0.30;
/// Maximum share of clipped samples (HC-11).
pub const MAX_CLIPPING_RATIO: f64 = 0.01;
/// Maximum duration deviation as a factor of the expected duration (HC-11).
pub const MAX_DURATION_FACTOR: f64 = 2.5;
/// A sample at or beyond this magnitude counts as clipped.
pub const CLIP_LEVEL: f32 = 0.999;

/// Why the signal cannot be evaluated.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RefusalReason {
    /// `snr_db < MIN_SNR_DB`.
    LowSnr,
    /// Too few voiced frames.
    LowVoicedRatio,
    /// Too many clipped samples.
    Clipping,
    /// Duration outside the 2.5x band.
    Duration,
}

impl RefusalReason {
    /// A short, human-readable reason for the UI.
    #[must_use]
    pub fn label(self) -> &'static str {
        match self {
            Self::LowSnr => "声音太小或环境噪声太大",
            Self::LowVoicedRatio => "没有检测到稳定嗓音（耳语/气声无法测声调）",
            Self::Clipping => "录音过载削波",
            Self::Duration => "录音时长不合适",
        }
    }

    /// A concrete next action for the learner.
    #[must_use]
    pub fn suggestion(self) -> &'static str {
        match self {
            Self::LowSnr => "靠近麦克风 10–15 厘米、正常出声再录一次；仍失败就换到更安静的地方",
            Self::LowVoicedRatio => "请正常出声，不要耳语或气声；说完整个字再停",
            Self::Clipping => "离麦克风远一点或把输入音量调低，避免爆音",
            Self::Duration => "按提示的长度说：一个词不要拖长或截断",
        }
    }
}

/// The measured signal statistics the gate inspects.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SignalStats {
    /// Signal-to-noise ratio in dB.
    pub snr_db: f64,
    /// Share of frames that are voiced, `0..=1`.
    pub voiced_ratio: f64,
    /// Share of clipped samples, `0..=1`.
    pub clipping_ratio: f64,
    /// Actual duration in seconds.
    pub duration_s: f64,
    /// Expected duration in seconds.
    pub expected_s: f64,
}

/// The gate outcome.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Verdict {
    /// The signal can be evaluated.
    Evaluable,
    /// The signal cannot be judged.
    Refused(Refusal),
}

/// A refusal with everything the UI needs.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Refusal {
    /// Which threshold failed.
    pub reason: RefusalReason,
    /// The measured value that failed.
    pub measured: f64,
    /// The threshold it had to stay above/below.
    pub threshold: f64,
}

impl Refusal {
    /// A refusal never counts as a failed attempt (PR9).
    #[must_use]
    pub fn counts_as_failure(&self) -> bool {
        false
    }

    /// It never contributes to mastery either.
    #[must_use]
    pub fn counts_toward_mastery(&self) -> bool {
        false
    }
}

/// Run the four checks in HC-11 order.
///
/// The order matters: the first failing check is the one the learner is
/// told about, so the cheapest thing to fix comes first.
#[must_use]
pub fn gate(stats: SignalStats) -> Verdict {
    if stats.snr_db < MIN_SNR_DB {
        return refused(RefusalReason::LowSnr, stats.snr_db, MIN_SNR_DB);
    }
    if stats.voiced_ratio < MIN_VOICED_RATIO {
        return refused(
            RefusalReason::LowVoicedRatio,
            stats.voiced_ratio,
            MIN_VOICED_RATIO,
        );
    }
    if stats.clipping_ratio > MAX_CLIPPING_RATIO {
        return refused(
            RefusalReason::Clipping,
            stats.clipping_ratio,
            MAX_CLIPPING_RATIO,
        );
    }
    if duration_out_of_range(stats.duration_s, stats.expected_s) {
        return refused(
            RefusalReason::Duration,
            stats.duration_s,
            stats.expected_s * MAX_DURATION_FACTOR,
        );
    }
    Verdict::Evaluable
}

/// Whether the duration deviates from `expected` by more than the band.
#[must_use]
pub fn duration_out_of_range(actual_s: f64, expected_s: f64) -> bool {
    if expected_s <= 0.0 || actual_s <= 0.0 {
        return true;
    }
    let ratio = actual_s / expected_s;
    ratio > MAX_DURATION_FACTOR || ratio < 1.0 / MAX_DURATION_FACTOR
}

/// Compute the signal-to-noise ratio from frame energies.
///
/// The speech level is the top decile of frame energies and the noise
/// floor is the bottom decile. Using the top decile instead of the
/// median keeps fixed-length takes with leading/trailing silence
/// evaluable (a short word is often less than half of the take).
/// Returns `None` when there is no energy at all.
#[must_use]
pub fn snr_db(frame_energies: &[f64]) -> Option<f64> {
    if frame_energies.is_empty() {
        return None;
    }
    let mut sorted = frame_energies.to_vec();
    sorted.sort_by(f64::total_cmp);
    let noise = sorted[sorted.len() / 10].max(1e-12);
    let signal = sorted[(sorted.len() * 9) / 10].max(1e-12);
    if signal <= noise {
        return Some(0.0);
    }
    Some(10.0 * (signal / noise).log10())
}

/// Share of samples at or beyond [`CLIP_LEVEL`].
#[must_use]
pub fn clipping_ratio(samples: &[f32]) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let clipped = samples
        .iter()
        .filter(|sample| sample.abs() >= CLIP_LEVEL)
        .count();
    clipped as f64 / samples.len() as f64
}

fn refused(reason: RefusalReason, measured: f64, threshold: f64) -> Verdict {
    Verdict::Refused(Refusal {
        reason,
        measured,
        threshold,
    })
}
