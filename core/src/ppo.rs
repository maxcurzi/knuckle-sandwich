//! Proximal policy optimisation (Schulman et al. 2017) with generalised advantage estimation, written out by hand.
//! Work comes in small units (`Trainer::tick`), so a browser worker can stop after any few milliseconds. With threads,
//! `Trainer::iterate` hands the same units to a pool. Sums run in a fixed order: thread count does not change a bit.
use crate::env::*;
use crate::nn::*;
use crate::pool::Pool;
use crate::real::Real;
use crate::rng::Rng;
use std::sync::Mutex;

pub type Actor<T> = Net<T, NA>;
pub type Critic<T> = Net<T, NC>;

#[derive(Clone, Copy, Debug)]
pub struct Hyper {
    pub lr: f32, pub gamma: f32, pub lam: f32, pub clip: f32, pub entropy: f32, pub epochs: usize, pub minibatches: usize,
    pub horizon: usize, pub kl: f32, pub vf_lr: f32, pub log_std0: f32, pub log_std_min: f32, pub grad_clip: f32,
    pub plan: usize, // planned iterations: the step size limit falls to 5 % over them. 0 = open-ended
}
pub const HYPER_NAMES: &str = "lr gamma lam clip entropy epochs minibatches horizon kl vf_lr log_std0 log_std_min grad_clip plan";
pub const N_HYPER: usize = 14;
impl Hyper {
    pub fn default(task: Task) -> Hyper {
        let h = Hyper { lr: 1e-3, gamma: 0.99, lam: 0.95, clip: 0.2, entropy: 0.0, epochs: 4, minibatches: 8, horizon: 32, kl: 0.012, vf_lr: 1e-3,
                        log_std0: -0.5, log_std_min: -3.0, grad_clip: 1.0, plan: 0 };
        match task { Task::SwingUp => Hyper { entropy: 0.001, ..h }, Task::Track => Hyper { gamma: 0.97, ..h } }
    }
    /// Overrides in HYPER_NAMES order; NaN keeps the default.
    pub fn with(mut self, v: &[f64]) -> Hyper {
        let get = |i: usize, d: f64| v.get(i).copied().filter(|x| x.is_finite()).unwrap_or(d);
        let f = |i: usize, d: f32| get(i, d as f64) as f32;
        let u = |i: usize, d: usize| get(i, d as f64).max(1.0) as usize;
        self = Hyper { lr: f(0, self.lr), gamma: f(1, self.gamma), lam: f(2, self.lam), clip: f(3, self.clip), entropy: f(4, self.entropy), epochs: u(5, self.epochs),
                       minibatches: u(6, self.minibatches), horizon: u(7, self.horizon), kl: f(8, self.kl), vf_lr: f(9, self.vf_lr), log_std0: f(10, self.log_std0),
                       log_std_min: f(11, self.log_std_min), grad_clip: f(12, self.grad_clip), plan: get(13, self.plan as f64).max(0.0) as usize };
        self
    }
}

/// One time slice of one chunk: L samples.
#[repr(align(64))]
pub struct Block<T> { pub x: [[T; L]; NC], pub act: [T; L], pub logp: [T; L], pub val: [T; L], pub adv: [T; L], pub ret: [T; L] }
impl<T: Real> Block<T> { pub fn zero() -> Self { let z = [T::of(0.0); L]; Block { x: [z; NC], act: z, logp: z, val: z, adv: z, ret: z } } }

#[derive(Clone)]
pub struct Grads<T> { pub a: Actor<T>, pub c: Critic<T>, pub log_std: T, pub loss_pi: T, pub loss_v: T, pub kl: T }
impl<T: Real> Grads<T> { pub fn zero() -> Self { let z = T::of(0.0); Grads { a: Net::zero(), c: Net::zero(), log_std: z, loss_pi: z, loss_v: z, kl: z } } }

const LN_SQRT_2PI: f64 = 0.918_938_533_204_672_7;

