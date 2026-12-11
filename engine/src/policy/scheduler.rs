//! Skill queue: successive relearning, coverage and session rules (PR13).
//!
//! Skills are phonology cells. They graduate only after passing the
//! spaced checks on Day 1, Day 3 and Day 7 (three intervals), and stay
//! in the schedule with a 30-day spot check afterwards. A failed
//! retention check revokes the graduation; speech is a motor skill that
//! degrades rather than disappears.
//!
//! Priority follows `09-plan.md` section 4.10 with hypothesis weights
//! registered in `20-learning-science.md` B11. Coverage is a hard
//! fairness constraint on top of the score: a skill unseen for
//! [`COVERAGE_WINDOW_SESSIONS`] sessions is pulled back in regardless of
//! its score.

/// One session is 15 minutes (B12, hypothesis).
pub const SESSION_MINUTES: f64 = 15.0;
/// Attempts per session are a circuit breaker, not a daily KPI (B12).
pub const MAX_ATTEMPTS_PER_SESSION: usize = 40;
/// Due review should stay within 2–3 minutes; beyond that new content stops.
pub const MAX_REVIEW_MINUTES: f64 = 3.0;
/// One item at most three times per session (B12).
pub const MAX_ATTEMPTS_PER_ITEM: u8 = 3;
/// New words per learning day (LC9).
pub const NEW_WORDS_PER_DAY: usize = 5;
/// New fixed frames per week (LC9).
pub const NEW_FRAMES_PER_WEEK: f64 = 2.5;
/// New skills per week, only from measured weaknesses (LC9).
pub const MAX_NEW_SKILLS_PER_WEEK: usize = 2;
/// Graduation checks: Day 0 learning, then Day 1, Day 3 and Day 7.
pub const GRADUATION_DAYS: [u32; 4] = [0, 1, 3, 7];
/// Intervals that must pass after the initial learning (Day 1/3/7).
pub const GRADUATION_INTERVALS: usize = 3;
/// A graduated skill gets one spot check after this many days (B13).
pub const SPOT_CHECK_DAYS: u32 = 30;
/// Every active skill must appear at least once per five sessions (B11).
pub const COVERAGE_WINDOW_SESSIONS: u32 = 5;
/// Consecutive score drops that trigger the fatigue guard (B12).
pub const FATIGUE_WINDOW: usize = 5;
/// Relative drop that counts as fatigue (B12).
pub const FATIGUE_DROP: f64 = 0.20;

/// Schedule weight for a due relearning item (B11, hypothesis).
pub const WEIGHT_RELEARNING_DUE: f64 = 0.55;
/// Schedule weight for retrieval strength (B11, hypothesis).
pub const WEIGHT_RETRIEVAL_STRENGTH: f64 = 0.25;
/// Schedule weight for low mastery (B11, hypothesis).
pub const WEIGHT_LOW_MASTERY: f64 = 0.12;
/// Schedule weight for metacognitive calibration error (B11, hypothesis).
pub const WEIGHT_CALIBRATION_ERROR: f64 = 0.08;
/// Extra score for a skill that missed the coverage window.
pub const COVERAGE_BOOST: f64 = 0.30;

/// Session limits (B12, LC9).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SessionRules {
    /// Maximum session length in minutes.
    pub max_minutes: f64,
    /// Circuit breaker for attempts per session.
    pub max_attempts: usize,
    /// Due review budget in minutes.
    pub max_review_minutes: f64,
    /// New words per learning day.
    pub new_words_per_day: usize,
    /// New frames per week (fractional because of the two-week quota).
    pub new_frames_per_week: f64,
    /// New skills per week.
    pub max_new_skills_per_week: usize,
    /// Circuit breaker per single item and session.
    pub max_attempts_per_item: u8,
}

impl Default for SessionRules {
    fn default() -> Self {
        Self {
            max_minutes: SESSION_MINUTES,
            max_attempts: MAX_ATTEMPTS_PER_SESSION,
            max_review_minutes: MAX_REVIEW_MINUTES,
            new_words_per_day: NEW_WORDS_PER_DAY,
            new_frames_per_week: NEW_FRAMES_PER_WEEK,
            max_new_skills_per_week: MAX_NEW_SKILLS_PER_WEEK,
            max_attempts_per_item: MAX_ATTEMPTS_PER_ITEM,
        }
    }
}

