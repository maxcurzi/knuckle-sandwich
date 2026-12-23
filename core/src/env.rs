//! Many randomised joints at once, seen through the firmware's eyes.
//!
//! `Chunk<T>` holds L joints in structure-of-arrays form. The same code runs
//!   - in f32 with coarse substeps for training (vectorised), and
//!   - in f64 with the reference simulator's fine substeps for the final exam, so a policy cannot pass by exploiting
//!     the training simulator's rounding or step size.
//! Controllers get what the ESP32 has: quantised and delayed encoder readings, its own speed estimate, its own thermal
//! model run on nominal parameters, and the current it asked for last time. Never the true state.
use crate::plant::*;
use crate::real::Real;
use crate::rng::Rng;
use crate::sim::H_FINE;

pub const L: usize = 64;           // joints per chunk
pub const NA: usize = 8;           // policy inputs (docs/ARCHITECTURE.md vocabulary, in this order)
pub const NC: usize = 16;          // critic inputs: the policy's, plus the true parameters of this joint (training only)
pub const OBS: [&str; NA] = ["cos_q", "sin_q", "w", "q_err", "w_ref", "iq_prev", "tw_norm", "qm_lag"];
pub const N_SUB: usize = 4;        // substeps per control period in training: 250 us
pub const N_GAINS: usize = 8;
pub const DERATE_K: f64 = 15.0;    // firmware current limit fades to zero over the last 15 K below T_w_max

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Task { SwingUp = 0, Track = 1 }

/// Reward weights, see `Chunk::reward`.
pub const N_REW: usize = 8;
pub const REW_SWING: [f64; N_REW] = [1.0, 1.0, 0.07, 1.0, 0.01, 0.2, 0.02, 14.0];
pub const REW_TRACK: [f64; N_REW] = [1.0, 0.5, 0.01, 0.1, 1.0, 10.0, 0.0, 0.0];

/// The task and the joint's data sheet: shared by all joints, and all the firmware knows.
#[derive(Clone)]
pub struct Spec {
    pub task: Task,
    pub nom: Params,
    pub lo: [f64; N_KEYS], pub hi: [f64; N_KEYS],
    pub ticks: usize,              // control periods per policy step
    pub steps: usize,              // policy steps per training episode
    pub i_lim: f64,                // current limit of this task (A)
    pub payload: (f64, f64),       // kg, range drawn per episode
    pub scale: [f64; NA],          // policy input scaling, 0 = not used
    pub rew: [f64; N_REW],
}

impl Spec {
    /// `lo`, `hi`: multiplicative randomisation per parameter (1, 1 = fixed), from Plant.rand.
    pub fn new(task: Task, p: Params, lo: [f64; N_KEYS], hi: [f64; N_KEYS]) -> Spec {
        let g = |k| p.g(k);
        let mut nom = p;
        let (ticks, secs, i_lim, payload, scale, rew);
        match task {
            Task::SwingUp => {
                // The heaviest torque the motor could make inside the continuous limit if the gears were perfect.
                // Every payload starts 25 % above it, so no episode can be solved by just lifting.
                i_lim = g(K::i_cont);
                let t = g(K::Kt) * i_lim * g(K::ratio);
                let m = |f: f64| (f * t / (g(K::arm_l) * g(K::g)) - 0.5 * g(K::arm_m)).max(0.0);
                payload = (m(1.25), m(1.65));
                nom.0[K::payload_m as usize] = m(1.45);
                ticks = 10; secs = 6.0;
                scale = [1.0, 1.0, 1.0 / 8.0, 0.0, 0.0, 1.0 / i_lim, 1.0, 100.0];
                rew = REW_SWING;
            }
            Task::Track => {
                i_lim = g(K::i_peak);
                let k = K::payload_m as usize;
                payload = (g(K::payload_m) * lo[k], g(K::payload_m) * hi[k]);
                ticks = 5; secs = 4.0;
                scale = [1.0, 1.0, 1.0 / 3.0, 60.0, 1.0 / 3.0, 1.0 / i_lim, 1.0, 100.0];
                rew = REW_TRACK;
            }
        }
        let steps = (secs / (ticks as f64 * g(K::dt_ctrl))).round() as usize;
        Spec { task, nom, lo, hi, ticks, steps, i_lim, payload, scale, rew }
    }
    pub fn rate_hz(&self) -> f64 { 1.0 / (self.ticks as f64 * self.nom.g(K::dt_ctrl)) }
}

