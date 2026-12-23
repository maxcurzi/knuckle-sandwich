/** A policy that was trained in this tab a moment ago, on its way from the arena to the live joint. */
import { create } from "zustand";
import type { PlantFile, PolicyFile, Task } from "../../core";
/** `plant`: the joint it was trained on. It is not offered for any other version. */
export interface Fresh { plant: PlantFile; policy: PolicyFile; task: Task; success: number; samples: number; seconds: number; seed: number }
export const useFresh = create<{ fresh: Fresh | null; send: boolean }>(() => ({ fresh: null, send: false }));
