//! Item queue: versioned FSRS for words, chunks, frames and scenarios (PR13).
//!
//! The item queue is independent of the skill queue. Only unprompted
//! `Test` attempts enter it; practice attempts with curves, subtitles,
//! glosses or models must never be written into a review grade (LC8).
//!
//! The algorithm is a pure, deterministic implementation of FSRS-5 with
//! the published default weights. Both `algorithm_version` and
//! `scheduler_version` are stored with every state so a later upgrade
//! can be compared against the learner's own log rather than assumed
//! better.
//!
//! When FSRS fits badly the caller may fall back to a Leitner box; see
//! [`LeitnerBox`].

use crate::policy::scheduler::{AttemptMode, SessionRules};

/// The FSRS algorithm version implemented here.
pub const ALGORITHM_VERSION: &str = "fsrs-5";
/// The scheduler version; bump when the policy around FSRS changes.
pub const SCHEDULER_VERSION: &str = "polylect-1";
/// Target retention default (B11: 0.70–0.97).
pub const DESIRED_RETENTION: f64 = 0.90;
/// FSRS-5 default weights (published defaults, not fitted to this project).
pub const DEFAULT_WEIGHTS: [f64; 19] = [
    0.402_55, 1.183_85, 3.173, 15.691_05, 7.194_9, 0.534_5, 1.460_4, 0.004_6, 1.545_75, 0.119_2,
    1.019_25, 1.939_5, 0.11, 0.296_05, 2.269_8, 0.231_5, 2.989_8, 0.516_55, 0.662_1,
];
/// Forgetting-curve decay used by FSRS-5.
pub const DECAY: f64 = -0.5;
/// Forgetting-curve factor `19/81`.
pub const FACTOR: f64 = 19.0 / 81.0;
/// Minimum stability in days.
pub const MIN_STABILITY: f64 = 0.1;
/// Maximum interval in days; keeps the arithmetic bounded.
pub const MAX_INTERVAL: f64 = 36_500.0;

/// A self-reported grade. Only these four values exist.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Grade {
    /// Complete failure to recall.
    Again = 1,
    /// Recalled with serious difficulty.
    Hard = 2,
    /// Recalled correctly.
    Good = 3,
    /// Recalled effortlessly.
    Easy = 4,
}

impl Grade {
    /// Build a grade from a `1..=4` value.
    #[must_use]
    pub fn from_rating(rating: u8) -> Option<Self> {
        match rating {
            1 => Some(Self::Again),
            2 => Some(Self::Hard),
            3 => Some(Self::Good),
            4 => Some(Self::Easy),
            _ => None,
        }
    }

    fn index(self) -> usize {
        self as usize
    }

    /// Signed offset from the `Good` grade; `-2..=1`.
    fn offset(self) -> f64 {
        f64::from(self as i8 - 3)
    }
}

/// Errors from the item scheduler.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ScheduleError {
    /// A practice attempt cannot be written into the item schedule.
    PracticeNotAllowed,
    /// The state belongs to another algorithm version.
    AlgorithmMismatch,
    /// A grade outside `1..=4`.
    BadGrade(u8),
}

/// The scheduling state of one item.
#[derive(Debug, Clone, PartialEq)]
pub struct ItemState {
    /// Item id, opaque to the engine.
    pub item: String,
    /// Stability in days.
    pub stability: f64,
    /// Difficulty in `1..=10`.
    pub difficulty: f64,
    /// Day of the last review.
    pub last_review_day: u32,
    /// Day the next review is due.
    pub due_day: u32,
    /// Number of successful reviews.
    pub reviews: u32,
    /// Number of times forgotten after being learned.
    pub lapses: u32,
    /// Algorithm identifier, e.g. `fsrs-5`.
    pub algorithm_version: String,
    /// Scheduler policy identifier.
    pub scheduler_version: String,
}