/// Firmware constants in working precision.
#[derive(Clone, Copy)]
struct Nom<T> { dt: T, ratio: T, inv_n: T, lsb_m: T, lsb_o: T, inv_lsb_m: T, inv_lsb_o: T, td: T, turns: T, a_w: T, i_lim: T, t_max: T, t_amb: T, inv_trange: T,
                j: T, grav: T, tc: T, b: T, ktn: T, inv_ktn: T, inv_eta: T }
impl<T: Real> Nom<T> {
    fn new(s: &Spec) -> Nom<T> {
        let g = |k| s.nom.g(k);
        let (o, dt, n) = (T::of, g(K::dt_ctrl), g(K::ratio));
        let (lm, lo) = (std::f64::consts::TAU / g(K::enc_motor_bits).exp2(), std::f64::consts::TAU / g(K::enc_out_bits).exp2());
        Nom { dt: o(dt), ratio: o(n), inv_n: o(1.0 / n), lsb_m: o(lm), lsb_o: o(lo), inv_lsb_m: o(1.0 / lm), inv_lsb_o: o(1.0 / lo), td: o(g(K::enc_delay)), turns: o(g(K::enc_out_turns)),
              a_w: o(dt / (dt + g(K::w_filter_s))), i_lim: o(s.i_lim), t_max: o(g(K::T_w_max)), t_amb: o(g(K::T_amb)), inv_trange: o(1.0 / (g(K::T_w_max) - g(K::T_amb))),
              j: o(s.nom.inertia() + g(K::J_rotor) * n * n), grav: o(s.nom.grav()), tc: o(g(K::tc_out) + g(K::tc_rotor) * n), b: o(g(K::b_out) + g(K::b_rotor) * n * n),
              ktn: o(g(K::Kt) * n), inv_ktn: o(1.0 / (g(K::Kt) * n)), inv_eta: o(1.0 / g(K::eta)) }
    }
}

/// What the firmware knows at one instant, unscaled.
#[derive(Clone, Copy)]
pub struct Seen<T> { pub q_m: T, pub qm_m: T, pub w_e: T, pub iq: T, pub tw_e: T }

/// Policy inputs in vocabulary order. The firmware computes exactly this:
/// cos and sin of the output encoder, estimated output speed (rad/s), reference minus encoder wrapped to [-pi, pi] (rad),
/// reference speed (rad/s), last current command (A), winding estimate as a share of the allowed rise,
/// motor encoder / ratio - output encoder (rad). Each times its scale.
#[inline(always)]
fn features<T: Real>(n: &Nom<T>, s: &[T; NA], x: &Seen<T>, qr: T, wr: T) -> [T; NA] {
    let (si, co) = x.q_m.sin_cos();
    [co * s[0], si * s[1], x.w_e * s[2], (qr - x.q_m).wrap() * s[3], wr * s[4], x.iq * s[5],
     (x.tw_e - n.t_amb) * n.inv_trange * s[6], (x.qm_m * n.inv_n - x.q_m) * s[7]]
}

/// Firmware current limit: the task's limit, faded out as the firmware's own winding estimate nears the maximum.
#[inline(always)]
fn limit<T: Real>(n: &Nom<T>, tw_e: T) -> T { n.i_lim * ((n.t_max - tw_e) * T::of(1.0 / DERATE_K)).clamp(T::of(0.0), T::of(1.0)) }