/// Loss and gradient of one block, summed over its samples (the caller divides by the minibatch size through `inv_n`).
/// Policy: clipped surrogate, minus entropy bonus, plus a soft wall that keeps the mean inside the actuator's range.
#[inline(always)]
pub fn block_grad<T: Real>(actor: &Actor<T>, critic: &Critic<T>, log_std: T, b: &Block<T>, clip: T, entropy: T, inv_n: T, g: &mut Grads<T>) {
    let o = T::of;
    let (z, one) = (o(0.0), o(1.0));
    let mut tape = Tape::default();
    let xa: &[[T; L]; NA] = b.x[..NA].try_into().unwrap();
    let mu = actor.forward(xa, &mut tape);
    let inv_s = (-log_std).exp();
    let (mut d, mut dls, mut lp, mut kl) = ([z; L], [z; L], [z; L], [z; L]);
    let wall = o(0.05);
    for l in 0..L {
        let e = (b.act[l] - mu[l]) * inv_s;
        let logp = -(o(0.5) * e * e) - log_std - o(LN_SQRT_2PI);
        let dl = logp - b.logp[l];
        let r = dl.exp();
        let (s1, s2) = (r * b.adv[l], r.clamp(one - clip, one + clip) * b.adv[l]);
        let active = if s1 <= s2 { -(r * b.adv[l]) } else { z };
        let out = (mu[l].abs() - one).max(z);
        let side = if mu[l] > z { one } else { -one };
        lp[l] = (-(s1.min(s2)) + wall * out * out) * inv_n;
        d[l] = (active * e * inv_s + o(2.0) * wall * out * side) * inv_n;
        dls[l] = (active * (e * e - one) - entropy) * inv_n;
        kl[l] = (r - one - dl) * inv_n;
    }
    actor.backward(xa, &tape, &d, &mut g.a);
    g.log_std += sum(&dls);
    g.loss_pi += sum(&lp) - entropy * log_std * o(L as f64) * inv_n;
    g.kl += sum(&kl);
    let v = critic.forward(&b.x, &mut tape);
    let mut lv = [z; L];
    for l in 0..L { let e = v[l] - b.ret[l]; d[l] = e * inv_n; lv[l] = o(0.5) * e * e * inv_n; }
    critic.backward(&b.x, &tape, &d, &mut g.c);
    g.loss_v += sum(&lv);
}
#[inline(always)]
fn shard_body(a: &Actor<f32>, c: &Critic<f32>, ls: f32, bufs: &[ChunkBuf], idx: &[u32], horizon: usize, clip: f32, ent: f32, inv_n: f32, g: &mut Grads<f32>) {
    for &i in idx { block_grad(a, c, ls, &bufs[i as usize / horizon].b[i as usize % horizon], clip, ent, inv_n, g); }
}
multiversion! { fn shard_grad(a: &Actor<f32>, c: &Critic<f32>, ls: f32, bufs: &[ChunkBuf], idx: &[u32], horizon: usize, clip: f32, ent: f32, inv_n: f32, g: &mut Grads<f32>) = shard_body; }

pub struct ChunkBuf { b: Vec<Block<f32>>, rew: Vec<[f32; L]>, done: Vec<[bool; L]>, last: [f32; L], q: Vec<[f32; L]>, r: Vec<[f32; L]>, ended: f32, upright: f32, sum_rew: f64, adv: (f64, f64) }

/// Reward scale: keeps the critic's target near one whatever the horizon.
fn rew_scale(gamma: f32) -> f32 { 2.0 * (1.0 - gamma) }