impl ItemState {
    /// A brand-new item, due immediately.
    #[must_use]
    pub fn new(item: impl Into<String>) -> Self {
        Self {
            item: item.into(),
            stability: 0.0,
            difficulty: 0.0,
            last_review_day: 0,
            due_day: 0,
            reviews: 0,
            lapses: 0,
            algorithm_version: ALGORITHM_VERSION.to_owned(),
            scheduler_version: SCHEDULER_VERSION.to_owned(),
        }
    }

    /// Whether the item is due on `day`.
    #[must_use]
    pub fn is_due(&self, day: u32) -> bool {
        self.due_day <= day
    }

    /// Elapsed days since the last review.
    #[must_use]
    pub fn elapsed_days(&self, day: u32) -> f64 {
        f64::from(day.saturating_sub(self.last_review_day))
    }

    /// The interval in days this state would schedule at the target
    /// retention.
    #[must_use]
    pub fn interval_days(&self, desired_retention: f64) -> f64 {
        interval(self.stability, desired_retention)
    }
}

/// Retrievability after `elapsed_days` at `stability` (FSRS-5).
#[must_use]
pub fn retrievability(elapsed_days: f64, stability: f64) -> f64 {
    if stability <= 0.0 {
        return 0.0;
    }
    (1.0 + FACTOR * elapsed_days.max(0.0) / stability).powf(DECAY)
}

/// Interval in days for a stability value at a target retention.
#[must_use]
pub fn interval(stability: f64, desired_retention: f64) -> f64 {
    let retention = desired_retention.clamp(0.70, 0.97);
    let days = stability / FACTOR * (retention.powf(1.0 / DECAY) - 1.0);
    days.clamp(1.0, MAX_INTERVAL)
}

fn initial_stability(grade: Grade) -> f64 {
    DEFAULT_WEIGHTS[grade.index() - 1].max(MIN_STABILITY)
}

fn initial_difficulty(grade: Grade) -> f64 {
    let value = DEFAULT_WEIGHTS[4] - grade.offset() * DEFAULT_WEIGHTS[5];
    value.clamp(1.0, 10.0)
}

fn next_difficulty(difficulty: f64, grade: Grade) -> f64 {
    let delta = -DEFAULT_WEIGHTS[6] * grade.offset();
    let value = difficulty + delta;
    let mean_reversion =
        DEFAULT_WEIGHTS[7] * initial_difficulty(Grade::Easy) + (1.0 - DEFAULT_WEIGHTS[7]) * value;
    mean_reversion.clamp(1.0, 10.0)
}

fn stability_after_recall(stability: f64, difficulty: f64, retention: f64, grade: Grade) -> f64 {
    let hard_penalty = if grade == Grade::Hard {
        DEFAULT_WEIGHTS[15]
    } else {
        1.0
    };
    let easy_bonus = if grade == Grade::Easy {
        DEFAULT_WEIGHTS[16]
    } else {
        1.0
    };
    let growth = (DEFAULT_WEIGHTS[8].exp())
        * (11.0 - difficulty)
        * stability.powf(-DEFAULT_WEIGHTS[9])
        * (((1.0 - retention) * DEFAULT_WEIGHTS[10]).exp() - 1.0)
        * hard_penalty
        * easy_bonus;
    (stability * (1.0 + growth)).max(MIN_STABILITY)
}

fn stability_after_forget(stability: f64, difficulty: f64, retention: f64) -> f64 {
    let value = DEFAULT_WEIGHTS[11]
        * difficulty.powf(-DEFAULT_WEIGHTS[12])
        * ((stability + 1.0).powf(DEFAULT_WEIGHTS[13]) - 1.0)
        * (((1.0 - retention) * DEFAULT_WEIGHTS[14]).exp());
    value.clamp(MIN_STABILITY, MAX_INTERVAL)
}