/// Swing-up: push with the motion in proportion to the missing energy, then catch with PD and gravity feed-forward,
/// at the latest where the motor can carry the load by itself. Returns Nm.
/// Gains: energy gain (1/J), energy margin (fraction), catch angle (rad), catch speed (rad/s), Kp, Kd (Nm/rad, Nms/rad), friction share,
/// turn-round speed (rad/s). `slow` is the output angle through a 20 ms filter: while the rotor crosses the play its speed says
/// nothing about the arm, so the direction of the push comes from the output encoder.
#[inline(always)]
fn pump_and_catch<T: Real>(n: &Nom<T>, g: &[T; N_GAINS], x: &Seen<T>, slow: &mut T, goal: T) -> T {
    let one = T::of(1.0);
    let (s, c) = x.q_m.sin_cos();
    let w = x.w_e;
    let e = (x.q_m - goal).wrap();
    let wo = (x.q_m - *slow) * T::of(1.0 / 0.02);
    *slow += wo * n.dt;
    let energy = T::of(0.5) * n.j * wo * wo - n.grav * c;
    // push with the motion; at a turning point push back down, or motor plus stiction would hold the arm there
    let still = if s > T::of(0.1) { -one } else { one };
    let dir = if wo > g[7] { one } else if wo < -g[7] { -one } else { still };
    let missing = n.grav * (one + g[1]) - energy;
    let pump = dir * (g[0] * missing * n.i_lim * n.ktn + g[6] * n.tc);
    let hold = -(g[4] * e) - g[5] * w + n.grav * s + g[6] * n.tc * (w * T::of(20.0)).tanh();
    let near = e.abs() * (one / g[2]) + w.abs() * (one / g[3]);
    // so high up that the motor can carry the load: no more pumping, go to the top
    let top = c < T::of(0.0) && n.grav * s.abs() < T::of(0.8) * n.i_lim * n.ktn / n.inv_eta;
    if near < one || top { hold } else { pump }
}

/// Tracking: computed torque on nominal data, PI + D on the error, friction feed-forward from the reference speed. Returns Nm.
/// Gains: Kp, Kd, Ki, friction share, friction speed (rad/s), integrator limit (Nm), model share, load-loss share.
#[inline(always)]
fn computed_torque<T: Real>(n: &Nom<T>, g: &[T; N_GAINS], x: &Seen<T>, integ: &mut T, r: (T, T, T)) -> T {
    let one = T::of(1.0);
    let e = (r.0 - x.q_m).wrap();
    let model = g[6] * (n.j * r.2 + n.grav * r.0.sin()) + n.b * r.1;
    let dir = (r.1 / g[4]).tanh();
    let lossy = model.abs() * (n.inv_eta - one) * g[7] * dir;
    *integ = (*integ + g[2] * e * n.dt).clamp(-g[5], g[5]);
    model + lossy + g[3] * n.tc * dir + g[0] * e + g[1] * (r.1 - x.w_e) + *integ
}

type V<T> = [T; L];

#[repr(align(64))]
pub struct Chunk<T: Real> {
    pub spec: Spec,
    n: Nom<T>,
    der_nom: Der<T>,
    n_sub: usize,
    der: [V<T>; N_DER],
    // true state
    pub q: V<T>, d: V<T>, wm: V<T>, pub w: V<T>, pub i: V<T>, pub tw: V<T>, th: V<T>,
    // what the firmware sees and remembers
    pm: V<T>, po: V<T>, em: V<T>, eo: V<T>, vm: V<T>, vo: V<T>, // sensor count phase, smooth error amplitude and phase
    qm_m: V<T>, pub q_m: V<T>, pub w_e: V<T>, pub tw_e: V<T>, th_e: V<T>, pub iq: V<T>, integ: V<T>,
    // reference: c + sum of a_j (1 - cos(o_j t)), so it starts at rest
    c: V<T>, a: [V<T>; 3], o: [V<T>; 3],
    pub t: V<T>,                   // s into the episode
    pub k: [u32; L],               // policy steps into the episode
    rng: Rng<L>,
}

