import { useEffect, useMemo, useState } from "react";
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import {
  ChartTooltip, ConfidenceBar, ErrorState, FigureRow, Flag, PageHead, Shape, SkeletonBlock, SkeletonTable, SortTable, StateBadge,
  StatusBadge, useLoad,
} from "../components/ui.jsx";
import { Cross } from "../glyphs.jsx";
import { ACTION_LABEL, CHART, NONE, SERIES, STATES, STATE_ORDER, TYPE_LABEL, dateTime, longDate, num, plain, shortDate } from "../theme.js";
import { money } from "../money.js";

const size = (r) => {
  if (r.type === "ec2") return `${r.instance_type}, ${r.vcpu} vCPU, ${num(r.memory_gb, 0)} GB`;
  if (r.type === "ebs") return `${r.instance_type}, ${num(r.size_gb, 0)} GB`;
  if (r.type === "rds") return `${r.instance_type}${r.size_gb ? `, ${num(r.size_gb, 0)} GB` : ""}`;
  return r.name || NONE;
};
const pctCell = (v) => (v == null ? <span className="muted">{NONE}</span> : `${num(v)}%`);

const COLUMNS = [
  {
    key: "id",
    label: "Resource",
    render: (r) => (
      <div>
        <div className="rid">{r.id}</div>
        <div className="rname">{r.name}</div>
        {r.flags.some((f) => f !== "collecting") && (
          <div className="cell-flags">
            {r.flags.filter((f) => f !== "collecting").map((f) => <Flag key={f} flag={f} />)}
          </div>
        )}
      </div>
    ),
  },
  { key: "type", label: "Type", render: (r) => <span className="ink2">{TYPE_LABEL[r.type]}</span> },
  { key: "size", label: "Size", sort: (r) => r.vcpu ?? r.size_gb ?? 0, render: (r) => <span className="ink2 nowrap">{size(r)}</span> },
  { key: "cpu_avg_7d", label: "CPU, 7 days", className: "r", defaultDir: -1, render: (r) => pctCell(r.cpu_avg_7d) },
  { key: "mem_avg_7d", label: "Memory, 7 days", className: "r", defaultDir: -1, render: (r) => pctCell(r.mem_avg_7d) },
  { key: "current_state", label: "Current", sort: (r) => STATE_ORDER.indexOf(r.current_state), render: (r) => <StateBadge state={r.current_state} /> },
  { key: "predicted_state", label: "Next week", sort: (r) => STATE_ORDER.indexOf(r.predicted_state), render: (r) => <StateBadge state={r.predicted_state} /> },
  { key: "confidence", label: "Confidence", defaultDir: -1, render: (r) => <ConfidenceBar value={r.confidence} state={r.predicted_state} /> },
  { key: "monthly_cost", label: "Monthly cost", className: "r", defaultDir: -1, render: (r) => money(r.monthly_cost, r.currency) },
  { key: "waste_cost", label: "Waste", className: "r", defaultDir: -1, render: (r) => (r.waste_cost ? money(r.waste_cost, r.currency) : <span className="muted">{NONE}</span>) },
];

// y-axis top: a round number just above the data (at least 5), capped by domainMax (100 for %),
// so an idle machine's 1-2 % CPU is readable instead of a flat line at the bottom of 0-100 %
function niceCeil(max, cap) {
  const m = Math.max(5, (max || 0) * 1.15);
  const step = Math.pow(10, Math.floor(Math.log10(m)));
  const nice = [1, 2, 4, 5, 10].map((k) => k * step).find((v) => v >= m);
  return cap ? Math.min(cap, nice) : nice;
}

