import { useState } from "react";
import { Link } from "react-router-dom";
import { CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, errorText } from "../api.js";
import {
  Btn, ChartTooltip, ConfidenceBar, Empty, ErrorState, FigureRow, PageHead, RiskBadge, Section, Shape, Skel, SkeletonBlock, SkeletonTable,
  SortTable, StateBadge, useApp, useLoad,
} from "../components/ui.jsx";
import { currencyOf, currencyWords, money, moneyHead, moneyTick, rateText } from "../money.js";
import { ACTION_LABEL, CHART, SERIES, STATES, STATE_ORDER, longDate, shortDate } from "../theme.js";

const ACTION_STATE = { stop_instance: "idle", schedule_shutdown: "idle", snapshot_delete: "idle", release_address: "idle", rightsize: "underutilized", monitor: "collecting" };

function JobBar({ summary }) {
  const { toast, refresh } = useApp();
  const [busy, setBusy] = useState(null);
  const run = async (job, label) => {
    setBusy(job);
    try {
      const out = await api.job(job);
      const r = out.result;
      const msg =
        job === "collect"
          ? `Collection done: ${r.new_metrics.toLocaleString()} new metric rows.`
          : `${label} done for ${r.run_date}: ${r.recommendations?.open ?? 0} open recommendations.`;
      toast("ok", msg);
      refresh();
    } catch (e) {
      toast("err", `${label} failed: ${errorText(e)}`);
    } finally {
      setBusy(null);
    }
  };
  return (
    <>
      <span className="clock" title="The simulated adapter's virtual clock. Advance 1 day moves it forward.">
        {summary?.simulated === false ? "Clock" : "Simulated clock"}{" "}
        <span className="tnum" data-testid="clock">
          {summary ? summary.clock.replace("T", " ").slice(0, 16) : <Skel w={118} h={13} />}
        </span>
      </span>
      <Btn busy={busy === "collect"} busyLabel="Collecting" disabled={!!busy} onClick={() => run("collect", "Collection")} data-testid="job-collect">
        Run collection
      </Btn>
      <Btn busy={busy === "analyse"} busyLabel="Analysing" disabled={!!busy} onClick={() => run("analyse", "Analysis")} data-testid="job-analyse">
        Run analysis
      </Btn>
      {summary?.simulated && (
        <Btn className="primary" busy={busy === "advance"} busyLabel="Advancing" disabled={!!busy} onClick={() => run("advance", "Advance 1 day")} data-testid="job-advance">
          Advance 1 day
        </Btn>
      )}
    </>
  );
}