impl<T: Real> Chunk<T> {
    /// `id` fixes the random streams. `n_sub` 0 = the reference simulator's fine step.
    pub fn new(spec: &Spec, id: usize, seed: u64, n_sub: usize) -> Box<Chunk<T>> {
        let dt = spec.nom.g(K::dt_ctrl);
        let n_sub = if n_sub == 0 { (dt / H_FINE - 1e-9).ceil() as usize } else { n_sub };
        let z = [T::of(0.0); L];
        let der_nom = Der::new(&spec.nom, dt / n_sub as f64, dt);
        Box::new(Chunk { spec: spec.clone(), n: Nom::new(spec), der_nom, n_sub, der: [z; N_DER], q: z, d: z, wm: z, w: z, i: z, tw: z, th: z,
                         pm: z, po: z, em: z, eo: z, vm: z, vo: z, qm_m: z, q_m: z, w_e: z, tw_e: z, th_e: z, iq: z, integ: z, c: z, a: [z; 3], o: [z; 3], t: z, k: [0; L], rng: Rng::new(seed, id) })
    }

    /// Draw a new joint and a new episode for lane l. Exams start hanging (or on the reference), cold.
    #[inline(never)]
    pub fn reset(&mut self, l: usize, exam: bool) {
        let s = &self.spec;
        let r = &mut self.rng;
        let mut p = s.nom;
        // static and Coulomb friction share one draw: a tight gearbox is tight in both
        let mut fr = 0.0;
        for k in 0..N_KEYS {
            let u = r.uni(l) as f64;
            if k == K::tc_out as usize { fr = u; }
            let u = if k == K::ts_out as usize { fr } else { u };
            p.0[k] *= s.lo[k] + (s.hi[k] - s.lo[k]) * u;
        }
        p.0[K::eta as usize] = p.g(K::eta).min(0.98);
        p.0[K::payload_m as usize] = r.range(l, s.payload.0, s.payload.1);
        let dt = p.g(K::dt_ctrl);
        Der::<T>::new(&p, dt / self.n_sub as f64, dt).store(&mut self.der, l);
        let o = T::of;
        let pi = std::f64::consts::PI;
        let (mut q, mut w);
        match s.task {
            Task::SwingUp => {
                let hang = r.uni(l) < 0.5 || exam;
                q = r.range(l, -1.0, 1.0);
                w = r.range(l, -8.0, 8.0);
                if hang { q *= 0.05; w = 0.0; } else { q *= pi; }
                self.c[l] = o(pi);
            }
            Task::Track => {
                let c = r.range(l, -pi, pi);
                self.c[l] = o(c);
                q = c + r.range(l, -0.02, 0.02) * (!exam) as u32 as f64;
                w = 0.0;
                for j in 0..3 {
                    self.a[j][l] = o(r.range(l, -0.4, 0.4));
                    self.o[j][l] = o(2.0 * pi * r.range(l, 0.1, 0.8));
                }
            }
        }
        let play = p.g(K::backlash);
        self.d[l] = o(r.range(l, -0.5, 0.5) * play);
        (self.pm[l], self.po[l]) = (o(r.uni(l) as f64), o(r.uni(l) as f64));
        (self.em[l], self.eo[l]) = (o(p.g(K::enc_motor_err)), o(p.g(K::enc_out_err)));
        (self.vm[l], self.vo[l]) = (o(r.range(l, 0.0, 2.0 * pi)), o(r.range(l, 0.0, 2.0 * pi)));
        let (warm, err) = (r.range(l, 0.0, 60.0), r.range(l, -5.0, 5.0));
        let t0 = p.g(K::T_amb) + if exam { 0.0 } else { warm };
        (self.q[l], self.w[l], self.wm[l], self.i[l]) = (o(q), o(w), o(w * p.g(K::ratio)), o(0.0));
        (self.tw[l], self.th[l]) = (o(t0), o(t0));
        (self.tw_e[l], self.th_e[l]) = (o(t0 + if exam { 0.0 } else { err }), o(t0));
        (self.iq[l], self.integ[l], self.t[l], self.k[l]) = (o(0.0), o(0.0), o(0.0), 0);
        self.sense(l);
        self.w_e[l] = o(w);
        if self.spec.task == Task::SwingUp { self.integ[l] = self.q_m[l]; }
    }