function MetricChart({ title, points, series, unit, domainMax }) {
  const top = niceCeil(Math.max(0, ...points.flatMap((p) => series.map((s) => p[s.key] ?? 0))), domainMax);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((k) => +(k * top).toFixed(2));
  const ticks = points.filter((p) => p.t.endsWith("T00:00:00")).map((p) => p.t).filter((_, i) => i % 2 === 0);
  return (
    <div className="mini-chart">
      <h4>
        <span>{title}</span>
        {series.length > 1 && (
          <span className="legend row" style={{ gap: 14 }}>
            {series.map((s) => (
              <span className="legend-item" key={s.key} style={{ fontSize: 12 }}>
                <span className="ln" style={{ "--c": s.color }} />
                {s.name}
              </span>
            ))}
          </span>
        )}
      </h4>
      <div style={{ height: 140 }}>
        <ResponsiveContainer>
          <ComposedChart data={points} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={CHART.grid} vertical={false} />
            <XAxis dataKey="t" ticks={ticks} tickFormatter={shortDate} stroke={CHART.axis} tick={{ fill: CHART.muted, fontSize: 11 }} tickLine={false} />
            <YAxis stroke={CHART.axis} tick={{ fill: CHART.muted, fontSize: 11 }} tickLine={false} axisLine={false} width={46}
                   domain={[0, top]} ticks={yTicks} tickFormatter={(v) => `${+v.toFixed(1)}${unit === "%" ? "%" : ""}`} />
            <Tooltip isAnimationActive={false} content={<ChartTooltip fmt={(v) => (v == null ? NONE : `${Number(v).toFixed(2)} ${unit}`)} labelFmt={(l) => dateTime(l)} />}
                     cursor={{ stroke: CHART.axis, strokeWidth: 1 }} />
            {series.map((s) => (
              <Line key={s.key} type="linear" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={s.width || 1.5} dot={false} isAnimationActive={false} connectNulls />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function Drawer({ id, onClose }) {
  const [detail, setDetail] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    setDetail(null);
    setMetrics(null);
    setError(null);
    api.resource(id).then(setDetail).catch(setError);
    api.metrics(id, 14).then(setMetrics).catch(setError);
  }, [id, tick]);
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const d = detail;
  const pts = metrics?.points || [];
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" data-testid="resource-drawer" role="dialog" aria-modal="true" aria-label={`Resource ${id}`}>
        <div className="drawer-head">
          <div>
            <div className="drawer-kicker">{d ? `${TYPE_LABEL[d.type]} resource` : "Resource"}</div>
            <h2>{id}</h2>
            <div className="drawer-meta">{d ? `${d.name}, ${size(d)}, ${d.region} ${d.availability_zone || ""}` : "Loading details"}</div>
          </div>
          <button className="btn sm close-x" onClick={onClose} autoFocus>
            <Cross /> Close
          </button>
        </div>
        <ErrorState error={error} what="this resource" onRetry={() => setTick((t) => t + 1)} />
        {!d && !error && <SkeletonBlock height={150} label="Loading resource details" />}
        {d && (
          <>
            <div className="drawer-states">
              <span><span className="k">Now</span><StateBadge state={d.current_state} /></span>
              <span><span className="k">Next week</span><StateBadge state={d.predicted_state} /></span>
              <span className="badge">{d.state}</span>
              {d.flags.filter((f) => f !== "collecting").map((f) => <Flag key={f} flag={f} />)}
            </div>
            <FigureRow
              items={[
                { label: "Monthly cost", value: money(d.monthly_cost, d.currency) },
                { label: "Waste", value: money(d.waste_cost, d.currency) },
                { label: "CPU, 7 days", value: d.cpu_avg_7d == null ? NONE : `${num(d.cpu_avg_7d)}%` },
                { label: "Memory, 7 days", value: d.mem_avg_7d == null ? NONE : `${num(d.mem_avg_7d)}%` },
              ]}
            />
            {d.probabilities && (
              <>
                <h3 className="drawer-sub">Model probabilities</h3>
                <p className="drawer-note" style={{ marginTop: 0, marginBottom: 10 }}>
                  Random Forest, run of {longDate(d.prediction_run_date)}. The platform acts only when the top probability is at least τ = 0.80 (the tick).
                </p>
                <div className="probs">
                  {["idle", "underutilized", "active"].map((k) => (
                    <div key={k} style={{ display: "contents" }}>
                      <StateBadge state={k} />
                      <ConfidenceBar value={d.probabilities[k]} state={k} />
                    </div>
                  ))}
                </div>
              </>
            )}
            {d.recommendation && (
              <p className="drawer-note">
                Recommendation: <strong>{ACTION_LABEL[d.recommendation.action]}</strong> <StatusBadge status={d.recommendation.status} />{" "}
                {plain(d.recommendation.reason)}
              </p>
            )}
          </>
        )}
        <h3 className="drawer-sub">Last 14 days, hourly</h3>
        {!metrics && !error && (
          <div data-testid="drawer-skeleton">
            <SkeletonBlock height={150} label="Loading CPU chart" />
            <div style={{ height: 16 }} />
            <SkeletonBlock height={150} label="Loading memory chart" />
            <div style={{ height: 16 }} />
            <SkeletonBlock height={150} label="Loading network chart" />
          </div>
        )}
        {metrics && !pts.length && <p className="drawer-note">No utilisation metrics for this resource type. It is tracked for inventory and cost only.</p>}
        {pts.length > 0 && (
          <>
            <MetricChart title="CPU utilisation" unit="%" domainMax={100} points={pts}
                         series={[{ key: "cpu_avg", name: "average", color: SERIES.a, width: 1.75 }, { key: "cpu_max", name: "hourly maximum", color: SERIES.b, width: 1.25 }]} />
            <MetricChart title="Memory used" unit="%" domainMax={100} points={pts} series={[{ key: "mem_pct", name: "memory", color: SERIES.a, width: 1.75 }]} />
            <MetricChart title="Network, in plus out" unit="KB/s" points={pts} series={[{ key: "net_kbps", name: "network", color: SERIES.a, width: 1.75 }]} />
          </>
        )}
      </aside>
    </>
  );
}

export default function Resources() {
  const { data, error, reload } = useLoad(() => api.resources());
  const [type, setType] = useState("all");
  const [state, setState] = useState("all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const rows = data || [];
  const filtered = useMemo(
    () =>
      rows.filter(
        (r) =>
          (type === "all" || r.type === type) &&
          (state === "all" || r.current_state === state) &&
          (!q || `${r.id} ${r.name} ${r.instance_type}`.toLowerCase().includes(q.toLowerCase()))
      ),
    [rows, type, state, q]
  );
  const count = (k, v) => rows.filter((r) => r[k] === v).length;
  return (
    <>
      <PageHead title="Resources" sub="Inventory with the current state and next week's predicted state. Select a row for 14 days of utilisation." />
      <ErrorState error={error} what="the resource list" onRetry={reload} />
      <div className="filters" role="group" aria-label="Filters">
        <span className="group-label">Type</span>
        {["all", "ec2", "ebs", "eip", "rds"].map((t) => (
          <button key={t} className={`chip ${type === t ? "on" : ""}`} aria-pressed={type === t} onClick={() => setType(t)} data-testid={`type-${t}`}>
            {t === "all" ? "All" : TYPE_LABEL[t]} <span className="count">{t === "all" ? rows.length : count("type", t)}</span>
          </button>
        ))}
        <span className="sep" />
        <span className="group-label">Current state</span>
        {["all", ...STATE_ORDER].map((s) => (
          <button key={s} className={`chip ${state === s ? "on" : ""}`} aria-pressed={state === s} onClick={() => setState(s)} data-testid={`state-${s}`}>
            {s !== "all" && <Shape state={s} />}
            {s === "all" ? "Any" : STATES[s].label}
            {s !== "all" && <span className="count">{count("current_state", s)}</span>}
          </button>
        ))}
        <label className="push sr-only" htmlFor="res-search">Search resources</label>
        <input id="res-search" className="input push" placeholder="Search id or name" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 200 }} />
      </div>
      {data ? (
        <SortTable columns={COLUMNS} rows={filtered} initialSort={{ key: "monthly_cost", dir: -1 }} onRowClick={(r) => setOpen(r.id)}
                   selectedKey={open} testid="resources-table" rowTestId={(r) => `res-${r.id}`} empty="No resource matches these filters." />
      ) : (
        !error && <SkeletonTable rows={10} cols={10} label="Loading resources" />
      )}
      <p className="note" style={{ marginTop: 14 }}>
        CPU and memory are 7-day averages of the 5-minute samples. The tick on each confidence bar marks τ = 0.80. Volumes and Elastic IPs
        are idle by rule (confidence 1.0). RDS is tracked for inventory and cost only.
      </p>
      {open && <Drawer id={open} onClose={() => setOpen(null)} />}
    </>
  );
}