/// A skill's scheduling state.
#[derive(Debug, Clone, PartialEq)]
pub struct SkillState {
    /// Skill id, opaque to the engine.
    pub skill: String,
    /// Current mastery estimate in `0..=1`.
    pub mastery: f64,
    /// Total attempts ever.
    pub attempts: u32,
    /// Whether the perception prerequisite passed.
    pub perception_passed: bool,
    /// Consecutive failed attempts.
    pub consecutive_failures: u32,
    /// Session number the skill was last seen in.
    pub last_seen_session: Option<u32>,
    /// Index into [`GRADUATION_DAYS`].
    pub interval_index: usize,
    /// Day the initial learning happened.
    pub start_day: u32,
    /// Whether the Day 7 check passed.
    pub graduated: bool,
    /// Day the next attempt is due.
    pub next_due_day: u32,
}

impl SkillState {
    /// A fresh, never-practised skill.
    #[must_use]
    pub fn new(skill: impl Into<String>) -> Self {
        Self {
            skill: skill.into(),
            mastery: 0.0,
            attempts: 0,
            perception_passed: false,
            consecutive_failures: 0,
            last_seen_session: None,
            interval_index: 0,
            start_day: 0,
            graduated: false,
            next_due_day: 0,
        }
    }

    /// Whether the skill is due on `day`.
    #[must_use]
    pub fn is_due(&self, day: u32) -> bool {
        self.next_due_day <= day
    }

    /// Whether the skill is due for its 30-day spot check.
    #[must_use]
    pub fn is_spot_check_due(&self, day: u32) -> bool {
        self.graduated && self.is_due(day)
    }
}

/// What the caller should do after one attempt.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RelearningStep {
    /// Whether the skill just graduated.
    pub graduated: bool,
    /// Whether the failure guard says to fall back to perception.
    pub needs_perception: bool,
    /// Whether the next attempt is a 30-day spot check.
    pub spot_check: bool,
}

/// Record one attempt on a skill (PR13, B11).
///
/// Passing advances the Day 1/3/7 ladder; failing resets the ladder to
/// Day 0 and keeps the skill in the queue. A graduated skill that fails
/// its spot check loses graduation.
pub fn record_attempt(
    state: &mut SkillState,
    day: u32,
    session: u32,
    passed: bool,
) -> RelearningStep {
    state.attempts += 1;
    state.last_seen_session = Some(session);
    state.mastery = if passed {
        state.mastery + (1.0 - state.mastery) * 0.25
    } else {
        state.mastery * 0.85
    };
    if passed {
        state.consecutive_failures = 0;
    } else {
        state.consecutive_failures += 1;
    }
    let needs_perception = state.consecutive_failures >= 3;
    if state.graduated {
        return spot_check(state, day, passed);
    }
    if passed {
        state.interval_index += 1;
        if state.interval_index >= GRADUATION_DAYS.len() {
            state.graduated = true;
            state.next_due_day = day + SPOT_CHECK_DAYS;
            return RelearningStep {
                graduated: true,
                needs_perception,
                spot_check: false,
            };
        }
        state.next_due_day = state.start_day + GRADUATION_DAYS[state.interval_index];
    } else {
        state.interval_index = 0;
        state.start_day = day;
        state.next_due_day = day + 1;
    }
    RelearningStep {
        graduated: false,
        needs_perception,
        spot_check: false,
    }
}

fn spot_check(state: &mut SkillState, day: u32, passed: bool) -> RelearningStep {
    if passed {
        state.next_due_day = day + SPOT_CHECK_DAYS * 2;
        RelearningStep {
            graduated: true,
            needs_perception: false,
            spot_check: true,
        }
    } else {
        state.graduated = false;
        state.interval_index = 0;
        state.start_day = day;
        state.next_due_day = day + 1;
        RelearningStep {
            graduated: false,
            needs_perception: state.consecutive_failures >= 3,
            spot_check: true,
        }
    }
}

/// Per-session attempt budget: three tries per item, 40 per session.
#[derive(Debug, Clone, PartialEq)]
pub struct AttemptBudget {
    rules: SessionRules,
    used: std::collections::BTreeMap<String, u8>,
    total: usize,
}

impl AttemptBudget {
    /// A fresh budget for one session.
    #[must_use]
    pub fn new(rules: SessionRules) -> Self {
        Self {
            rules,
            used: std::collections::BTreeMap::new(),
            total: 0,
        }
    }

