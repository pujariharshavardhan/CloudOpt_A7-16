import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { Btn, ConfidenceBar, ErrorState, PageHead, RiskBadge, SkeletonTable, SortTable, StatusBadge, useApp, useLoad } from "../components/ui.jsx";
import { currencyOf, money } from "../money.js";
import { ACTION_LABEL, NONE, plain } from "../theme.js";

// the state each action responds to (colours the confidence bar like everywhere else)
const ACTION_STATE = { stop_instance: "idle", schedule_shutdown: "idle", snapshot_delete: "idle", release_address: "idle", rightsize: "underutilized", monitor: "collecting" };

const FILTERS = [
  { key: "pending", label: "Pending", match: (r) => r.status === "open" || r.status === "approved" },
  { key: "open", label: "Open", match: (r) => r.status === "open" },
  { key: "approved", label: "Approved", match: (r) => r.status === "approved" },
  { key: "done", label: "Done", match: (r) => r.status === "done" },
  { key: "failed", label: "Failed", match: (r) => r.status === "failed" },
  { key: "rejected", label: "Rejected", match: (r) => r.status === "rejected" },
  { key: "undone", label: "Undone", match: (r) => r.status === "undone" },
  { key: "all", label: "All", match: () => true },
];

function Actions({ r, onChange }) {
  const { operator, toast } = useApp();
  const [busy, setBusy] = useState(null);
  const call = async (kind) => {
    setBusy(kind);
    try {
      const out = await api[kind](r.id, operator);
      onChange(out.recommendation);
      const what = `${ACTION_LABEL[r.action]} on ${r.resource_id}`;
      if (kind === "approve") toast("ok", `Approved: ${what}`);
      if (kind === "reject") toast("info", `Rejected: ${what}`);
      if (kind === "execute") toast("ok", `Executed: ${what}. ${plain(out.action.message)}. Dry run passed, logged as action ${out.action.id}.`);
    } catch (e) {
      const d = e?.response?.data;
      if (d?.recommendation) onChange(d.recommendation);
      toast("err", `${kind[0].toUpperCase() + kind.slice(1)} failed: ${errorText(e)}`);
    } finally {
      setBusy(null);
    }
  };
  if (!r.executable) return <span className="muted" style={{ fontSize: 12 }}>Watch only</span>;
  return (
    <div className="btn-row" style={{ gap: 6, flexWrap: "nowrap" }}>
      {(r.status === "open" || r.status === "failed") && (
        <Btn className="sm" busy={busy === "approve"} disabled={!!busy} onClick={() => call("approve")} data-testid={`approve-${r.id}`}>
          {r.status === "failed" ? "Re-approve" : "Approve"}
        </Btn>
      )}
      {r.status === "approved" && (
        <Btn className="sm primary" busy={busy === "execute"} disabled={!!busy} onClick={() => call("execute")} data-testid={`execute-${r.id}`}>
          Execute
        </Btn>
      )}
      {(r.status === "open" || r.status === "approved") && (
        <Btn className="sm quiet" busy={busy === "reject"} disabled={!!busy} onClick={() => call("reject")} data-testid={`reject-${r.id}`}>
          Reject
        </Btn>
      )}
      {(r.status === "done" || r.status === "undone") && (
        <Link to="/history" style={{ fontSize: 12 }}>See history</Link>
      )}
    </div>
  );
}

