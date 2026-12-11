//! Deterministic simulated learner for the scheduling policy (PR13).
//!
//! This is a **policy probe**, not evidence about learning efficacy. A
//! simulated learner has a hidden ability per skill and a hidden recall
//! probability per item; attempts are drawn from a seeded generator, so
//! the same seed always yields the same report.
//!
//! What it can show:
//!
//! * the skill queue converges and no active skill is starved;
//! * what sessions 20 and 40 look like in load terms;
//! * the same seed produces the same trace.
//!
//! What it cannot show: that real learners improve. The noise model is
//! listed as an open risk in `09-plan.md` section 8 and must be
//! calibrated against real recordings before any such claim.

use crate::policy::item_schedule::{retrievability, review, Grade, ItemState};
use crate::policy::scheduler::{
    fatigue_guard, plan_skills, record_attempt, review_plan, AttemptBudget, AttemptMode,
    ReviewPlan, SessionRules, SkillState,
};

/// Xorshift64* generator; deterministic across platforms.
#[derive(Debug, Clone)]
pub struct Rng(u64);

impl Rng {
    /// Seed the generator; zero is remapped so the state never sticks.
    #[must_use]
    pub fn new(seed: u64) -> Self {
        Self(if seed == 0 {
            0x9E37_79B9_7F4A_7C15
        } else {
            seed
        })
    }

    fn next_u64(&mut self) -> u64 {
        let mut value = self.0;
        value ^= value >> 12;
        value ^= value << 25;
        value ^= value >> 27;
        self.0 = value;
        value.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }

    /// Uniform in `[0, 1)`.
    pub fn uniform(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 / (1u64 << 53) as f64
    }
}

/// The kind of item in the item queue; each kind expires independently.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum ItemKind {
    /// A word from the teaching lexicon.
    Word,
    /// A fixed chunk (social formula).
    Chunk,
    /// A fixed frame with slots.
    Frame,
    /// A scenario can-do.
    Scenario,
}

/// Simulation parameters.
#[derive(Debug, Clone, PartialEq)]
pub struct SimulationConfig {
    /// Seed for every random draw.
    pub seed: u64,
    /// Number of sessions (= days) to simulate.
    pub sessions: u32,
    /// Number of active phonology skills.
    pub skills: usize,
    /// Size of the word item pool.
    pub words: usize,
    /// Number of scenario items.
    pub scenarios: usize,
    /// Words introduced per learning day.
    pub new_words_per_day: usize,
    /// Target retention handed to FSRS.
    pub desired_retention: f64,
    /// Hidden ability level that makes a check pass half the time.
    pub pass_threshold: f64,
    /// Ability gain per supported practice attempt.
    pub learning_rate: f64,
    /// Seconds per review, used for the load account.
    pub seconds_per_review: f64,
}

impl Default for SimulationConfig {
    fn default() -> Self {
        Self {
            seed: 42,
            sessions: 1_000,
            skills: 20,
            words: 200,
            scenarios: 6,
            new_words_per_day: 5,
            desired_retention: 0.90,
            pass_threshold: 0.72,
            learning_rate: 0.06,
            seconds_per_review: 10.0,
        }
    }
}

/// Per-session record; the unit of the early-efficiency report.
#[derive(Debug, Clone, PartialEq)]
pub struct SessionRecord {
    /// Zero-based session number.
    pub session: u32,
    /// Attempts actually spent.
    pub attempts: usize,
    /// Modelled session minutes.
    pub minutes: f64,
    /// Items due at the start of the session.
    pub due_items: usize,
    /// New words introduced in this session.
    pub new_words: usize,
    /// Mean engine mastery across active skills.
    pub mean_mastery: f64,
    /// Whether this session contained the first scenario can-do.
    pub first_can_do: bool,
    /// Day 1/3/7 or 30-day checks attempted this session.
    pub retention_checks: usize,
    /// Those checks that passed.
    pub retention_passes: usize,
    /// Input-comprehension evidence count.
    pub comprehension: usize,
    /// Repair evidence count.
    pub repair: usize,
    /// Whether the session ended on the fatigue guard.
    pub fatigued: bool,
    /// Whether new content stopped for backlog.
    pub new_content_stopped: bool,
}

