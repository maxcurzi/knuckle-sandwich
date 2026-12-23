//! C ABI for training and exams. Used by knuckle/learn code through ctypes and by the studio through WASM.
use crate::env::*;
use crate::plant::*;
use crate::pool::Pool;
use crate::ppo::*;
use std::slice;

unsafe fn spec(params: *const f64, lo: *const f64, hi: *const f64, n: usize, task: i32, rew: *const f64) -> Option<Spec> {
    let task = match task { 0 => Task::SwingUp, 1 => Task::Track, _ => return None };
    let p = Params::new(slice::from_raw_parts(params, n))?;
    let (mut a, mut b) = ([1.0; N_KEYS], [1.0; N_KEYS]);
    if !lo.is_null() && !hi.is_null() { a[..n].copy_from_slice(slice::from_raw_parts(lo, n)); b[..n].copy_from_slice(slice::from_raw_parts(hi, n)); }
    if a.iter().zip(&b).any(|(x, y)| !(x <= y) || *x < 0.0) { return None; }
    let mut s = Spec::new(task, p, a, b);
    if !rew.is_null() { for k in 0..N_REW { let r = *rew.add(k); if r.is_finite() { s.rew[k] = r; } } }
    Some(s)
}

/// task 0 swingup, 1 track. `lo`/`hi` multiplicative ranges (NULL = no randomisation), `hyper` and `rew` may be NULL, NaN entries keep defaults.
#[no_mangle]
pub unsafe extern "C" fn kn_tr_new(params: *const f64, lo: *const f64, hi: *const f64, n: usize, task: i32, envs: usize, seed: u32, threads: usize,
                                   hyper: *const f64, rew: *const f64) -> *mut Trainer {
    let Some(s) = spec(params, lo, hi, n, task, rew) else { return std::ptr::null_mut() };
    let mut h = Hyper::default(s.task);
    if !hyper.is_null() { h = h.with(slice::from_raw_parts(hyper, N_HYPER)); }
    Box::into_raw(Box::new(Trainer::new(&s, h, envs, seed as u64, threads)))
}
#[no_mangle] pub unsafe extern "C" fn kn_tr_free(t: *mut Trainer) { if !t.is_null() { drop(Box::from_raw(t)) } }
#[no_mangle] pub unsafe extern "C" fn kn_tr_iterate(t: *mut Trainer) { (*t).iterate() }
/// One small unit of work. 0 = was playing, 1 = was learning, 2 = just finished an iteration.
#[no_mangle] pub unsafe extern "C" fn kn_tr_tick(t: *mut Trainer) -> i32 { (*t).tick() as i32 }
/// out[10]: iter samples reward good episodes kl lr log_std loss_pi loss_v
#[no_mangle]
pub unsafe extern "C" fn kn_tr_stats(t: *const Trainer, out: *mut f64) {
    let s = (*t).stats;
    slice::from_raw_parts_mut(out, 10).copy_from_slice(&[s.iter, s.samples, s.reward, s.good, s.episodes, s.kl, s.lr, s.log_std, s.loss_pi, s.loss_v]);
}
#[no_mangle] pub unsafe extern "C" fn kn_tr_envs(t: *const Trainer) -> usize { (*t).envs() }
#[no_mangle] pub unsafe extern "C" fn kn_tr_horizon(t: *const Trainer) -> usize { (*t).h.horizon }
/// Output angles of the last rollout, [step][joint], and the same for the reference.
#[no_mangle] pub unsafe extern "C" fn kn_tr_q(t: *const Trainer) -> *const f32 { (*t).q_hist.as_ptr() }
#[no_mangle] pub unsafe extern "C" fn kn_tr_ref(t: *const Trainer) -> *const f32 { (*t).r_hist.as_ptr() }
/// Policy weights: w1[32][8] b1[32] w2[32][32] b2[32] w3[32] b3. Returns the count.
#[no_mangle]
pub unsafe extern "C" fn kn_tr_policy(t: *const Trainer, out: *mut f32) -> usize {
    let f = (*t).actor.flat();
    if !out.is_null() { slice::from_raw_parts_mut(out, f.len()).copy_from_slice(f); }
    f.len()
}
/// Start from given policy weights (fine-tuning on a changed joint).
#[no_mangle] pub unsafe extern "C" fn kn_tr_set_policy(t: *mut Trainer, w: *const f32) { let f = (*t).actor.flat_mut(); f.copy_from_slice(slice::from_raw_parts(w, f.len())); }

unsafe fn pilot(policy: *const f32, gains: *const f64) -> Option<Pilot> {
    if !policy.is_null() {
        let mut a = Box::new(Actor::<f32>::zero());
        a.flat_mut().copy_from_slice(slice::from_raw_parts(policy, Actor::<f32>::LEN));
        Some(Pilot::Policy(a))
    } else if !gains.is_null() { Some(Pilot::Classic(slice::from_raw_parts(gains, N_GAINS).try_into().ok()?)) } else { None }
}