/// Play `horizon` steps with exploration noise, then work out advantages.
#[inline(always)]
fn rollout_body(env: &mut Chunk<f32>, noise: &mut Rng<L>, a: &Actor<f32>, c: &Critic<f32>, ls: f32, h: &Hyper, buf: &mut ChunkBuf) {
    let mut tape = Tape::default();
    let std = Real::exp(ls);
    let scale = rew_scale(h.gamma);
    let mut xa = [[0f32; L]; NA];
    let mut xc = [[0f32; L]; NC];
    (buf.ended, buf.upright, buf.sum_rew) = (0.0, 0.0, 0.0);
    let steps = env.spec.steps as u32;
    for t in 0..h.horizon {
        let b = &mut buf.b[t];
        env.observe(&mut xa);
        env.observe_critic(&xa, &mut b.x);
        let mu = a.forward(&xa, &mut tape);
        b.val = c.forward(&b.x, &mut tape);
        let n = noise.normal();
        for l in 0..L {
            b.act[l] = mu[l] + std * n[l];
            b.logp[l] = -(0.5 * n[l] * n[l]) - ls - LN_SQRT_2PI as f32;
        }
        let mut r = [0f32; L];
        env.step(&b.act, &mut r);
        buf.sum_rew += sum(&r) as f64;
        for l in 0..L { r[l] *= scale; buf.done[t][l] = env.k[l] >= steps; }
        for l in 0..L { buf.q[t][l] = env.q[l]; buf.r[t][l] = env.q_ref(l); }
        if buf.done[t].iter().any(|&d| d) {
            // Episodes end because time is up, not because anything is over: value of where they stopped counts.
            env.observe(&mut xa);
            env.observe_critic(&xa, &mut xc);
            let v = c.forward(&xc, &mut tape);
            for l in 0..L {
                if buf.done[t][l] {
                    r[l] += h.gamma * v[l];
                    buf.ended += 1.0;
                    buf.upright += good(env, l) as u32 as f32;
                    env.reset(l, false);
                }
            }
        }
        buf.rew[t] = r;
    }
    env.observe(&mut xa);
    env.observe_critic(&xa, &mut xc);
    buf.last = c.forward(&xc, &mut tape);
    let mut next = buf.last;
    let mut acc = [0f32; L];
    for t in (0..h.horizon).rev() {
        let b = &mut buf.b[t];
        for l in 0..L {
            let m = if buf.done[t][l] { 0.0 } else { h.gamma };
            let delta = buf.rew[t][l] + m * next[l] - b.val[l];
            acc[l] = delta + m * h.lam * acc[l];
            b.adv[l] = acc[l];
            b.ret[l] = acc[l] + b.val[l];
        }
        next = b.val;
    }
    let (mut s, mut s2) = (0f64, 0f64);
    for b in &buf.b { s += sum(&b.adv) as f64; let mut q = [0f32; L]; for l in 0..L { q[l] = b.adv[l] * b.adv[l]; } s2 += sum(&q) as f64; }
    buf.adv = (s, s2);
}
/// Did the episode in lane l end where it should? Swing-up: near the top and slow. Track: within 50 mrad.
fn good(env: &Chunk<f32>, l: usize) -> bool {
    let e = Real::abs(env.error(l));
    match env.spec.task { Task::SwingUp => e < 0.2 && Real::abs(env.w[l]) < 1.0, Task::Track => e < 0.05 }
}
multiversion! { fn rollout(env: &mut Chunk<f32>, noise: &mut Rng<L>, a: &Actor<f32>, c: &Critic<f32>, ls: f32, h: &Hyper, buf: &mut ChunkBuf) = rollout_body; }

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Phase { Rollout = 0, Update = 1, Done = 2 }
const SHARDS: usize = 16;

#[derive(Clone, Copy, Default, Debug)]
pub struct Stats { pub iter: f64, pub samples: f64, pub reward: f64, pub good: f64, pub episodes: f64, pub kl: f64, pub lr: f64, pub log_std: f64, pub loss_pi: f64, pub loss_v: f64 }

struct Work { env: Box<Chunk<f32>>, noise: Rng<L> }

pub struct Trainer {
    pub h: Hyper,
    pub actor: Actor<f32>, pub critic: Critic<f32>, pub log_std: f32,
    opt_a: Adam, opt_c: Adam, opt_s: Adam, lr: f32,
    work: Vec<Mutex<Work>>, bufs: Vec<ChunkBuf>,
    order: Vec<u32>, rng: Rng<1>, shards: Vec<Grads<f32>>,
    phase: Phase, at: usize, epoch: usize, mb: usize, kl_sum: f64, loss: (f64, f64), kl_n: usize,
    pub stats: Stats,
    /// Angles for drawing: output angle and reference of every joint for each step of the last rollout, [step][joint].
    pub q_hist: Vec<f32>, pub r_hist: Vec<f32>,
    pool: Pool,
}

fn init<const N: usize>(net: &mut Net<f32, N>, rng: &mut Rng<1>, last: f32) {
    let mut n = |s: f32| rng.normal()[0] * s;
    let (a, b) = (1.0 / Real::sqrt(N as f32), 1.0 / Real::sqrt(H as f32));
    for r in net.w1.iter_mut() { for x in r { *x = n(a) } }
    for r in net.w2.iter_mut() { for x in r { *x = n(b) } }
    for x in net.w3.iter_mut() { *x = n(b * last) }
}

