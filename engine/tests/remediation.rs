//! Remediation tests (PR12, 23-diagnosis-remediation section 5).

use engine::policy::{
    chain_ends_on_new_carrier, coverage_ok, practice_chain, remediation, Intervention, Retest,
    RetestOutcome,
};
use engine::scoring::DiagnosisCode;

#[test]
fn remediation_every_code_has_an_intervention() {
    for code in DiagnosisCode::ALL {
        let entry = remediation(code);
        assert_ne!(entry.demonstration, "", "{code}");
    }
    assert!(coverage_ok());
}

#[test]
fn remediation_entering_points_at_the_glottal_stop() {
    let entry = remediation(DiagnosisCode::EnteringMissing);
    assert_eq!(entry.intervention, Intervention::GlottalStop);
    assert_eq!(entry.retest, Retest::TwoAfcThenRead);
}

#[test]
fn remediation_not_evaluable_has_no_retest() {
    let entry = remediation(DiagnosisCode::NotEvaluable);
    assert_eq!(entry.intervention, Intervention::EnvironmentCheck);
    assert_eq!(entry.retest, Retest::None);
}

#[test]
fn remediation_chain_has_three_steps_ending_on_a_new_carrier() {
    for code in DiagnosisCode::ALL {
        let chain = practice_chain(code);
        assert_eq!(chain.len(), 3);
        for step in chain {
            assert_ne!(step.exercise, "");
            assert_ne!(step.success, "");
        }
        assert!(chain_ends_on_new_carrier(code), "{code}");
    }
}

#[test]
fn remediation_chain_ends_on_the_frame_carrier() {
    for code in DiagnosisCode::ALL {
        let chain = practice_chain(code);
        assert_eq!(chain[2].carrier, "frame", "{code}");
    }
}

#[test]
fn remediation_retest_clears_a_passing_code() {
    let outcome = RetestOutcome {
        code: DiagnosisCode::DurationWrong,
        passed: true,
    };
    assert!(outcome.cleared());
    let refused = RetestOutcome {
        code: DiagnosisCode::NotEvaluable,
        passed: true,
    };
    assert!(!refused.cleared(), "a refusal is not an intervention");
}