    #[inline(always)]
    fn sense(&mut self, l: usize) {
        let n = &self.n;
        let qm = n.ratio * (self.q[l] + self.d[l]) - self.wm[l] * n.td;
        let q = self.q[l] - self.w[l] * n.td;
        let qm = qm + self.em[l] * (qm + self.vm[l]).sin();
        let q = q + self.eo[l] * (n.turns * q + self.vo[l]).sin();
        self.qm_m[l] = ((qm * n.inv_lsb_m + self.pm[l]).round() - self.pm[l]) * n.lsb_m;
        self.q_m[l] = ((q * n.inv_lsb_o + self.po[l]).round() - self.po[l]) * n.lsb_o;
    }

    /// One control period with the current reference `self.iq`.
    #[inline(always)]
    fn tick(&mut self) {
        let z = T::of(0.0);
        let (mut r, mut inv_r, mut a, mut r_1ma, mut i2, mut heat) = ([z; L], [z; L], [z; L], [z; L], [z; L], [z; L]);
        for l in 0..L {
            let e = Elec::new(&Der::load(&self.der, l), self.tw[l]);
            (r[l], inv_r[l], a[l], r_1ma[l]) = (e.rw, e.inv_r, e.a, e.r_1ma);
        }
        for _ in 0..self.n_sub {
            for l in 0..L {
                let x = Dyn { q: self.q[l], d: self.d[l], wm: self.wm[l], w: self.w[l], i: self.i[l] };
                let el = Elec { rw: r[l], inv_r: inv_r[l], a: a[l], r_1ma: r_1ma[l] };
                let (x, f) = substep::<T, true>(&x, &el, &Der::load(&self.der, l), self.iq[l], z);
                (self.q[l], self.d[l], self.wm[l], self.w[l], self.i[l]) = (x.q, x.d, x.wm, x.w, x.i);
                i2[l] += f.heat_i2;
                heat[l] += f.e_fric + f.e_damp;
            }
        }
        let k = T::of(1.0 / self.n_sub as f64);
        let inv_dt = T::of(1.0) / self.n.dt;
        for l in 0..L {
            let e = Der::load(&self.der, l);
            (self.tw[l], self.th[l]) = thermal(&e, r[l], self.tw[l], self.th[l], i2[l] * k, heat[l] * inv_dt);
            let old = self.qm_m[l];
            self.sense(l);
            self.w_e[l] += self.n.a_w * ((self.qm_m[l] - old) * inv_dt * self.n.inv_n - self.w_e[l]);
            // the firmware's own winding model: measured current, data-sheet parameters, no friction heat
            let en = &self.der_nom;
            (self.tw_e[l], self.th_e[l]) = thermal(en, en.resistance(self.tw_e[l]), self.tw_e[l], self.th_e[l], self.i[l] * self.i[l], z);
            self.t[l] += self.n.dt;
        }
    }

    /// Reference angle, speed and acceleration at time t of lane l.
    #[inline(always)]
    fn reference(&self, l: usize) -> (T, T, T) {
        let (mut q, mut w, mut a) = (self.c[l], T::of(0.0), T::of(0.0));
        if self.spec.task == Task::Track {
            for j in 0..3 {
                let (s, c) = (self.o[j][l] * self.t[l]).sin_cos();
                let (m, o) = (self.a[j][l], self.o[j][l]);
                q += m * (T::of(1.0) - c); w += m * o * s; a += m * o * o * c;
            }
        }
        (q, w, a)
    }
    pub fn q_ref(&self, l: usize) -> T { self.reference(l).0 }