/// The report for one simulation run.
#[derive(Debug, Clone, PartialEq)]
pub struct SimulationReport {
    /// Every session in order.
    pub sessions: Vec<SessionRecord>,
    /// Session of the first scenario can-do.
    pub first_can_do_session: Option<u32>,
    /// Words introduced in total.
    pub words_introduced: usize,
    /// Sessions where new content stopped for backlog.
    pub backlog_sessions: u32,
    /// Largest overdue gap for any item, in days.
    pub max_item_overdue: u32,
    /// Whether every active skill appeared within the coverage window.
    pub coverage_ok: bool,
    /// Sessions that started with more due items than the review budget.
    pub sessions_with_backlog: u32,
    /// Final mean mastery.
    pub final_mastery: f64,
}

impl SimulationReport {
    /// The record for a given session number.
    #[must_use]
    pub fn at(&self, session: u32) -> Option<&SessionRecord> {
        self.sessions.get(session as usize)
    }

    fn tail(&self, window: usize) -> &[SessionRecord] {
        &self.sessions[self.sessions.len().saturating_sub(window)..]
    }

    /// Mean mastery over the last `window` sessions.
    #[must_use]
    pub fn tail_mean(&self, window: usize) -> f64 {
        let tail = self.tail(window);
        if tail.is_empty() {
            return 0.0;
        }
        tail.iter().map(|record| record.mean_mastery).sum::<f64>() / tail.len() as f64
    }

    /// Least-squares slope of mean mastery per session over the tail.
    #[must_use]
    pub fn tail_slope(&self, window: usize) -> f64 {
        let tail = self.tail(window);
        let count = tail.len() as f64;
        if count < 2.0 {
            return 0.0;
        }
        let mean_x = (count - 1.0) / 2.0;
        let mean_y = tail.iter().map(|record| record.mean_mastery).sum::<f64>() / count;
        let mut numerator = 0.0;
        let mut denominator = 0.0;
        for (index, record) in tail.iter().enumerate() {
            let x = index as f64 - mean_x;
            numerator += x * (record.mean_mastery - mean_y);
            denominator += x * x;
        }
        numerator / denominator
    }

    /// Standard deviation of mean mastery over the tail.
    #[must_use]
    pub fn tail_stddev(&self, window: usize) -> f64 {
        let tail = self.tail(window);
        if tail.is_empty() {
            return 0.0;
        }
        let mean = tail.iter().map(|record| record.mean_mastery).sum::<f64>() / tail.len() as f64;
        let variance = tail
            .iter()
            .map(|record| (record.mean_mastery - mean).powi(2))
            .sum::<f64>()
            / tail.len() as f64;
        variance.sqrt()
    }
}

fn sigmoid(value: f64) -> f64 {
    1.0 / (1.0 + (-value).exp())
}

fn pass_probability(ability: f64, threshold: f64) -> f64 {
    sigmoid((ability - threshold) * 12.0)
}

/// Mutable state carried between sessions.
struct World {
    ability: Vec<f64>,
    ease: Vec<f64>,
    skills: Vec<SkillState>,
    words: Vec<ItemState>,
    scenarios: Vec<ItemState>,
    introduced: Vec<bool>,
    scenario_introduced: Vec<bool>,
    scores: Vec<f64>,
    first_can_do: Option<u32>,
    words_introduced: usize,
    backlog_sessions: u32,
    sessions_with_backlog: u32,
    max_item_overdue: u32,
    coverage_ok: bool,
}

impl World {
    fn new(config: &SimulationConfig, rng: &mut Rng) -> Self {
        Self {
            ability: (0..config.skills)
                .map(|_| 0.30 + 0.25 * rng.uniform())
                .collect(),
            ease: (0..config.words)
                .map(|_| 0.90 + 0.20 * rng.uniform())
                .collect(),
            skills: (0..config.skills)
                .map(|index| SkillState::new(format!("skill-{index:02}")))
                .collect(),
            words: (0..config.words)
                .map(|index| ItemState::new(format!("w{index:04}")))
                .collect(),
            scenarios: (0..config.scenarios)
                .map(|index| ItemState::new(format!("sc{index:04}")))
                .collect(),
            introduced: vec![false; config.words],
            scenario_introduced: vec![false; config.scenarios],
            scores: Vec::new(),
            first_can_do: None,
            words_introduced: 0,
            backlog_sessions: 0,
            sessions_with_backlog: 0,
            max_item_overdue: 0,
            coverage_ok: true,
        }
    }
}

struct SessionTally {
    attempts: usize,
    minutes: f64,
    review_minutes: f64,
    new_words: usize,
    retention_checks: usize,
    retention_passes: usize,
    comprehension: usize,
    repair: usize,
    new_content_stopped: bool,
}

