//! Knuckle core: one joint model, used natively, in the FMU and in the browser. See docs/ARCHITECTURE.md.
#![allow(clippy::missing_safety_doc, clippy::needless_range_loop, clippy::too_many_arguments)]
#[macro_use]
pub mod simd;
pub mod real;
pub mod plant;
pub mod sim;
pub mod ffi;
pub mod rng;
pub mod pool;
pub mod nn;
pub mod env;
pub mod ppo;
pub mod ffi_learn;
#[cfg(not(target_arch = "wasm32"))]
pub mod fmi2;
