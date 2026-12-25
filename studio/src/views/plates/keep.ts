/** Ticks that stay in this browser. Without storage (a private window) they stay on screen only. */
import { useCallback, useEffect, useState } from "react";

export function useTicks(key: string) {
  const read = () => { try { const x = JSON.parse(localStorage.getItem(key) || "[]"); return new Set<string>(Array.isArray(x) ? x.map(String) : []); } catch { return new Set<string>(); } };
  const [on, set] = useState(read);
  useEffect(() => { set(read()); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [key]);
  const save = useCallback((n: Set<string>) => { try { localStorage.setItem(key, JSON.stringify([...n])); } catch { /* stays on screen */ } return n; }, [key]);
  const toggle = useCallback((id: string) => set((p) => { const n = new Set(p); if (!n.delete(id)) n.add(id); return save(n); }), [save]);
  const clear = useCallback((only?: (id: string) => boolean) => set((p) => save(new Set([...p].filter((x) => (only ? !only(x) : false))))), [save]);
  return { on, toggle, clear };
}
export type Ticks = ReturnType<typeof useTicks>;