impl SessionTally {
    fn new() -> Self {
        Self {
            attempts: 0,
            minutes: 0.0,
            review_minutes: 0.0,
            new_words: 0,
            retention_checks: 0,
            retention_passes: 0,
            comprehension: 0,
            repair: 0,
            new_content_stopped: false,
        }
    }
}

/// Run the simulation. Pure: same config, same report.
#[must_use]
pub fn run(config: &SimulationConfig) -> SimulationReport {
    let mut rng = Rng::new(config.seed);
    let mut world = World::new(config, &mut rng);
    let mut records = Vec::with_capacity(config.sessions as usize);
    for session in 0..config.sessions {
        records.push(run_session(
            config,
            &mut rng,
            &mut world,
            session,
            records
                .last()
                .map_or(0.0, |record: &SessionRecord| record.mean_mastery),
        ));
    }
    let final_mastery = records.last().map_or(0.0, |record| record.mean_mastery);
    SimulationReport {
        sessions: records,
        first_can_do_session: world.first_can_do,
        words_introduced: world.words_introduced,
        backlog_sessions: world.backlog_sessions,
        max_item_overdue: world.max_item_overdue,
        coverage_ok: world.coverage_ok,
        sessions_with_backlog: world.sessions_with_backlog,
        final_mastery,
    }
}

fn run_session(
    config: &SimulationConfig,
    rng: &mut Rng,
    world: &mut World,
    session: u32,
    previous_mastery: f64,
) -> SessionRecord {
    let rules = SessionRules::default();
    let day = session;
    let mut budget = AttemptBudget::new(rules);
    let mut tally = SessionTally::new();
    let due_items = (0..world.words.len())
        .filter(|index| world.introduced[*index] && world.words[*index].is_due(day))
        .count();
    run_skill_block(config, rng, world, session, day, &mut budget, &mut tally);
    run_item_block(config, rng, world, day, &mut budget, &mut tally);
    run_new_words(config, rng, world, day, &mut budget, &mut tally);
    run_scenarios(config, rng, world, day, &mut tally);
    let mean_mastery =
        world.skills.iter().map(|state| state.mastery).sum::<f64>() / config.skills as f64;
    world.scores.push((previous_mastery + mean_mastery) / 2.0);
    let fatigued = fatigue_guard(&world.scores);
    SessionRecord {
        session,
        attempts: tally.attempts,
        minutes: tally.minutes,
        due_items,
        new_words: tally.new_words,
        mean_mastery,
        first_can_do: world.first_can_do == Some(session),
        retention_checks: tally.retention_checks,
        retention_passes: tally.retention_passes,
        comprehension: tally.comprehension,
        repair: tally.repair,
        fatigued,
        new_content_stopped: tally.new_content_stopped,
    }
}

fn run_skill_block(
    config: &SimulationConfig,
    rng: &mut Rng,
    world: &mut World,
    session: u32,
    day: u32,
    budget: &mut AttemptBudget,
    tally: &mut SessionTally,
) {
    // Fairness needs ceil(skills / coverage window) slots. 20 skills and a
    // 5-session window means at least 4 per session.
    let fairness_slots = world.skills.len().div_ceil(5).max(6);
    for entry in plan_skills(&world.skills, day, session, fairness_slots) {
        let Some(index) = world
            .skills
            .iter()
            .position(|state| state.skill == entry.skill)
        else {
            continue;
        };
        if !budget.try_attempt(&entry.skill) {
            continue;
        }
        world.ability[index] += config.learning_rate * (1.0 - world.ability[index]);
        tally.attempts += 1;
        tally.minutes += 20.0 / 60.0;
        let is_check = world.skills[index].interval_index > 0 || world.skills[index].graduated;
        let passed = rng.uniform() < pass_probability(world.ability[index], config.pass_threshold);
        let step = record_attempt(&mut world.skills[index], day, session, passed);
        if is_check || step.spot_check {
            tally.retention_checks += 1;
            if passed {
                tally.retention_passes += 1;
            }
        }
    }
    for state in &world.skills {
        // Before the window has elapsed a never-seen skill is still
        // pending, not starved; after it, a miss is a fairness failure.
        let starved = match state.last_seen_session {
            Some(last) => session.saturating_sub(last) >= 5,
            None => session >= 5,
        };
        if starved {
            world.coverage_ok = false;
        }
    }
}

