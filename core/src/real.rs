//! One arithmetic for two precisions. The plant, the firmware model and the network are written once over `Real`.
//! f64 uses the platform maths. f32 uses our own branch-free polynomials, for two reasons: loops over them
//! vectorise (AVX-512, AVX2, WASM simd128), and every platform gets bit-identical results.
use std::ops::*;

pub trait Real:
    Copy + PartialOrd + Send + Sync + 'static
    + Add<Output = Self> + Sub<Output = Self> + Mul<Output = Self> + Div<Output = Self> + Neg<Output = Self>
    + AddAssign + SubAssign + MulAssign
{
    fn of(x: f64) -> Self;
    fn f64(self) -> f64;
    fn exp(self) -> Self;
    fn ln(self) -> Self;
    fn sin_cos(self) -> (Self, Self);
    fn tanh(self) -> Self;
    fn sqrt(self) -> Self;
    /// Nearest integer (ties to even). Valid for |x| < 2^22 in f32.
    fn round(self) -> Self;
    #[inline(always)] fn max(self, o: Self) -> Self { if self > o { self } else { o } }
    #[inline(always)] fn min(self, o: Self) -> Self { if self < o { self } else { o } }
    #[inline(always)] fn clamp(self, lo: Self, hi: Self) -> Self { self.max(lo).min(hi) }
    #[inline(always)] fn abs(self) -> Self { self.max(-self) }
    #[inline(always)] fn sin(self) -> Self { self.sin_cos().0 }
    #[inline(always)] fn cos(self) -> Self { self.sin_cos().1 }
    /// Move towards zero by `by` without crossing it. This is Coulomb friction: it can stop motion, never reverse it.
    #[inline(always)]
    fn shrink(self, by: Self) -> Self {
        let z = Self::of(0.0);
        if self > by { self - by } else if self < -by { self + by } else { z }
    }
    /// Wrap an angle into [-pi, pi].
    #[inline(always)]
    fn wrap(self) -> Self {
        let tau = Self::of(std::f64::consts::TAU);
        self - tau * (self * Self::of(1.0 / std::f64::consts::TAU)).round()
    }
}

impl Real for f64 {
    #[inline(always)] fn of(x: f64) -> f64 { x }
    #[inline(always)] fn f64(self) -> f64 { self }
    #[inline(always)] fn exp(self) -> f64 { f64::exp(self) }
    #[inline(always)] fn ln(self) -> f64 { f64::ln(self) }
    #[inline(always)] fn sin_cos(self) -> (f64, f64) { f64::sin_cos(self) }
    #[inline(always)] fn tanh(self) -> f64 { f64::tanh(self) }
    #[inline(always)] fn sqrt(self) -> f64 { f64::sqrt(self) }
    #[inline(always)] fn round(self) -> f64 { f64::round_ties_even(self) }
}

const MAGIC: f32 = 12_582_912.0; // 1.5 * 2^23: adding it rounds to the nearest integer, in the low mantissa bits