    /// Policy inputs, already scaled. Exactly what the firmware computes.
    #[inline(always)]
    pub fn observe(&self, x: &mut [V<T>; NA]) {
        let s: [T; NA] = std::array::from_fn(|k| T::of(self.spec.scale[k]));
        for l in 0..L {
            let (qr, wr, _) = self.reference(l);
            let f = features(&self.n, &s, &self.seen(l), qr, wr);
            for k in 0..NA { x[k][l] = f[k]; }
        }
    }
    #[inline(always)]
    fn seen(&self, l: usize) -> Seen<T> { Seen { q_m: self.q_m[l], qm_m: self.qm_m[l], w_e: self.w_e[l], iq: self.iq[l], tw_e: self.tw_e[l] } }
    /// The critic also sees what makes this joint different, and the true speed. It is thrown away after training.
    #[inline(always)]
    pub fn observe_critic(&self, x: &[V<T>; NA], y: &mut [V<T>; NC]) {
        y[..NA].copy_from_slice(x);
        let e = &self.der_nom;
        let o = T::of;
        let (g, k, c, p) = (o(1.0) / e.grav.max(o(0.1)), o(10.0) / e.kt, o(0.5) / e.tc.max(o(0.01)), o(0.5) / e.half_play.max(o(1e-4)));
        for l in 0..L {
            let d = Der::load(&self.der, l);
            y[8][l] = d.grav * g;
            y[9][l] = d.kt * k - o(10.0);
            y[10][l] = d.load * o(3.0);
            y[11][l] = d.tc * c;
            y[12][l] = d.half_play * p;
            y[13][l] = self.w[l] * o(1.0 / 6.0);
            y[14][l] = self.reference(l).2 * o(0.05);
            y[15][l] = self.d[l] * o(60.0);
        }
    }

    /// One policy step: `u` in units of the task's current limit, held for `ticks` control periods. Returns the reward.
    #[inline(always)]
    pub fn step(&mut self, u: &V<T>, rew: &mut V<T>) {
        let mut du = [T::of(0.0); L];
        for l in 0..L {
            let lim = limit(&self.n, self.tw_e[l]);
            let iq = (u[l] * self.n.i_lim).clamp(-lim, lim);
            du[l] = iq - self.iq[l];
            self.iq[l] = iq;
        }
        for _ in 0..self.spec.ticks { self.tick(); }
        for l in 0..L { self.k[l] += 1; }
        self.reward(&du, rew);
    }

    #[inline(always)]
    fn reward(&self, du: &V<T>, rew: &mut V<T>) {
        let c: [T; N_REW] = std::array::from_fn(|k| T::of(self.spec.rew[k]));
        let one = T::of(1.0);
        let half = T::of(0.5);
        let inv_i = one / self.n.i_lim;
        if self.spec.task == Task::SwingUp {
            // height + bonus for standing still at the top - effort - jerky current - overspeed
            let (kq, kw) = (one / (c[2] * c[2]), one / (c[3] * c[3]));
            for l in 0..L {
                let h = half * (one - self.q[l].cos());
                let e = (self.q[l] - self.c[l]).wrap();
                let near = (-(e * e * kq + self.w[l] * self.w[l] * kw)).exp();
                let (u, j) = (self.iq[l] * inv_i, du[l] * inv_i);
                let over = (self.w[l].abs() - c[7]).max(T::of(0.0));
                rew[l] = c[0] * h + c[1] * near - c[4] * u * u - c[5] * j * j - c[6] * over * over;
            }
        } else {
            // sharp and wide reward for small error - distance, so that a lost arm finds its way back - jerky current
            let (k1, k2) = (one / (c[2] * c[2]), one / (c[3] * c[3]));
            for l in 0..L {
                let e = self.error(l);
                let j = du[l] * inv_i;
                rew[l] = c[0] * (-(e * e * k1)).exp() + c[1] * (-(e * e * k2)).exp() - c[4] * e.abs() - c[5] * j * j;
            }
        }
    }

    /// The classical controller for the same duration, run at the full control rate as the firmware would.
    #[inline(always)]
    pub fn step_classic(&mut self, g: &[f64; N_GAINS], rew: &mut V<T>) {
        let g: [T; N_GAINS] = g.map(T::of);
        let i0 = self.iq;
        for _ in 0..self.spec.ticks {
            for l in 0..L {
                let x = self.seen(l);
                let tau = if self.spec.task == Task::SwingUp { pump_and_catch(&self.n, &g, &x, &mut self.integ[l], self.c[l]) } else { let r = self.reference(l); computed_torque(&self.n, &g, &x, &mut self.integ[l], r) };
                let lim = limit(&self.n, self.tw_e[l]);
                self.iq[l] = (tau * self.n.inv_ktn).clamp(-lim, lim);
            }
            self.tick();
        }
        let mut du = [T::of(0.0); L];
        for l in 0..L { self.k[l] += 1; du[l] = self.iq[l] - i0[l]; }
        self.reward(&du, rew);
    }