function StateDonut({ counts }) {
  const data = STATE_ORDER.filter((k) => counts[k]).map((k) => ({ key: k, name: STATES[k].label, value: counts[k], fill: STATES[k].color }));
  const total = data.reduce((a, b) => a + b.value, 0);
  if (!total) return <Empty>No analysis yet. Run the analysis job to label the resources.</Empty>;
  return (
    <div className="donut-wrap">
      <div style={{ position: "relative", height: 210 }}>
        <ResponsiveContainer>
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="name" innerRadius={70} outerRadius={100} startAngle={90} endAngle={-270}
                 stroke={CHART.surface} strokeWidth={2} isAnimationActive={false}>
              {data.map((d) => (
                <Cell key={d.key} fill={STATES[d.key].color} />
              ))}
            </Pie>
            <Tooltip isAnimationActive={false} content={<ChartTooltip fmt={(v) => `${v} resources`} labelFmt={() => "Current state"} />} />
          </PieChart>
        </ResponsiveContainer>
        <div className="donut-center">
          <div>
            <div className="big">{total}</div>
            <div className="small">resources analysed</div>
          </div>
        </div>
      </div>
      <div className="legend" data-testid="state-legend">
        {STATE_ORDER.map((k) => (
          <div className="legend-item" key={k}>
            <Shape state={k} />
            {STATES[k].label}
            <span className="v">
              {counts[k] || 0}
              <span className="muted">{total ? Math.round(((counts[k] || 0) / total) * 100) : 0}%</span>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

// direct label at the right end of a line (dataviz: label the series, not every point)
const endLabel = (text, color, n) =>
  function EndLabel({ x, y, index }) {
    if (index !== n - 1) return null;
    return (
      <text x={x - 2} y={y - 10} textAnchor="end" fill={color} fontSize={12} fontWeight={600}>
        {text}
      </text>
    );
  };

function CostChart({ history, currency }) {
  if (!history.length) return <Empty>No cost history yet. It fills in after the first daily analysis.</Empty>;
  const compact = (v) => moneyTick(v, currency);
  const n = history.length;
  return (
    <>
      <div className="legend row" style={{ marginBottom: 6 }}>
        <div className="legend-item"><span className="ln" style={{ "--c": SERIES.b }} />Total cost</div>
        <div className="legend-item"><span className="ln" style={{ "--c": SERIES.a }} />Detected waste</div>
      </div>
      <div style={{ height: 232 }} data-testid="cost-chart">
        <ResponsiveContainer>
          <ComposedChart data={history} margin={{ top: 22, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={CHART.grid} vertical={false} />
            <XAxis dataKey="day" tickFormatter={shortDate} stroke={CHART.axis} tick={{ fill: CHART.muted, fontSize: 12 }} tickLine={false} padding={{ left: 12, right: 12 }} />
            <YAxis tickFormatter={compact} stroke={CHART.axis} tick={{ fill: CHART.muted, fontSize: 12 }} tickLine={false} axisLine={false} width={54} domain={[0, "auto"]} />
            <Tooltip isAnimationActive={false} content={<ChartTooltip fmt={(v) => money(v, currency)} labelFmt={(l) => `${longDate(l)}, monthly-equivalent`} />} cursor={{ stroke: CHART.axis, strokeWidth: 1 }} />
            <Line type="linear" dataKey="total_cost" name="Total cost" stroke={SERIES.b} strokeWidth={1.5} dot={{ r: 3.5, fill: SERIES.b, stroke: CHART.surface, strokeWidth: 2 }} activeDot={{ r: 4.5 }} isAnimationActive={false} label={endLabel("Total cost", CHART.ink, n)} />
            <Line type="linear" dataKey="waste_cost" name="Detected waste" stroke={SERIES.a} strokeWidth={2} dot={{ r: 3.5, fill: SERIES.a, stroke: CHART.surface, strokeWidth: 2 }} activeDot={{ r: 4.5 }} isAnimationActive={false} label={endLabel("Detected waste", SERIES.a, n)} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}

function TopRecs() {
  const { data, error, reload } = useLoad(() => api.recommendations({ status: "open", include_monitor: false }));
  if (error) return <ErrorState error={error} what="the open recommendations" onRetry={reload} />;
  if (!data) return <SkeletonTable rows={4} cols={5} label="Loading recommendations" />;
  const rows = data.slice(0, 5);
  const columns = [
    { key: "resource_id", label: "Resource", sortable: false, render: (r) => <span className="rid">{r.resource_id}</span> },
    { key: "action", label: "Action", sortable: false, render: (r) => <span>{ACTION_LABEL[r.action]}{r.target_instance_type ? ` to ${r.target_instance_type}` : ""}</span> },
    { key: "confidence", label: "Confidence", sortable: false, render: (r) => <ConfidenceBar value={r.confidence} state={ACTION_STATE[r.action]} /> },
    { key: "risk", label: "Risk", sortable: false, render: (r) => <RiskBadge risk={r.risk} /> },
    { key: "est_monthly_saving", label: "Saving per month", sortable: false, className: "r", render: (r) => money(r.est_monthly_saving, r.currency) },
  ];
  return <SortTable columns={columns} rows={rows} testid="top-recs" empty="No actionable recommendations are open." />;
}

export default function Overview() {
  const { data: s, error, reload } = useLoad(() => api.summary());
  const wastePct = s && s.monthly_cost ? (s.waste_cost / s.monthly_cost) * 100 : 0;
  const nRes = s ? Object.values(s.resource_counts).reduce((a, b) => a + b, 0) : null;
  const cur = currencyOf(s);
  return (
    <>
      <PageHead
        title="Overview"
        sub={`Cost, waste and savings across ${nRes != null ? `${nRes} cloud resources` : "the account"}. All amounts are monthly-equivalent ${currencyWords(cur)}.`}
      >
        <JobBar summary={s} />
      </PageHead>
      <ErrorState error={error} what="the account summary" onRetry={reload} />
      <FigureRow
        loading={!s}
        count={4}
        items={
          s
            ? [
                { testid: "kpi-cost", label: "Monthly cost", value: moneyHead(s.monthly_cost, cur), foot: <>Hourly price × 730 h, run-rate on {longDate(s.as_of)}</> },
                { testid: "kpi-waste", label: "Detected waste", value: moneyHead(s.waste_cost, cur), foot: <>{wastePct.toFixed(1)}% of the bill is idle or oversized</> },
                { testid: "kpi-potential", label: "Potential savings", value: moneyHead(s.potential_saving, cur), foot: <>From {s.actionable_recommendations} actionable recommendations still open</> },
                { testid: "kpi-realised", label: "Realised savings", value: moneyHead(s.realised_saving, cur), foot: <>Saved so far. Actions in effect save <span className="tnum nowrap">{money(s.executed_monthly_saving, cur)}</span> a month</> },
              ]
            : []
        }
      />

      <div className="cols cols-gap">
        <Section title="Resource states" sub={s ? `Current state from the analysis of ${longDate(s.latest_run_date)}, by the threshold rule.` : "Current state from the latest analysis."}>
          {s ? <StateDonut counts={s.state_counts} /> : <SkeletonBlock height={210} label="Loading resource states" />}
          {s && (
            <div className="predicted">
              <span>Predicted for next week by the model:</span>
              {STATE_ORDER.filter((k) => s.predicted_state_counts[k]).map((k) => (
                <span key={k}>
                  <StateBadge state={k} />
                  <span className="tnum">{s.predicted_state_counts[k]}</span>
                </span>
              ))}
            </div>
          )}
        </Section>
        <Section title="Daily cost" sub="Total cost and detected waste for each analysed day, from the cost_history table.">
          {s ? <CostChart history={s.cost_history} currency={cur} /> : <SkeletonBlock height={256} label="Loading cost history" />}
        </Section>
      </div>

      <div className="cols wide-left cols-gap">
        <Section title="Top open recommendations" sub="Largest estimated monthly saving first." right={<Link to="/recommendations">Review all recommendations</Link>}>
          <TopRecs />
        </Section>
        <Section title="How the numbers are made" sub="Engine rules, spec AC-5.4 and AC-5.5.">
          <div className="note">
            <p data-testid="how-cost">
              {cur === "INR" ? (
                <>
                  Monthly cost is the hourly list price (US dollars, converted at the configured rate
                  {s ? <>, <span className="tnum nowrap">{rateText(s.usd_to_inr)}</span> per dollar</> : null}) times 730 hours.
                </>
              ) : (
                <>Monthly cost is the hourly list price in US dollars times 730 hours.</>
              )}
            </p>
            <p>
              Waste is the full cost of a resource predicted <StateBadge state="idle" />, half the cost of one predicted <StateBadge state="underutilized" /> and
              nothing for <StateBadge state="active" />. Unattached volumes and unused Elastic IPs count in full.
            </p>
            <p>
              An action is proposed only when the model's confidence is at least τ = 0.80. Below that the resource is monitored. Realised
              savings are pro-rated from each action's execution time on the platform clock.
            </p>
          </div>
        </Section>
      </div>
    </>
  );
}
