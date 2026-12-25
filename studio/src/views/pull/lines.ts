/** Two small helpers for plots of a few points. */
export function extent(...lists: ArrayLike<number>[]): [number, number] { let a = Infinity, b = -Infinity; for (const l of lists) for (let i = 0; i < l.length; i++) { a = Math.min(a, l[i]); b = Math.max(b, l[i]); } return a > b ? [0, 1] : [a, b]; }
export const linePath = (x: number[], y: number[], sx: (v: number) => number, sy: (v: number) => number) => x.map((v, i) => `${i ? "L" : "M"}${sx(v).toFixed(1)} ${sy(y[i]).toFixed(1)}`).join("");
