//! FMI 2.0 co-simulation wrapper, by hand. The same binary serves every design: parameters, start values and the GUID come from
//! `resources/plant.txt` inside the FMU, written by knuckle/recipes/joint/stages/plant.py together with modelDescription.xml.
//!
//! Value references: 0 iq_ref (A), 1 vq (V), 2 tau_ext (Nm); 10..26 the sixteen signals of kn_get;
//! 100.. plant parameters in KEYS order; 200 q0, 201 w0; integers 300 mode (0 current, 1 voltage), 301 seed.
#![allow(non_snake_case)]
use crate::plant::*;
use crate::sim::Sim;
use std::ffi::{c_char, c_int, c_void, CStr, CString};

type Status = c_int;
const OK: Status = 0;
const ERROR: Status = 3;
type Logger = unsafe extern "C" fn(*mut c_void, *const c_char, Status, *const c_char, *const c_char, ...);
#[repr(C)]
pub struct Callbacks { logger: Option<Logger>, alloc: *const c_void, free: *const c_void, step: *const c_void, env: *mut c_void }

pub struct Inst { sim: Sim, start: Params, u: [f64; 3], q0: f64, w0: f64, mode: c_int, seed: c_int, t: f64, running: bool, t0: f64 }

fn percent_decode(s: &str) -> String {
    let b = s.as_bytes();
    let (mut o, mut i) = (Vec::new(), 0);
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Ok(x) = u8::from_str_radix(&s[i + 1..i + 3], 16) { o.push(x); i += 3; continue; }
        }
        o.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&o).into_owned()
}
/// `file:///C:/x`, `file:///x`, `file:/x` or a bare path -> path
fn folder(uri: &str) -> String {
    let p = match uri.strip_prefix("file:") {
        None => return uri.to_string(),
        Some(r) => { let r = r.strip_prefix("//localhost").unwrap_or(r); if let Some(x) = r.strip_prefix("//") { x } else { r } }
    };
    let p = percent_decode(p);
    let b = p.as_bytes();
    if b.len() > 2 && b[0] == b'/' && b[2] == b':' { p[1..].to_string() } else { p }
}
/// `guid <text>` and one `name value` per line.
fn read_plant(dir: &str) -> Result<(String, Params), String> {
    let path = format!("{}/plant.txt", dir.trim_end_matches(['/', '\\']));
    let text = std::fs::read_to_string(&path).map_err(|e| format!("cannot read {path}: {e}"))?;
    let mut a = [f64::NAN; N_KEYS];
    let mut guid = String::new();
    for l in text.lines() {
        let Some((k, v)) = l.split_once(' ') else { continue };
        if k == "guid" { guid = v.trim().to_string(); continue; }
        let i = KEYS.iter().position(|n| *n == k).ok_or(format!("unknown parameter {k}"))?;
        a[i] = v.trim().parse().map_err(|_| format!("bad value for {k}"))?;
    }
    Params::new(&a).map(|p| (guid, p)).ok_or("a parameter is missing or makes no physical sense".into())
}

impl Inst {
    fn restart(&mut self) { self.sim.reset(self.q0, self.w0, self.seed as u32 as u64); }
}
unsafe fn inst<'a>(c: *mut c_void) -> &'a mut Inst { &mut *(c as *mut Inst) }
unsafe fn text<'a>(p: *const c_char) -> std::borrow::Cow<'a, str> { if p.is_null() { "".into() } else { CStr::from_ptr(p).to_string_lossy() } }