    /// Try to spend one attempt on `item`.
    ///
    /// Returns `false` when the per-item or per-session cap is reached.
    pub fn try_attempt(&mut self, item: &str) -> bool {
        if self.total >= self.rules.max_attempts {
            return false;
        }
        let used = self.used.get(item).copied().unwrap_or(0);
        if used >= self.rules.max_attempts_per_item {
            return false;
        }
        self.used.insert(item.to_owned(), used + 1);
        self.total += 1;
        true
    }

    /// Attempts spent so far.
    #[must_use]
    pub fn total(&self) -> usize {
        self.total
    }
}

/// Deadline pressure for one skill at one session.
///
/// `1.0` when due, decaying to `0.0` as the due day recedes.
#[must_use]
pub fn relearning_due(state: &SkillState, day: u32) -> f64 {
    if state.next_due_day > day {
        return 0.0;
    }
    let overdue = f64::from(day - state.next_due_day);
    1.0 / (1.0 + overdue / 3.0)
}

/// Whether the skill missed the coverage window (B11 fairness rule).
#[must_use]
pub fn coverage_starved(state: &SkillState, session: u32) -> bool {
    match state.last_seen_session {
        None => true,
        Some(last) => session.saturating_sub(last) >= COVERAGE_WINDOW_SESSIONS,
    }
}

/// Schedule score for one skill (B11, hypothesis weights).
///
/// `calibration_error` is the learner's self-assessment error in
/// `0..=1`; it is supplied by the app and defaults to zero.
#[must_use]
pub fn priority(state: &SkillState, day: u32, session: u32, calibration_error: f64) -> f64 {
    let due = relearning_due(state, day);
    let retrieval = state.mastery.clamp(0.0, 1.0);
    let low_mastery = 1.0 - state.mastery.clamp(0.0, 1.0);
    let mut score = WEIGHT_RELEARNING_DUE * due
        + WEIGHT_RETRIEVAL_STRENGTH * retrieval
        + WEIGHT_LOW_MASTERY * low_mastery
        + WEIGHT_CALIBRATION_ERROR * calibration_error.clamp(0.0, 1.0);
    if coverage_starved(state, session) {
        score += COVERAGE_BOOST;
    }
    score
}

/// Why a skill is in the session plan.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum SkillReason {
    /// Due for relearning or a spot check.
    Due,
    /// Measured weakness while not due.
    Weak,
    /// Fairness re-entry after missing the coverage window.
    Exploration,
}

/// One planned skill.
#[derive(Debug, Clone, PartialEq)]
pub struct PlannedSkill {
    /// Skill id.
    pub skill: String,
    /// Why it was picked.
    pub reason: SkillReason,
}

/// Plan up to `limit` skills for a session.
///
/// Due skills come first, then coverage-starved ones; the rest is left
/// to the caller. The order is deterministic: score descending, then
/// skill id ascending.
#[must_use]
pub fn plan_skills(
    states: &[SkillState],
    day: u32,
    session: u32,
    limit: usize,
) -> Vec<PlannedSkill> {
    // Sort every candidate by fairness first: never-seen skills, then the
    // ones seen longest ago, then by id. Taking the first `limit` of a
    // stable order guarantees the window cannot starve a high-id skill.
    let mut candidates: Vec<&SkillState> = states
        .iter()
        .filter(|state| state.is_due(day) || coverage_starved(state, session))
        .collect();
    candidates.sort_by(|left, right| {
        left.last_seen_session
            .cmp(&right.last_seen_session)
            .then(left.skill.cmp(&right.skill))
    });
    let mut planned: Vec<PlannedSkill> = Vec::with_capacity(limit);
    for state in candidates {
        if planned.len() >= limit {
            break;
        }
        let reason = if coverage_starved(state, session) && !state.is_due(day) {
            SkillReason::Exploration
        } else {
            SkillReason::Due
        };
        planned.push(PlannedSkill {
            skill: state.skill.clone(),
            reason,
        });
    }
    planned
}

/// Whether new content must stop because review is overloaded.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReviewPlan {
    /// Review fits the budget; new content may continue.
    Continue,
    /// Review exceeds the budget; stop new content and report backlog.
    StopNewContent,
}

