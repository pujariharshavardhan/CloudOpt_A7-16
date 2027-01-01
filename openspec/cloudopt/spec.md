# Spec: CloudOpt - A Predictive Analytics Framework for Cloud Resource Efficiency and Cost Management

Capstone, Batch A7-16, Dept. of CSE, Mohan Babu University (2026–2027). Guide: Ms. V. Jyothi.
Base paper: Piao, C., Kim, E., & Lee, C. (2026). *Optimizing Cloud Service Efficiency With Infrastructure-Aware Scheduling.* IEEE Access 14, 24686–24699. doi:10.1109/ACCESS.2026.3663565.
Source of requirements: `CloudOpt_Project_Guide.pdf` (the "Guide"). Section numbers like §9.2 refer to it; A1–A7 are its algorithm labels and Steps 1–9 its Part 1 steps. The review slides (`MBU Capstone Project Review Presentation - A7.pptx`) and the abstract (`Cloud Computing Abstract.pdf`) are the students' own documents and are treated as the "Proposal".
Builder: Ram (sole developer). Spec status: v1 implemented, 2026-11-19. Decisions taken on 2026-11-19: offline-first with a simulated AWS, React + FastAPI dashboard, SQLite via SQLAlchemy (PostgreSQL-ready), no fixed deadline; no AWS account, so the live system is shown on LocalStack / moto server (F22).

---

## 1. Problem and goals

**Problem.** Cloud resources (VMs, volumes, addresses) keep running and keep billing while idle or oversized. The base paper attacks the related problem of *energy* waste inside a Kubernetes cluster: it benchmarks nodes, solves an ILP for pod placement, and re-schedules idle-but-powered nodes. It never forecasts usage, never defines "low utilisation" with numbers, never converts watts to money, never stops or resizes anything, was tested on 4 lab VMs, and has no dashboard or human approval (Guide §3, gaps 1–7).

**Goal.** Build a working platform that (1) collects utilisation metrics per resource, (2) labels each resource Idle / Underutilized / Active with explicit thresholds, (3) predicts next week's state with a confidence-gated Random Forest trained on a public trace of 500 real VMs, (4) converts waste to money (stored in US dollars, shown in Indian rupees, F24), (5) recommends stop / rightsize / schedule / snapshot-and-delete actions, (6) executes approved actions safely with undo, and (7) shows all of it on a dashboard, and an honest experimental study that reports the model the way the Guide §4 and §8 insist: accuracy on *unseen VMs in a later month*, macro-F1, per-class recall, dangerous mistakes, and high accuracy only *together with coverage*.

**Objectives:**

| # | Objective | Measured by |
|---|---|---|
| O1 | Next-week state is predicted for VMs never seen in training | Test accuracy and macro-F1 on 150 held-out VMs, September windows, vs. majority-class and threshold-rule baselines (Table A) |
| O2 | Recommendations are trustworthy when confident | Accuracy and coverage at τ ∈ {0, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95} (Table C, Figure 1) |
| O3 | The model makes fewer dangerous mistakes than the rule | Count of Active VMs predicted Idle, and savings claimed vs. correct, over 4 test weeks (Table D) |
| O4 | Results are stable | Mean and spread over 5 VM-split seeds (Table B) |
| O5 | The live platform uses the same features, labels and model as the study | One shared `engine/` code path; a parity test feeds the same VM through the ML pipeline and the platform pipeline and gets identical features, label and prediction |
| O6 | The platform works end to end without an AWS account | Simulated-AWS mode: collect → analyse → recommend → approve → execute → undo → savings, all visible on the dashboard |
| O7 | Automated actions cannot destroy data | DryRun first, snapshot before delete, protected-tag skip, undo log; each covered by a test |

**Deliverables:**

1. Part 1: `ml/` pipeline producing every table and figure of Guide §8, the saved model, feature list and thresholds JSON.
2. Part 2: `collector/`, `engine/`, `db/`, `api/` - the platform backend with a simulated-AWS adapter and a real Boto3 adapter behind one interface.
3. `dashboard/` - React dashboard with Overview, Resources, Recommendations, History and Model pages.
4. Tests (`pytest` + a React smoke test), one-command demo (`make demo` / `python -m cloudopt demo`).
5. The written capstone report, the corrected abstract, a student handover walkthrough and README.

---

## 2. Non-goals (deliberately not building)

