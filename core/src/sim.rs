//! One joint in f64 with fine substeps: the reference simulator behind the C ABI, the FMU and the studio's live view.
use crate::plant::*;

/// Target substep (s). 20 us keeps the first-order terms (friction, contact damping) well below 0.1 %.
pub const H_FINE: f64 = 2.0e-5;

#[derive(Clone)]
pub struct Sim {
    pub p: Params,
    der: Der<f64>,
    dt: f64, h_target: f64, n: usize,
    pub t: f64,
    pub x: Dyn<f64>,
    pub tw: f64, pub th: f64,
    phase: (f64, f64),         // where the sensors' steps fall, a fraction of one count
    wave: (f64, f64),          // phase of the sensors' smooth error (rad)
    pub qm_meas: f64, pub q_meas: f64, pub w_est: f64,
    v: f64, tau_out: f64, i_bus: f64, p_loss: f64,
    pub e: [f64; 5],           // energy totals (J): electrical in, resistance (winding, driver, wires), friction, flank damping, external torque in
}

fn splitmix(s: &mut u64) -> f64 {
    *s = s.wrapping_add(0x9E37_79B9_7F4A_7C15);
    let mut z = *s;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    ((z ^ (z >> 31)) >> 11) as f64 / (1u64 << 53) as f64
}

