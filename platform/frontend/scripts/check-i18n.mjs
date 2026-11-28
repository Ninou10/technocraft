// Fail when a UI string passed to t() has no French translation, or a translation drops a {placeholder}.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const src = new URL("../src/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const files = (dir) => readdirSync(dir).flatMap((f) => {
  const p = join(dir, f);
  return statSync(p).isDirectory() ? files(p) : /\.(tsx?|mjs)$/.test(f) && f !== "fr.ts" ? [p] : [];
});

const frText = readFileSync(join(src, "fr.ts"), "utf8");
const fr = new Map();
for (const m of frText.matchAll(/^\s*("(?:[^"\\]|\\.)*"):\s*\n?\s*("(?:[^"\\]|\\.)*"),?$/gm)) fr.set(JSON.parse(m[1]), JSON.parse(m[2]));

const keys = new Set();
for (const f of files(src)) {
  const text = readFileSync(f, "utf8");
  for (const m of text.matchAll(/\bt\(\s*("(?:[^"\\]|\\.)*")/g)) keys.add(JSON.parse(m[1]));
  for (const m of text.matchAll(/\bt\([^()"]*\?\s*("(?:[^"\\]|\\.)*")\s*:\s*("(?:[^"\\]|\\.)*")/g)) {
    keys.add(JSON.parse(m[1]));
    keys.add(JSON.parse(m[2]));
  }
  for (const table of ["NAV", "KIND_LABEL", "MODEL_LABELS", "ACTIONS", "RUN_STATUS", "STATUS_LABEL", "CONTACT_LABEL", "PRIORITY_REASON", "PRIORITY_DRIVER", "LIFECYCLE", "RULE_LABEL", "OPERATOR_LABEL", "ACTION_LABEL", "OWNER_FILTER", "STATE_FILTER"]) {
    const m = text.match(new RegExp(`const ${table}\\b[^=]*=\\s*([\\[{][\\s\\S]*?[\\]}]);`));
    if (!m) continue;
    for (const v of m[1].matchAll(/label: "([^"]+)"|: "([^"]+)"|, "([^"]+)"\]/g)) keys.add(v[1] || v[2] || v[3]);
  }
}
const missing = [...keys].filter((k) => !fr.has(k) && !k.startsWith("/"));
const holes = [...fr].filter(([k, v]) => [...k.matchAll(/\{(\w+)\}/g)].some((p) => !v.includes(p[0])));
const unused = [...fr.keys()].filter((k) => !keys.has(k));
console.log(`${keys.size} UI strings, ${fr.size} French entries, ${unused.length} entries for data values / tables`);
if (missing.length) console.log("MISSING:", missing);
if (holes.length) console.log("PLACEHOLDER LOST:", holes.map(([k]) => k));
process.exit(missing.length || holes.length ? 1 : 0);
