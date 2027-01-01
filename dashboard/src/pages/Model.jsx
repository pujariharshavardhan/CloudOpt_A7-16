import { CartesianGrid, Label, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, asset } from "../api.js";
import { ChartTooltip, ErrorState, FigureRow, PageHead, Section, SkeletonBlock, SkeletonTable, StateBadge, useLoad } from "../components/ui.jsx";
import { money, rateText } from "../money.js";
import { CHART, NONE, SERIES, plain } from "../theme.js";

/* minimal, safe markdown for the summary paragraph: **bold**, `code` (no innerHTML) */
function Md({ text }) {
  const parts = plain(text).split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean);
  return parts.map((p, i) =>
    p.startsWith("**") ? <strong key={i}>{p.slice(2, -2)}</strong> : p.startsWith("`") ? <code key={i}>{p.slice(1, -1)}</code> : <span key={i}>{p}</span>
  );
}

const P = (x, d = 1) => (x == null ? NONE : `${(x * 100).toFixed(d)}%`);
const F = (x, d = 3) => (x == null ? NONE : Number(x).toFixed(d));
const isChosen = (r) => r.chosen === true || r.chosen === "True";

function Table({ cols, rows, highlight, testid }) {
  return (
    <div className="panel table-wrap">
      <table className="data" data-testid={testid}>
        <thead>
          <tr>{cols.map((c) => <th key={c.key} className={c.num ? "r" : ""}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={highlight && highlight(r) ? "chosen" : ""}>
              {cols.map((c) => (
                <td key={c.key} className={c.num ? "r" : ""}>{c.fmt ? c.fmt(r[c.key], r) : r[c.key] ?? NONE}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CoverageChart({ rows, tau }) {
  const data = rows.map((r) => ({ tau: String(r.tau), accuracy: +(r.accuracy * 100).toFixed(2), coverage: +(r.coverage * 100).toFixed(2) }));
  const n = data.length;
  const endLabel = (text, color) =>
    function EndLabel({ x, y, index }) {
      if (index !== n - 1) return null;
      return (
        <text x={x - 6} y={y + (text === "Coverage" ? 18 : -10)} textAnchor="end" fill={color} fontSize={12} fontWeight={600}>
          {text}
        </text>
      );
    };
  return (
    <>
      <div className="legend row" style={{ marginBottom: 6 }}>
        <div className="legend-item"><span className="ln" style={{ "--c": SERIES.a }} />Accuracy on the windows acted on</div>
        <div className="legend-item"><span className="ln" style={{ "--c": SERIES.b }} />Coverage, share of windows acted on</div>
      </div>
      <div style={{ height: 270 }} data-testid="coverage-chart">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 14, right: 16, left: 0, bottom: 18 }}>
            <CartesianGrid stroke={CHART.grid} vertical={false} />
            <XAxis dataKey="tau" stroke={CHART.axis} tick={{ fill: CHART.muted, fontSize: 12 }} tickLine={false}>
              <Label value="Confidence threshold τ" position="insideBottom" offset={-12} fill={CHART.muted} fontSize={12} />
            </XAxis>
            <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tickFormatter={(v) => `${v}%`} stroke={CHART.axis} tick={{ fill: CHART.muted, fontSize: 12 }} tickLine={false} axisLine={false} width={46} />
            <ReferenceLine x={String(tau)} stroke={CHART.ink} strokeWidth={1} strokeDasharray="3 3">
              <Label value={`Platform τ = ${tau}`} position="insideBottomLeft" fill={CHART.ink} fontSize={12} offset={8} />
            </ReferenceLine>
            <Tooltip isAnimationActive={false} content={<ChartTooltip fmt={(v) => `${v.toFixed(1)}%`} labelFmt={(l) => `τ = ${l}`} />} cursor={{ stroke: CHART.axis, strokeWidth: 1 }} />
            <Line type="linear" dataKey="accuracy" name="accuracy" stroke={SERIES.a} strokeWidth={2} dot={{ r: 3.5, fill: SERIES.a, stroke: CHART.surface, strokeWidth: 2 }} isAnimationActive={false} label={endLabel("Accuracy", SERIES.a)} />
            <Line type="linear" dataKey="coverage" name="coverage" stroke={SERIES.b} strokeWidth={1.5} dot={{ r: 3.5, fill: SERIES.b, stroke: CHART.surface, strokeWidth: 2 }} isAnimationActive={false} label={endLabel("Coverage", CHART.ink)} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}

const CLASS_STATE = { Idle: "idle", Underutilized: "underutilized", Active: "active" };

function ModelSkeleton() {
  return (
    <>
      <FigureRow loading count={6} testid="model-stats-loading" />
      <div className="cols cols-gap">
        <SkeletonBlock height={290} label="Loading the coverage chart" />
        <SkeletonTable rows={4} cols={5} label="Loading per-class metrics" />
      </div>
      <div className="cols-gap">
        <SkeletonTable rows={6} cols={5} label="Loading Table A" />
      </div>
      <div className="figs cols-gap">
        <SkeletonBlock height={260} label="Loading Figure 1" />
        <SkeletonBlock height={260} label="Loading Figure 2" />
        <SkeletonBlock height={260} label="Loading Figure 3" />
      </div>
    </>
  );
}

function About({ m }) {
  return (
    <Section title="About this build" sub="Where the data and the numbers on this page come from." data-testid="about-build">
      <div className="panel about">
        <dl>
          <dt>Data source</dt>
          <dd>The public Bitbrains VM trace: {m.data_summary.n_vms} real VMs, 5-minute samples, July to September 2013.</dd>
          <dt>Platform</dt>
          <dd>
            Runs on a simulated AWS account that replays test VMs from the trace, or on an AWS-compatible emulator (LocalStack or moto
            server). No real AWS account is used in this demo.
          </dd>
          <dt>Accuracy numbers</dt>
          <dd>
            Measured on {m.model_choice.n_test?.toLocaleString()} September windows of VMs the model never saw in training: unseen machines, in a
            later month.
          </dd>
          <dt>How to read them</dt>
          <dd>Coverage is always shown next to accuracy. Accuracy at a threshold only counts the windows the platform would act on.</dd>
        </dl>
      </div>
    </Section>
  );
}

const FIGS = [
  ["fig1", "Figure 1", "Coverage against accuracy as the confidence threshold τ rises."],
  ["fig2", "Figure 2", "Confusion matrix of the Random Forest on the test set."],
  ["fig3", "Figure 3", "The 20 most important features of the Random Forest."],
];

export default function Model() {
  const { data: m, error, reload } = useLoad(() => api.model());
  const head = (
    <PageHead
      title="Model"
      sub={
        m
          ? `Part 1 study: ${m.data_summary.n_windows?.toLocaleString()} windows from ${m.data_summary.n_vms} Bitbrains VMs, tested on ${m.model_choice.n_test?.toLocaleString()} September windows of VMs never seen in training.`
          : "Part 1 study: the evidence behind the predictions, from results/."
      }
    />
  );
  if (error) return <>{head}<ErrorState error={error} what="the study results" onRetry={reload} /></>;
  if (!m) return <>{head}<ModelSkeleton /></>;
  const A = m.tables.A, C = m.tables.C, D = m.tables.D, B = m.tables.B;
  const chosen = A.find(isChosen) || {};
  const rule = A.find((r) => r.kind === "baseline" && String(r.method).startsWith("Threshold")) || {};
  const tau = m.thresholds.tau ?? 0.8;
  const atTau = C.find((r) => Math.abs(r.tau - tau) < 1e-9) || {};
  const dGate = D.find((r) => String(r.method).includes("tau")) || {};
  const dRule = D.find((r) => String(r.method).startsWith("Threshold")) || {};
  // Table D: the study is in US dollars; the API adds *_inr twins at the configured rate (F24)
  const mon = m.money || {};
  const dCur = mon.currency === "USD" || !D.length || D[0].bill_inr === undefined ? "USD" : "INR";
  const dKey = (k) => (dCur === "INR" ? `${k}_inr` : k);
  return (
    <>
      {head}
      <FigureRow
        className="compact"
        testid="model-stats"
        items={[
          { label: "Chosen by cross-validation", value: m.model_choice.chosen_model },
          { label: "Test accuracy", value: P(chosen.test_accuracy) },
          { label: "Threshold rule baseline", value: P(rule.test_accuracy) },
          { label: "Macro-F1", value: F(chosen.test_macro_f1) },
          { label: `Accuracy at τ = ${tau}`, value: <>{P(atTau.accuracy)}<small>on {P(atTau.coverage, 0)} of windows</small></> },
          { label: "Dangerous stops", value: <>{dGate.dangerous_stops ?? NONE}<small>rule: {dRule.dangerous_stops ?? NONE}</small></> },
        ]}
      />

      <div className="cols cols-gap">
        <Section title="How to read these results" sub="From results/summary.md." data-testid="interpretation">
          <div className="prose">
            <ol>
              {m.interpretation.map((t, i) => (
                <li key={i}><Md text={t} /></li>
              ))}
            </ol>
          </div>
        </Section>
        <About m={m} />
      </div>

      <div className="cols cols-gap">
        <Section title="Coverage and accuracy" sub="Table C redrawn. Acting only on confident predictions trades coverage for accuracy.">
          <CoverageChart rows={C} tau={tau} />
        </Section>
        <Section title="Per-class metrics" sub={`${m.model_choice.chosen_model}, seed ${m.model_choice.seed}, test set.`}>
          <Table
            testid="per-class"
            rows={m.per_class}
            cols={[
              { key: "class", label: "Class", fmt: (v) => (CLASS_STATE[v] ? <StateBadge state={CLASS_STATE[v]} /> : <span className="muted">{v}</span>) },
              { key: "precision", label: "Precision", num: true, fmt: (v) => F(v) },
              { key: "recall", label: "Recall", num: true, fmt: (v) => F(v) },
              { key: "f1", label: "F1", num: true, fmt: (v) => F(v) },
              { key: "support", label: "Windows", num: true, fmt: (v) => Number(v).toLocaleString() },
            ]}
          />
        </Section>
      </div>

      <Section title="Table A. Model comparison" sub="5-fold GroupKFold cross-validation on the training VMs. Test: unseen VMs, later month. The chosen model is shaded.">
        <Table
          testid="table-a"
          rows={A}
          highlight={isChosen}
          cols={[
            { key: "method", label: "Method", fmt: (v, r) => <>{v}{isChosen(r) ? <span className="muted" style={{ fontWeight: 400 }}> (chosen)</span> : ""}</> },
            { key: "kind", label: "Kind", fmt: (v) => <span className="ink2">{v}</span> },
            { key: "cv_accuracy", label: "CV accuracy", num: true, fmt: (v, r) => `${P(v)} ± ${P(r.cv_std)}` },
            { key: "test_accuracy", label: "Test accuracy", num: true, fmt: (v) => P(v) },
            { key: "test_macro_f1", label: "Test macro-F1", num: true, fmt: (v) => F(v) },
          ]}
        />
      </Section>

      <div className="cols cols-gap">
        <Section title="Table B. Robustness over VM-split seeds" sub="Same pipeline, different random train and test VM splits.">
          <Table
            testid="table-b"
            rows={B}
            highlight={(r) => r.seed === "mean"}
            cols={[
              { key: "seed", label: "Seed" },
              { key: "model_accuracy", label: "Model accuracy", num: true, fmt: (v) => P(v) },
              { key: "rule_accuracy", label: "Rule accuracy", num: true, fmt: (v) => P(v) },
              { key: "model_accuracy_at_0.8", label: "Accuracy at 0.8", num: true, fmt: (v) => P(v) },
              { key: "coverage_at_0.8", label: "Coverage at 0.8", num: true, fmt: (v) => P(v) },
            ]}
          />
        </Section>
        <Section title="Table C. Coverage and accuracy" sub="Share of test windows whose top probability is at least τ, and the accuracy on them.">
          <Table
            testid="table-c"
            rows={C}
            highlight={(r) => Math.abs(r.tau - tau) < 1e-9}
            cols={[
              { key: "tau", label: "τ", fmt: (v) => <span className="tnum">{Number(v).toFixed(2)}</span> },
              { key: "coverage", label: "Coverage", num: true, fmt: (v) => P(v) },
              { key: "accuracy", label: "Accuracy", num: true, fmt: (v) => P(v) },
              { key: "macro_f1", label: "Macro-F1", num: true, fmt: (v) => F(v) },
              { key: "n_covered", label: "Windows", num: true, fmt: (v, r) => `${Number(v).toLocaleString()} of ${Number(r.n_total).toLocaleString()}` },
            ]}
          />
        </Section>
      </div>

      <Section title="Table D. Cost study" sub="Four September test weeks. Weekly cost is cores × price per vCPU-hour × 168 h. Dangerous means truly Active but predicted Idle.">
        <Table
          testid="table-d"
          rows={D}
          highlight={(r) => String(r.method).includes("tau")}
          cols={[
            { key: "method", label: "Method", fmt: (v) => String(v).replace("tau >=", "τ ≥") },
            { key: dKey("bill"), label: "Bill", num: true, fmt: (v) => money(v, dCur) },
            { key: dKey("oracle_waste"), label: "Oracle waste", num: true, fmt: (v) => money(v, dCur) },
            { key: "recommendations", label: "Recommendations", num: true },
            { key: dKey("claimed_savings"), label: "Claimed savings", num: true, fmt: (v) => money(v, dCur) },
            { key: dKey("correct_savings"), label: "Correct savings", num: true, fmt: (v) => money(v, dCur) },
            { key: "correct_pct_of_oracle", label: "Share of oracle", num: true, fmt: (v) => `${Number(v).toFixed(1)}%` },
            { key: "dangerous_stops", label: "Dangerous stops", num: true, fmt: (v) => <strong>{v}</strong> },
          ]}
        />
        <p className="note" style={{ marginTop: 12 }} data-testid="table-d-note">
          {dCur === "INR" ? (
            <>
              Computed in US dollars from the assumed price of ${mon.price_per_vcpu_hour_usd ?? 0.048} per vCPU-hour, shown here at{" "}
              <span className="tnum nowrap">{rateText(mon.usd_to_inr)}</span> per dollar. The rate is an approximate setting in config.yaml, not a
              live exchange rate.
            </>
          ) : (
            <>Computed and shown in US dollars, from the assumed price of ${mon.price_per_vcpu_hour_usd ?? 0.048} per vCPU-hour, as in the Guide.</>
          )}
        </p>
      </Section>

      <Section title="Figures" sub="The study figures as produced by ml/plots.py into results/, the same images as in the report.">
        <div className="figs">
          {FIGS.map(([k, label, cap]) =>
            m.figures[k] ? (
              <figure className="fig" key={k}>
                <div className="fig-frame">
                  <img src={asset(m.figures[k])} alt={`${label}. ${cap}`} loading="lazy" data-testid={`img-${k}`} />
                </div>
                <figcaption>
                  <strong>{label}.</strong> {cap} <span className="muted">Source: {m.figures[k].split("/").pop()}</span>
                </figcaption>
              </figure>
            ) : null
          )}
        </div>
      </Section>
    </>
  );
}
