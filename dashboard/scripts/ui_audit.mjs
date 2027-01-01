#!/usr/bin/env node
/*
 * UI audit: Ram's 30-point "looks AI-made" checklist as a build gate (spec AC-7.2, decision F23).
 *
 *   node scripts/ui_audit.mjs          (or `npm run audit`; also runs before every `npm run build`)
 *
 * Scans dashboard/src, dashboard/index.html, dashboard/public/*.svg and package.json, plus the
 * dashboard sections of README.md and HANDOVER.md and the AC-7.2 / F23 lines of the spec, and
 * exits 1 with one line per violation. No dependencies.
 *
 * Checklist items covered statically: 1, 2, 3, 4/29/30 (palette hues), 5, 6, 7, 9, 10, 11, 19,
 * 20, 22, 23, 24, 25, 28. The built page is checked in the browser by tests/e2e/dashboard.spec.js
 * (computed styles, focus outlines, skeletons, no external requests).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const DASH = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const ROOT = path.resolve(DASH, "..");
const rel = (p) => path.relative(ROOT, p).replace(/\\/g, "/");

const KEYFRAMES_ALLOWED = new Set(["skel-pulse"]);
const MAX_RADIUS_PX = 4;
const ICON_LIBS = /(^|\/)(lucide|lucide-react|lucide-static|react-feather|feather-icons|@heroicons|heroicons|react-icons|@fortawesome|font-awesome|@phosphor-icons|phosphor-react|@tabler\/icons|@radix-ui\/react-icons|@mui\/icons-material)/;
const BANNED_FONTS = /\b(Inter|Geist|Geist Mono|Space Grotesk|Roboto|Arial|system-ui|-apple-system|BlinkMacSystemFont)\b/;
// emoji, dingbats (check marks, sparkles), misc symbols, arrows, geometric shapes, media glyphs
const EMOJI = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{2300}-\u{23FF}\u{2190}-\u{21FF}\u{25A0}-\u{25FF}\u{2700}-\u{27BF}\u{FE0F}\u{200D}\u{2042}\u{2055}]/u;
const EM_DASH = /\u2014/;

const problems = [];
const fail = (file, line, msg) => problems.push(`${rel(file)}:${line}  ${msg}`);
const lineOf = (text, idx) => text.slice(0, idx).split("\n").length;

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(jsx?|mjs|css|html|svg)$/.test(e.name)) out.push(p);
  }
  return out;
}

// blank out comments but keep offsets, so line numbers stay right
function stripComments(text, kind) {
  const blank = (m) => m.replace(/[^\n]/g, " ");
  let t = text.replace(/\/\*[\s\S]*?\*\//g, blank);
  if (kind === "js") t = t.replace(/(^|[^:"'`\\])\/\/[^\n]*/g, (m, pre) => pre + blank(m.slice(pre.length)));
  if (kind === "html") t = t.replace(/<!--[\s\S]*?-->/g, blank);
  return t;
}

function hexToHsl(hex) {
  let h = hex.replace("#", "");
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
  if (!d) return { h: 0, s: 0, l };
  const s = d / (1 - Math.abs(2 * l - 1));
  let hue = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  hue = (hue * 60 + 360) % 360;
  return { h: hue, s, l, c: d };
}

