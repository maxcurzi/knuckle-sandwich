import type * as S from "./schema";
import type { Check, Confidence, Layout as JointLayout, Status } from "./schema";
export type * from "./schema";

/** What was asked for, as the pages of a joint read it. A design of another kind lists it in Manifest.asks. */
export type Requirements = S.JointRequirements;
/** The studio makes up a few entities of its own (a check the pipeline did not describe), and those belong to no group. */
export type Entity = Omit<S.Entity, "group"> & { group?: string };
export type DesignIntent = Omit<S.DesignIntent, "requirements"> & { requirements: Requirements };
/** Manifests written before open designs lack the lists; tidy() puts empty ones there, so a page may read them without asking. */
export type Manifest = Omit<S.Manifest, "intent" | "entities"> & { intent: DesignIntent; entities: Entity[] };

/** layout.json. A robot has no axis to stack things on; it says what every layer weighs instead. */
export interface Layout extends JointLayout { mass_g?: Partial<Record<string, number>> }

/** data/index.json */
export interface VariantInfo {
  id: string; title: string; parent: string; created: string;
  /** building, proposed, accepted, rejected, previous, failed */
  status: string;
  /** the rest is there when the server wrote the index */
  built?: boolean; by?: string; rationale?: string; changes?: Record<string, unknown>;
}
export interface DesignInfo {
  design: string; title: string; head: string; variants: VariantInfo[];
  /** Only the example data set carries this. The studio then says so on every screen. */
  fixture?: boolean;
  brief?: string;
  /** a joint, unless it says something else: see kinds/ */
  kind?: string;
  /** a brief without an accepted build yet */
  draft?: boolean;
}

/** data/<design>/studies/<id>.json */
export interface StudyColumn { key: string; label: string; unit?: string }
export interface Study {
  id: string; title: string; question: string; entity: string;
  params: { id: string; values: unknown[] }[];
  columns: StudyColumn[];
  rows: Record<string, unknown>[];
  best: number | null;
  note: string; seconds?: number; evaluated?: number;
}

/** control.json */
export interface BodeData {
  id: string; title: string; w: number[]; mag_db: number[]; phase_deg: number[];
  margins?: { gm_db?: number | null; pm_deg?: number | null; w_gc?: number | null; w_pc?: number | null };
}
export interface StepData { id: string; title: string; unit: string; t: number[]; series: { name: string; y: number[] }[] }
export interface ControlData {
  bode: BodeData[]; steps: StepData[];
  gains: Record<string, { value: number; unit: string; note: string }>;
  blocks: { id: string; title: string; kind: string; equation: string; x: number; y: number; entities: string[] }[];
  links: { from: string; to: string; signal: string }[];
}

/** mechanics.json: the part the 3D stage needs to move the gears. Everything else in the file belongs to the mechanics view. */
export interface Kinematics {
  type: "planetary" | "cycloidal";
  /** motor turns per output turn, always positive */
  ratio: number;
  /** +1: the output turns with the motor; -1: against it. Without it: planetary +1, cycloidal -1 */
  direction?: number;
  zs?: number; zp?: number; zr?: number;
  /** x, y of each planet axis at rest, in the order of Part.index */
  planet_axes_mm?: [number, number][];
  /** cycloidal: eccentricity, and the direction of each disc centre at rest (rad) */
  e_mm?: number; disc_phase_rad?: number[];
  encoder_axis_mm?: [number, number];
  /** pinion turns per output turn */
  encoder_ratio?: number;
}

/** effort.json: how the agent's work on an open design stands. "holds": every check passes. "stopped": it ran out of time or could not go on, `why` says so. */
export interface Effort { state: "designing" | "reviewing" | "recipe" | "declined" | "stopped" | "holds" | "impossible"; started?: string; rounds?: number; seconds?: number; why?: string }

/** Server-sent events from api/events */
export interface KnEvent {
  type: "stage" | "log" | "agent" | "thread" | "variant" | "study" | "job" | "attempt" | "effort";
  design?: string; variant?: string; job?: string;
  stage?: string; state?: string; seconds?: number; text?: string; error?: string;
  /** thread id; agent events name the thread they answer */
  thread?: string;
  /** job: build | new | agent. agent: start | text | tool | tool_result | error | log | done */
  kind?: string; name?: string; study?: string; done?: number; total?: number;
  [k: string]: unknown;
}

export const CONFIDENCE_LABEL: Record<Confidence, string> = {
  datasheet: "from the datasheet", measured: "measured", vendor: "seller's figure",
  calculated: "calculated", estimate: "estimate", unknown: "not known yet",
};
export const STATUS_LABEL: Record<Status, string> = { pass: "Pass", warn: "Warning", fail: "Fail", unknown: "Not known yet" };
export const STATUS_ORDER: Record<Status, number> = { fail: 0, unknown: 1, warn: 2, pass: 3 };
type Measured = Pick<Check, "value" | "limit" | "sense">;
/** Is the number on the wrong side of its own limit, whatever the pipeline calls the result? */
export const beyond = (c: Measured) => c.value != null && c.limit != null && c.sense !== "info" && (c.sense === "min" ? c.value < c.limit : c.value > c.limit);
/** Filed as a warning, but over its own limit. Never a pass, never "close": it is named wherever the unknowns are named. */
export const isOver = (c: Measured & Pick<Check, "status">) => c.status === "warn" && beyond(c);
/** The status in words. A warning is not always a near miss: some have no limit, some are past it. */
export const statusText = (c: Measured & Pick<Check, "status">) => (c.status !== "warn" ? STATUS_LABEL[c.status] : beyond(c) ? "Over its own limit" : c.limit != null && c.sense !== "info" ? "Close to the limit" : "Take care");
const rank = (c: Check) => (isOver(c) ? 0.5 : STATUS_ORDER[c.status]);
export const sortChecks = (cs: Check[]) => [...cs].sort((a, b) => rank(a) - rank(b) || (a.margin ?? 9) - (b.margin ?? 9));