- **No Kubernetes, no ILP, no power measurement.** The base paper's scheduler is the literature anchor, not something we reimplement. Gap 7 is addressed by working on plain VMs and storage.
- **No multi-cloud.** AWS API shapes only; the adapter interface leaves Azure/GCP as future work (slides' future-work list).
- **No real-time streaming.** Collection is hourly, analysis daily, as the Guide §5 says. The dashboard refreshes on request.
- **No deep learning / time-series forecasting of raw CPU curves.** The target is next week's *class*, predicted by tree models from engineered features (Guide A4). LightGBM and XGBoost are comparison models only, and optional if they will not install on Ram's Windows laptop.
- **No RDS actions.** RDS instances are listed in the inventory (Guide §9.3 "optionally") but never acted on.
- **No AWS Cost Explorer dependency.** It costs money per call; the cost module uses the Pricing API (real adapter) or a bundled price table (simulated adapter). Cost Explorer is an optional read, off by default.
- **No authentication / multi-user.** Single admin; the "executed_by" field is a free-text name. Login is future work.
- **No AWS account (F22).** Everything that needs a real account (§9.3 IAM setup, §9.10 live test, real Pricing API) is built, unit-tested with mocked Boto3 (`moto` if installable, else hand stubs), and marked **AWS** in tasks.md for later. The *live code path* (Boto3 adapter → collector → engine → executor → API/dashboard) is instead demonstrated end to end against an AWS-compatible emulator - LocalStack (Docker) or moto server (no Docker) - at no cost (AC-4.6). The emulator account and its metrics are emulated/replayed, not real AWS, and are reported as such.
- **No extra infrastructure.** One `config.yaml`, one SQLAlchemy model set, one results folder. No message queues, Docker-compose is optional convenience only (`docker-compose.localstack.yml` for the emulator demo, AC-4.6).

---

## 3. Functional requirements

Each requirement lists acceptance criteria (AC). Every AC is checked by a test, a script, or a produced file. The accuracy numbers in §5 are soft targets, not ACs.

### FR-0 Project skeleton, configuration and reproducibility

- **AC-0.1** Layout follows Guide §9.1: `ml/` (data prep, training, evaluation, saved model), `collector/`, `engine/`, `api/`, `dashboard/`, `db/`, `results/`, plus `cloudopt/` (shared package: config loading, logging, the AWS adapter interface), `tests/`, `report/`, `scripts/`. Python code is one installable package (`pip install -e .`) so `ml/` and `engine/` import the same modules.
- **AC-0.2** One `config.yaml` (loaded by `cloudopt/config.py`, overridable by environment variables) holds every tunable value the Guide names: thresholds (5 % CPU, 5 KB/s net, 40 % CPU, 50 % memory, 2 vCPUs), window lengths (14 history / 7 future, min 12 / 6 valid days, min 200 samples per day), τ = 0.8, price per vCPU-hour $0.048, hours per month 730, AWS region, adapter mode (`simulated` | `boto3`), protected tag (`Environment=production`), DB URL (default `sqlite:///cloudopt.db`), schedule intervals, split seed 42, test fraction 0.3, train cut-off 2013-08-31, test start 2013-09-01, cost-evaluation weeks (Sep 1, 8, 15, 22). A test asserts each value.
- **AC-0.3** `requirements.txt` (pandas, numpy, scikit-learn, matplotlib, joblib, SQLAlchemy, FastAPI, uvicorn, APScheduler, boto3, pydantic, pyyaml, pytest, httpx) plus `requirements-optional.txt` (lightgbm, xgboost, moto). Python 3.10+. `dashboard/package.json` with React 18, Vite, axios, Recharts, react-router. Nothing OS-specific; Part 1 must also run in Google Colab.
- **AC-0.4** Part 1 is deterministic: running `python -m ml.run_all` twice from an empty `results/` produces byte-identical CSV/JSON (seed 42 everywhere: VM split, RF, LightGBM/XGBoost, CV folds). Timing files are the one exception.
- **AC-0.5** Documented commands: `python -m ml.run_all [--seeds 42 1 2 3 4] [--skip-optional-models] [--results DIR]`; `python -m cloudopt demo` (seed the DB from the simulated adapter, run analysis, start the API); `python -m cloudopt collect`, `python -m cloudopt analyse`, `python -m cloudopt serve`, `python -m cloudopt scheduler`; `npm run dev` in `dashboard/`.
- **AC-0.6** Secrets never enter the repo: `.gitignore` covers `.env`, `*.db`, `data/`, `results/models/*.joblib` is kept (small) but `data/` is not. A test greps the tree for `AKIA` patterns.

### FR-1 Dataset and daily aggregation (Guide §7, §9.2 Steps 1–2)

- **AC-1.1** `scripts/get_data.sh` / `ml/data.py::download()` does a git sparse checkout of only `bitbrains/201307`, `201308`, `201309` from `github.com/muse-research-lab/cloud-forecast-data-persistence` into `data/bitbrains/`, skipping if present. Each month folder must hold exactly 500 CSVs (verified 2026-11-19 on Ram's laptop: 500/500/500). The sibling folder `1201308` is ignored. *(F1)*
- **AC-1.2** `ml/data.py::load_vm(vm_id)` reads the three monthly files with `sep=None, engine="python"`, concatenates, renames to short names (`ts, cores, cpu_cap_mhz, cpu_mhz, cpu_pct, mem_cap_kb, mem_kb, disk_r, disk_w, net_rx, net_tx`), converts the timestamp as **Unix seconds** (the header says `[ms]` but values such as 1372629804 are seconds - verified), sorts, drops duplicate timestamps. *(F2)*
- **AC-1.3** Derived columns: `mem_pct = 100 × mem_kb / mem_cap_kb` clipped to 0–100; `net = net_rx + net_tx`; `disk = disk_r + disk_w` (KB/s).
- **AC-1.4** `ml/data.py::daily_rows(vm_df)` groups by calendar day (UTC) and returns the 11 daily metrics in this fixed order: `cpu_mean, cpu_p95, cpu_max, cpu_std, mem_mean, mem_max, net_mean, net_p95, disk_mean, disk_p95, busy_frac` (busy = share of samples with `cpu_pct > 5`), plus `n_samples`, `cores` (median), `mem_gb` (median capacity / 1024²). Hand test on a two-day toy VM.
- **AC-1.5** `ml/data.py::build_daily_table()` runs all 500 VMs (joblib Parallel), drops days with `n_samples < 200`, applies `log1p` to `net_mean, net_p95, disk_mean, disk_p95`, and saves `data/daily.csv`. Expected size about 44,000 VM-days (Guide: 44,339); the exact count is recorded in `results/data_summary.json`, not asserted. *(F3)*

### FR-2 Labelling and windows (Guide A2, A3, Steps 3–4)

- **AC-2.1 Labelling (A3).** `engine/rules.py::label_window(days: DataFrame, cores: int) -> int` on a 7-day block of daily rows: **Idle (0)** if `max(cpu_p95) < 5` and `mean(expm1(net_mean)) < 5` KB/s; else **Underutilized (1)** if `max(cpu_p95) < 40` and `max(mem_max) < 50` and `cores >= 2`; else **Active (2)**. The log transform is undone before the network comparison. This one function is used by the ML pipeline and the live engine. Hand tests for all three classes and the boundary (cores = 1 cannot be Underutilized). *(F4)*
- **AC-2.2 Windows (Step 4).** `ml/features.py::build_windows()`: per VM, reindex days to a complete calendar; for each day t with 14 days before and 7 after (history t−14…t−1, future t…t+6), skip if history has < 12 valid days or future < 6. Features = for each of the 11 daily metrics: 14-day mean, max, min, last-7-day mean, trend (mean of last 7 − mean of first 7), yesterday's value (66) + `idle_days` (history days whose single-day label would be Idle by the CPU rule `cpu_p95 < 5` and net < 5 KB/s) + `cores` + `mem_gb` + `dow` (day of week of t) + `rule_label` (label_window on the last 7 history days) = **71 features**. Target `y` = `label_window` on the future 7 days. Also stores `vm_id`, `window_start`. Saved to `data/windows.csv` so it is built once. Expected about 32,000 samples with roughly 48.6 / 16.5 / 35.0 % class share (recorded, not asserted). *(F5, F6)*
- **AC-2.3** Feature names are a single ordered list in `engine/features.py::FEATURE_NAMES`; the saved model stores the same list; the live engine refuses to predict if the lists differ (Guide §11 "different feature order").

### FR-3 Models, evaluation and cost study (Guide A4, A5, Steps 5–9, §8)

- **AC-3.1 Split (Step 5).** Shuffle VM ids with seed s (default 42), 30 % test. Train = train VMs with `window_start + 20 days ≤ 2013-08-31` (target ends by 31 Aug); test = test VMs with `window_start ≥ 2013-09-01`. A test asserts no VM id appears in both. Expected ≈ 12,759 / 3,401 samples (recorded). *(F7)*
- **AC-3.2 Models (Step 6).** Logistic Regression in a pipeline (median imputer, standard scaler, `max_iter=2000`); Random Forest (400 trees, `min_samples_leaf=3`, `class_weight="balanced"`, `random_state=seed`, `n_jobs=-1`); LightGBM and XGBoost (400 trees, learning rate 0.05, seed) when importable, otherwise skipped with a note in the results. Each gets 5-fold `GroupKFold` (groups = vm_id) CV accuracy on train, then fit on all train and score on test. Baselines: majority class and `rule_label`. The final model is chosen by CV accuracy (expected RF); the choice is written to `results/model_choice.json`, never made by looking at the test set. *(F8)*
- **AC-3.3 Evaluation (Step 7).** `results/table_a_models.csv` (CV accuracy, test accuracy, test macro-F1 per method), `results/per_class_seed42.csv` (precision/recall per class, chosen model), `results/fig2_confusion.png`, `results/table_c_coverage.csv` and `results/fig1_coverage_vs_accuracy.png` (coverage = share of test samples with top probability ≥ τ; accuracy on those, τ ∈ {0, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95}), `results/fig3_feature_importance.png` (top 20, RF impurity importance). *(F9)*
- **AC-3.4 Robustness.** `--seeds 42 1 2 3 4` repeats split + train + test for the chosen model and the rule; `results/table_b_seeds.csv` with per-seed RF accuracy, rule accuracy, RF accuracy at τ = 0.8 and coverage at 0.8, plus a mean row.
- **AC-3.5 Cost study (Step 8, A5).** Non-overlapping test weeks starting 2013-09-01, -08, -15, -22: one window per test VM per week (the window whose `window_start` equals the week start; VMs lacking it are skipped). Weekly cost = `cores × 0.048 × 168`. Waste fraction by predicted class: Idle 1.0, Underutilized 0.5, Active 0. For the rule, the model (all) and the model at τ ≥ 0.8 (below τ → no saving claimed): claimed savings = Σ cost × waste(pred); correct savings = Σ cost × waste(pred) where pred == truth; dangerous = count of truth Active and pred Idle; recommendations = count of pred ≠ Active (and ≥ τ). Output `results/table_d_cost.csv` with the total bill and the oracle waste (Σ cost × waste(truth)). *(F10)*
- **AC-3.6 Saving (Step 9).** `results/models/model.joblib` (fitted chosen model), `results/models/feature_names.json`, `results/models/thresholds.json` (A3 thresholds, τ, price, seed, training date). The live engine loads exactly these.
- **AC-3.7 Summary.** `results/summary.md` lists every §5 soft target with achieved value and met / not met, plus the data counts of AC-1.5, 2.2, 3.1 and the model choice. The Guide's "how to interpret honestly" paragraph is the template: raw accuracy of RF vs. rule, then confident-only accuracy with coverage, then dangerous-stop counts.
- **AC-3.8 Runtime.** Daily table under 10 min, windows under 10 min, 5-model training + 5 seeds under 20 min on a laptop CPU; times recorded in `results/run_info.json`. `ml.run_all` caches `daily.csv` and `windows.csv` and skips rebuilding when present.

### FR-4 Database and AWS adapter (Guide §9.3, §9.4)

- **AC-4.1 Schema.** SQLAlchemy models in `db/models.py` for the seven Guide §9.4 tables with their columns: `resources`, `metrics`, `daily_features`, `predictions`, `recommendations`, `actions_log`, `cost_history`. Unique constraint on `(resource_id, timestamp)` in `metrics` and `(resource_id, day)` in `daily_features`; `recommendations.status ∈ {open, approved, rejected, done, failed, undone}`. `db/init.py` creates the schema; works on SQLite and PostgreSQL (CI test runs on SQLite; the PostgreSQL path is a documented connection-string change, **Laptop**-verified if Ram installs Postgres).
- **AC-4.2 Adapter interface.** `cloudopt/aws/base.py::CloudAdapter` with: `list_instances()`, `list_volumes()`, `list_addresses()`, `list_db_instances()`, `instance_type_specs(types)`, `get_metrics(instance_ids, start, end)` → rows of `(resource_id, timestamp, cpu_avg, cpu_max, mem_pct, net_kbps, disk_kbps)`, `hourly_price(instance_type)`, `volume_gb_month_price(volume_type)`, and action methods `stop_instance`, `start_instance`, `modify_instance_type`, `create_snapshot`, `delete_volume`, `release_address`, each with a `dry_run: bool` parameter. Chosen by `config.adapter`.
- **AC-4.3 Simulated adapter** (`cloudopt/aws/simulated.py`). Replays Bitbrains VMs as EC2 instances under a **virtual clock**: VM k's trace day d is mapped to `today − (last_trace_day − d)`, so a full 14-day history exists on day one and new "5-minute" points appear as the clock advances. Default inventory: 12 instances drawn from the *test* VM ids (so the model has never seen them), 1 instance tagged `Environment=production`, 2 unattached EBS volumes (one older than 7 days, one newer), 1 unassociated Elastic IP, 1 RDS entry. Instance types are assigned from (cores, mem_gb) with a fixed mapping to t3/m5/r5 sizes; prices come from a bundled `cloudopt/aws/prices_us_east_1.json` (on-demand Linux, with its retrieval date noted; real prices are an **AWS** task). Actions change the simulated state (stopped instances report state `stopped`, deleted volumes disappear, snapshots get ids) and respect `dry_run`. Seeded, so a demo is repeatable. *(F11, F12)*
- **AC-4.4 Boto3 adapter** (`cloudopt/aws/boto3_adapter.py`). Implements the interface per Guide §9.3 and §9.6: `describe_instances` with paginator; `describe_volumes` (status `available` = unattached); `describe_addresses` (no `AssociationId` = unused); `describe_instance_types`; `get_metric_data` batched (≤ 500 queries per call) for `CPUUtilization` Average/Maximum, `NetworkIn`, `NetworkOut`, `CWAgent mem_used_percent`, period 300; NetworkIn/Out bytes per 5 min → KB/s (÷300 ÷1024); Pricing API `get_products` with the Guide's filters, served from `us-east-1`, result cached in `resources.hourly_price`; every action method passes `DryRun=dry_run` and translates `DryRunOperation` into "allowed". Unit-tested with `moto` where it supports the call, otherwise with a stubbed client. Never run live here. *(F13)*
- **AC-4.6 AWS-compatible endpoint (LocalStack / moto server).** `aws.endpoint_url` (default null; `CLOUDOPT_AWS__ENDPOINT_URL`; `--endpoint-url` on every platform command, which implies `--adapter boto3`) is passed by `get_adapter` to `Boto3Adapter(endpoint_url=...)`, which passes it to every client it creates (ec2, cloudwatch, rds, pricing). With an endpoint, or when the Pricing API fails or returns nothing, prices come from the bundled table and the source (`pricing-api` | `bundled` | `none`) is recorded per type (`Boto3Adapter.price_sources`, a log line, and `collect`'s output). Only when an endpoint is set *and* no credentials are configured, the dummy credentials `test`/`test` are used. Metric reads use period-aligned Start/EndTime (and, with an endpoint, one-hour chunks); an RDS error yields an empty RDS inventory instead of a failed collection. `python -m cloudopt localstack-seed` / `scripts/localstack_seed.py` (endpoint required, refuses real AWS) creates 6 instances replaying fixture VMs 84, 85 (Idle), 1 (Underutilized), 73, 78 (Active) and 101 (Idle, `Environment=production`), one unattached 100 GB gp3 volume, one unassociated EIP, and 14 days of 5-minute CloudWatch metrics (`AWS/EC2` CPUUtilization as `StatisticValues`, NetworkIn/Out and EBSRead/WriteBytes as bytes per 5 min, `CWAgent mem_used_percent`) with the simulated adapter's week-aligned time mapping; data from `data/bitbrains` or the bundled extract `cloudopt/aws/localstack_replay.csv.gz` (< 3 MB); idempotent by the tag `CloudOpt=seed`. `scripts/aws_smoke.py` (T4.4-AWS) is read-only: lists instances/volumes/addresses, 1 hour of CPU for one instance and one price (Pricing API, or bundled with a note), against real AWS or `--endpoint-url`. `tests/test_localstack_e2e.py` (moto `ThreadedMotoServer`, skipped without `moto[server]`) checks seed → collect → analyse (predictions, not `collecting`) → recommend (≥ 1 actionable, none for the protected instance) → approve → execute a stop through Boto3 with DryRun → `stopped` in the emulator → undo → `running`. Windows instructions in `docs/LOCALSTACK.md` (option A LocalStack via Docker Desktop, option B `moto_server -p 4566`). *(F22)*
- **AC-4.5 Memory absent.** If `mem_used_percent` is missing for an instance (no CloudWatch agent), `mem_pct` is stored NULL, the feature builder imputes with the training median, and the resource row shows a "no memory agent" flag on the dashboard.

### FR-5 Collector and daily engine (Guide §9.3, §9.5–9.7)

- **AC-5.1 Collector.** `collector/collect.py::run(adapter, db)`: upserts inventory into `resources` (type, instance_type, vcpu, memory_gb, state, launch_time, region, tags, hourly_price); first run fetches 14 days of metrics, later runs fetch from the last stored timestamp per resource; inserts into `metrics` skipping duplicates. Idempotent: running twice inserts nothing new (test).
- **AC-5.2 Daily analysis.** `engine/analyse.py::run(db, model_bundle, as_of)`: for every running EC2 resource, rebuilds the last 14 daily rows from `metrics` with **the same `daily_rows()` function as AC-1.4** into `daily_features`; builds the feature row with **the same `build_features()` as AC-2.2**; if < 12 valid days → `predictions.predicted_state = "collecting"`; else `current_state = label_window(last 7 days)`, `predicted_state, confidence = model.predict_proba` (top class and its probability); writes one `predictions` row per resource per run_date. Unattached volumes and unassociated addresses get `current_state = idle, confidence = 1.0` with no model. *(F14)*
- **AC-5.3 Parity test (O5).** `tests/test_parity.py` takes one Bitbrains test VM, runs it through `ml/` (daily → window → features → predict) and through the simulated adapter → collector → `engine.analyse` for the same window end date, and asserts identical feature vectors (to 1e-9), identical `rule_label`, and identical predicted class and probability.
- **AC-5.4 Cost (§9.6, A5).** `engine/cost.py`: monthly cost = `hourly_price × 730`; waste fraction Idle 1.0 / Underutilized 0.5 / Active 0 / unattached volume 1.0 (`gb × gb_month_price`) / unused EIP 1.0 (bundled hourly price); `cost_history` row per day with `total_cost`, `waste_cost`, `realised_saving` (sum of monthly savings of recommendations in status `done`, pro-rated from their execution date).
- **AC-5.5 Recommendations (A6, §9.7).** `engine/recommend.py`: per prediction - Idle & confidence ≥ τ → `stop_instance`, or `schedule_shutdown` when the resource is busy only in office hours (≥ 70 % of busy samples fall 08:00–20:00 local on weekdays, and the 7-day label is Idle but the 14-day history has ≥ 2 Active days); Underutilized & ≥ τ → `rightsize` to the next smaller type in the same family (bundled family ladder; if none, `monitor`); unattached volume older than 7 days → `snapshot_delete`; unassociated EIP → `release_address`; below τ or `collecting` → `monitor`. Each row: `est_monthly_saving`, `confidence`, `risk` (low: volume/EIP; medium: stop with confidence ≥ 0.9; high: stop or rightsize with 0.8 ≤ confidence < 0.9). One open recommendation per resource, updated in place; protected-tag resources get no automatic recommendation (shown as "protected" instead). *(F15, F16)*
- **AC-5.6 Executor (A7, §9.7).** `engine/execute.py::execute(recommendation_id, executed_by)`: refuses unless status is `approved`; refuses protected resources; calls the adapter with `dry_run=True` first, then for real; `stop` → stop_instance; `rightsize` → stop, modify_instance_type, start; `snapshot_delete` → create_snapshot, wait for completion, delete_volume; `release_address` → release_address; `schedule_shutdown` → records a nightly schedule in `undo_info` and stops the instance now if outside office hours. Writes `actions_log` with `previous_state`, `result`, `undo_info`; status → `done` or `failed`. `undo(action_id)` reverses: start again, change back to the old type, restore from snapshot (create volume from snapshot), re-allocate is not possible for EIPs (undo marked unsupported). Tests cover every branch on the simulated adapter, including dry-run failure → no real call, and protected → refused.
- **AC-5.8 Display currency (F24, 2026-11-19).** Storage, engine, bundled price tables and the Part 1 study stay in US dollars (AWS list prices are USD; `results/` stays byte-identical). `config.yaml` `display.currency` (`INR` default, `USD` restores dollars) and `display.usd_to_inr` (an approximate placeholder, 88.0 assumed on 2026-11-19, overridable with `CLOUDOPT_DISPLAY__USD_TO_INR`) set what is shown. Amounts are converted once at the presentation boundary: `api/money.py` for every API response that carries money (summary KPIs and daily cost series, resource cost / waste / hourly price, recommendation saving, action-log saving, job results), each with `currency`, `symbol` and `usd_to_inr` and unchanged field names; `/api/model` serves Table D in USD plus `*_inr` twins; `cloudopt/money.py` (`format_inr`, Indian digit grouping) for the CLI and the report. **Check:** tests compare API amounts with the DB value times the rate exactly once, cover the USD switch, the config override and the formatter table (`tests/test_money.py`, `tests/test_api.py`).
- **AC-5.7 Scheduler.** `cloudopt/scheduler.py` with APScheduler: collection hourly, analysis + cost + recommendations daily at 00:30, both also callable on demand through the API. In simulated mode the virtual clock advances one day per analysis run so a demo can "fast-forward".

### FR-6 REST API (Guide §9.8)

- **AC-6.1** FastAPI app in `api/main.py`, CORS enabled for the Vite origin, JSON only, auto docs at `/docs`. Endpoints: `GET /summary` (monthly cost, waste, potential savings, realised savings, state counts, last run times); `GET /resources` (filters: type, state, predicted_state) and `GET /resources/{id}` with `GET /resources/{id}/metrics?days=14` for charts; `GET /recommendations?status=` ; `POST /recommendations/{id}/approve|reject` (body: `by`); `POST /recommendations/{id}/execute`; `GET /actions` and `POST /actions/{id}/undo`; `POST /jobs/collect`, `POST /jobs/analyse`; `GET /model` (Table A–D and figures from `results/` as JSON + static file URLs); `GET /health`.
- **AC-6.2** Pydantic response models; every endpoint has a test with FastAPI's `TestClient` against a seeded SQLite DB (simulated adapter). Approve → execute → undo round-trip tested through the API.

### FR-7 React dashboard (Guide §9.9)

- **AC-7.1** Vite + React 18 + react-router + axios + Recharts in `dashboard/`. Pages: **Overview** (cards: monthly cost, detected waste, potential savings, realised savings; pie of Idle / Underutilized / Active; line of daily cost from `cost_history`), **Resources** (table: type, size, CPU/memory averages, current state, predicted state, confidence, monthly cost; row click → CPU/memory/network 14-day charts), **Recommendations** (sorted by saving; approve / reject buttons; risk badge; execute button for approved), **History** (actions, who approved, result, undo button), **Model** (Table A–D, Figures 1–3, per-class metrics, the honest-interpretation paragraph). Plus "Run collection" / "Run analysis" buttons that call the job endpoints.
- **AC-7.2** Look and feel (revised 2026-11-19, F23; replaces the earlier dark, glowing style): the dashboard must not look AI-generated, judged against Ram's 30-point checklist (item 8 unknown). Light, flat, editorial layout on a warm paper page `#f4f1ea` with panels `#faf8f3` (never pure white), ink text `#1d1c1a`, one accent (oxblood `#8d3329`), everything else neutral grey. Structure from 1px hairlines and spacing; corner radius at most 2px; no box-shadow, text-shadow, blur, backdrop-filter, gradient, glow, radial orbs, dot or grid backgrounds, background images, coloured left or top stripes, bento grids or boxed KPI cards (the Overview headline figures sit in one row split by vertical hairlines). Fonts bundled from npm (`@fontsource-variable/source-serif-4` for titles and headline figures, `@fontsource/ibm-plex-sans` for the interface, `@fontsource/ibm-plex-mono` for resource ids), tabular figures in tables, no runtime font request; not Inter, Geist, Space Grotesk, Roboto, Arial or system-ui. No icon library, emoji, sparkle or arrow glyphs: words, plus one hand-drawn chevron and cross in `src/glyphs.jsx`. State colours Idle `#c4561d`, Underutilized `#2a78d6`, Active `#1f8a5e` pass the dataviz validator (`--pairs all`) on both surfaces, Collecting is grey `#8a8579`, and state is always shown with its label and a CSS shape (square, triangle, circle, ring); the second chart series is the accent with a grey reference line, direct-labelled. No decorative motion: hover changes colour or underline only, keyboard focus shows a 2px accent outline, the only animation is the skeleton pulse (off under `prefers-reduced-motion`). Every async region shows a skeleton loader, and errors are written in plain words with a "Try again" button. Copy is plain and specific, sentence case, no em dashes, no "not X, it's Y" lines, no checkmark bullets, no marketing words. The Model page carries an "About this build" note (public Bitbrains trace, simulated or emulated AWS, accuracy on unseen VMs in a later month, coverage always next to accuracy); `/terms` and `/privacy` hold plain-language terms and a privacy notice for the academic demo, linked in the footer of every page. **Check:** `npm run audit` (`dashboard/scripts/ui_audit.mjs`, also the `prebuild` step and `tests/test_ui_audit.py`) fails on the static violations; the Playwright e2e checks the built page (computed styles, focus outlines, skeletons with a 500 ms API delay, no external requests).
- **AC-7.3** Smoke test: `npm run build` succeeds; a Playwright script (`tests/e2e/dashboard.spec.js`) loads each page against the demo API and asserts the cards show numbers and the approve → execute → undo flow updates History.
- **AC-7.5 Rupee display (F24, 2026-11-19).** One formatter, `dashboard/src/money.js` (`Intl.NumberFormat("en-IN", {style: "currency", currency: "INR"})` with a fallback that groups the Indian way): ₹12,34,567.89 in tables and copy; headline figures from ₹1 lakh up without paise; chart axis ticks ₹10k, ₹1L, ₹1Cr (never K / M / B); tabular numerals kept. The dashboard formats the `currency` the API names and never converts. The rupee sign U+20B9 is drawn from the bundled latin-ext faces of Source Serif 4 and IBM Plex Sans (declared with their unicode-range in `src/fonts.css`), with no network font request. The Overview's "How the numbers are made" says monthly cost is the hourly list price (US dollars, converted at the configured rate) times 730 hours; the Model page shows Table D in rupees with "Computed in US dollars from the assumed price of $0.048 per vCPU-hour, shown here at ₹<rate> per dollar." **Check:** the e2e compares each KPI with the API value formatted en-IN, the axis ticks, Table D and its note, and that the rupee faces loaded; screenshots in `docs/screenshots/` reviewed by eye for tofu, clipping and alignment.
- **AC-7.4** `API_BASE_URL` from `.env` in `dashboard/`; the production build is served by FastAPI at `/` when `dashboard/dist` exists, so the whole demo runs from one process.

### FR-8 Documents and handover

- **AC-8.1 Abstract fix.** `report/abstract_corrected.md` with the "Details of Base Paper" changed to Piao et al. (2026) and Rai et al. moved to the literature survey (the Guide's "fix before your next review"). Also a short `report/slide_updates.md` listing the slide changes needed: slide 10 (dataset: Bitbrains used for accuracy, AWS for the live system - Guide §4 d), slide 11 (replace the claims list with the real Tables A–D), slide 12 ("AI-based prediction" moves from future work to the proposed system).
- **AC-8.2 Report.** `report/report.md` → `report/report.docx` via pandoc (Times New Roman 12 pt, 1.5 spacing, as for the previous capstones), chapters: abstract, introduction, literature survey (base paper in detail per Guide §1–2; Rai et al.; the slide references), research gaps (§3), proposed system (§4–5), algorithms (§6), dataset (§7), implementation (§9), experimental results (every table and figure of §8 with our numbers), honest discussion (§8 "how to interpret"), live AWS validation (§9.10; a marked placeholder table until the **AWS** task runs), conclusion, future work, references (§12 list; its "written from memory" note becomes a verification checklist for the students).
- **AC-8.3** Every number in the report traces to a file in `results/` or `report/number_sources.txt`; `report/check_numbers.py` verifies this.
- **AC-8.4 Handover.** `HANDOVER.md` walks the four students through: setup, getting the data, running Part 1, reading `summary.md`, starting the demo, the approve/execute/undo walkthrough, switching to the Boto3 adapter with `aws configure` and the IAM policy in `docs/iam_policy.json`, the §9.10 live test with a billing alarm, and what to say at the review (the circular-accuracy point from Guide §4 a, the coverage framing from §4 c).
- **AC-8.5 README.** Install, commands (AC-0.5), dataset source and licence, architecture diagram (Mermaid), hardware/time used for AC-3.8.

---

## 4. Constraints

- **Deadline:** none fixed (Ram, 2026-11-19). Build in the Guide's order: Part 1 first, verify against Table A–D, then platform, then dashboard, then documents.
- **Team:** one developer (Ram), four presenting students (D Kanishka, Golla Prathyusha, Virupakshi Tagorenatha Reddy, Challa Harinadh Reddy).
- **Compute:** laptop CPU, Windows, Python 3.10+, Node 18+; Part 1 must also run unchanged in Google Colab.
- **Stack:** fixed by the decisions of 2026-11-19 - Python/scikit-learn, SQLAlchemy on SQLite (PostgreSQL by URL), FastAPI + Uvicorn, APScheduler, React + Vite + Recharts, boto3; pytest; Playwright for the e2e smoke test.
- **Dataset:** Bitbrains GWA-T-12 "Rnd" trace (Shen, van Beek & Iosup 2015) as redistributed in `muse-research-lab/cloud-forecast-data-persistence` (Christofidi et al. 2023). Licence to be confirmed from the repository's LICENSE file at T1.1 (the Guide says MIT). About 1,500 CSVs, ~100 MB; downloaded on first run, gitignored.
- **AWS (no account, Ram 2026-11-19):** everything needing an account is built against the simulated adapter and mocked Boto3, and marked **AWS** in tasks.md; the live code path is shown on LocalStack / moto server (AC-4.6, F22). In the cloud build Docker Hub is unreachable, so the LocalStack image itself is exercised only on the **Laptop**; the moto server (the engine of LocalStack's EC2/CloudWatch emulation) is tested here.
- **Network in the cloud build:** GitHub and PyPI reachable; the Guide's reference checks and AWS docs are not fetchable from here - the students verify references (AC-8.2).

## 5. Assumptions and soft targets

**Assumptions** (flag any that are wrong):

- **A1.** The Guide's Table A–D came from one particular implementation; ours must reproduce the *pattern* (rule ≈ RF ≈ 83–84 %, majority ≈ 49 %, confident-only ≈ 90–92 % at ~63 % coverage, RF fewer dangerous stops than the rule), not the decimals (Guide §9.2 "small differences are normal").
- **A2.** "Trend" = mean of last 7 history days − mean of first 7. "Yesterday" = day t−1. "Idle days in history" uses the single-day CPU + network rule.
- **A3.** Train/test cut-off uses the window's *target end* (t+6 ≤ 31 Aug) for training and *window start* (t ≥ 1 Sep) for test, as the Guide words it.
- **A4.** The simulated adapter's instance-type mapping and bundled price table are illustrative; the report says so and the live AWS test replaces them.
- **A5.** No university report template was provided; the previous capstones' B.Tech structure is reused.
- **A6.** "Schedule nightly shutdown" is a stored schedule + immediate stop outside office hours; a real cron on AWS (EventBridge) is future work.

**Soft targets** (Guide §8). Reported in `results/summary.md`, not pass/fail:

| Metric | Target |
|---|---|
| Majority-class test accuracy | ≈ 49 % |
| Threshold-rule test accuracy | ≈ 84 % |
| Chosen model (RF) test accuracy | ≈ 84 %, macro-F1 ≈ 0.80, chosen by CV (≈ 91 %) |
| RF accuracy at τ = 0.8 | ≈ 90–92 % at ≈ 60–65 % coverage |
| RF accuracy at τ = 0.95 | ≈ 96 % at ≈ 30 % coverage |
| 5-seed RF mean | ≈ 83 %, within 1 % of the rule |
| Dangerous stops (4 weeks) | RF (all) < rule; RF at τ = 0.8 ≤ 5 |
| Correct savings at τ = 0.8 | ≈ 45 % of oracle waste while dangerous stops ≤ 5 |
| Parity test (O5) | identical features, label, prediction - this one is an AC |

---

## 6. Open questions and risks

**Open questions**

1. **Dataset licence.** The Guide says MIT; the sparse checkout did not bring a LICENSE file. Checked at T1.1 by fetching the root LICENSE; if absent, cite the Grid Workloads Archive terms. *(students / Ram)*
2. **LightGBM / XGBoost on Ram's Windows laptop.** If `pip install` fails, Table A shows them as "not run on this machine" and the cloud-build numbers are quoted. Decided at T3.2.
3. **AWS account.** None for now (F22): the live code path is validated on an AWS-compatible emulator (T4.5-LocalStack, report Table 10.1). When an account is available: run T4.4-AWS (IAM + `scripts/aws_smoke.py`), T8.5-AWS (live test). Until then the report carries a placeholder (Table 10.2).
4. **PostgreSQL for the final demo?** SQLite is the default; switching is a URL change, tested on the **Laptop** if Ram wants it for the review.
5. **Does the review want the real abstract re-submitted?** AC-8.1 prepares it; submission is the students' step.
6. **USD to INR rate for the review (F24).** `display.usd_to_inr` is 88.0, an approximate placeholder assumed on 2026-11-19, not a live rate. Set the current rate before the review, restart `serve` and rebuild the report (`python report/build_report.py`, `python report/check_numbers.py`). *(Ram / students)*

**Risks**

- **R1: Our numbers differ from Table A–D.** Mitigation: A1; report our own numbers and say so; the ranking and the coverage/accuracy trade-off are what matter.
- **R2: Underutilized recall is weak (Guide: 0.579).** Expected; the report explains it (class sits between the others) and the recommendation engine's 50 % waste fraction limits the damage.
- **R3: Window building is slow** (Guide: "several minutes"). Mitigation: vectorised rolling features per VM, joblib across VMs, cached CSV.
- **R4: Simulated AWS looks fake to examiners.** Mitigation: it replays *real* VM traces, the Boto3 adapter is the same interface with mocked tests, and the real Boto3 path is shown live against LocalStack / moto server (AC-4.6) with an honest statement of what is emulated; the live §9.10 test closes the gap when an account exists.
- **R8: Emulator behaviour differs from AWS.** Found and handled: no back-dated volume creation time (snapshot_delete appears after 7 days), no Pricing API (bundled prices, source recorded), moto `GetMetricData` quadratic in the time range (one-hour chunks with an endpoint), `AWS/` namespace and 2-week limit on `PutMetricData` (seed is emulator-only). The adapter keeps real-AWS semantics; gaps are documented, not faked.
- **R5: Executor does real damage once on AWS.** Mitigation: AC-5.6 (approved-only, dry-run, snapshot, protected tag, undo) each with a test; the IAM policy ships read-only by default with the action permissions in a separate, commented block.
- **R6: Feature drift between study and live.** Mitigation: one shared code path (AC-5.2) and the parity test (AC-5.3); units converted at the adapter boundary (KB/s, %).
- **R7: Vite/Node toolchain on Windows.** Mitigation: `npm run build` output is committed to `dashboard/dist` for the review so the demo runs from FastAPI alone.

---

## 7. Decision log

Flags found while breaking the Guide into tasks, with the default taken.

| # | Decision | Recorded in | Date |
|---|---|---|---|
| F1 | Sparse checkout of the three month folders only; `1201308` ignored | AC-1.1 | 2026-11-19 |
| F2 | Timestamps are Unix seconds despite the `[ms]` header | AC-1.2 | 2026-11-19 |
| F3 | Data counts (VM-days, windows, split sizes) are recorded, not asserted | AC-1.5, 2.2, 3.1 | 2026-11-19 |
| F4 | One `label_window()` in `engine/rules.py` shared by ML and live engine; net compared after `expm1` | AC-2.1 | 2026-11-19 |
| F5 | Trend = last-7 mean − first-7 mean; yesterday = t−1; `idle_days` by single-day CPU+net rule | AC-2.2, A2 | 2026-11-19 |
| F6 | `FEATURE_NAMES` is one ordered list saved with the model; live engine refuses on mismatch | AC-2.3 | 2026-11-19 |
| F7 | Train cut-off on target end, test on window start | AC-3.1, A3 | 2026-11-19 |
| F8 | LightGBM/XGBoost optional; model chosen by CV accuracy, written to JSON | AC-3.2 | 2026-11-19 |
| F9 | Figure 1 = coverage vs accuracy, Figure 2 = confusion, Figure 3 = feature importance (Guide numbering) | AC-3.3 | 2026-11-19 |
| F10 | Cost study picks the window starting exactly on each test week; below-τ predictions claim nothing | AC-3.5 | 2026-11-19 |
| F11 | Simulated adapter replays *test-split* VMs under a virtual clock, with protected, volume, EIP and RDS fixtures | AC-4.3 | 2026-11-19 |
| F12 | Bundled us-east-1 price table for simulated mode; Pricing API only in the Boto3 adapter | AC-4.3, AC-5.4 | 2026-11-19 |
| F13 | Boto3 adapter unit-tested with moto/stubs only; never run live here | AC-4.4 | 2026-11-19 |
| F14 | Volumes and EIPs bypass the model (confidence 1.0) | AC-5.2 | 2026-11-19 |
| F15 | "Office-hours only" rule for schedule_shutdown defined numerically (≥ 70 % busy samples 08–20 weekdays, ≥ 2 Active history days) | AC-5.5 | 2026-11-19 |
| F16 | Risk levels: low / medium / high as defined; protected resources get no recommendation | AC-5.5 | 2026-11-19 |
| F17 | SQLite default, PostgreSQL by URL (Ram, 2026-11-19) | AC-4.1 | 2026-11-19 |
| F18 | React + Vite + Recharts dashboard served by FastAPI from `dashboard/dist` (Ram, 2026-11-19) | FR-7 | 2026-11-19 |
| F19 | Offline-first: simulated adapter is the default; AWS tasks marked and deferred (Ram, 2026-11-19) | §2, FR-4 | 2026-11-19 |
| F20 | Abstract/slide corrections delivered as documents for the students, not edited in place | AC-8.1 | 2026-11-19 |
| F21 | No auth, no multi-cloud, no RDS actions, no Cost Explorer by default | §2 | 2026-11-19 |
| F22 | No AWS account; live system shown on LocalStack / moto server (Ram, 2026-11-19) | §2, §4, §6, AC-4.6 | 2026-11-19 |
| F23 | Dashboard redesigned to Ram's 30-point checklist of AI-generated UI tells (item 8 unknown, so other generic tells are avoided too): light flat paper theme, one oxblood accent, bundled serif and sans fonts, no icons or decorative motion, skeleton loaders, Terms and Privacy pages; enforced by `npm run audit` and the e2e. Replaces the dark, glowing style of the first AC-7.2 (Ram, 2026-11-19) | AC-7.2, AC-7.3 | 2026-11-19 |
| F24 | Display currency INR at a configurable USD to INR rate; storage and the study stay in USD (Ram, 2026-11-19) | AC-5.8, AC-7.5, §6 Q6 | 2026-11-19 |
