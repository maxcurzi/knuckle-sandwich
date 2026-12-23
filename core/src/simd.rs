//! Compile a hot function several times and pick the best version at run time, so one binary is fast on a new
//! laptop and still runs on an old one. The body must be `#[inline(always)]`. Results are the same bits either way:
//! no fused multiply-add is ever generated.
#[macro_export]
macro_rules! multiversion {
    ($(#[$m:meta])* $v:vis fn $name:ident($($a:ident: $t:ty),* $(,)?) $(-> $r:ty)? = $body:path;) => {
        $(#[$m])* $v fn $name($($a: $t),*) $(-> $r)? {
            #[cfg(target_arch = "x86_64")]
            {
                #[target_feature(enable = "avx512f,avx512vl,avx512dq,avx512bw,avx2")]
                fn v4($($a: $t),*) $(-> $r)? { $body($($a),*) }
                #[target_feature(enable = "avx2")]
                fn v3($($a: $t),*) $(-> $r)? { $body($($a),*) }
                if is_x86_feature_detected!("avx512dq") && is_x86_feature_detected!("avx512vl") && is_x86_feature_detected!("avx512bw") { return unsafe { v4($($a),*) }; }
                if is_x86_feature_detected!("avx2") { return unsafe { v3($($a),*) }; }
            }
            $body($($a),*)
        }
    };
}