impl Trainer {
    /// `envs` is rounded up to whole chunks of 64.
    pub fn new(spec: &Spec, h: Hyper, envs: usize, seed: u64, threads: usize) -> Trainer {
        let nc = envs.div_ceil(L).max(1);
        let mut rng = Rng::<1>::new(seed ^ 0x5EED, 0);
        let (mut actor, mut critic) = (Net::zero(), Net::zero());
        init(&mut actor, &mut rng, 0.01);
        init(&mut critic, &mut rng, 0.5);
        let work = (0..nc).map(|c| {
            let mut env = Chunk::<f32>::new(spec, c, seed, N_SUB);
            for l in 0..L { env.reset(l, false); env.k[l] = ((c * L + l) * 7919 % spec.steps) as u32; } // spread the episode ends
            Mutex::new(Work { env, noise: Rng::new(seed ^ 0xA0_15E, c) })
        }).collect();
        let bufs = (0..nc).map(|_| ChunkBuf { b: (0..h.horizon).map(|_| Block::zero()).collect(), rew: vec![[0.0; L]; h.horizon], done: vec![[false; L]; h.horizon], last: [0.0; L],
                                              q: vec![[0.0; L]; h.horizon], r: vec![[0.0; L]; h.horizon], ended: 0.0, upright: 0.0, sum_rew: 0.0, adv: (0.0, 0.0) }).collect();
        Trainer { h, actor, critic, log_std: h.log_std0, opt_a: Adam::new(Actor::<f32>::LEN), opt_c: Adam::new(Critic::<f32>::LEN), opt_s: Adam::new(1), lr: h.lr, work, bufs,
                  order: (0..(nc * h.horizon) as u32).collect(), rng, shards: vec![Grads::zero(); SHARDS], phase: Phase::Rollout, at: 0, epoch: 0, mb: 0, kl_sum: 0.0, loss: (0.0, 0.0), kl_n: 0,
                  stats: Stats { log_std: h.log_std0 as f64, lr: h.lr as f64, ..Default::default() }, q_hist: vec![0.0; nc * L * h.horizon], r_hist: vec![0.0; nc * L * h.horizon], pool: Pool::new(threads) }
    }
    pub fn envs(&self) -> usize { self.work.len() * L }

