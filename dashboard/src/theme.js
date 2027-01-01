// Colour tokens for the light "paper" theme (spec AC-7.2, decision F23).
//
// Surfaces: page #f4f1ea, panel #faf8f3 (never pure white). Ink #1d1c1a.
// One accent, oxblood #8d3329, used for links, focus rings, the primary button and the
// first non-state chart series. Everything else is neutral grey.
//
// State colours were run through the dataviz validator (scripts/validate_palette.js,
// --mode light --pairs all) on both surfaces, #f4f1ea and #faf8f3: all checks pass.
// Worst CVD dE 9.2 (Idle vs Active, deutan), worst normal-vision dE 20.8
// (Active vs Underutilized), contrast 3.8 to 4.2 : 1 against the surfaces.
// State is never shown by colour alone: every badge, legend and chip also carries the
// label and a CSS shape (Idle square, Underutilized triangle, Active circle, Collecting ring).
export const STATES = {
  idle: { label: "Idle", color: "#c4561d", shape: "square" },
  underutilized: { label: "Underutilized", color: "#2a78d6", shape: "triangle" },
  active: { label: "Active", color: "#1f8a5e", shape: "circle" },
  collecting: { label: "Collecting", color: "#8a8579", shape: "ring" },
};
export const STATE_ORDER = ["idle", "underutilized", "active", "collecting"];

// Two non-state series (cost lines, metric charts, coverage/accuracy): the accent and a
// neutral grey. Validated as a pair (adjacent) on both surfaces: CVD dE 16.8, normal dE 20.5,
// both >= 3:1. The grey fails only the validator's chroma floor, on purpose: it is the neutral
// reference line, and it is always direct-labelled or listed in a legend.
export const SERIES = { a: "#8d3329", b: "#8a8579" };

// Risk is shown as text plus a 1-3 bar gauge in ink; no colour carries it.
export const RISK = {
  low: { label: "Low risk", level: 1 },
  medium: { label: "Medium risk", level: 2 },
  high: { label: "High risk", level: 3 },
};

export const CHART = {
  surface: "#f4f1ea",
  panel: "#faf8f3",
  grid: "#e2ddd1",
  axis: "#c9c3b5",
  muted: "#6b675f",
  ink: "#1d1c1a",
};

export const ACTION_LABEL = {
  stop_instance: "Stop instance",
  schedule_shutdown: "Schedule nightly shutdown",
  rightsize: "Rightsize",
  snapshot_delete: "Snapshot and delete volume",
  release_address: "Release Elastic IP",
  monitor: "Monitor",
};

export const TYPE_LABEL = { ec2: "EC2", ebs: "EBS", eip: "EIP", rds: "RDS" };

// Placeholder for a missing value: a plain hyphen, never an em dash (checklist item 9).
export const NONE = "-";

// Text that comes from the API or results/ is shown as written, except that an em dash is
// turned into a comma so the UI never shows one.
export const plain = (s) => (s == null ? s : String(s).replace(/\s*\u2014\s*/g, ", "));

// Money is formatted in money.js (display currency, Indian digit grouping; decision F24).
export const pct = (x, digits = 1) => (x == null ? NONE : (Number(x) * 100).toFixed(digits) + "%");
export const num = (x, digits = 1) => (x == null ? NONE : Number(x).toFixed(digits));
export const shortDate = (iso) => {
  if (!iso) return NONE;
  const d = new Date(iso.length <= 10 ? iso + "T00:00:00Z" : iso + (iso.endsWith("Z") ? "" : "Z"));
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", timeZone: "UTC" });
};
export const longDate = (iso) => {
  if (!iso) return NONE;
  const d = new Date(iso.length <= 10 ? iso + "T00:00:00Z" : iso + (iso.endsWith("Z") ? "" : "Z"));
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
};
export const dateTime = (iso) => {
  if (!iso) return NONE;
  const d = new Date(iso + (iso.endsWith("Z") ? "" : "Z"));
  return d.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
};
