/** Cuts a program into coloured words, and finds the places where it names things of the design. Small on purpose: it colours, it does not understand. */
export type Sort = "c" | "s" | "n" | "k" | "f" | "";
export interface Bit { t: string; s: Sort; /** the thing of the design this word names */ id?: string }

const PY = new Set("False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case".split(" "));
const C = new Set("auto bool break byte case char class const constexpr continue default delete do double else enum extern false float for if inline int int16_t int32_t int8_t long namespace new nullptr private public return short signed sizeof static struct switch template this true typedef uint16_t uint32_t uint8_t union unsigned using virtual void volatile while let var function import export from async await".split(" "));
const PY_RE = /(#[^\n]*)|([rRbBfFuU]{0,2}(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|(\b(?:0[xXbBoO][\da-fA-F_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)\b|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_]\w*)|([^\w"'#]+|.)/g;
const C_RE = /(\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)|^[ \t]*#[^\n]*)|("(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)|(\b(?:0[xXbB][\da-fA-F']+|\d[\d']*(?:\.\d*)?(?:[eE][+-]?\d+)?)[uUlLfF]*\b|\.\d+f?)|([A-Za-z_]\w*)|([^\w"'/#]+|.)/gm;
const PLAIN = /(?!)()()()()()/g;
export const langOf = (f: string): "py" | "c" | "" => (/\.pyi?$/i.test(f) ? "py" : /\.(c|h|cc|cpp|hpp|ino|js|ts|cs|scad)$/i.test(f) ? "c" : "");
/** can this file be read as text at all? */
export const isText = (f: string) => /\.(py|pyi|c|h|cc|cpp|hpp|ino|js|ts|scad|txt|md|csv|json|ya?ml|toml|ini|cfg|conf|sh|net|cir|inp|nec|xml|html|css|gcode|lua|rs|go|service|rules)$/i.test(f) || /(^|\/)(Makefile|README|LICENSE)$/.test(f);

/** what d.<word>("key") makes */
const MAKES: Record<string, string> = { param: "param", choose: "param", check: "check", num: "num", part: "part", buy: "part", group: "group", block: "block", chart: "plot", hazard: "hazard", assume: "assume", ask: "req", file: "file" };
export interface Named { id: string; line: number }
export function read(text: string, file: string, known: (id: string) => boolean): { lines: Bit[][]; made: Named[] } {
  const lang = langOf(file), words = lang === "py" ? PY : C, re = lang === "py" ? PY_RE : lang === "c" ? C_RE : PLAIN, lines: Bit[][] = [[]], made: Named[] = [], seen = new Set<string>();
  const keys = new Map<number, string>();
  if (lang === "py") for (const m of text.matchAll(/\bd\.(\w+)\(\s*(["'])([\w.\-/]+)\2/g)) { const k = MAKES[m[1]], id = k && `${k}:${m[3]}`; if (id && known(id)) keys.set(m.index + m[0].length - m[3].length - 2, id); }
  const put = (t: string, s: Sort, id?: string) => { t.split("\n").forEach((x, i) => { if (i) lines.push([]); if (x) lines.at(-1)!.push({ t: x, s, id }); }); };
  if (!lang) { put(text, ""); return { lines, made }; }
  let prev = "";
  for (const m of text.matchAll(re)) {
    const [t, com, str, no, word] = m;
    if (com) put(t, "c");
    else if (str) {
      const own = keys.get(m.index), bare = t.replace(/^\w*["']+|["']+$/g, ""), id = own ?? (/^[a-z]+:[\w.\-/]+$/.test(bare) && known(bare) ? bare : undefined);
      if (own && !seen.has(own)) { seen.add(own); made.push({ id: own, line: lines.length }); }
      put(t, "s", id);
    } else if (no) put(t, "n");
    else if (word) { put(t, words.has(t) ? "k" : prev === "def" || prev === "class" ? "f" : ""); prev = t; continue; }
    else put(t, "");
    if (t.trim()) prev = "";
  }
  return { lines, made };
}
