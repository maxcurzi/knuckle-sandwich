/** The one clock of the page. The stage advances it, the scrubber, the numbers and the plots listen. Nothing here goes through React. */
import type { Act, Moment } from "./act";

export class Player {
  act: Act | null = null; t = 0; playing = false; now: Moment | null = null;
  /** after every change of the moment */
  readonly on = new Set<(m: Moment, t: number, act: Act) => void>();
  /** when playing starts or stops, or another act begins */
  readonly state = new Set<() => void>();
  /** the page itself has put the clock on the moment that shows how it ends. Playing begins at the start then; once somebody has moved the clock, it goes on from where it stands */
  fresh = false;
  private version = 0;
  subscribe = (f: () => void) => { this.state.add(f); return () => { this.state.delete(f); }; };
  snapshot = () => this.version;
  /** it is clear by now how this ends; before that no colour and no word in the picture, around it or beside it may tell it */
  get told() { return this.act != null && this.t >= this.act.decided - 1e-3; }
  hear = (f: () => void) => { this.on.add(f); return () => { this.on.delete(f); }; };
  private tell() { this.version++; for (const f of this.state) f(); }

  /** a pull that has just been chosen: it shows how it ends */
  open(pull: Act) { this.pull = pull; this.load(pull, pull.opens); this.fresh = true; }
  load(act: Act, t: number) { this.act = act; this.playing = false; this.seek(t); this.tell(); }
  seek(t: number) { const a = this.act; if (!a) return; this.fresh = false; this.t = Math.min(a.length, Math.max(0, t)); const m = (this.now = a.at(this.t)); for (const f of this.on) f(m, this.t, a); }
  /** a time of the simulated pull, whatever is on: goes back to the pull if the whole job was playing */
  pull: Act | null = null;
  seekSimulated(t: number) { if (this.pull && this.act !== this.pull) this.load(this.pull, t); else this.seek(Math.min(t, this.act?.simulated ?? t)); }
  play() { if (!this.act) return; if (this.fresh || this.t >= this.act.length - 0.02) this.seek(0); if (!this.playing) { this.playing = true; this.tell(); } }
  pause() { if (this.playing) { this.playing = false; this.tell(); } }
  tick(dt: number) { if (!this.playing || !this.act) return; this.seek(this.t + dt); if (this.t >= this.act.length) this.pause(); }
}