    /// True angle error to the goal or reference (wrapped).
    #[inline(always)]
    pub fn error(&self, l: usize) -> T { (self.q[l] - self.reference(l).0).wrap() }
    /// Parameters of the joint in lane l, for looking at the worst episodes: gravity torque, friction, play (rad), Kt, load loss.
    pub fn draw(&self, l: usize) -> [f64; 5] {
        let d = Der::load(&self.der, l);
        [d.grav.f64(), d.tc.f64(), 2.0 * d.half_play.f64(), d.kt.f64(), d.load.f64()]
    }
}

/// One controller for one joint, fed with what kn_get reports: what the firmware runs, for the live view, for tests and as
/// the reference the C code is compared with.
#[derive(Clone)]
pub struct Live {
    pub spec: Spec,
    n: Nom<f64>, der: Der<f64>,
    net: Option<Box<crate::nn::Net<f64, NA>>>, gains: [f64; N_GAINS],
    pub iq: f64, integ: f64, pub tw_e: f64, th_e: f64, k: usize,
    pub x: [f64; NA],
}
impl Live {
    pub fn new(spec: &Spec, pilot: &crate::ppo::Pilot) -> Live {
        let dt = spec.nom.g(K::dt_ctrl);
        let (net, gains) = match pilot { crate::ppo::Pilot::Policy(a) => (Some(Box::new(a.cast())), [0.0; N_GAINS]), crate::ppo::Pilot::Classic(g) => (None, *g) };
        let t0 = spec.nom.g(K::T_amb);
        Live { spec: spec.clone(), n: Nom::new(spec), der: Der::new(&spec.nom, dt, dt), net, gains, iq: 0.0, integ: 0.0, tw_e: t0, th_e: t0, k: 0, x: [0.0; NA] }
    }
    pub fn reset(&mut self) { let t0 = self.spec.nom.g(K::T_amb); (self.iq, self.integ, self.tw_e, self.th_e, self.k) = (0.0, 0.0, t0, t0, 0); }
    /// Call once per control period with the 16 signals and the reference (angle, speed, acceleration). Returns iq_ref.
    pub fn act(&mut self, s: &[f64; 16], r: (f64, f64, f64)) -> f64 {
        let r = if self.spec.task == Task::SwingUp { (std::f64::consts::PI, 0.0, 0.0) } else { r };
        if self.k > 0 { (self.tw_e, self.th_e) = thermal(&self.der, self.der.resistance(self.tw_e), self.tw_e, self.th_e, s[5] * s[5], 0.0); }
        let x = Seen { q_m: s[13], qm_m: s[12], w_e: s[14], iq: self.iq, tw_e: self.tw_e };
        if self.k == 0 && self.spec.task == Task::SwingUp { self.integ = x.q_m; }
        let lim = limit(&self.n, self.tw_e);
        match &self.net {
            Some(net) => if self.k % self.spec.ticks == 0 {
                self.x = features(&self.n, &self.spec.scale, &x, r.0, r.1);
                let y = net.forward::<1>(&self.x.map(|v| [v]), &mut Default::default())[0];
                self.iq = (y * self.n.i_lim).clamp(-lim, lim);
            },
            None => {
                let tau = if self.spec.task == Task::SwingUp { pump_and_catch(&self.n, &self.gains, &x, &mut self.integ, r.0) } else { computed_torque(&self.n, &self.gains, &x, &mut self.integ, r) };
                self.iq = (tau * self.n.inv_ktn).clamp(-lim, lim);
            }
        }
        self.k += 1;
        self.iq
    }
}