function checkColours(file, text) {
  for (const m of text.matchAll(/#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b/g)) {
    // c = chroma (max - min channel), so warm paper tones (c < 0.06) are neutral, not pastel
    const { h, l, c } = hexToHsl(m[0]);
    if (c > 0.12 && h >= 255 && h <= 320) fail(file, lineOf(text, m.index), `purple/violet colour ${m[0]} (item 20)`);
    if (c > 0.75 && l > 0.4 && l < 0.75) fail(file, lineOf(text, m.index), `neon colour ${m[0]} (item 29)`);
    if (c > 0.12 && l > 0.75) fail(file, lineOf(text, m.index), `pastel colour ${m[0]} (item 30)`);
  }
}

function checkCss(file, raw) {
  const css = stripComments(raw, "css");
  const rules = [
    [/box-shadow\s*:(?!\s*none\b)/g, "box-shadow (item 5)"],
    [/text-shadow\s*:(?!\s*none\b)/g, "text-shadow (item 5)"],
    [/backdrop-filter\s*:(?!\s*none\b)/g, "backdrop-filter (item 7)"],
    [/filter\s*:\s*[^;]*\b(blur|drop-shadow)\s*\(/g, "filter blur / drop-shadow (items 5, 7)"],
    [/gradient\s*\(/g, "gradient (items 1, 22)"],
    [/background-image\s*:(?!\s*none\b)/g, "background-image (items 22, 23)"],
    [/mask-image\s*:/g, "mask-image (items 22, 23)"],
    [/(^|[^-])transition\s*:(?!\s*none\b)/g, "transition (item 28)"],
  ];
  for (const [re, msg] of rules) for (const m of css.matchAll(re)) fail(file, lineOf(css, m.index), msg);

  for (const m of css.matchAll(/border-(left|inline-start)(-color|-width)?\s*:\s*([^;}]+)/g)) {
    const v = m[3].trim();
    const ok = /^(none|0)$/.test(v) || /transparent/.test(v) || (/^1px\s+(solid|dashed)\s+var\(--rule(-strong)?\)$/.test(v));
    if (!ok) fail(file, lineOf(css, m.index), `border-${m[1]} "${v}": only a 1px neutral hairline is allowed, no coloured stripe (item 11)`);
  }
  for (const m of css.matchAll(/border-(top|bottom)\s*:\s*([2-9]|\d{2,})px\s+solid\s+var\(--(accent|idle|under|active)\)/g))
    fail(file, lineOf(css, m.index), `coloured top/bottom stripe (item 11)`);

  for (const m of css.matchAll(/border(-[a-z]+)?-radius\s*:\s*([^;}]+)/g)) {
    for (const n of m[2].matchAll(/(\d+(?:\.\d+)?)(px|rem|em|%)/g)) {
      const v = Number(n[1]);
      const px = n[2] === "px" ? v : n[2] === "%" ? (v === 50 ? 0 : 99) : v * 16;
      if (px > MAX_RADIUS_PX) fail(file, lineOf(css, m.index), `border-radius ${n[0]} > ${MAX_RADIUS_PX}px (item 19)`);
    }
  }
  // rule blocks: hover rules may change colour/underline only
  for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const sel = m[1], body = m[2];
    if (/:hover/.test(sel) && /\b(transform|transition|animation|translate|scale)\b/.test(body))
      fail(file, lineOf(css, m.index), `hover rule "${sel.trim()}" moves or animates (items 25, 28)`);
    if (/\b(background|background-color)\s*:\s*(#fff\b|#ffffff\b|white\b|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\))/i.test(body))
      fail(file, lineOf(css, m.index), `pure white background in "${sel.trim()}" (item 3)`);
    if (/animation(-name)?\s*:/.test(body)) {
      const name = (body.match(/animation(?:-name)?\s*:\s*([\w-]+)/) || [])[1];
      if (name && name !== "none" && !KEYFRAMES_ALLOWED.has(name)) fail(file, lineOf(css, m.index), `animation "${name}" (item 28; only the skeleton pulse is allowed)`);
    }
  }
  for (const m of css.matchAll(/@keyframes\s+([\w-]+)/g))
    if (!KEYFRAMES_ALLOWED.has(m[1])) fail(file, lineOf(css, m.index), `@keyframes ${m[1]} (only ${[...KEYFRAMES_ALLOWED]} allowed)`);
  for (const m of css.matchAll(/font-family\s*:\s*([^;}]+)|--(sans|serif|mono)\s*:\s*([^;}]+)/g)) {
    const v = m[1] || m[3];
    if (BANNED_FONTS.test(v)) fail(file, lineOf(css, m.index), `banned font in "${v.trim()}" (item 10)`);
  }
  checkColours(file, css);
}