/// Review an item on `day` with `grade`.
///
/// Returns an error for a practice attempt: only unsupported tests may
/// enter the item schedule (LC8).
///
/// # Errors
///
/// Returns [`ScheduleError::PracticeNotAllowed`] for practice attempts
/// and [`ScheduleError::AlgorithmMismatch`] when the state was written by
/// a different algorithm version.
pub fn review(
    state: &mut ItemState,
    day: u32,
    grade: Grade,
    mode: AttemptMode,
    desired_retention: f64,
) -> Result<f64, ScheduleError> {
    if mode != AttemptMode::Test {
        return Err(ScheduleError::PracticeNotAllowed);
    }
    if state.algorithm_version != ALGORITHM_VERSION {
        return Err(ScheduleError::AlgorithmMismatch);
    }
    let elapsed = state.elapsed_days(day);
    let retention = retrievability(elapsed, state.stability);
    if state.stability <= 0.0 {
        state.stability = initial_stability(grade);
        state.difficulty = initial_difficulty(grade);
    } else if grade == Grade::Again {
        state.lapses += 1;
        state.stability = stability_after_forget(state.stability, state.difficulty, retention);
        state.difficulty = next_difficulty(state.difficulty, grade);
    } else {
        state.stability =
            stability_after_recall(state.stability, state.difficulty, retention, grade);
        state.difficulty = next_difficulty(state.difficulty, grade);
    }
    state.reviews += 1;
    state.last_review_day = day;
    let days = interval(state.stability, desired_retention);
    state.due_day = day + days.round().max(1.0) as u32;
    Ok(days)
}

/// Whether new content must stop because the item backlog is too big.
#[must_use]
pub fn backlog_pressure(states: &[ItemState], day: u32, rules: SessionRules) -> bool {
    let due: usize = states.iter().filter(|state| state.is_due(day)).count();
    // Assume a conservative 20 seconds per due review; the caller may
    // substitute measured durations.
    let minutes = due as f64 * 20.0 / 60.0;
    minutes > rules.max_review_minutes
}

/// A Leitner box fallback when FSRS fitting is unstable (B11).
#[derive(Debug, Clone, PartialEq)]
pub struct LeitnerBox {
    /// Item id.
    pub item: String,
    /// Box index `0..=5`; higher boxes are reviewed less often.
    pub box_index: u8,
    /// Day of the last review.
    pub last_review_day: u32,
    /// Day the next review is due.
    pub due_day: u32,
}

impl LeitnerBox {
    /// Interval in days for a box.
    #[must_use]
    pub fn interval_days(box_index: u8) -> u32 {
        match box_index {
            0 | 1 => 1,
            2 => 2,
            3 => 4,
            4 => 7,
            _ => 15,
        }
    }

    /// Review the box; a lapse sends it back to box 0.
    pub fn review(&mut self, day: u32, passed: bool) {
        self.box_index = if passed {
            (self.box_index + 1).min(5)
        } else {
            0
        };
        self.last_review_day = day;
        self.due_day = day + Self::interval_days(self.box_index);
    }
}

/// Target versus actual retention for the calibration report.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RetentionReport {
    /// The target the scheduler aimed for.
    pub desired: f64,
    /// The measured share of successful reviews.
    pub actual: f64,
}

impl RetentionReport {
    /// Build a report, clamping the actual share to `0..=1`.
    #[must_use]
    pub fn new(desired: f64, successes: usize, reviews: usize) -> Self {
        let actual = if reviews == 0 {
            0.0
        } else {
            successes as f64 / reviews as f64
        };
        Self {
            desired: desired.clamp(0.70, 0.97),
            actual: actual.clamp(0.0, 1.0),
        }
    }

    /// Absolute gap between target and actual.
    #[must_use]
    pub fn gap(&self) -> f64 {
        (self.desired - self.actual).abs()
    }

    /// Whether the measured retention is within 5 percentage points.
    #[must_use]
    pub fn is_calibrated(&self) -> bool {
        self.gap() <= 0.05
    }
}
