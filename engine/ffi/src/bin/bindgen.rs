//! `UniFFI` bindgen entry point.
//!
//! Building the bindings is a maintainer step, not part of a normal build,
//! so the binary is only invoked by `scripts/generate_bindings.py`.
#![forbid(unsafe_code)]
#![allow(clippy::unnecessary_wraps)]

fn main() -> uniffi::Result<()> {
    uniffi::uniffi_bindgen_main();
    Ok(())
}