    fn play(&self, c: usize, buf: &mut ChunkBuf) {
        let w = &mut *self.work[c].lock().unwrap();
        rollout(&mut w.env, &mut w.noise, &self.actor, &self.critic, self.log_std, &self.h, buf);
    }
    /// After the last chunk: normalise advantages over the whole batch, collect statistics, shuffle.
    fn finish_rollout(&mut self) {
        let n = (self.envs() * self.h.horizon) as f64;
        let (mut s, mut s2, mut rew, mut ended, mut good) = (0.0, 0.0, 0.0, 0.0, 0.0);
        let ne = self.envs();
        for (c, b) in self.bufs.iter().enumerate() {
            s += b.adv.0; s2 += b.adv.1; rew += b.sum_rew; ended += b.ended as f64; good += b.upright as f64;
            for t in 0..self.h.horizon {
                self.q_hist[t * ne + c * L..][..L].copy_from_slice(&b.q[t]);
                self.r_hist[t * ne + c * L..][..L].copy_from_slice(&b.r[t]);
            }
        }
        let mean = s / n;
        let k = (1.0 / ((s2 / n - mean * mean).max(0.0).sqrt() + 1e-8)) as f32;
        let mean = mean as f32;
        for b in self.bufs.iter_mut() { for b in b.b.iter_mut() { for l in 0..L { b.adv[l] = (b.adv[l] - mean) * k; } } }
        let st = &mut self.stats;
        st.samples += n;
        st.reward = rew / n;
        st.episodes = ended;
        if ended > 0.0 { st.good = good / ended; }
        (self.kl_sum, self.kl_n, self.loss) = (0.0, 0, (0.0, 0.0));
        self.shuffle();
    }
    fn shuffle(&mut self) { for i in (1..self.order.len()).rev() { let j = self.rng.below(0, i + 1); self.order.swap(i, j); } }
    fn mb_blocks(&self) -> usize { (self.order.len() / self.h.minibatches).max(1) }
    fn shard(&self, s: usize, g: &mut Grads<f32>) {
        let m = self.mb_blocks();
        let idx = &self.order[self.mb * m..][..m];
        let (a, b) = (m * s / SHARDS, m * (s + 1) / SHARDS);
        *g = Grads::zero();
        shard_grad(&self.actor, &self.critic, self.log_std, &self.bufs, &idx[a..b], self.h.horizon, self.h.clip, self.h.entropy, 1.0 / (m * L) as f32, g);
    }
    /// Add up the shards and take one Adam step.
    fn apply(&mut self) {
        let (first, rest) = self.shards.split_first_mut().unwrap();
        for g in rest.iter() {
            for (x, y) in first.a.flat_mut().iter_mut().zip(g.a.flat()) { *x += *y; }
            for (x, y) in first.c.flat_mut().iter_mut().zip(g.c.flat()) { *x += *y; }
            first.log_std += g.log_std; first.kl += g.kl; first.loss_pi += g.loss_pi; first.loss_v += g.loss_v;
        }
        let limit = |g: &mut [f32], max: f32| {
            let n = g.iter().map(|x| *x as f64 * *x as f64).sum::<f64>().sqrt() as f32;
            if n > max { let k = max / n; for x in g { *x *= k; } }
        };
        limit(first.a.flat_mut(), self.h.grad_clip);
        limit(first.c.flat_mut(), self.h.grad_clip);
        self.opt_a.step(self.actor.flat_mut(), first.a.flat(), self.lr);
        self.opt_c.step(self.critic.flat_mut(), first.c.flat(), self.h.vf_lr);
        let mut s = [self.log_std];
        self.opt_s.step(&mut s, &[first.log_std], self.lr);
        self.log_std = Real::clamp(s[0], self.h.log_std_min, 0.5);
        self.kl_sum += first.kl as f64;
        self.loss.0 += first.loss_pi as f64;
        self.loss.1 += first.loss_v as f64;
        self.kl_n += 1;
        self.mb += 1;
        if self.mb == self.h.minibatches.min(self.order.len()) {
            self.mb = 0;
            self.epoch += 1;
            self.shuffle();
            // step size follows the measured policy change of the last epoch, as in large-batch PPO practice
            let kl = self.kl_sum / self.kl_n as f64;
            if self.epoch == self.h.epochs {
                let st = &mut self.stats;
                let left = if self.h.plan == 0 { 1.0 } else { (1.0 - (st.iter + 1.0) as f32 / self.h.plan as f32).max(0.0) };
                if kl > 2.0 * self.h.kl as f64 { self.lr = (self.lr / 1.5).max(1e-5); }
                if kl < 0.5 * self.h.kl as f64 { self.lr *= 1.5; }
                self.lr = self.lr.min(1e-2 * (0.05 + 0.95 * left));
                (st.kl, st.lr, st.log_std, st.loss_pi, st.loss_v) = (kl, self.lr as f64, self.log_std as f64, self.loss.0 / self.kl_n as f64, self.loss.1 / self.kl_n as f64);
                st.iter += 1.0;
                self.epoch = 0;
            }
        }
    }

    /// One small unit of work, single-threaded: a chunk's rollout or a sixteenth of a minibatch.
    pub fn tick(&mut self) -> Phase {
        match self.phase {
            Phase::Rollout => {
                let mut buf = std::mem::replace(&mut self.bufs[self.at], ChunkBuf { b: vec![], rew: vec![], done: vec![], last: [0.0; L], q: vec![], r: vec![], ended: 0.0, upright: 0.0, sum_rew: 0.0, adv: (0.0, 0.0) });
                self.play(self.at, &mut buf);
                self.bufs[self.at] = buf;
                self.at += 1;
                if self.at == self.work.len() { self.finish_rollout(); self.at = 0; self.phase = Phase::Update; }
                Phase::Rollout
            }
            _ => {
                let mut g = std::mem::replace(&mut self.shards[self.at], Grads::zero());
                self.shard(self.at, &mut g);
                self.shards[self.at] = g;
                self.at += 1;
                if self.at < SHARDS { return Phase::Update; }
                self.at = 0;
                self.apply();
                if self.epoch == 0 && self.mb == 0 { self.phase = Phase::Rollout; return Phase::Done; }
                Phase::Update
            }
        }
    }

    /// A full iteration on all threads. Same result as ticking until `Done`.
    pub fn iterate(&mut self) {
        while self.phase != Phase::Rollout || self.at != 0 { self.tick(); }
        let mut bufs = std::mem::take(&mut self.bufs);
        {
            let slots: Vec<Mutex<&mut ChunkBuf>> = bufs.iter_mut().map(Mutex::new).collect();
            self.pool.run(slots.len(), &|c| self.play(c, &mut slots[c].lock().unwrap()));
        }
        self.bufs = bufs;
        self.finish_rollout();
        loop {
            let mut sh = std::mem::take(&mut self.shards);
            {
                let slots: Vec<Mutex<&mut Grads<f32>>> = sh.iter_mut().map(Mutex::new).collect();
                self.pool.run(SHARDS, &|s| self.shard(s, &mut slots[s].lock().unwrap()));
            }
            self.shards = sh;
            self.apply();
            if self.epoch == 0 && self.mb == 0 { break; }
        }
    }
}

