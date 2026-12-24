//! Race only: the training environment as a plain batched step, so that an outside trainer plays the same task.
use crate::env::*; use crate::plant::*; use std::slice;
pub struct Envs { c: Vec<Box<Chunk<f32>>>, threads: usize }
#[no_mangle] pub unsafe extern "C" fn kn_env_new(p: *const f64, lo: *const f64, hi: *const f64, n: usize, task: i32, envs: usize, seed: u64, threads: usize) -> *mut Envs {
    let Some(s) = crate::ffi_learn::spec(p, lo, hi, n, task, std::ptr::null()) else { return std::ptr::null_mut() };
    let mut c: Vec<_> = (0..envs / L).map(|i| Chunk::<f32>::new(&s, i, seed, N_SUB)).collect();
    for (i, e) in c.iter_mut().enumerate() { for l in 0..L { e.reset(l, false); e.k[l] = ((i * L + l) * s.steps / envs) as u32; } }
    Box::into_raw(Box::new(Envs { c, threads }))
}
#[no_mangle] pub unsafe extern "C" fn kn_env_obs(e: *const Envs, out: *mut f32) {
    for (i, c) in (*e).c.iter().enumerate() { let mut x = [[0f32; L]; NA]; c.observe(&mut x); let o = slice::from_raw_parts_mut(out.add(i * L * NA), L * NA); for l in 0..L { for k in 0..NA { o[l * NA + k] = x[k][l]; } } }
}
/// act[envs] -> obs after reset, reward, done, and the observation the episode ended with.
#[no_mangle] pub unsafe extern "C" fn kn_env_step(e: *mut Envs, act: *const f32, obs: *mut f32, rew: *mut f32, done: *mut u8, last: *mut f32) {
    let n = (*e).c.len(); let per = n.div_ceil((*e).threads); let (a, o, r, d, z) = (act as usize, obs as usize, rew as usize, done as usize, last as usize);
    std::thread::scope(|sc| for (j, cs) in (*e).c.chunks_mut(per).enumerate() { sc.spawn(move || for (m, c) in cs.iter_mut().enumerate() {
        let i = (j * per + m) * L; let steps = c.spec.steps as u32;
        let u: &[f32; L] = &*((a as *const f32).add(i) as *const [f32; L]); let mut rw = [0f32; L]; c.step(u, &mut rw);
        let dn = slice::from_raw_parts_mut((d as *mut u8).add(i), L); slice::from_raw_parts_mut((r as *mut f32).add(i), L).copy_from_slice(&rw);
        let mut x = [[0f32; L]; NA]; let put = |x: &[[f32; L]; NA], p: usize| { let q = slice::from_raw_parts_mut((p as *mut f32).add(i * NA), L * NA); for l in 0..L { for k in 0..NA { q[l * NA + k] = x[k][l]; } } };
        let mut any = false; for l in 0..L { dn[l] = (c.k[l] >= steps) as u8; any |= dn[l] == 1; }
        if any { c.observe(&mut x); put(&x, z); for l in 0..L { if dn[l] == 1 { c.reset(l, false); } } }
        c.observe(&mut x); put(&x, o);
    }); });
}
