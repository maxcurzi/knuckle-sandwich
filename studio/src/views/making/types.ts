/** bom.json, making.json and guide.json as stage `papers` writes them for an open design; print.json and cut.json are there when a plate or a sheet was laid out. */
import type { Guide, GuideStep, Plate } from "../build/types";
export type { Bom, BomLine } from "../build/types";
export type Step = GuideStep;
export interface Steps extends Guide { dangers?: string[]; remarks?: string[] }
export interface MadePart { part: string; title: string; how: string; kind: "printed" | "cut" | "made"; material: string; qty: number; size_mm: number[]; grams: number; files: Record<string, string>; settings: Record<string, unknown>; sheet_mm: number | null; note: string }
export interface Making { parts: MadePart[]; printer?: { name?: string; bed_mm?: number[]; nozzle_mm?: number; layer_mm?: number; note?: string } }
export interface Plates { printer?: string; slicer?: string; plates: Partial<Plate>[]; totals?: { time_text?: string; seconds?: number }; warnings?: string[] }
export interface Sheet { index: number; name: string; material: string; thickness_mm: number; size_mm: number[]; used_pct?: number; cut_length_mm?: number; file: string; thumbnail?: string; parts: { part: string; label: string }[] }
export interface Cut { sheets: Sheet[]; parts?: { part: string; title: string; notes?: string[] }[]; how?: string; note?: string; stock?: string; warnings?: string[] }
