import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { Btn, Empty, ErrorState, FigureRow, PageHead, SkeletonTable, SortTable, useApp, useLoad } from "../components/ui.jsx";
import { currencyOf, money, moneyHead } from "../money.js";
import { ACTION_LABEL, NONE, dateTime, plain } from "../theme.js";

const RESULT = {
  success: { cls: "result-success", label: "success" },
  failed: { cls: "result-failed", label: "failed" },
  dry_run_failed: { cls: "result-failed", label: "dry run failed" },
};

function ResultBadge({ a }) {
  if (a.undone_at) return <span className="badge status-undone">undone</span>;
  const r = RESULT[a.result] || { cls: "", label: a.result };
  return (
    <span className={`badge ${r.cls}`} data-result={a.result}>
      {r.label}
    </span>
  );
}

function detail(a) {
  const u = a.undo_info || {};
  if (a.undone_at) return `Undone by ${a.undone_by}, ${dateTime(a.undone_at)}${u.restored_volume_id ? `, restored ${u.restored_volume_id}` : ""}`;
  if (u.snapshot_id) return `Snapshot ${u.snapshot_id} kept`;
  if (u.previous_type) return `Was ${u.previous_type}`;
  if (u.schedule) return `Nightly ${u.schedule.stop_at} to ${u.schedule.start_at}, ${u.schedule.days}`;
  if (u.note) return plain(u.note);
  return plain(a.message || "");
}

export default function History() {
  const { operator, toast } = useApp();
  const { data, error, reload } = useLoad(() => api.actions());
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(null);
  useEffect(() => {
    if (data) setRows(data);
  }, [data]);

  const undo = async (a) => {
    setBusy(a.id);
    try {
      const out = await api.undo(a.id, operator);
      setRows((rs) => rs.map((x) => (x.id === a.id ? out.action : x)));
      toast("ok", `Undone: ${ACTION_LABEL[a.action]} on ${a.resource_id}.`);
    } catch (e) {
      toast("err", `Undo failed: ${errorText(e)}`);
    } finally {
      setBusy(null);
    }
  };

  const columns = [
    { key: "id", label: "No.", className: "r", defaultDir: -1, render: (a) => <span className="muted">{a.id}</span> },
    { key: "executed_at", label: "Executed, platform clock", defaultDir: -1, render: (a) => <span className="tnum nowrap">{dateTime(a.executed_at)}</span> },
    { key: "resource_id", label: "Resource", render: (a) => <span className="rid">{a.resource_id}</span> },
    { key: "action", label: "Action", render: (a) => <span className="nowrap">{ACTION_LABEL[a.action] || a.action}</span> },
    { key: "approved_by", label: "Approved by", render: (a) => <span className="ink2">{a.approved_by || NONE}</span> },
    { key: "executed_by", label: "Executed by", render: (a) => <span className="ink2">{a.executed_by || NONE}</span> },
    { key: "result", label: "Result", render: (a) => <ResultBadge a={a} /> },
    { key: "est_monthly_saving", label: "Saving per month", className: "r", defaultDir: -1, render: (a) => money(a.est_monthly_saving, a.currency) },
    { key: "detail", label: "Details", sortable: false, render: (a) => <span className="rname">{detail(a)}</span> },
    {
      key: "undo",
      label: "",
      sortable: false,
      render: (a) =>
        a.undone_at ? null : a.undo_supported ? (
          <Btn className="sm" busy={busy === a.id} busyLabel="Undoing" disabled={busy != null} onClick={() => undo(a)} data-testid={`undo-${a.id}`}>
            Undo
          </Btn>
        ) : a.result === "success" ? (
          <span className="muted" style={{ fontSize: 12 }} title={plain((a.undo_info || {}).note)}>
            Cannot be undone
          </span>
        ) : null,
    },
  ];

  const ok = rows.filter((a) => a.result === "success");
  const live = ok.filter((a) => !a.undone_at);
  return (
    <>
      <PageHead title="History" sub="Every executed action: who approved it, the dry-run result, and what is kept so it can be undone." />
      <ErrorState error={error} what="the action log" onRetry={reload} />
      <FigureRow
        loading={!data && !error}
        count={5}
        items={[
          { label: "Actions", value: rows.length, valueTestid: "hist-count" },
          { label: "In effect", value: live.length },
          { label: "Undone", value: rows.filter((a) => a.undone_at).length },
          { label: "Failed", value: rows.filter((a) => a.result !== "success").length },
          { label: "Saving in effect", value: <>{moneyHead(live.reduce((s, a) => s + (a.est_monthly_saving || 0), 0), currencyOf(rows))}<small>per month</small></> },
        ]}
      />
      <div style={{ marginTop: 28 }}>
        {!data && !error ? (
          <SkeletonTable rows={4} cols={9} label="Loading the action log" />
        ) : rows.length ? (
          <SortTable columns={columns} rows={rows} initialSort={{ key: "id", dir: -1 }} testid="history-table" rowTestId={(a) => `act-${a.resource_id}-${a.action}`} />
        ) : data ? (
          <div className="panel">
            <Empty>No actions yet. Approve and execute a recommendation and it appears here.</Empty>
          </div>
        ) : null}
      </div>
      <p className="note" style={{ marginTop: 14 }}>
        Undo starts a stopped instance again, returns a rightsized one to its old type, and restores a deleted volume from its snapshot. AWS
        cannot give back a released Elastic IP, so that undo is not offered.
      </p>
    </>
  );
}
