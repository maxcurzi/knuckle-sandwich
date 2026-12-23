//! `run(n, f)` calls f(0..n) on a few long-lived threads. Work is handed out one item at a time, so a thread that the
//! machine takes away delays one item, not a whole share. Without threads (WASM) it is a plain loop.
#[cfg(target_arch = "wasm32")]
pub struct Pool;
#[cfg(target_arch = "wasm32")]
impl Pool {
    pub fn new(_threads: usize) -> Pool { Pool }
    pub fn run(&self, n: usize, f: &(dyn Fn(usize) + Sync)) { for i in 0..n { f(i) } }
}

#[cfg(not(target_arch = "wasm32"))]
pub use native::Pool;
#[cfg(not(target_arch = "wasm32"))]
mod native {
    use std::sync::{atomic::{AtomicUsize, Ordering::*}, Arc, Condvar, Mutex};
    use std::thread::JoinHandle;

    type Job = &'static (dyn Fn(usize) + Sync);
    struct State { gen: u64, job: Option<Job>, n: usize, active: usize, quit: bool }
    struct Shared { m: Mutex<State>, start: Condvar, done: Condvar, next: AtomicUsize }
    pub struct Pool { s: Arc<Shared>, th: Vec<JoinHandle<()>> }

    impl Pool {
        pub fn new(threads: usize) -> Pool {
            let s = Arc::new(Shared { m: Mutex::new(State { gen: 0, job: None, n: 0, active: 0, quit: false }), start: Condvar::new(), done: Condvar::new(), next: AtomicUsize::new(0) });
            let th = (1..threads.max(1)).map(|_| { let s = s.clone(); std::thread::spawn(move || worker(&s)) }).collect();
            Pool { s, th }
        }
        pub fn run(&self, n: usize, f: &(dyn Fn(usize) + Sync)) {
            if self.th.is_empty() || n < 2 { for i in 0..n { f(i) } return; }
            // The job outlives every use: this function returns only after all workers have let go of it.
            let job: Job = unsafe { std::mem::transmute(f) };
            {
                let mut g = self.s.m.lock().unwrap();
                self.s.next.store(0, Relaxed);
                (g.job, g.n, g.gen) = (Some(job), n, g.gen + 1);
            }
            self.s.start.notify_all();
            loop { let i = self.s.next.fetch_add(1, Relaxed); if i >= n { break; } f(i); }
            let mut g = self.s.m.lock().unwrap();
            g.job = None; // late sleepers find nothing to do
            while g.active > 0 { g = self.s.done.wait(g).unwrap(); }
        }
    }
    fn worker(s: &Shared) {
        let mut seen = 0;
        loop {
            let (job, n) = {
                let mut g = s.m.lock().unwrap();
                loop {
                    if g.quit { return; }
                    if g.gen != seen { seen = g.gen; if let Some(j) = g.job { g.active += 1; break (j, g.n); } }
                    g = s.start.wait(g).unwrap();
                }
            };
            loop { let i = s.next.fetch_add(1, Relaxed); if i >= n { break; } job(i); }
            let mut g = s.m.lock().unwrap();
            g.active -= 1;
            if g.active == 0 { s.done.notify_all(); }
        }
    }
    impl Drop for Pool {
        fn drop(&mut self) {
            self.s.m.lock().unwrap().quit = true;
            self.s.start.notify_all();
            for t in self.th.drain(..) { let _ = t.join(); }
        }
    }
}
#[cfg(all(test, not(target_arch = "wasm32")))]
#[test]
fn pool_runs_everything_once() {
    use std::sync::atomic::{AtomicU32, Ordering::*};
    let p = Pool::new(6);
    for r in 0..300 {
        let c: Vec<AtomicU32> = (0..1 + r % 97).map(|_| AtomicU32::new(0)).collect();
        p.run(c.len(), &|i| { c[i].fetch_add(1, Relaxed); });
        assert!(c.iter().all(|x| x.load(Relaxed) == 1));
    }
}