export default function Recommendations() {
  const { data, error, reload } = useLoad(() => api.recommendations());
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState("pending");
  const [showMonitor, setShowMonitor] = useState(false);
  useEffect(() => {
    if (data) setRows(data);
  }, [data]);
  // rows acted on stay visible under the current filter until the page is left, so the
  // status change (approved -> done) is seen in place
  const [touched, setTouched] = useState(() => new Set());
  const replace = (rec) => {
    setTouched((t) => new Set(t).add(rec.id));
    setRows((rs) => rs.map((x) => (x.id === rec.id ? { ...x, ...rec } : x)));
  };
  const f = FILTERS.find((x) => x.key === filter);
  const visible = useMemo(() => rows.filter((r) => (f.match(r) || touched.has(r.id)) && (showMonitor || r.action !== "monitor")), [rows, f, showMonitor, touched]);
  const pendingSaving = rows.filter((r) => r.status === "open" && r.action !== "monitor").reduce((a, r) => a + r.est_monthly_saving, 0);
  const nMonitor = rows.filter((r) => f.match(r) && r.action === "monitor").length;

  const columns = [
    {
      key: "resource_id",
      label: "Resource",
      render: (r) => (
        <div>
          <div className="rid">{r.resource_id}</div>
          <div className="rname">{r.resource_name}, {r.instance_type || r.resource_type?.toUpperCase()}</div>
        </div>
      ),
    },
    {
      key: "action",
      label: "Action",
      render: (r) => (
        <div>
          <div className="nowrap" style={{ fontWeight: 500 }}>{ACTION_LABEL[r.action]}{r.target_instance_type ? ` to ${r.target_instance_type}` : ""}</div>
          <div className="rname" style={{ maxWidth: 360 }}>{plain(r.reason)}</div>
        </div>
      ),
    },
    { key: "confidence", label: "Confidence", defaultDir: -1, render: (r) => <ConfidenceBar value={r.confidence} state={ACTION_STATE[r.action]} /> },
    { key: "risk", label: "Risk", sort: (r) => ({ low: 0, medium: 1, high: 2 }[r.risk] ?? -1), render: (r) => <RiskBadge risk={r.risk} /> },
    { key: "est_monthly_saving", label: "Saving per month", className: "r", defaultDir: -1, render: (r) => (r.est_monthly_saving ? money(r.est_monthly_saving, r.currency) : <span className="muted">{NONE}</span>) },
    { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
    { key: "decided_by", label: "Decided by", render: (r) => <span className="ink2">{r.decided_by || NONE}</span> },
    { key: "act", label: "", sortable: false, render: (r) => <Actions r={r} onChange={replace} /> },
  ];

  return (
    <>
      <PageHead
        title="Recommendations"
        sub={
          <>
            Approve, then execute. Every execution runs a dry run first and is logged with what is needed to undo it.{" "}
            {data && <>Open recommendations would save <strong className="tnum nowrap" data-testid="pending-saving">{money(pendingSaving, currencyOf(data))}</strong> a month.</>}
          </>
        }
      />
      <ErrorState error={error} what="the recommendations" onRetry={reload} />
      <div className="filters" role="group" aria-label="Status filter">
        <span className="group-label">Status</span>
        {FILTERS.map((x) => (
          <button key={x.key} className={`chip ${filter === x.key ? "on" : ""}`} aria-pressed={filter === x.key} onClick={() => setFilter(x.key)} data-testid={`filter-${x.key}`}>
            {x.label}
            <span className="count">{rows.filter((r) => x.match(r) && (showMonitor || r.action !== "monitor")).length}</span>
          </button>
        ))}
        <label className="chip push">
          <input type="checkbox" checked={showMonitor} onChange={(e) => setShowMonitor(e.target.checked)} data-testid="show-monitor" />
          Show monitor-only rows ({nMonitor})
        </label>
      </div>
      {data ? (
        <SortTable columns={columns} rows={visible} initialSort={{ key: "est_monthly_saving", dir: -1 }} testid="recs-table" rowTestId={(r) => `rec-${r.resource_id}-${r.action}`}
                   empty="No recommendation has this status." />
      ) : (
        !error && <SkeletonTable rows={6} cols={8} label="Loading recommendations" />
      )}
      <p className="note" style={{ marginTop: 14 }}>
        Risk is <strong>low</strong> for volumes and Elastic IPs, <strong>medium</strong> for a stop at 0.90 confidence or more, and{" "}
        <strong>high</strong> for a stop or rightsize between 0.80 and 0.90. Monitor-only rows are predictions below τ = 0.80, so no action
        is offered. Protected resources (tag <code>Environment=production</code>) never get a recommendation.
      </p>
    </>
  );
}
