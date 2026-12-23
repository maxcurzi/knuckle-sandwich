//! The Knuckle joint. One source for the native library, the FMU and the browser.
//!
//! State: output angle `q` (0 = arm hanging down, pi = upright), gear deflection `d = qm/ratio - q` seen at the output,
//! motor speed `wm`, output speed `w`, q-axis current `i` (phase amplitude), winding and housing temperature.
//! Keeping `d` instead of the motor angle keeps the small number small, which is what makes f32 good enough for training.
//!
//!   L di/dt        = v - (R(Tw) + R_ext) i - (2/3) Kt wm,   |v| <= v_bus/sqrt(3)
//!   J_rotor dwm/dt = Kt i - tau/ratio - b_rotor wm - friction(tc_rotor)
//!   J dw/dt        = tau + tau_ext - G sin q - b_out w - friction(tc_out + stribeck + (1-eta)|tau|)
//!   tau            = k dz(d) + c (wm/ratio - w), only while the flanks touch, and never pulling them together
//!   C_w dTw/dt     = 1.5 R i^2 - (Tw-Th)/R_wh
//!   C_h dTh/dt     = (Tw-Th)/R_wh - (Th-T_amb)/R_ha + friction heat + 1.5 R_ext i^2
//!
//! Friction is an impulse budget per step: it takes speed away until zero and stops there (`Real::shrink`), so a joint
//! at rest stays exactly at rest until the drive beats the budget, and friction can never push it backwards.
use crate::real::Real;

macro_rules! keys { ($($n:ident)*) => {
    /// Same names and order as PLANT_KEYS in knuckle/schema.py, then the optional extras.
    #[allow(non_camel_case_types, clippy::upper_case_acronyms)]
    #[derive(Clone, Copy, PartialEq, Debug)]
    #[repr(usize)] pub enum K { $($n),* }
    pub const KEYS: &[&str] = &[$(stringify!($n)),*];
} }
keys!(v_bus i_peak i_cont R L Kt pole_pairs J_rotor b_rotor tc_rotor alpha_cu
      ratio eta tc_out ts_out vs_stribeck b_out backlash k_out c_out J_out
      arm_m arm_l arm_J payload_m g
      C_w R_wh C_h R_ha T_amb T_w_max T_h_max
      enc_motor_bits enc_out_bits enc_delay dt_ctrl
      i_loop_hz w_filter_s R_ext enc_motor_err enc_out_err enc_out_turns);
/// Number of keys in the shared contract. The rest are optional extras with the defaults below.
pub const N_CONTRACT: usize = 37;
pub const N_KEYS: usize = 43;
/// Current-loop bandwidth (Hz), speed-estimate filter (s), series resistance outside the motor (ohm: driver switches and wires),
/// amplitude of the encoders' smooth error (rad: motor encoder at the motor shaft, output encoder at the output), and
/// turns of the output encoder's pinion per output turn, which is how often its error repeats.
pub const EXTRA_DEFAULTS: [f64; 6] = [300.0, 0.002, 0.0, 0.0, 0.0, 3.0];
/// Reference temperature of R (degrees C): the copper coefficient 0.00393 belongs to 20 C.
pub const T_REF: f64 = 20.0;

#[derive(Clone, Copy, Debug)]
pub struct Params(pub [f64; N_KEYS]);
impl Params {
    pub fn new(p: &[f64]) -> Option<Params> {
        if p.len() < N_CONTRACT || p.len() > N_KEYS { return None; }
        let mut a = [0.0; N_KEYS];
        a[N_CONTRACT..].copy_from_slice(&EXTRA_DEFAULTS);
        a[..p.len()].copy_from_slice(p);
        let r = Params(a);
        let positive = [K::v_bus, K::i_peak, K::R, K::L, K::Kt, K::J_rotor, K::ratio, K::vs_stribeck, K::k_out, K::J_out,
                        K::C_w, K::R_wh, K::C_h, K::R_ha, K::dt_ctrl, K::i_loop_hz, K::enc_motor_bits, K::enc_out_bits];
        if a.iter().any(|x| !x.is_finite()) || positive.iter().any(|&k| r.g(k) <= 0.0) { return None; }
        Some(r)
    }
    #[inline(always)] pub fn g(&self, k: K) -> f64 { self.0[k as usize] }
    /// Output-side inertia: flange, arm about the pivot, payload as a point mass at the tip.
    pub fn inertia(&self) -> f64 { self.g(K::J_out) + self.g(K::arm_J) + self.g(K::payload_m) * self.g(K::arm_l).powi(2) }
    /// Gravity torque with the arm horizontal (arm centre of mass at half length).
    pub fn grav(&self) -> f64 { (0.5 * self.g(K::arm_m) + self.g(K::payload_m)) * self.g(K::arm_l) * self.g(K::g) }
}