// ------------------------------------------------------------------------------------------------ evaluation
/// Who is at the controls.
#[derive(Clone)]
pub enum Pilot { Policy(Box<Actor<f32>>), Classic([f64; N_GAINS]) }

pub const N_SCORE: usize = 16;
pub const SCORE_NAMES: &str = "success rms_err max_err settle_s rms_iq max_iq mean_abs_diq max_w tw_max tw_est_err reward grav_nm tc_nm play_rad kt load_loss";

/// Run L exam episodes of `secs` seconds and score each. Errors count over the last second (swing-up) or after the
/// first half second (track). Scores: see SCORE_NAMES.
#[inline(always)]
fn exam_body<T: Real>(spec: &Spec, id: usize, seed: u64, n_sub: usize, secs: f64, pilot: &Pilot, out: &mut [[f64; N_SCORE]; L]) {
    let mut env = Chunk::<T>::new(spec, id, seed, n_sub);
    for l in 0..L { env.reset(l, true); out[l] = [0.0; N_SCORE]; let d = env.draw(l); out[l][11..16].copy_from_slice(&d); }
    let steps = (secs * spec.rate_hz()).round() as usize;
    let tail = match spec.task { Task::SwingUp => steps - spec.rate_hz() as usize, Task::Track => (0.5 * spec.rate_hz()) as usize };
    let net = match pilot { Pilot::Policy(a) => Some(a.cast::<T>()), _ => None };
    let mut tape = Tape::default();
    let mut x = [[T::of(0.0); L]; NA];
    let mut rew = [T::of(0.0); L];
    let mut good = [true; L];
    let mut out_t = [0usize; L];
    for t in 0..steps {
        let i0 = env.iq;
        match pilot {
            Pilot::Policy(_) => { env.observe(&mut x); let u = net.as_ref().unwrap().forward(&x, &mut tape); env.step(&u, &mut rew); }
            Pilot::Classic(g) => env.step_classic(g, &mut rew),
        }
        for l in 0..L {
            let (e, w, i) = (env.error(l).f64().abs(), env.w[l].f64().abs(), env.i[l].f64());
            let o = &mut out[l];
            let near = match spec.task { Task::SwingUp => e < 0.2 && w < 1.0, Task::Track => e < 0.05 };
            if !near { out_t[l] = t + 1; }
            if t >= tail { good[l] &= near; o[1] += e * e; o[2] = o[2].max(e); }
            o[4] += i * i;
            o[5] = o[5].max(i.abs());
            o[6] += (env.iq[l] - i0[l]).f64().abs();
            o[7] = o[7].max(w);
            o[8] = o[8].max(env.tw[l].f64());
            o[9] = o[9].max((env.tw[l] - env.tw_e[l]).f64().abs());
            o[10] += rew[l].f64();
        }
    }
    for l in 0..L {
        let o = &mut out[l];
        let n = steps as f64;
        o[0] = good[l] as u32 as f64;
        o[1] = (o[1] / (steps - tail) as f64).sqrt();
        o[3] = if out_t[l] == steps { f64::NAN } else { out_t[l] as f64 / spec.rate_hz() };
        o[4] = (o[4] / n).sqrt();
        o[6] /= n;
        o[10] /= n;
    }
}
multiversion! { fn exam_f32(spec: &Spec, id: usize, seed: u64, n_sub: usize, secs: f64, pilot: &Pilot, out: &mut [[f64; N_SCORE]; L]) = exam_body::<f32>; }
multiversion! { fn exam_f64(spec: &Spec, id: usize, seed: u64, n_sub: usize, secs: f64, pilot: &Pilot, out: &mut [[f64; N_SCORE]; L]) = exam_body::<f64>; }

