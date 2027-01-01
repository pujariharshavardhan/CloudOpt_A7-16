import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { errorText } from "../api.js";
import { Chevron, Cross } from "../glyphs.jsx";
import { NONE, RISK, STATES, plain } from "../theme.js";

/* ------------------------------------------------------------------ app context */
const AppCtx = createContext(null);

const TOAST_LABEL = { ok: "Done", err: "Error", info: "Note" };

export function AppProvider({ children }) {
  const [operator, setOperatorState] = useState(() => localStorage.getItem("cloudopt.operator") || "admin");
  const [toasts, setToasts] = useState([]);
  const [version, setVersion] = useState(0); // bump -> pages refetch
  const seq = useRef(0);

  const setOperator = (v) => {
    setOperatorState(v);
    localStorage.setItem("cloudopt.operator", v);
  };
  const dismiss = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const toast = useCallback(
    (kind, text) => {
      const id = ++seq.current;
      setToasts((t) => [...t, { id, kind, text: plain(text) }]);
      setTimeout(() => dismiss(id), kind === "err" ? 8000 : 4200);
    },
    [dismiss]
  );
  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  const value = useMemo(
    () => ({ operator: operator.trim() || "admin", rawOperator: operator, setOperator, toast, version, refresh }),
    [operator, toast, version, refresh]
  );
  return (
    <AppCtx.Provider value={value}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`} data-testid={`toast-${t.kind}`}>
            <span className="toast-kind">{TOAST_LABEL[t.kind]}</span>
            <span className="toast-text">{t.text}</span>
            <button className="toast-close" onClick={() => dismiss(t.id)} aria-label="Dismiss message">
              <Cross />
            </button>
          </div>
        ))}
      </div>
    </AppCtx.Provider>
  );
}
export const useApp = () => useContext(AppCtx);

/* ------------------------------------------------------------------ data hook */
// { data, error, loading, reload }. `data` stays null until the first answer, so callers show a
// skeleton while `!data && !error`.
export function useLoad(fn, deps = []) {
  const { version } = useApp();
  const [tick, setTick] = useState(0);
  const [state, setState] = useState({ data: null, error: null, loading: true });
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, error: null, loading: true }));
    fn()
      .then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState((s) => ({ data: s.data, error, loading: false })));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version, tick, ...deps]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, reload };
}

/* ------------------------------------------------------------------ layout pieces */
export function PageHead({ title, sub, children }) {
  return (
    <header className="page-head">
      <div className="page-head-text">
        <h1 className="page-title">{title}</h1>
        {sub && <p className="page-sub">{sub}</p>}
      </div>
      {children && <div className="page-head-side">{children}</div>}
    </header>
  );
}

export function Section({ title, sub, right, children, className = "", ...rest }) {
  return (
    <section className={`section ${className}`} {...rest}>
      {(title || right) && (
        <div className="section-head">
          <div>
            {title && <h2 className="section-title">{title}</h2>}
            {sub && <p className="section-sub">{sub}</p>}
          </div>
          {right && <div className="section-right">{right}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

/* A row of headline figures separated by vertical hairlines. items: [{label, value, foot, testid}] */
export function FigureRow({ items, testid, loading, count, className = "" }) {
  if (loading) {
    return (
      <div className="figure-row" data-testid={testid} aria-busy="true">
        {Array.from({ length: count || items?.length || 4 }).map((_, i) => (
          <div className="figure" key={i} data-testid="skeleton">
            <Skel w="45%" h={11} />
            <Skel w="70%" h={30} style={{ margin: "12px 0 10px" }} />
            <Skel w="85%" h={11} />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className={`figure-row ${className}`} data-testid={testid}>
      {items.map((it) => (
        <div className="figure" key={it.label} data-testid={it.testid}>
          <div className="figure-label">{it.label}</div>
          <div className="figure-value" data-testid={it.testid ? `${it.testid}-value` : it.valueTestid}>
            {it.value}
          </div>
          {it.foot && <div className="figure-foot">{it.foot}</div>}
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ skeletons, empty, error */
export function Skel({ w = "100%", h = 12, style }) {
  return <span className="skel" style={{ width: w, height: h, ...style }} aria-hidden="true" />;
}

export function SkeletonBlock({ height = 200, label = "Loading" }) {
  return (
    <div className="skel-block" style={{ height }} data-testid="skeleton" role="status" aria-label={label}>
      <span className="skel" style={{ width: "100%", height: "100%" }} aria-hidden="true" />
    </div>
  );
}

export function SkeletonTable({ rows = 6, cols = 6, label = "Loading table" }) {
  return (
    <div className="panel" data-testid="skeleton" role="status" aria-label={label}>
      <table className="data skeleton-table">
        <thead>
          <tr>
            {Array.from({ length: cols }).map((_, i) => (
              <th key={i}>
                <Skel w={i === 0 ? 90 : 56} h={10} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }).map((_, r) => (
            <tr key={r}>
              {Array.from({ length: cols }).map((_, c) => (
                <td key={c}>
                  <Skel w={c === 0 ? "80%" : `${40 + ((r * 7 + c * 13) % 45)}%`} h={12} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}

export function ErrorState({ error, what = "this page", onRetry }) {
  if (!error) return null;
  return (
    <div className="error-state" role="alert">
      <p>
        Could not load {what} from the CloudOpt API ({errorText(error)}). Check that <code>python -m cloudopt serve</code> is
        running, then try again.
      </p>
      {onRetry && (
        <button className="btn" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ badges */
export function Shape({ state }) {
  const s = STATES[state] || STATES.collecting;
  return <span className={`shape ${s.shape}`} style={{ "--c": s.color }} aria-hidden="true" />;
}

export function StateBadge({ state, title }) {
  if (!state) return <span className="muted">{NONE}</span>;
  const s = STATES[state] || { label: state };
  return (
    <span className="state" title={title} data-state={state}>
      <Shape state={state} />
      {s.label}
    </span>
  );
}

export function RiskBadge({ risk }) {
  if (!risk) return <span className="muted">{NONE}</span>;
  const r = RISK[risk];
  return (
    <span className="risk" data-risk={risk}>
      <span className="risk-gauge" aria-hidden="true">
        {[1, 2, 3].map((i) => (
          <span key={i} className={i <= r.level ? "on" : ""} />
        ))}
      </span>
      {r.label}
    </span>
  );
}

export function StatusBadge({ status }) {
  return (
    <span className={`badge status-${status}`} data-status={status}>
      {status}
    </span>
  );
}

const FLAG_LABEL = {
  protected: "protected",
  no_memory_agent: "no memory agent",
  unattached: "unattached",
  unassociated: "unassociated",
  inventory_only: "inventory only",
  stopped: "stopped",
  collecting: "collecting",
  deleted: "deleted",
  released: "released",
};
export function Flag({ flag }) {
  return <span className={`badge flag ${flag}`}>{FLAG_LABEL[flag] || flag}</span>;
}

export function ConfidenceBar({ value, state, tau = 0.8 }) {
  if (value == null) return <span className="muted">{NONE}</span>;
  const color = (STATES[state] || STATES.collecting).color;
  return (
    <div className="conf" title={`confidence ${(value * 100).toFixed(1)}%, threshold τ = ${tau}`}>
      <div className="conf-track">
        <div className="conf-fill" style={{ width: `${Math.max(1, value * 100)}%`, background: color }} />
        <div className="conf-tau" style={{ left: `${tau * 100}%` }} />
      </div>
      <span className="conf-val">{(value * 100).toFixed(0)}%</span>
    </div>
  );
}

export function Btn({ busy, busyLabel, children, className = "", ...rest }) {
  return (
    <button className={`btn ${className}`} disabled={busy || rest.disabled} aria-busy={busy ? "true" : undefined} {...rest}>
      {busy && busyLabel ? busyLabel : children}
    </button>
  );
}

/* Tooltip for Recharts: a flat bordered box; value first, then the series name. */
export function ChartTooltip({ active, payload, label, fmt = (v) => v, labelFmt = (l) => l }) {
  if (!active || !payload || !payload.length) return null;
  return (
    <div className="tooltip">
      <div className="t-title">{labelFmt(label)}</div>
      {payload
        .filter((p) => !String(p.name).startsWith("__"))
        .map((p) => (
          <div className="t-row" key={p.dataKey}>
            <span className="ln" style={{ background: p.color || p.stroke || p.payload?.fill }} />
            <span className="val">{fmt(p.value, p.dataKey)}</span>
            <span className="name">{p.name}</span>
          </div>
        ))}
    </div>
  );
}

/* Sortable table: columns = [{key, label, sort?: (row)=>value, render?: (row)=>node, className}]
   Header cells hold real buttons (keyboard sortable); rows with onRowClick are focusable and
   open on Enter. */
export function SortTable({ columns, rows, initialSort, onRowClick, selectedKey, rowKey = (r) => r.id, testid, rowTestId, empty = "Nothing to show." }) {
  const [sort, setSort] = useState(initialSort || { key: null, dir: 1 });
  const sorted = useMemo(() => {
    if (!sort.key) return rows;
    const col = columns.find((c) => c.key === sort.key);
    const get = col.sort || ((r) => r[col.key]);
    return [...rows].sort((a, b) => {
      const x = get(a),
        y = get(b);
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
  }, [rows, sort, columns]);
  const click = (c) => {
    if (c.sortable === false) return;
    setSort((s) => (s.key === c.key ? { key: c.key, dir: -s.dir } : { key: c.key, dir: c.defaultDir || 1 }));
  };
  return (
    <div className="panel table-wrap">
      <table className="data" data-testid={testid}>
        <thead>
          <tr>
            {columns.map((c) => {
              const on = sort.key === c.key;
              return (
                <th
                  key={c.key}
                  className={c.className || ""}
                  aria-sort={on ? (sort.dir > 0 ? "ascending" : "descending") : undefined}
                  style={c.width ? { width: c.width } : undefined}
                >
                  {c.sortable === false ? (
                    c.label
                  ) : (
                    <button className={`th-sort ${on ? "on" : ""}`} onClick={() => click(c)}>
                      {c.label}
                      <span className="th-dir">{on ? <Chevron dir={sort.dir > 0 ? "up" : "down"} size={9} /> : null}</span>
                    </button>
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr
              key={rowKey(r)}
              data-testid={rowTestId ? rowTestId(r) : undefined}
              className={`${onRowClick ? "clickable" : ""} ${selectedKey === rowKey(r) ? "selected" : ""}`}
              onClick={onRowClick ? () => onRowClick(r) : undefined}
              tabIndex={onRowClick ? 0 : undefined}
              onKeyDown={onRowClick ? (e) => e.key === "Enter" && onRowClick(r) : undefined}
            >
              {columns.map((c) => (
                <td key={c.key} className={c.className || ""}>
                  {c.render ? c.render(r) : r[c.key] ?? NONE}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <div className="empty">{empty}</div>}
    </div>
  );
}