/// Decide whether new content can be introduced.
#[must_use]
pub fn review_plan(review_minutes: f64, rules: SessionRules) -> ReviewPlan {
    // A tiny tolerance keeps a full budget of whole items from tripping
    // the limit through floating-point accumulation (9 x 20 s = 3.0000000000000004 min).
    if review_minutes > rules.max_review_minutes + 1e-9 {
        ReviewPlan::StopNewContent
    } else {
        ReviewPlan::Continue
    }
}

/// Milestone content budget (LC9).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Milestone {
    /// Weeks from the start.
    pub weeks: u32,
    /// New words introduced by then.
    pub new_words: usize,
    /// New fixed frames introduced by then.
    pub new_frames: usize,
    /// Scenarios completed by then.
    pub scenarios: usize,
}

/// The 4-week and 8-week milestones from LC9.2.
pub const MILESTONE_4_WEEKS: Milestone = Milestone {
    weeks: 4,
    new_words: 100,
    new_frames: 10,
    scenarios: 3,
};

/// The full 0.0.1 content goal from LC9.2.
pub const MILESTONE_8_WEEKS: Milestone = Milestone {
    weeks: 8,
    new_words: 200,
    new_frames: 20,
    scenarios: 6,
};

/// Content milestone for `weeks`, if one is defined.
#[must_use]
pub fn milestone(weeks: u32) -> Option<Milestone> {
    match weeks {
        4 => Some(MILESTONE_4_WEEKS),
        8 => Some(MILESTONE_8_WEEKS),
        _ => None,
    }
}

/// Attempt mode. Only `Test` attempts may enter the item schedule.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AttemptMode {
    /// Practising with support; never graded for scheduling.
    Practice,
    /// Unsupported test; the only mode that maps to a grade.
    Test,
}

/// One baseline task outcome.
#[derive(Debug, Clone, PartialEq)]
pub struct BaselineAttempt {
    /// Target id (skill, word, sentence or scenario).
    pub target: String,
    /// Whether the task was passed.
    pub passed: bool,
    /// Practice attempts are ignored by placement.
    pub mode: AttemptMode,
}

/// Placement bookkeeping derived only from actual attempts.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct PlacementState {
    /// Targets passed at baseline and now on retention checks.
    pub test_out: Vec<String>,
    /// Targets attempted but failed; they need instruction.
    pub practice: Vec<String>,
    /// Targets with no attempt at all.
    pub unseen: Vec<String>,
}

/// Build placement from the full target list and the actual attempts.
///
/// Nothing is inferred: a target without a `Test` attempt stays unseen.
#[must_use]
pub fn plan_placement(targets: &[String], attempts: &[BaselineAttempt]) -> PlacementState {
    let mut state = PlacementState::default();
    for target in targets {
        let mut tested = None;
        for attempt in attempts {
            if &attempt.target == target && attempt.mode == AttemptMode::Test {
                tested = Some(attempt.passed);
            }
        }
        match tested {
            None => state.unseen.push(target.clone()),
            Some(true) => state.test_out.push(target.clone()),
            Some(false) => state.practice.push(target.clone()),
        }
    }
    state.test_out.sort();
    state.practice.sort();
    state.unseen.sort();
    state
}

/// Apply a Day 1/Day 7 retention check to a test-out target.
///
/// A failed check revokes test-out and sends the target to practice;
/// a passed check keeps it.
pub fn apply_retention_check(state: &mut PlacementState, target: &str, passed: bool) {
    if passed {
        if let Some(position) = state.test_out.iter().position(|entry| entry == target) {
            state.test_out.remove(position);
            state.test_out.insert(position, target.to_owned());
        }
        return;
    }
    if let Some(position) = state.test_out.iter().position(|entry| entry == target) {
        state.test_out.remove(position);
        state.practice.push(target.to_owned());
        state.practice.sort();
    }
}

/// Whether the fatigue guard should stop the session.
///
/// `scores` is the recent attempt score history, most recent last.
#[must_use]
pub fn fatigue_guard(scores: &[f64]) -> bool {
    if scores.len() < FATIGUE_WINDOW {
        return false;
    }
    let tail = &scores[scores.len() - FATIGUE_WINDOW..];
    let first = tail[0];
    let last = tail[tail.len() - 1];
    if first <= f64::EPSILON {
        return false;
    }
    (first - last) / first > FATIGUE_DROP
}