macro_rules! der { ($($n:ident)*) => {
    /// Everything a substep needs, worked out once per parameter set and step size.
    #[derive(Clone, Copy, Debug)]
    pub struct Der<T> { $(pub $n: T),* }
    #[allow(non_camel_case_types, dead_code)] enum D { $($n),* }
    pub const N_DER: usize = [$(D::$n as usize),*].len();
    impl<T: Real> Der<T> {
        /// Structure-of-arrays access for the batched simulator: `a[field][lane]`.
        #[inline(always)] pub fn load<const L: usize>(a: &[[T; L]; N_DER], l: usize) -> Der<T> { Der { $($n: a[D::$n as usize][l]),* } }
        pub fn store<const L: usize>(&self, a: &mut [[T; L]; N_DER], l: usize) { $(a[D::$n as usize][l] = self.$n;)* }
    }
} }
der!(h half_h r20 r_ext alpha h_l kt ke v_max i_peak ac
     inv_n h_jr visc_r b_r tc_r inv_h_jr
     half_play k c damp_den
     h_jo visc_o b_o tc dts inv_vs load grav inv_h_jo
     dt dt_cw dt_ch g_wh g_ha t_amb);

impl<T: Real> Der<T> {
    /// `h` substep, `dt` control period (the thermal states move once per control period).
    pub fn new(p: &Params, h: f64, dt: f64) -> Der<T> {
        let g = |k| p.g(k);
        let (n, jr, jo) = (g(K::ratio), g(K::J_rotor), p.inertia());
        let jr_out = jr * n * n;
        let j_red = jr_out * jo / (jr_out + jo);
        let o = T::of;
        Der {
            h: o(h), half_h: o(0.5 * h), r20: o(g(K::R)), r_ext: o(g(K::R_ext)), alpha: o(g(K::alpha_cu)), h_l: o(h / g(K::L)), kt: o(g(K::Kt)), ke: o(2.0 / 3.0 * g(K::Kt)),
            v_max: o(g(K::v_bus) / 3f64.sqrt()), i_peak: o(g(K::i_peak)), ac: o((-std::f64::consts::TAU * g(K::i_loop_hz) * h).exp()),
            inv_n: o(1.0 / n), h_jr: o(h / jr), visc_r: o(1.0 / (1.0 + h * g(K::b_rotor) / jr)), b_r: o(g(K::b_rotor)), tc_r: o(g(K::tc_rotor)), inv_h_jr: o(jr / h),
            half_play: o(0.5 * g(K::backlash)), k: o(g(K::k_out)), c: o(g(K::c_out)), damp_den: o(1.0 / (1.0 + g(K::c_out) * h / j_red)),
            h_jo: o(h / jo), visc_o: o(1.0 / (1.0 + h * g(K::b_out) / jo)), b_o: o(g(K::b_out)), tc: o(g(K::tc_out)),
            dts: o(g(K::ts_out) - g(K::tc_out)), inv_vs: o(1.0 / g(K::vs_stribeck)), load: o(1.0 - g(K::eta)), grav: o(p.grav()), inv_h_jo: o(jo / h),
            dt: o(dt), dt_cw: o(dt / g(K::C_w)), dt_ch: o(dt / g(K::C_h)), g_wh: o(1.0 / g(K::R_wh)), g_ha: o(1.0 / g(K::R_ha)), t_amb: o(g(K::T_amb)),
        }
    }
    #[inline(always)]
    pub fn resistance(&self, tw: T) -> T { self.r20 * (T::of(1.0) + self.alpha * (tw - T::of(T_REF))) }
}

#[derive(Clone, Copy, Debug)]
pub struct Dyn<T> { pub q: T, pub d: T, pub wm: T, pub w: T, pub i: T }

