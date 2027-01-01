// The only symbols in the dashboard: a plain chevron and a plain cross, drawn by hand.
// 1.5px stroke, currentColor, no animation. Everything else is a word.
const base = {
  width: 10,
  height: 10,
  viewBox: "0 0 10 10",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "square",
  "aria-hidden": true,
  focusable: false,
};

export function Chevron({ dir = "down", size = 10 }) {
  const d = {
    down: "M2 3.5 L5 6.5 L8 3.5",
    up: "M2 6.5 L5 3.5 L8 6.5",
    right: "M3.5 2 L6.5 5 L3.5 8",
    left: "M6.5 2 L3.5 5 L6.5 8",
  }[dir];
  return (
    <svg {...base} width={size} height={size} className="glyph">
      <path d={d} />
    </svg>
  );
}

export function Cross({ size = 10 }) {
  return (
    <svg {...base} width={size} height={size} className="glyph">
      <path d="M2 2 L8 8 M8 2 L2 8" />
    </svg>
  );
}
