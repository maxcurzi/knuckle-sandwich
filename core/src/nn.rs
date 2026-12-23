//! Two hidden layers of 32 tanh units, forward and backward by hand, on blocks of L samples (structure of arrays).
//! Generic over the precision so that the gradient check can run in f64.
use crate::real::Real;

pub const H: usize = 32;

#[derive(Clone)]
#[repr(C)]
pub struct Net<T, const N: usize> {
    pub w1: [[T; N]; H], pub b1: [T; H],
    pub w2: [[T; H]; H], pub b2: [T; H],
    pub w3: [T; H], pub b3: T,
}

/// Hidden activations of the last forward pass, needed by `backward`.
#[repr(C, align(64))]
pub struct Tape<T, const L: usize> { h1: [[T; L]; H], h2: [[T; L]; H] }
impl<T: Real, const L: usize> Default for Tape<T, L> { fn default() -> Self { Tape { h1: [[T::of(0.0); L]; H], h2: [[T::of(0.0); L]; H] } } }

#[inline(always)]
pub fn sum<T: Real, const L: usize>(a: &[T; L]) -> T {
    let mut s = [T::of(0.0); 16];
    let mut k = 0;
    while k + 16 <= L { for j in 0..16 { s[j] += a[k + j]; } k += 16; }
    for j in 0..8 { s[j] += s[j + 8]; }
    for j in 0..4 { s[j] += s[j + 4]; }
    (s[0] + s[2]) + (s[1] + s[3])
}

/// The one kernel all matrix products go through: y += sum over k of c(k) * x(k), four rows at a time. `K` must be a
/// multiple of 4. Written this way the compiler turns it into plain vector code, and the order of additions is fixed.
#[inline(always)]
fn gemv<T: Real, const M: usize, const K: usize>(y: &mut [T; M], x: &[[T; M]; K], c: impl Fn(usize) -> T) {
    let mut a = *y;
    let mut k = 0;
    while k + 4 <= K {
        let (c0, c1, c2, c3) = (c(k), c(k + 1), c(k + 2), c(k + 3));
        let (x0, x1, x2, x3) = (&x[k], &x[k + 1], &x[k + 2], &x[k + 3]);
        for m in 0..M { a[m] += (c0 * x0[m] + c1 * x1[m]) + (c2 * x2[m] + c3 * x3[m]); }
        k += 4;
    }
    *y = a;
}
#[inline(always)]
fn transpose<T: Real, const A: usize, const B: usize>(x: &[[T; B]; A]) -> [[T; A]; B] {
    let mut y = [[T::of(0.0); A]; B];
    for a in 0..A { for b in 0..B { y[b][a] = x[a][b]; } }
    y
}
#[inline(always)]
fn layer<T: Real, const I: usize, const L: usize>(w: &[[T; I]; H], b: &[T; H], x: &[[T; L]; I], y: &mut [[T; L]; H]) {
    for o in 0..H {
        let mut a = [b[o]; L];
        gemv(&mut a, x, |i| w[o][i]);
        for l in 0..L { y[o][l] = a[l].tanh(); }
    }
}

impl<T: Real, const N: usize> Net<T, N> {
    pub const LEN: usize = N * H + H + H * H + H + H + 1;
    pub fn zero() -> Self { let z = T::of(0.0); Net { w1: [[z; N]; H], b1: [z; H], w2: [[z; H]; H], b2: [z; H], w3: [z; H], b3: z } }
    pub fn flat(&self) -> &[T] { unsafe { std::slice::from_raw_parts(self as *const _ as *const T, Self::LEN) } }
    pub fn flat_mut(&mut self) -> &mut [T] { unsafe { std::slice::from_raw_parts_mut(self as *mut _ as *mut T, Self::LEN) } }
    pub fn cast<U: Real>(&self) -> Net<U, N> {
        let mut n = Net::<U, N>::zero();
        for (a, b) in n.flat_mut().iter_mut().zip(self.flat()) { *a = U::of(b.f64()); }
        n
    }
    #[inline(always)]
    pub fn forward<const L: usize>(&self, x: &[[T; L]; N], tp: &mut Tape<T, L>) -> [T; L] {
        layer(&self.w1, &self.b1, x, &mut tp.h1);
        layer(&self.w2, &self.b2, &tp.h1, &mut tp.h2);
        let mut y = [self.b3; L];
        gemv(&mut y, &tp.h2, |i| self.w3[i]);
        y
    }
    /// Adds d(loss)/d(parameters) to `g`, given `dy` = d(loss)/d(output) per sample.
    #[inline(always)]
    pub fn backward<const L: usize>(&self, x: &[[T; L]; N], tp: &Tape<T, L>, dy: &[T; L], g: &mut Net<T, N>) {
        let one = T::of(1.0);
        let z = [T::of(0.0); L];
        let (xt, h1t, h2t) = (transpose(x), transpose(&tp.h1), transpose(&tp.h2));
        g.b3 += sum(dy);
        gemv(&mut g.w3, &h2t, |l| dy[l]);
        let mut d2 = [z; H];
        for o in 0..H {
            let c = self.w3[o];
            for l in 0..L { d2[o][l] = dy[l] * c * (one - tp.h2[o][l] * tp.h2[o][l]); }
            g.b2[o] += sum(&d2[o]);
            gemv(&mut g.w2[o], &h1t, |l| d2[o][l]);
        }
        for i in 0..H {
            let mut a = z;
            gemv(&mut a, &d2, |o| self.w2[o][i]);
            for l in 0..L { a[l] *= one - tp.h1[i][l] * tp.h1[i][l]; }
            g.b1[i] += sum(&a);
            gemv(&mut g.w1[i], &xt, |l| a[l]);
        }
    }
}

/// Adam with bias correction.
#[derive(Clone)]
pub struct Adam { m: Vec<f32>, v: Vec<f32>, t: i32 }
impl Adam {
    pub fn new(n: usize) -> Self { Adam { m: vec![0.0; n], v: vec![0.0; n], t: 0 } }
    pub fn step(&mut self, p: &mut [f32], g: &[f32], lr: f32) {
        const B1: f32 = 0.9;
        const B2: f32 = 0.999;
        self.t += 1;
        let c1 = (1.0 - (B1 as f64).powi(self.t)) as f32;
        let c2 = (1.0 - (B2 as f64).powi(self.t)) as f32;
        for k in 0..p.len() {
            self.m[k] = B1 * self.m[k] + (1.0 - B1) * g[k];
            self.v[k] = B2 * self.v[k] + (1.0 - B2) * g[k] * g[k];
            p[k] -= lr * (self.m[k] / c1) / (Real::sqrt(self.v[k] / c2) + 1e-5);
        }
    }
}
