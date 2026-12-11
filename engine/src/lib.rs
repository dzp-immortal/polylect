//! Language-agnostic core: measurement, scoring and scheduling.
//!
//! The engine must not know any specific language (HC-10). Language
//! content arrives through pack data; this crate only knows skills,
//! evidence and numbers.

pub mod analysis;
pub mod learner;
pub mod measurement;
pub mod policy;
pub mod scoring;