#[no_mangle] pub extern "C" fn fmi2GetTypesPlatform() -> *const c_char { c"default".as_ptr() }
#[no_mangle] pub extern "C" fn fmi2GetVersion() -> *const c_char { c"2.0".as_ptr() }
#[no_mangle] pub extern "C" fn fmi2SetDebugLogging(_c: *mut c_void, _on: c_int, _n: usize, _cat: *const *const c_char) -> Status { OK }
#[no_mangle]
pub unsafe extern "C" fn fmi2Instantiate(name: *const c_char, kind: c_int, guid: *const c_char, res: *const c_char, cb: *const Callbacks, _visible: c_int, _log: c_int) -> *mut c_void {
    let fail = |m: String| -> *mut c_void {
        if !cb.is_null() {
            if let (Some(log), Ok(m)) = ((*cb).logger, CString::new(m)) { log((*cb).env, name, ERROR, c"error".as_ptr(), c"%s".as_ptr(), m.as_ptr()); }
        }
        std::ptr::null_mut()
    };
    if kind != 1 { return fail("this FMU is for co-simulation only".into()); }
    match read_plant(&folder(&text(res))) {
        Err(e) => fail(e),
        Ok((g, _)) if g != text(guid) => fail(format!("the GUID in modelDescription.xml does not match the resources ({g})")),
        Ok((_, p)) => Box::into_raw(Box::new(Inst { sim: Sim::new(p), start: p, u: [0.0; 3], q0: 0.0, w0: 0.0, mode: 0, seed: 0, t: 0.0, running: false, t0: 0.0 })) as *mut c_void,
    }
}
#[no_mangle] pub unsafe extern "C" fn fmi2FreeInstance(c: *mut c_void) { if !c.is_null() { drop(Box::from_raw(c as *mut Inst)) } }
#[no_mangle] pub unsafe extern "C" fn fmi2SetupExperiment(c: *mut c_void, _td: c_int, _tol: f64, start: f64, _sd: c_int, _stop: f64) -> Status { let i = inst(c); i.t = start; i.t0 = start; OK }
#[no_mangle] pub unsafe extern "C" fn fmi2EnterInitializationMode(_c: *mut c_void) -> Status { OK }
#[no_mangle] pub unsafe extern "C" fn fmi2ExitInitializationMode(c: *mut c_void) -> Status { let i = inst(c); i.restart(); i.running = true; OK }
#[no_mangle] pub unsafe extern "C" fn fmi2Terminate(_c: *mut c_void) -> Status { OK }
#[no_mangle]
pub unsafe extern "C" fn fmi2Reset(c: *mut c_void) -> Status {
    let i = inst(c);
    *i = Inst { sim: Sim::new(i.start), start: i.start, u: [0.0; 3], q0: 0.0, w0: 0.0, mode: 0, seed: 0, t: 0.0, running: false, t0: 0.0 };
    OK
}
#[no_mangle]
pub unsafe extern "C" fn fmi2GetReal(c: *mut c_void, vr: *const u32, n: usize, v: *mut f64) -> Status {
    let i = inst(c);
    let s = i.sim.get();
    for k in 0..n {
        *v.add(k) = match *vr.add(k) as usize {
            r @ 0..=2 => i.u[r],
            10 => i.t0 + s[0],
            r @ 11..=25 => s[r - 10],
            r if (100..100 + N_KEYS).contains(&r) => i.sim.p.0[r - 100],
            200 => i.q0,
            201 => i.w0,
            _ => return ERROR,
        };
    }
    OK
}
#[no_mangle]
pub unsafe extern "C" fn fmi2SetReal(c: *mut c_void, vr: *const u32, n: usize, v: *const f64) -> Status {
    let i = inst(c);
    for k in 0..n {
        let x = *v.add(k);
        match *vr.add(k) as usize {
            r @ 0..=2 => i.u[r] = x,
            r if (100..100 + N_KEYS).contains(&r) => { if !i.sim.set_param(r - 100, x) { return ERROR; } }
            200 if !i.running => i.q0 = x,
            201 if !i.running => i.w0 = x,
            _ => return ERROR,
        }
    }
    if !i.running { i.restart(); }
    OK
}
#[no_mangle]
pub unsafe extern "C" fn fmi2GetInteger(c: *mut c_void, vr: *const u32, n: usize, v: *mut c_int) -> Status {
    let i = inst(c);
    for k in 0..n { *v.add(k) = match *vr.add(k) { 300 => i.mode, 301 => i.seed, _ => return ERROR } }
    OK
}
#[no_mangle]
pub unsafe extern "C" fn fmi2SetInteger(c: *mut c_void, vr: *const u32, n: usize, v: *const c_int) -> Status {
    let i = inst(c);
    for k in 0..n {
        match *vr.add(k) { 300 if (0..=1).contains(&*v.add(k)) => i.mode = *v.add(k), 301 if !i.running => { i.seed = *v.add(k); i.restart(); } _ => return ERROR }
    }
    OK
}
fn none(n: usize) -> Status { if n == 0 { OK } else { ERROR } }
#[no_mangle] pub extern "C" fn fmi2GetBoolean(_c: *mut c_void, _r: *const u32, n: usize, _v: *mut c_int) -> Status { none(n) }
#[no_mangle] pub extern "C" fn fmi2SetBoolean(_c: *mut c_void, _r: *const u32, n: usize, _v: *const c_int) -> Status { none(n) }
#[no_mangle] pub extern "C" fn fmi2GetString(_c: *mut c_void, _r: *const u32, n: usize, _v: *mut *const c_char) -> Status { none(n) }
#[no_mangle] pub extern "C" fn fmi2SetString(_c: *mut c_void, _r: *const u32, n: usize, _v: *const *const c_char) -> Status { none(n) }
/// Steps longer than the control period are split, so the encoders and the speed estimate behave as in the firmware.
#[no_mangle]
pub unsafe extern "C" fn fmi2DoStep(c: *mut c_void, _t: f64, h: f64, _no_prior: c_int) -> Status {
    let i = inst(c);
    if !(h > 0.0) { return ERROR; }
    let n = (h / i.sim.p.g(K::dt_ctrl) - 1e-9).ceil().max(1.0) as usize;
    let dt = h / n as f64;
    for _ in 0..n { if i.mode == 1 { i.sim.step::<false>(i.u[1], i.u[2], dt) } else { i.sim.step::<true>(i.u[0], i.u[2], dt) } }
    i.t += h;
    if i.sim.x.q.is_finite() { OK } else { ERROR }
}
#[no_mangle] pub extern "C" fn fmi2CancelStep(_c: *mut c_void) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetStatus(_c: *mut c_void, _k: c_int, _v: *mut c_int) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetRealStatus(_c: *mut c_void, _k: c_int, _v: *mut f64) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetIntegerStatus(_c: *mut c_void, _k: c_int, _v: *mut c_int) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetBooleanStatus(_c: *mut c_void, _k: c_int, _v: *mut c_int) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetStringStatus(_c: *mut c_void, _k: c_int, _v: *mut *const c_char) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2SetRealInputDerivatives(_c: *mut c_void, _r: *const u32, _n: usize, _o: *const c_int, _v: *const f64) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetRealOutputDerivatives(_c: *mut c_void, _r: *const u32, _n: usize, _o: *const c_int, _v: *mut f64) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2GetDirectionalDerivative(_c: *mut c_void, _u: *const u32, _nu: usize, _k: *const u32, _nk: usize, _dv: *const f64, _d: *mut f64) -> Status { ERROR }
/// Save and restore: rolling back a step, or branching a simulation.
#[no_mangle]
pub unsafe extern "C" fn fmi2GetFMUstate(c: *mut c_void, s: *mut *mut c_void) -> Status {
    let i = inst(c);
    if !(*s).is_null() { drop(Box::from_raw(*s as *mut Inst)); }
    *s = Box::into_raw(Box::new(Inst { sim: i.sim.clone(), ..*i })) as *mut c_void;
    OK
}
#[no_mangle] pub unsafe extern "C" fn fmi2SetFMUstate(c: *mut c_void, s: *mut c_void) -> Status { let b = &*(s as *const Inst); *inst(c) = Inst { sim: b.sim.clone(), ..*b }; OK }
#[no_mangle] pub unsafe extern "C" fn fmi2FreeFMUstate(_c: *mut c_void, s: *mut *mut c_void) -> Status { if !(*s).is_null() { drop(Box::from_raw(*s as *mut Inst)); *s = std::ptr::null_mut(); } OK }
#[no_mangle] pub extern "C" fn fmi2SerializedFMUstateSize(_c: *mut c_void, _s: *mut c_void, _n: *mut usize) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2SerializeFMUstate(_c: *mut c_void, _s: *mut c_void, _b: *mut u8, _n: usize) -> Status { ERROR }
#[no_mangle] pub extern "C" fn fmi2DeSerializeFMUstate(_c: *mut c_void, _b: *const u8, _n: usize, _s: *mut *mut c_void) -> Status { ERROR }

#[cfg(test)]
mod tests {
    #[test]
    fn resource_uris() {
        assert_eq!(super::folder("file:///C:/a%20b/resources"), "C:/a b/resources");
        assert_eq!(super::folder("file:///tmp/x"), "/tmp/x");
        assert_eq!(super::folder("file:/tmp/x"), "/tmp/x");
        assert_eq!(super::folder("file://localhost/tmp/x"), "/tmp/x");
    }
}
