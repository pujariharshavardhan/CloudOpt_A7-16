// Display money (decision F24). The API sends every amount already converted to the display
// currency and names it in a `currency` field ("INR" by default, "USD" when config.yaml
// display.currency is USD), so the dashboard only formats; it never converts.
//
// Rupees use Indian digit grouping (last three digits, then pairs): ₹12,34,567.89.
//   money(x, cur)      table cells, tooltips, copy: always 2 decimals
//   moneyHead(x, cur)  headline figures: 2 decimals below ₹1 lakh, none from ₹1 lakh up
//   moneyTick(v, cur)  chart axis ticks: ₹950, ₹10k, ₹1.5L, ₹2Cr (dollars: $950, $1.2k, $3.4M)
import { NONE } from "./theme.js";

export const DEFAULT_CURRENCY = "INR";
export const SYMBOL = { INR: "₹", USD: "$" };
export const LAKH = 1e5;
export const CRORE = 1e7;

// 1234567 -> "12,34,567"
export function groupIndian(digits) {
  if (digits.length <= 3) return digits;
  let head = digits.slice(0, -3);
  const tail = digits.slice(-3);
  const pairs = [];
  while (head.length > 2) {
    pairs.unshift(head.slice(-2));
    head = head.slice(0, -2);
  }
  return [head, ...pairs, tail].filter(Boolean).join(",");
}

const groupWestern = (digits) => digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");

// Used when the runtime has no en-IN locale data (a small-ICU build would group 1,234,567).
export function formatFallback(x, cur = DEFAULT_CURRENCY, digits = 2) {
  const n = Number(x);
  const fixed = Math.abs(n).toFixed(digits);
  const [whole, frac] = fixed.split(".");
  const sign = n < 0 && Number(fixed) !== 0 ? "-" : "";
  const grouped = cur === "INR" ? groupIndian(whole) : groupWestern(whole);
  return `${sign}${SYMBOL[cur] || ""}${grouped}${frac ? "." + frac : ""}`;
}

const formatters = new Map();
function formatter(cur, digits) {
  const key = `${cur}:${digits}`;
  if (!formatters.has(key)) {
    let fmt = (x) => formatFallback(x, cur, digits);
    try {
      const f = new Intl.NumberFormat(cur === "INR" ? "en-IN" : "en-US", {
        style: "currency",
        currency: cur,
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });
      // trust Intl only if it really groups the Indian way and uses the expected symbol
      if (f.format(1234567) === formatFallback(1234567, cur, digits)) fmt = (x) => f.format(x);
    } catch (_) {
      /* keep the fallback */
    }
    formatters.set(key, fmt);
  }
  return formatters.get(key);
}

const cur0 = (cur) => (SYMBOL[cur] ? cur : DEFAULT_CURRENCY);

export const money = (x, cur = DEFAULT_CURRENCY, digits = 2) => (x == null || Number.isNaN(Number(x)) ? NONE : formatter(cur0(cur), digits)(Number(x)));

export const moneyHead = (x, cur = DEFAULT_CURRENCY) => (x == null ? NONE : money(x, cur, Math.abs(Number(x)) >= LAKH ? 0 : 2));

// "1.50" -> "1.5", "2.0" -> "2"
const short = (v) => String(+v.toFixed(v < 10 ? 1 : 0));

export function moneyTick(v, cur = DEFAULT_CURRENCY) {
  const c = cur0(cur);
  const s = SYMBOL[c];
  const n = Number(v);
  const a = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (c === "INR") {
    if (a >= CRORE) return `${sign}${s}${short(a / CRORE)}Cr`;
    if (a >= LAKH) return `${sign}${s}${short(a / LAKH)}L`;
    if (a >= 1000) return `${sign}${s}${short(a / 1000)}k`;
    return `${sign}${s}${Math.round(a)}`;
  }
  if (a >= 1e6) return `${sign}${s}${short(a / 1e6)}M`;
  if (a >= 1000) return `${sign}${s}${short(a / 1000)}k`;
  return `${sign}${s}${Math.round(a)}`;
}

// The currency of an API object or list ("INR" when the API predates F24).
export const currencyOf = (x) => (Array.isArray(x) ? x[0]?.currency : x?.currency) || DEFAULT_CURRENCY;

// Words for copy: "Indian rupees" / "US dollars".
export const currencyWords = (cur) => (cur0(cur) === "INR" ? "Indian rupees" : "US dollars");

// The configured rate for copy: "₹88" (or "₹83.25" when it has paise).
export const rateText = (rate) => (rate == null ? NONE : money(rate, "INR", Number.isInteger(Number(rate)) ? 0 : 2));