impl Real for f32 {
    #[inline(always)] fn of(x: f64) -> f32 { x as f32 }
    #[inline(always)] fn f64(self) -> f64 { self as f64 }
    #[inline(always)]
    fn exp(self) -> f32 {
        let x = Real::clamp(self, -87.0, 88.0);
        let z = x * std::f32::consts::LOG2_E + MAGIC;
        let n = z - MAGIC;
        let r = x - n * 0.693_359_4 + n * 2.121_944_4e-4;
        let p = 1.987_569_1e-4 * r + 1.398_199_9e-3;
        let p = p * r + 8.333_452e-3;
        let p = p * r + 4.166_579_6e-2;
        let p = p * r + 1.666_666_5e-1;
        let p = p * r + 0.5;
        let p = p * r * r + r + 1.0;
        let i = z.to_bits().wrapping_sub(MAGIC.to_bits()).wrapping_add(127) << 23;
        p * f32::from_bits(i)
    }
    /// Cephes logf for positive normal numbers.
    #[inline(always)]
    fn ln(self) -> f32 {
        let b = self.to_bits();
        let k = (b.wrapping_sub(0x3f35_04f3) as i32) >> 23; // mantissa ends up in [sqrt(1/2), sqrt(2))
        let m = f32::from_bits(b.wrapping_sub((k as u32) << 23)) - 1.0;
        let e = k as f32;
        let z = m * m;
        let p = 7.037_683_6e-2 * m - 1.151_461e-1;
        let p = p * m + 1.167_699_9e-1;
        let p = p * m - 1.242_014_1e-1;
        let p = p * m + 1.424_932_3e-1;
        let p = p * m - 1.666_805_8e-1;
        let p = p * m + 2.000_071_5e-1;
        let p = p * m - 2.499_999_4e-1;
        let p = p * m + 3.333_333_1e-1;
        m + (p * m * z - e * 2.121_944_4e-4 - 0.5 * z) + e * 0.693_359_4
    }
    #[inline(always)]
    fn sin_cos(self) -> (f32, f32) {
        let z = self * std::f32::consts::FRAC_2_PI + MAGIC;
        let n = z - MAGIC;
        let k = z.to_bits();
        let r = self - n * 1.570_312_5 - n * 4.837_512_97e-4 - n * 7.549_79e-8;
        let r2 = r * r;
        let s = ((-1.951_529_6e-4 * r2 + 8.332_161e-3) * r2 - 1.666_665_5e-1) * r2 * r + r;
        let c = ((2.443_315_7e-5 * r2 - 1.388_731_6e-3) * r2 + 4.166_664_6e-2) * r2 * r2 - 0.5 * r2 + 1.0;
        let odd = 0u32.wrapping_sub(k & 1); // all ones in odd quadrants
        let (sb, cb) = (s.to_bits(), c.to_bits());
        let a = (sb & !odd) | (cb & odd);
        let b = (cb & !odd) | (sb & odd);
        (f32::from_bits(a ^ ((k & 2) << 30)), f32::from_bits(b ^ ((k.wrapping_add(1) & 2) << 30)))
    }
    /// Rational approximation (the one Eigen uses), within 3 ulp of tanhf over the whole range.
    #[inline(always)]
    fn tanh(self) -> f32 {
        let x = Real::clamp(self, -7.905_311, 7.905_311);
        let y = x * x;
        let p = -2.760_768_5e-16 * y + 2.000_187_9e-13;
        let p = p * y - 8.604_672e-11;
        let p = p * y + 5.122_297e-8;
        let p = p * y + 1.485_722_4e-5;
        let p = p * y + 6.372_619e-4;
        let p = (p * y + 4.893_524_6e-3) * x;
        let q = 1.198_258_4e-6 * y + 1.185_347_1e-4;
        let q = q * y + 2.268_434_6e-3;
        let q = q * y + 4.893_525e-3;
        Real::clamp(p / q, -1.0, 1.0)
    }
    #[inline(always)] fn sqrt(self) -> f32 { f32::sqrt(self) }
    #[inline(always)] fn round(self) -> f32 { (self + MAGIC) - MAGIC }
}

#[cfg(test)]
mod tests {
    use super::Real;
    #[test]
    fn f32_functions_match_libm() {
        let mut worst = [0f64; 5];
        for k in -200_000..200_000 {
            let x = k as f32 * 2e-4; // -40..40
            let d = x as f64;
            worst[0] = worst[0].max(((Real::exp(x) as f64 - d.exp()) / d.exp()).abs());
            let (s, c) = Real::sin_cos(x);
            worst[1] = worst[1].max((s as f64 - d.sin()).abs()).max((c as f64 - d.cos()).abs());
            worst[2] = worst[2].max((Real::tanh(x) as f64 - d.tanh()).abs());
            if k > 0 { worst[3] = worst[3].max((Real::ln(x) as f64 - d.ln()).abs()); }
            worst[4] = worst[4].max(((Real::wrap(x) as f64).sin() - d.sin()).abs());
        }
        println!("max errors exp(rel) {:.1e} sincos {:.1e} tanh {:.1e} ln {:.1e} wrap {:.1e}", worst[0], worst[1], worst[2], worst[3], worst[4]);
        assert!(worst[0] < 3e-7 && worst[1] < 3e-6 && worst[2] < 5e-7 && worst[3] < 1e-6 && worst[4] < 5e-6, "{worst:?}");
    }
}