/// One controller for one simulated joint. `params` is the firmware's data sheet: the plant it was designed for.
#[no_mangle]
pub unsafe extern "C" fn kn_live_new(params: *const f64, n: usize, task: i32, policy: *const f32, gains: *const f64) -> *mut Live {
    let (Some(s), Some(p)) = (spec(params, std::ptr::null(), std::ptr::null(), n, task, std::ptr::null()), pilot(policy, gains)) else { return std::ptr::null_mut() };
    Box::into_raw(Box::new(Live::new(&s, &p)))
}
#[no_mangle] pub unsafe extern "C" fn kn_live_free(c: *mut Live) { if !c.is_null() { drop(Box::from_raw(c)) } }
#[no_mangle] pub unsafe extern "C" fn kn_live_reset(c: *mut Live) { (*c).reset() }
/// Once per control period: 16 signals from kn_get and the reference in, current reference out. Swing-up ignores the reference.
#[no_mangle]
pub unsafe extern "C" fn kn_live_act(c: *mut Live, s: *const f64, q_ref: f64, w_ref: f64, a_ref: f64) -> f64 { (*c).act(&*(s as *const [f64; 16]), (q_ref, w_ref, a_ref)) }
/// Run `n` control periods with the controller in the loop, reference held. For the live view.
#[no_mangle]
pub unsafe extern "C" fn kn_live_run(c: *mut Live, s: *mut crate::sim::Sim, n: usize, q_ref: f64, w_ref: f64, a_ref: f64, tau_ext: f64) {
    let dt = (*c).spec.nom.g(K::dt_ctrl);
    for _ in 0..n { let u = (*c).act(&(*s).get(), (q_ref, w_ref, a_ref)); (*s).step::<true>(u, tau_ext, dt); }
}

/// Exam: `policy` (weights) or `gains` (8 numbers) at the controls, the other NULL. Writes rows of 16 scores, returns the
/// number of episodes (rounded up to a multiple of 64; `out` must have room for that many), 0 on bad input.
#[no_mangle]
pub unsafe extern "C" fn kn_exam(params: *const f64, lo: *const f64, hi: *const f64, n: usize, task: i32, rew: *const f64, episodes: usize, seed: u32, secs: f64, fine: i32, threads: usize,
                                 policy: *const f32, gains: *const f64, out: *mut f64) -> usize {
    let Some(s) = spec(params, lo, hi, n, task, rew) else { return 0 };
    let Some(pilot) = pilot(policy, gains) else { return 0 };
    let r = exam(&Pool::new(threads), &s, episodes, seed as u64, secs, fine != 0, &pilot);
    for (k, row) in r.iter().enumerate() { slice::from_raw_parts_mut(out.add(k * N_SCORE), N_SCORE).copy_from_slice(row); }
    r.len()
}
/// Tuning: `m` sets of 8 gains on the same episodes, out[m] = mean reward + share of successes. Returns 0 on bad input.
#[no_mangle]
pub unsafe extern "C" fn kn_exam_gains(params: *const f64, lo: *const f64, hi: *const f64, n: usize, task: i32, rew: *const f64, episodes: usize, seed: u32, secs: f64, threads: usize,
                                       gains: *const f64, m: usize, out: *mut f64) -> i32 {
    let Some(s) = spec(params, lo, hi, n, task, rew) else { return 0 };
    let p: Vec<Pilot> = slice::from_raw_parts(gains, m * N_GAINS).chunks(N_GAINS).map(|g| Pilot::Classic(g.try_into().unwrap())).collect();
    slice::from_raw_parts_mut(out, m).copy_from_slice(&exam_many(&Pool::new(threads), &s, episodes, seed as u64, secs, &p));
    1
}
/// Task facts: rate_hz, i_lim, payload lo, payload hi, nominal payload, episode steps, then the 8 input scales. out[14]
#[no_mangle]
pub unsafe extern "C" fn kn_task(params: *const f64, lo: *const f64, hi: *const f64, n: usize, task: i32, out: *mut f64) -> i32 {
    let Some(s) = spec(params, lo, hi, n, task, std::ptr::null()) else { return 0 };
    let o = slice::from_raw_parts_mut(out, 14);
    o[..6].copy_from_slice(&[s.rate_hz(), s.i_lim, s.payload.0, s.payload.1, s.nom.g(K::payload_m), s.steps as f64]);
    o[6..].copy_from_slice(&s.scale);
    1
}
#[no_mangle] pub extern "C" fn kn_policy_len() -> usize { Actor::<f32>::LEN }
