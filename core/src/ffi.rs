//! C ABI (docs/ARCHITECTURE.md). Pointers come from kn_new and are owned by the caller until kn_free.
use crate::plant::*;
use crate::sim::Sim;
use std::slice;

/// Parameter names in order, space separated, NUL terminated. The first 37 are PLANT_KEYS.
#[no_mangle]
pub extern "C" fn kn_keys() -> *const u8 {
    use std::sync::OnceLock;
    static S: OnceLock<String> = OnceLock::new();
    S.get_or_init(|| KEYS.join(" ") + "\0").as_ptr()
}
#[no_mangle] pub extern "C" fn kn_n_keys() -> usize { N_KEYS }

/// NULL if the count is wrong or a value makes no physical sense.
#[no_mangle]
pub unsafe extern "C" fn kn_new(params: *const f64, n: usize) -> *mut Sim {
    if params.is_null() || n > 1024 { return std::ptr::null_mut(); }
    match Params::new(slice::from_raw_parts(params, n)) {
        Some(p) => Box::into_raw(Box::new(Sim::new(p))),
        None => std::ptr::null_mut(),
    }
}
#[no_mangle] pub unsafe extern "C" fn kn_free(s: *mut Sim) { if !s.is_null() { drop(Box::from_raw(s)) } }
#[no_mangle] pub unsafe extern "C" fn kn_reset(s: *mut Sim, q: f64, w: f64, seed: u64) { (*s).reset(q, w, seed) }
/// WASM cannot pass u64 without BigInt: same call with a 32-bit seed.
#[no_mangle] pub unsafe extern "C" fn kn_reset32(s: *mut Sim, q: f64, w: f64, seed: u32) { (*s).reset(q, w, seed as u64) }
#[no_mangle] pub unsafe extern "C" fn kn_step(s: *mut Sim, iq_ref: f64, tau_ext: f64, dt: f64) { (*s).step::<true>(iq_ref, tau_ext, dt) }
#[no_mangle] pub unsafe extern "C" fn kn_step_v(s: *mut Sim, vq: f64, tau_ext: f64, dt: f64) { (*s).step::<false>(vq, tau_ext, dt) }
#[no_mangle] pub unsafe extern "C" fn kn_get(s: *const Sim, out: *mut f64) { slice::from_raw_parts_mut(out, 16).copy_from_slice(&(*s).get()) }
/// out[9], see Sim::energy
#[no_mangle] pub unsafe extern "C" fn kn_energy(s: *const Sim, out: *mut f64) { slice::from_raw_parts_mut(out, 9).copy_from_slice(&(*s).energy()) }
/// 1 if accepted
#[no_mangle] pub unsafe extern "C" fn kn_set_param(s: *mut Sim, i: usize, v: f64) -> i32 { (*s).set_param(i, v) as i32 }
#[no_mangle] pub unsafe extern "C" fn kn_set_substep(s: *mut Sim, h: f64) { (*s).set_substep(h) }
/// Teleport for tests and cross-checks: output angle, gear deflection (output side), motor speed, output speed, current, temperatures.
#[no_mangle]
pub unsafe extern "C" fn kn_set_state(s: *mut Sim, x: *const f64) {
    let v = slice::from_raw_parts(x, 7);
    (*s).x = Dyn { q: v[0], d: v[1], wm: v[2], w: v[3], i: v[4] };
    ((*s).tw, (*s).th) = (v[5], v[6]);
}
/// Run n control periods from arrays. `voltage` != 0: u is vq. `tau` may be NULL. `out` gets n rows of 16.
#[no_mangle]
pub unsafe extern "C" fn kn_run(s: *mut Sim, voltage: i32, u: *const f64, tau: *const f64, n: usize, dt: f64, out: *mut f64) {
    for k in 0..n {
        let te = if tau.is_null() { 0.0 } else { *tau.add(k) };
        if voltage != 0 { (*s).step::<false>(*u.add(k), te, dt) } else { (*s).step::<true>(*u.add(k), te, dt) }
        if !out.is_null() { kn_get(s, out.add(16 * k)); }
    }
}
/// Run n control periods with a C controller in the loop: `ctrl(user, state16) -> iq_ref`, called before each period.
#[no_mangle]
pub unsafe extern "C" fn kn_run_ctrl(s: *mut Sim, ctrl: extern "C" fn(*mut std::ffi::c_void, *const f64) -> f64, user: *mut std::ffi::c_void,
                                     tau: *const f64, n: usize, dt: f64, out: *mut f64) {
    for k in 0..n {
        let g = (*s).get();
        let u = ctrl(user, g.as_ptr());
        (*s).step::<true>(u, if tau.is_null() { 0.0 } else { *tau.add(k) }, dt);
        if !out.is_null() { kn_get(s, out.add(16 * k)); }
    }
}
/// Memory for callers without their own allocator (WASM). Size in bytes, 16-byte aligned.
#[no_mangle] pub extern "C" fn kn_alloc(n: usize) -> *mut u8 { unsafe { std::alloc::alloc_zeroed(std::alloc::Layout::from_size_align_unchecked(n.max(1), 16)) } }
#[no_mangle] pub unsafe extern "C" fn kn_dealloc(p: *mut u8, n: usize) { if !p.is_null() { std::alloc::dealloc(p, std::alloc::Layout::from_size_align_unchecked(n.max(1), 16)) } }