/// `episodes` is rounded up to a multiple of 64. `fine`: f64 at the reference simulator's 20 us step, else the training simulator.
pub fn exam(pool: &Pool, spec: &Spec, episodes: usize, seed: u64, secs: f64, fine: bool, pilot: &Pilot) -> Vec<[f64; N_SCORE]> {
    let n = episodes.div_ceil(L);
    let out: Vec<Mutex<[[f64; N_SCORE]; L]>> = (0..n).map(|_| Mutex::new([[0.0; N_SCORE]; L])).collect();
    pool.run(n, &|c| {
        let o = &mut *out[c].lock().unwrap();
        if fine { exam_f64(spec, c, seed, 0, secs, pilot, o) } else { exam_f32(spec, c, seed, N_SUB, secs, pilot, o) }
    });
    out.into_iter().flat_map(|m| m.into_inner().unwrap()).collect()
}

/// Mean reward plus share of successes for many controllers on the same episodes, all spread over the pool at once.
/// This is what classical gains are tuned on.
pub fn exam_many(pool: &Pool, spec: &Spec, episodes: usize, seed: u64, secs: f64, pilots: &[Pilot]) -> Vec<f64> {
    let n = episodes.div_ceil(L);
    let out: Vec<Mutex<f64>> = (0..n * pilots.len()).map(|_| Mutex::new(0.0)).collect();
    pool.run(out.len(), &|k| {
        let mut o = [[0.0; N_SCORE]; L];
        exam_f32(spec, k % n, seed, N_SUB, secs, &pilots[k / n], &mut o);
        *out[k].lock().unwrap() = o.iter().map(|r| r[0] + r[10]).sum::<f64>() / L as f64;
    });
    let v: Vec<f64> = out.into_iter().map(|m| m.into_inner().unwrap()).collect();
    v.chunks(n).map(|c| c.iter().sum::<f64>() / n as f64).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    /// Central differences on every kind of parameter, in f64, on the full PPO loss including clipping and the critic.
    #[test]
    fn gradient_matches_finite_differences() {
        let mut r = Rng::<1>::new(11, 0);
        let mut n = |s: f64| r.normal()[0] as f64 * s;
        let mut a = Actor::<f64>::zero();
        let mut c = Critic::<f64>::zero();
        for x in a.flat_mut() { *x = n(0.35); }
        for x in c.flat_mut() { *x = n(0.35); }
        let ls = -0.4;
        let mut b = Block::<f64>::zero();
        for k in 0..NC { for l in 0..L { b.x[k][l] = n(1.0); } }
        let mu = a.forward::<L>(b.x[..NA].try_into().unwrap(), &mut Tape::default());
        for l in 0..L {
            b.act[l] = mu[l] + n(0.7); b.adv[l] = n(1.0); b.ret[l] = n(1.0);
            let e = (b.act[l] - mu[l]) * f64::exp(-ls);
            b.logp[l] = -0.5 * e * e - ls - LN_SQRT_2PI + n(0.15); // old policy a bit different, so some samples are clipped
        }
        let loss = |a: &Actor<f64>, c: &Critic<f64>, ls: f64| { let mut g = Grads::zero(); block_grad(a, c, ls, &b, 0.2, 0.01, 1.0 / L as f64, &mut g); (g.loss_pi + g.loss_v, g) };
        let g = loss(&a, &c, ls).1;
        let (mut worst, mut checked) = (0f64, 0);
        let h = 1e-6;
        let mut cmp = |an: f64, num: f64| { let e = (an - num).abs() / (an.abs() + num.abs()).max(1e-4); worst = worst.max(e); checked += 1; };
        for k in (0..Actor::<f64>::LEN).step_by(3) {
            let (mut p, mut m) = (a.clone(), a.clone());
            p.flat_mut()[k] += h; m.flat_mut()[k] -= h;
            cmp(g.a.flat()[k], (loss(&p, &c, ls).0 - loss(&m, &c, ls).0) / (2.0 * h));
        }
        for k in (0..Critic::<f64>::LEN).step_by(3) {
            let (mut p, mut m) = (c.clone(), c.clone());
            p.flat_mut()[k] += h; m.flat_mut()[k] -= h;
            cmp(g.c.flat()[k], (loss(&a, &p, ls).0 - loss(&a, &m, ls).0) / (2.0 * h));
        }
        cmp(g.log_std, (loss(&a, &c, ls + h).0 - loss(&a, &c, ls - h).0) / (2.0 * h));
        println!("gradient check: {checked} parameters, worst relative error {worst:.1e}");
        assert!(worst < 1e-4 && checked > 1000);
    }
}