fn run_item_block(
    config: &SimulationConfig,
    rng: &mut Rng,
    world: &mut World,
    day: u32,
    budget: &mut AttemptBudget,
    tally: &mut SessionTally,
) {
    let rules = SessionRules::default();
    let capacity = (rules.max_review_minutes * 60.0 / config.seconds_per_review).floor() as usize;
    let mut due: Vec<usize> = (0..world.words.len())
        .filter(|index| world.introduced[*index] && world.words[*index].is_due(day))
        .collect();
    due.sort_by(|left, right| {
        world.words[*left]
            .due_day
            .cmp(&world.words[*right].due_day)
            .then(left.cmp(right))
    });
    if due.len() > capacity {
        world.sessions_with_backlog += 1;
    }
    for index in due.iter().take(capacity) {
        world.max_item_overdue = world
            .max_item_overdue
            .max(day.saturating_sub(world.words[*index].due_day));
        if !budget.try_attempt(&format!("w{index:04}")) {
            break;
        }
        let elapsed = world.words[*index].elapsed_days(day);
        let chance = retrievability(elapsed, world.words[*index].stability) * world.ease[*index];
        let passed = rng.uniform() < chance;
        let grade = if passed { Grade::Good } else { Grade::Again };
        let _ = review(
            &mut world.words[*index],
            day,
            grade,
            AttemptMode::Test,
            config.desired_retention,
        );
        tally.attempts += 1;
        tally.minutes += config.seconds_per_review / 60.0;
        tally.review_minutes += config.seconds_per_review / 60.0;
    }
    let projected_minutes = due.len() as f64 * config.seconds_per_review / 60.0;
    if review_plan(projected_minutes, rules) == ReviewPlan::StopNewContent {
        tally.new_content_stopped = true;
        world.backlog_sessions += 1;
    }
}

fn run_new_words(
    config: &SimulationConfig,
    rng: &mut Rng,
    world: &mut World,
    day: u32,
    budget: &mut AttemptBudget,
    tally: &mut SessionTally,
) {
    if tally.new_content_stopped {
        return;
    }
    for index in 0..world.words.len() {
        if tally.new_words >= config.new_words_per_day {
            break;
        }
        if world.introduced[index] || !budget.try_attempt(&format!("n{index:04}")) {
            continue;
        }
        world.introduced[index] = true;
        let passed = rng.uniform() < 0.90 * world.ease[index];
        let grade = if passed { Grade::Good } else { Grade::Hard };
        let _ = review(
            &mut world.words[index],
            day,
            grade,
            AttemptMode::Test,
            config.desired_retention,
        );
        tally.new_words += 1;
        world.words_introduced += 1;
        tally.attempts += 1;
        tally.minutes += 0.5;
    }
}

fn run_scenarios(
    config: &SimulationConfig,
    rng: &mut Rng,
    world: &mut World,
    day: u32,
    tally: &mut SessionTally,
) {
    let scenario_words = (config.scenarios * 6).min(config.words);
    for index in 0..config.scenarios {
        if world.scenario_introduced[index] {
            continue;
        }
        let start = index * 6;
        if start + 6 <= scenario_words {
            let ready = (start..start + 6)
                .all(|word| world.introduced[word] && world.words[word].reviews >= 1);
            if !ready {
                continue;
            }
        }
        world.scenario_introduced[index] = true;
        let _ = review(
            &mut world.scenarios[index],
            day,
            Grade::Good,
            AttemptMode::Test,
            config.desired_retention,
        );
        tally.attempts += 1;
        tally.minutes += 0.5;
        tally.comprehension += 2;
        tally.repair += 1;
    }
    // Scenario can-dos are items too: they come back when due.
    for index in 0..config.scenarios {
        if !world.scenario_introduced[index] || !world.scenarios[index].is_due(day) {
            continue;
        }
        let passed = rng.uniform() < 0.92;
        let grade = if passed { Grade::Good } else { Grade::Again };
        let _ = review(
            &mut world.scenarios[index],
            day,
            grade,
            AttemptMode::Test,
            config.desired_retention,
        );
        tally.attempts += 1;
        tally.minutes += 30.0 / 60.0;
        tally.comprehension += 1;
        tally.repair += 1;
    }
    if world.first_can_do.is_none()
        && world
            .scenarios
            .iter()
            .any(|scenario| scenario.reviews >= 1 && scenario.stability >= 7.0)
    {
        world.first_can_do = Some(day);
    }
}