impl Sim {
    pub fn new(p: Params) -> Sim {
        let dt = p.g(K::dt_ctrl);
        let mut s = Sim {
            p, der: Der::new(&p, H_FINE, dt), dt: 0.0, h_target: H_FINE, n: 1, t: 0.0, x: Dyn { q: 0.0, d: 0.0, wm: 0.0, w: 0.0, i: 0.0 },
            tw: 0.0, th: 0.0, phase: (0.0, 0.0), wave: (0.0, 0.0), qm_meas: 0.0, q_meas: 0.0, w_est: 0.0, v: 0.0, tau_out: 0.0, i_bus: 0.0, p_loss: 0.0, e: [0.0; 5],
        };
        s.set_dt(dt);
        s.reset(0.0, 0.0, 0);
        s
    }
    fn set_dt(&mut self, dt: f64) {
        if dt != self.dt {
            self.n = (dt / self.h_target - 1e-9).ceil().max(1.0) as usize;
            self.dt = dt;
            self.der = Der::new(&self.p, dt / self.n as f64, dt);
        }
    }
    pub fn set_substep(&mut self, h: f64) { if h > 0.0 { self.h_target = h; let dt = self.dt; self.dt = 0.0; self.set_dt(dt); } }
    /// Change one parameter while running (payload slider, wear study). Returns false if the value is not allowed.
    pub fn set_param(&mut self, i: usize, v: f64) -> bool {
        if i >= N_KEYS { return false; }
        let mut a = self.p.0;
        a[i] = v;
        match Params::new(&a) {
            Some(p) => { self.p = p; let dt = self.dt; self.dt = 0.0; self.set_dt(dt); true }
            None => false,
        }
    }
    /// Seed 0 gives the nominal start: gear centred in its play, sensor counts aligned. Any other seed draws both.
    pub fn reset(&mut self, q: f64, w: f64, seed: u64) {
        let mut s = seed;
        let (a, b, c) = if seed == 0 { (0.5, 0.0, 0.0) } else { (splitmix(&mut s), splitmix(&mut s), splitmix(&mut s)) };
        self.phase = (b, c);
        self.wave = if seed == 0 { (0.0, 0.0) } else { (std::f64::consts::TAU * splitmix(&mut s), std::f64::consts::TAU * splitmix(&mut s)) };
        self.t = 0.0;
        self.x = Dyn { q, d: (a - 0.5) * self.p.g(K::backlash), wm: w * self.p.g(K::ratio), w, i: 0.0 };
        self.tw = self.p.g(K::T_amb);
        self.th = self.tw;
        self.e = [0.0; 5];
        (self.v, self.tau_out, self.i_bus, self.p_loss) = (0.0, 0.0, 0.0, 0.0);
        self.sense();
        self.w_est = w;
    }
    pub fn qm(&self) -> f64 { self.p.g(K::ratio) * (self.x.q + self.x.d) }
    /// Encoders: value a transport delay ago, bent by the magnet's and pinion's eccentricity, rounded to the sensor's counts
    /// (turns are tracked, so no wrap here).
    fn sense(&mut self) {
        let td = self.p.g(K::enc_delay);
        let q = |x: f64, bits: f64, ph: f64| { let l = std::f64::consts::TAU / bits.exp2(); ((x / l + ph).round() - ph) * l };
        let (a, b) = (self.qm() - self.x.wm * td, self.x.q - self.x.w * td);
        self.qm_meas = q(a + self.p.g(K::enc_motor_err) * (a + self.wave.0).sin(), self.p.g(K::enc_motor_bits), self.phase.0);
        self.q_meas = q(b + self.p.g(K::enc_out_err) * (self.p.g(K::enc_out_turns) * b + self.wave.1).sin(), self.p.g(K::enc_out_bits), self.phase.1);
    }
    pub fn step<const CURRENT: bool>(&mut self, u: f64, tau_ext: f64, dt: f64) {
        if !(dt > 0.0) { return; }
        self.set_dt(dt);
        let e = self.der;
        let u = if CURRENT { u.clamp(-e.i_peak, e.i_peak) } else { u };
        let el = Elec::new(&e, self.tw);
        let (mut i2, mut heat, mut p_in, mut tau) = (0.0, 0.0, 0.0, 0.0);
        for _ in 0..self.n {
            let (x, f) = substep::<f64, CURRENT>(&self.x, &el, &e, u, tau_ext);
            self.x = x;
            self.v = f.v;
            i2 += f.heat_i2;
            heat += f.e_fric + f.e_damp;
            p_in += 1.5 * f.v * f.i_avg;
            tau += f.tau - f.fric_o;
            self.e[2] += f.e_fric;
            self.e[3] += f.e_damp;
            self.e[4] += tau_ext * f.w_mid * e.h;
        }
        let k = 1.0 / self.n as f64;
        let (p_cu, p_fr) = (1.5 * (el.rw + e.r_ext) * i2 * k, heat / dt);
        self.e[0] += p_in * k * dt;
        self.e[1] += p_cu * dt;
        (self.tw, self.th) = thermal(&e, el.rw, self.tw, self.th, i2 * k, p_fr);
        self.t += dt;
        self.tau_out = tau * k;
        self.i_bus = p_in * k / self.p.g(K::v_bus);
        self.p_loss = p_cu + p_fr;
        let old = self.qm_meas;
        self.sense();
        self.w_est += dt / (dt + self.p.g(K::w_filter_s)) * ((self.qm_meas - old) / dt / self.p.g(K::ratio) - self.w_est);
    }
    /// t qm wm q w iq vq Tw Th tau_out i_bus p_loss qm_meas q_meas w_est tau_grav
    pub fn get(&self) -> [f64; 16] {
        let x = &self.x;
        [self.t, self.qm(), x.wm, x.q, x.w, x.i, self.v, self.tw, self.th, self.tau_out, self.i_bus, self.p_loss,
         self.qm_meas, self.q_meas, self.w_est, -self.p.grav() * x.q.sin()]
    }
    /// Running energy totals since reset, then stored energy: electrical in, resistance (winding, driver, wires), friction, flank damping, external
    /// torque in, kinetic, height, gear spring, winding field. First five and last four balance.
    pub fn energy(&self) -> [f64; 9] {
        let (p, x) = (&self.p, &self.x);
        let dz = crate::real::Real::shrink(x.d, 0.5 * p.g(K::backlash));
        [self.e[0], self.e[1], self.e[2], self.e[3], self.e[4],
         0.5 * p.g(K::J_rotor) * x.wm * x.wm + 0.5 * p.inertia() * x.w * x.w,
         p.grav() * (1.0 - x.q.cos()), 0.5 * p.g(K::k_out) * dz * dz, 0.75 * p.g(K::L) * x.i * x.i]
    }
}
