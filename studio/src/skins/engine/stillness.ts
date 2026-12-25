/** Heavy work waits until nothing on the page is moving: a scene that is built 300 ms later costs nothing, a stutter in the middle of a move is seen. */
let busy: Promise<void> | null = null, done = () => {};
export function beginMove() { done(); busy = new Promise<void>((ok) => { done = () => { busy = null; ok(); }; }); }
export const endMove = () => done();
/** Calls back right after the next paint, or after the move that is playing. */
export function whenStill(f: () => void): () => void {
  let off = false; const go = () => { if (off) return; if (busy) void busy.then(go); else requestAnimationFrame(() => setTimeout(() => { if (!off) { if (busy) go(); else f(); } }, 0)); };
  go();
  return () => { off = true; };
}
