//! xoshiro128++ per lane, so that every environment has its own reproducible stream on every platform.
use crate::real::Real;

#[derive(Clone)]
pub struct Rng<const L: usize> { s: [[u32; L]; 4] }

impl<const L: usize> Rng<L> {
    /// Lane l of chunk `id` gets a stream that depends only on (seed, id * L + l).
    pub fn new(seed: u64, id: usize) -> Self {
        let mut r = Rng { s: [[0; L]; 4] };
        for l in 0..L {
            let mut z = seed.wrapping_mul(0x2545_F491_4F6C_DD1D) ^ ((id * L + l) as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15);
            for k in 0..4 {
                z = z.wrapping_add(0x9E37_79B9_7F4A_7C15);
                let mut x = z;
                x = (x ^ (x >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
                x = (x ^ (x >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
                r.s[k][l] = ((x ^ (x >> 31)) >> 32) as u32 | (k == 0) as u32;
            }
        }
        r
    }
    #[inline(always)]
    fn next(&mut self, l: usize) -> u32 {
        let s = &mut self.s;
        let r = s[0][l].wrapping_add(s[3][l]).rotate_left(7).wrapping_add(s[0][l]);
        let t = s[1][l] << 9;
        s[2][l] ^= s[0][l]; s[3][l] ^= s[1][l]; s[1][l] ^= s[2][l]; s[0][l] ^= s[3][l]; s[2][l] ^= t;
        s[3][l] = s[3][l].rotate_left(11);
        r
    }
    /// Uniform in [0, 1).
    #[inline(always)] pub fn uni(&mut self, l: usize) -> f32 { f32::from_bits((self.next(l) >> 9) | 0x3f80_0000) - 1.0 }
    #[inline(always)] pub fn range(&mut self, l: usize, a: f64, b: f64) -> f64 { a + (b - a) * self.uni(l) as f64 }
    #[inline(always)] pub fn below(&mut self, l: usize, n: usize) -> usize { ((self.next(l) as u64 * n as u64) >> 32) as usize }
    /// Standard normal for every lane (Box-Muller).
    #[inline(always)]
    pub fn normal(&mut self) -> [f32; L] {
        let mut o = [0f32; L];
        for l in 0..L {
            let a = 1.0 - self.uni(l);
            let b = self.uni(l);
            let r = Real::sqrt(-2.0 * Real::ln(a));
            o[l] = r * Real::cos(b * std::f32::consts::TAU);
        }
        o
    }
}

#[test]
fn normal_has_unit_variance() {
    let mut r = Rng::<64>::new(5, 0);
    let (mut m, mut v, mut k4, n) = (0f64, 0f64, 0f64, 20000);
    for _ in 0..n { for x in r.normal() { let x = x as f64; m += x; v += x * x; k4 += x.powi(4); } }
    let n = (n * 64) as f64;
    assert!((m / n).abs() < 3e-3 && (v / n - 1.0).abs() < 5e-3 && (k4 / n - 3.0).abs() < 0.04, "{} {} {}", m / n, v / n, k4 / n);
}