function checkJs(file, raw) {
  const js = stripComments(raw, "js");
  for (const m of js.matchAll(/(?:from\s+|import\s*\(\s*|require\s*\(\s*)["']([^"']+)["']/g))
    if (ICON_LIBS.test(m[1])) fail(file, lineOf(js, m.index), `icon library import "${m[1]}" (item 2)`);
  const rules = [
    [/\bboxShadow\s*:/g, "boxShadow (item 5)"],
    [/\btextShadow\s*:/g, "textShadow (item 5)"],
    [/\b(backdropFilter|WebkitBackdropFilter)\s*:/g, "backdropFilter (item 7)"],
    [/gradient\s*\(/g, "gradient (items 1, 22)"],
    [/<(linearGradient|radialGradient)\b/g, "SVG gradient (items 1, 22)"],
    [/\bfilter\s*:\s*["'`][^"'`]*blur/g, "filter blur (item 7)"],
    [/\bborder(Left|InlineStart)\s*:/g, "inline borderLeft (item 11)"],
    [/\btransition\s*:\s*["'`](?!none)/g, "inline transition (item 28)"],
    [/\b(background|backgroundColor)\s*:\s*["'`](#fff\b|#ffffff\b|white\b)/gi, "pure white background (item 3)"],
    [/\bfontFamily\s*:\s*["'`][^"'`]*\b(Inter|Geist|Space Grotesk|Roboto|Arial|system-ui)\b/g, "banned font (item 10)"],
  ];
  for (const [re, msg] of rules) for (const m of js.matchAll(re)) fail(file, lineOf(js, m.index), msg);
  for (const m of js.matchAll(/\bborderRadius\s*:\s*["'`]?(\d+(?:\.\d+)?)(px)?/g))
    if (Number(m[1]) > MAX_RADIUS_PX) fail(file, lineOf(js, m.index), `borderRadius ${m[1]} > ${MAX_RADIUS_PX}px (item 19)`);
  // Recharts: an <Area> with a fill would be the gradient-ish wash we dropped
  for (const m of js.matchAll(/<Area\b/g)) fail(file, lineOf(js, m.index), "Recharts <Area> fill (item 1; use thin lines)");
  checkColours(file, js);
}

function checkText(file, raw, { emoji = true } = {}) {
  const lines = raw.split("\n");
  lines.forEach((l, i) => {
    if (EM_DASH.test(l)) fail(file, i + 1, "em dash U+2014 (item 9)");
    if (emoji) {
      const m = l.match(EMOJI);
      if (m) fail(file, i + 1, `emoji / pictograph / arrow glyph "${m[0]}" U+${m[0].codePointAt(0).toString(16).toUpperCase()} (items 6, 24, 25)`);
    }
  });
}

// 1. dashboard sources
const files = [...walk(path.join(DASH, "src")), path.join(DASH, "index.html"), ...walk(path.join(DASH, "public"))];
for (const f of files) {
  const raw = fs.readFileSync(f, "utf8");
  checkText(f, raw);
  if (f.endsWith(".css")) checkCss(f, raw);
  else if (/\.(jsx?|mjs)$/.test(f)) checkJs(f, raw);
  else {
    const t = stripComments(raw, "html");
    for (const m of t.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)) checkCss(f, m[1]);
    for (const m of t.matchAll(/(https?:)?\/\/(fonts\.googleapis|fonts\.gstatic|use\.typekit|cdn\.jsdelivr|unpkg|rsms\.me)[^"' >]*/g))
      fail(f, lineOf(t, m.index), `external font/CDN reference "${m[0]}"`);
    if (/<(linearGradient|radialGradient)\b/.test(t)) fail(f, 1, "SVG gradient (item 1)");
    checkColours(f, t);
  }
  if (/\.(jsx?|css)$/.test(f)) {
    const t = fs.readFileSync(f, "utf8");
    for (const m of t.matchAll(/(https?:)?\/\/(fonts\.googleapis|fonts\.gstatic|use\.typekit|rsms\.me)[^"' )]*/g))
      fail(f, lineOf(t, m.index), `external font reference "${m[0]}" (fonts must be bundled)`);
  }
}

// 2. package.json: no icon library dependency
const pkg = JSON.parse(fs.readFileSync(path.join(DASH, "package.json"), "utf8"));
for (const dep of Object.keys({ ...pkg.dependencies, ...pkg.devDependencies }))
  if (ICON_LIBS.test(dep)) fail(path.join(DASH, "package.json"), 1, `icon library dependency "${dep}" (item 2)`);

// 3. accent colour is not purple, and is one colour
const css = fs.readFileSync(path.join(DASH, "src", "styles.css"), "utf8");
const accent = (css.match(/--accent\s*:\s*(#[0-9a-fA-F]{3,6})/) || [])[1];
if (!accent) fail(path.join(DASH, "src", "styles.css"), 1, "no --accent colour defined");
else {
  const { h, c } = hexToHsl(accent);
  if (c > 0.1 && h >= 250 && h <= 330) fail(path.join(DASH, "src", "styles.css"), 1, `accent ${accent} is purple (item 20)`);
}

// 4. em dashes in the docs this redesign wrote: dashboard sections of README/HANDOVER, AC-7.2 and F23
function sections(file, headingRe) {
  if (!fs.existsSync(file)) return;
  const lines = fs.readFileSync(file, "utf8").split("\n");
  let on = false, level = 0;
  lines.forEach((l, i) => {
    const h = l.match(/^(#{2,4})\s+(.*)/);
    if (h) {
      if (on && h[1].length <= level) on = false;
      if (headingRe.test(h[2])) { on = true; level = h[1].length; }
    }
    if (on && EM_DASH.test(l)) fail(file, i + 1, "em dash U+2014 in a dashboard doc section (item 9)");
  });
}
sections(path.join(ROOT, "README.md"), /^Dashboard/);
sections(path.join(ROOT, "HANDOVER.md"), /^Dashboard/);
const spec = path.join(ROOT, "openspec", "cloudopt", "spec.md");
if (fs.existsSync(spec))
  fs.readFileSync(spec, "utf8").split("\n").forEach((l, i) => {
    if ((/\*\*AC-7\.2\*\*/.test(l) || /^\| F23 \|/.test(l)) && EM_DASH.test(l)) fail(spec, i + 1, "em dash U+2014 in AC-7.2 / F23 (item 9)");
  });

if (problems.length) {
  console.error(`UI audit failed: ${problems.length} problem(s)\n`);
  for (const p of problems) console.error("  " + p);
  console.error("\nThe rules come from Ram's checklist (spec AC-7.2, decision F23). Fix the code, do not loosen the audit.");
  process.exit(1);
}
console.log(`UI audit passed: ${files.length} files in dashboard/ and the dashboard doc sections checked, 0 problems.`);