/// Values that change slowly enough to be worked out once per control period: winding resistance `rw`, and the decay
/// factor `a` and inverse of the whole path.
#[derive(Clone, Copy, Debug)]
pub struct Elec<T> { pub rw: T, pub inv_r: T, pub a: T, pub r_1ma: T }
impl<T: Real> Elec<T> {
    #[inline(always)]
    pub fn new(e: &Der<T>, tw: T) -> Elec<T> {
        let rw = e.resistance(tw);
        let r = rw + e.r_ext;
        let a = (-(r * e.h_l)).exp();
        Elec { rw, inv_r: T::of(1.0) / r, a, r_1ma: r / (T::of(1.0) - a) }
    }
}

/// What happened during one substep. The optimiser drops what the caller ignores.
#[derive(Clone, Copy, Debug)]
pub struct Flow<T> { pub v: T, pub i_avg: T, pub tau: T, pub fric_r: T, pub fric_o: T, pub w_mid: T, pub e_fric: T, pub e_damp: T, pub heat_i2: T }

/// One substep. `CURRENT` = true: `u` is the current reference and the inner current loop picks the voltage.
/// False: `u` is the q-axis voltage. Position is moved half a step before and after the speeds (second order for the
/// smooth part), the current is solved exactly for a constant voltage, damping and friction are implicit.
#[inline(always)]
pub fn substep<T: Real, const CURRENT: bool>(x: &Dyn<T>, el: &Elec<T>, e: &Der<T>, u: T, tau_ext: T) -> (Dyn<T>, Flow<T>) {
    let z = T::of(0.0);
    let half = T::of(0.5);
    let dd0 = x.wm * e.inv_n - x.w;
    let q = x.q + e.half_h * x.w;
    let d = x.d + e.half_h * dd0;
    // winding
    let bemf = e.ke * x.wm;
    let want = if CURRENT {
        let goal = u + (x.i - u) * e.ac;            // where a first-order loop would be after h
        (goal - x.i * el.a) * el.r_1ma + bemf       // the constant voltage that gets there
    } else { u };
    let v = want.clamp(-e.v_max, e.v_max);
    let i_inf = (v - bemf) * el.inv_r;
    let i1 = i_inf + (x.i - i_inf) * el.a;
    let i_avg = half * (x.i + i1);
    // reducer
    let dz = d.shrink(e.half_play);
    let t = (e.k * dz + e.c * dd0) * e.damp_den;
    let tau = if dz > z { t.max(z) } else if dz < z { t.min(z) } else { z };
    // rotor
    let r_free = (x.wm + e.h_jr * (e.kt * i_avg - tau * e.inv_n)) * e.visc_r;
    let wm1 = r_free.shrink(e.h_jr * e.tc_r);
    // output
    let s = x.w * e.inv_vs;
    let budget = e.tc + e.dts * (-(s * s)).exp() + e.load * tau.abs();
    let o_free = (x.w + e.h_jo * (tau + tau_ext - e.grav * q.sin())) * e.visc_o;
    let w1 = o_free.shrink(e.h_jo * budget);
    let dd1 = wm1 * e.inv_n - w1;
    // bookkeeping: friction torques that actually acted, and the energy they and the flank damping took out
    let fric_r = (r_free - wm1) * e.inv_h_jr + e.b_r * r_free;
    let fric_o = (o_free - w1) * e.inv_h_jo + e.b_o * o_free;
    let w_mid = half * (x.w + w1);
    let e_fric = e.h * (fric_r * half * (x.wm + wm1) + fric_o * w_mid);
    let e_damp = e.h * (tau - e.k * dz) * half * (dd0 + dd1);
    (Dyn { q: q + e.half_h * w1, d: d + e.half_h * dd1, wm: wm1, w: w1, i: i1 },
     Flow { v, i_avg, tau, fric_r, fric_o, w_mid, e_fric, e_damp, heat_i2: i_avg * i_avg })
}

/// Winding and housing after one control period. `rw` winding resistance, `i2` mean square current, `p_fric` mean
/// friction power (W). Driver and wires sit in the housing, so their loss heats the housing.
#[inline(always)]
pub fn thermal<T: Real>(e: &Der<T>, rw: T, tw: T, th: T, i2: T, p_fric: T) -> (T, T) {
    let flow = (tw - th) * e.g_wh;
    let k = T::of(1.5) * i2;
    (tw + e.dt_cw * (k * rw - flow), th + e.dt_ch * (flow - (th - e.t_amb) * e.g_ha + p_fric + k * e.r_ext))
}
