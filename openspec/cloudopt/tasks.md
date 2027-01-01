# Tasks: CloudOpt - Predictive Analytics Framework for Cloud Resource Efficiency and Cost Management (Batch A7-16)

Derived from `openspec/cloudopt/spec.md` (draft v1, 2026-11-19). Tasks are ordered: each depends only on tasks above it unless a dependency says otherwise.

- Paths are relative to the project root (`harnew3/`).
- "Verify" is what must pass before the task is ticked.
- Tests use `pytest` (Python) and Playwright (dashboard). One commit per task.
- **Laptop** marks parts only Ram can do (Windows installs, PostgreSQL, Node toolchain check).
- **AWS** marks parts that need an AWS account; built and mock-tested here, run later.
- **Students** marks document steps the batch must do themselves (re-submitting the abstract, verifying references).

---

## Progress

Spec and plan written 2026-11-19. Dataset source verified on Ram's laptop (500 CSVs per month, columns as the Guide, timestamps in seconds).

- 2026-11-19: T1.1, T2.1, T2.2, T2.3 done (cloud build). Real data: 44,339 VM-days before / 41,962 after the 200-sample drop; 32,946 windows, 48.5 / 16.6 / 34.9 % (Idle / Under / Active). Daily table 40 s, windows 9 s on 2 vCPUs. The Guide's 32,447 windows = ours minus each VM's last window (Guide off-by-one); see results/data_summary.json.
- 2026-11-19: T5.1–T5.6 done (cloud build). Parity test exact for all 13 replayed VMs (day 0 and day +3). Simulated start is week-aligned by default (`aligned_start`, so `dow` and office hours match the trace); simulated account persisted to `<db>.sim.json`; `CloudAdapter.create_volume_from_snapshot` added for undo. `demo --fast-forward 3 --no-serve`: 17 resources, 63,360 metric rows, 16 predictions per day × 4 days, open recommendations 7 monitor / 2 stop_instance / 1 snapshot_delete / 1 release_address, 4 cost_history rows (start day + 3; the T5.6 Verify line's "3" counts only the fast-forwarded days). Full pytest 160 passed.
- 2026-11-19: T6.1, T7.1–T7.3 done (cloud build). All JSON endpoints live under `/api` (dashboard routes such as `/resources` would otherwise clash); `/docs`, `/static/results/*.png` (PNG only) and `dashboard/dist` with SPA fallback at `/`. Extra endpoint `POST /api/jobs/advance` (simulated: +1 day, collect, analyse). Dashboard API base is `VITE_API_BASE` (Vite needs the `VITE_` prefix; AC-7.4 said `API_BASE_URL`). State colours Idle #d95926 / Underutilized #3987e5 / Active #199e70 validated with the dataviz script; Collecting is neutral grey. `npm run test:e2e` (Playwright, 8 steps incl. approve → execute → undo on i-sim-85) passes; screenshots in `docs/screenshots/`. Full pytest 175 passed.
- 2026-11-19: T8.1–T8.3 done, T8.4 verification done (cloud build).
  - Documents: `report/abstract_corrected.md` (Piao et al. 2026 as base paper; Rai et al. as related work; one sentence on the confidence-gated RF) and `report/slide_updates.md` (slides 6, 7, 8, 10, 11, 12, 14). Full `README.md`; `HANDOVER.md` (demo script, talking points, examiner Q&A, §9.10 checklist).
  - Report: `report/build_report.py` fills `report/template.md` from `results/` → `report/report.md` (8,235 words, 39 pages A4 via LibreOffice) → `report/report.docx` (pandoc + `report/reference.docx` from `report/make_reference_docx.py`). `report/check_numbers.py` passes (628 numbers traced).
  - Verification: `python -m pytest -q` 175 passed. `python -m ml.run_all` twice into empty temp folders: byte-identical (all CSV/JSON/PNG/joblib except `run_info.json`; 185 s and 193 s), and identical to the committed `results/` except `summary.md`, whose parity row now says "checked by tests/test_parity.py" instead of "pending" (`ml/summary.py`). `npm run build` OK; `npm run test:e2e` 8/8 passed.
  - **All tasks done except these open items:**
    - **Laptop:** `pip install -r requirements-optional.txt` on Windows (LightGBM/XGBoost outcome, open question 2); Node 18+ / `npm install` on Windows (T7.1); optional PostgreSQL run of `tests/test_db.py` (T4.1, open question 4); one-command `python -m cloudopt demo` on the laptop (T8.4); a fresh-clone run through the README (T8.2 Verify).
    - **AWS:** T4.4-AWS (run the now-written `scripts/aws_smoke.py` with read-only IAM on a real account, record `docs/aws_smoke_output.md`); T8.5-AWS (Guide §9.10 live test with billing alarm, fills the report's placeholder Table 10.2, screenshots to `report/aws/`, teardown); real Pricing API prices instead of the bundled table.
    - **Laptop (T4.5):** run `docs/LOCALSTACK.md` once on Windows - option A (`docker compose -f docker-compose.localstack.yml up`; LocalStack may ask for a free account / `LOCALSTACK_AUTH_TOKEN`) and/or option B (`moto_server -p 4566`).
    - **Students:** re-submit the corrected abstract (T8.1, open question 5); apply `report/slide_updates.md`; verify references [3]–[11] with the checklist at the end of the report (T8.3); fill the live AWS table after T8.5-AWS; open `report.docx` in Word and update the table of contents field.
- 2026-11-19: T4.5-LocalStack done (cloud build; F22, AC-4.6: no AWS account, live system shown on LocalStack / moto server). `aws.endpoint_url` + `--adapter` / `--endpoint-url` flags; Boto3 adapter: endpoint on every client, `test`/`test` only with an endpoint and no credentials, bundled-price fallback with recorded source, period-aligned and (with an endpoint) hour-chunked metric reads, tolerant RDS inventory. `localstack-seed` (6 instances replaying VMs 84, 85, 1, 73, 78, 101 + volume + EIP + 14 days of metrics; bundled 0.5 MB extract `cloudopt/aws/localstack_replay.csv.gz`), `scripts/aws_smoke.py` (T4.4-AWS script written), `docker-compose.localstack.yml`, `docs/LOCALSTACK.md`. `tests/test_localstack_e2e.py` against moto 5.2.5 `ThreadedMotoServer` (pinned clock 2026-11-19 09:45): 144,192 data points seeded, 24,026 metric rows collected, all six instances predicted in their replayed class (confidences within 0.015 of the simulated adapter on the same day), recommendations stop_instance (vm-85) + release_address + 2 monitor, nothing for the protected vm-101; approve → DryRunOperation → stop → `stopped` in the emulator → undo → `running`. Also run by hand through `demo --endpoint-url ... --seed` + `serve` + REST approve/execute/undo/release. Emulator gaps documented (volume CreateTime, Pricing API, moto GetMetricData speed, `AWS/` namespace). LocalStack image not pulled here (Docker Hub unreachable) → Laptop step. Report: Chapter 10 "Validation on an AWS-compatible emulator" (Table 10.1; real-AWS placeholder is now Table 10.2), `check_numbers.py` passes. Full pytest 188 passed.
- 2026-11-19: F23 dashboard redesign done (cloud build; AC-7.2 revised). Light paper theme (page `#f4f1ea`, panels `#faf8f3`, ink `#1d1c1a`, oxblood accent `#8d3329`), Source Serif 4 + IBM Plex Sans/Mono bundled via @fontsource, state colours Idle `#c4561d` / Underutilized `#2a78d6` / Active `#1f8a5e` validated with the dataviz script on both surfaces (worst CVD dE 9.2, normal 20.8) and always paired with a label and a shape; skeletons for every async region; "About this build" on the Model page; `/terms` and `/privacy` routes with a footer on every page. New `dashboard/scripts/ui_audit.mjs` (`npm run audit`, run as `prebuild`) and `tests/test_ui_audit.py`; e2e now 11 steps (skeletons with a 500 ms API delay, computed-style and focus-outline checks, no external requests, legal pages). Screenshots replaced and `terms.png`, `privacy.png`, `loading.png` added; report Figures 4 to 8 rebuilt (`check_numbers.py` passes). Backend API and `results/` unchanged. `npm run audit` passes, e2e 11/11, full pytest 204 passed.
- 2026-11-19: F24 display currency done (cloud build; AC-5.8, AC-7.5, open question 6). Money shown in Indian rupees at `display.usd_to_inr` = 88.0, an approximate placeholder to be set to the current rate before the review; storage, engine, price tables and `results/` stay in USD (`git diff -- results ml` empty). One API boundary (`api/money.py`: `currency`, `symbol`, `usd_to_inr` on every money response, Table D `*_inr` twins), `cloudopt/money.py` (`format_inr`, Indian grouping) for CLI and report, `dashboard/src/money.js` (en-IN, no paise from 1 lakh up in headline figures, k / L / Cr ticks), latin-ext font faces for the rupee sign. Report rebuilt with rupee Table D / Table 8.2 and USD kept in the Guide comparison; `check_numbers.py` traces rupee amounts through the rate. Screenshots regenerated and reviewed. `npm run audit` passes, e2e 11/11, full pytest 232 passed.

---

## 0. Spec issues

F1–F24 are listed with defaults in `spec.md` §7. None blocks a task. Open questions 1–6 (§6) are resolved at: licence → T1.1; LightGBM/XGBoost → T3.2; AWS account → none (F22): emulator T4.5-LocalStack, later T4.4-AWS / T8.5-AWS; PostgreSQL → T4.1 Laptop note; abstract re-submission → Students; USD to INR rate → Ram / students before the review (`config.yaml` `display.usd_to_inr`).

---

## Flow at a glance

```
Part 1 (study)   Bitbrains CSVs → daily.csv → windows.csv → split → models → Tables A–D, Figs 1–3 → model.joblib
                                            ▲ shared code: daily_rows(), label_window(), build_features(), FEATURE_NAMES
Part 2 (platform) CloudAdapter (simulated | boto3) → collector → metrics table → daily engine (features → rule + model → cost)
                 → recommendations → API → React dashboard → approve → executor (dry-run, snapshot, undo) → actions_log → savings
```

Phases: 1 Foundation → 2 Data & labels → 3 Study → 4 Database & adapters → 5 Engine → 6 API & scheduler → 7 Dashboard → 8 Documents. Phase 4 can start in parallel with Phase 3 once Phase 2 is done.

---

## Phase 1: Foundation

### T1.1 Project skeleton and config

- **Build:** folder layout per AC-0.1; `pyproject.toml` (package `cloudopt`, plus `ml`, `engine`, `collector`, `api`, `db` as packages); `requirements.txt`, `requirements-optional.txt`; `config.yaml` with every AC-0.2 value and `cloudopt/config.py` (YAML + env override, typed with pydantic); `.gitignore`; README stub; `scripts/get_data.sh` and `ml/data.py::download()` (sparse checkout, AC-1.1); fetch the repository LICENSE and record the licence in the README (open question 1).
- **Files:** `pyproject.toml`, `requirements*.txt`, `config.yaml`, `cloudopt/config.py`, `.gitignore`, `README.md`, `scripts/get_data.sh`, `ml/data.py` (download part), `tests/test_config.py`, `tests/test_no_secrets.py`
- **Verify:** `pip install -e .` clean; `pytest tests/test_config.py` asserts every AC-0.2 value; `tests/test_no_secrets.py` passes; `download()` leaves 500 files in each of `data/bitbrains/2013{07,08,09}` and skips on second call.

---

## Phase 2: Data and labels

### T2.1 VM loader and daily aggregation

- **Build:** `ml/data.py::load_vm`, `daily_rows` (AC-1.2–1.4) and `build_daily_table` (AC-1.5, joblib Parallel, caches `data/daily.csv`, writes `results/data_summary.json`).
- **Files:** `ml/data.py`, `tests/test_data.py`, `tests/fixtures/vm_toy/` (three tiny monthly CSVs)
- **Verify:** toy VM: seconds timestamp parsed to the right date; duplicate timestamps dropped; `mem_pct` clipped; the 11 metrics match hand-computed values for a two-day toy (p95 via `numpy.percentile` default linear); `n_samples < 200` days dropped; log1p applied only to the four columns. Full build: `data/daily.csv` exists, about 44 k rows, runtime recorded (< 10 min).

### T2.2 Labelling rule (shared)

- **Build:** `engine/rules.py::label_window(days, cores)` and `single_day_idle(row)` (AC-2.1). This file is imported by both `ml/` and `engine/`.
- **Files:** `engine/rules.py`, `tests/test_rules.py`
- **Verify:** hand cases for Idle, Underutilized, Active; cores = 1 with low usage → Active; a net value stored as log1p(6) is read back as 6 KB/s and blocks Idle; a single CPU spike day (p95 low, max high) stays Idle.

### T2.3 Sliding windows and features (shared)

- **Build:** `engine/features.py::FEATURE_NAMES` (71, fixed order), `build_features(history_days: DataFrame, cores, mem_gb, t)` returning one row; `ml/features.py::build_windows()` applying it per VM with calendar reindexing, validity rules and the future label (AC-2.2), caching `data/windows.csv`.
- **Files:** `engine/features.py`, `ml/features.py`, `tests/test_features.py`
- **Verify:** `len(FEATURE_NAMES) == 71` and no duplicates; on a hand-built 21-day toy VM: trend, yesterday, min/max, last-7 mean, idle_days, dow and rule_label match values in the test docstring; windows with 11 valid history days or 5 future days are skipped; full build writes about 32 k rows with class shares logged to `results/data_summary.json`; runtime < 10 min.

---

## Phase 3: Study (Part 1)

### T3.1 Split

- **Build:** `ml/split.py::split(windows, seed, test_frac)` (AC-3.1).
- **Files:** `ml/split.py`, `tests/test_split.py`
- **Verify:** no VM in both sets; all train targets end ≤ 2013-08-31; all test windows start ≥ 2013-09-01; seed 42 twice → identical sets; sizes recorded.

### T3.2 Models and comparison

- **Build:** `ml/models.py::make_models(seed)` (LR pipeline, RF, optional LightGBM/XGBoost with import guards), `ml/train.py::compare(train, test, seed)` → GroupKFold CV accuracy, test accuracy, macro-F1 per model + majority and rule baselines; writes `results/table_a_models.csv` and `results/model_choice.json` (AC-3.2). **Laptop:** try `pip install -r requirements-optional.txt` on Windows; record the outcome (open question 2).
- **Files:** `ml/models.py`, `ml/train.py`, `tests/test_train.py`
- **Verify:** on a 1,500-row slice all models fit and the table has one row per model + 2 baselines; the chosen model is the argmax of CV accuracy; full run lands near the §5 soft targets (rule ≈ 84 %, RF ≈ 84 %, majority ≈ 49 %) - recorded in summary, not asserted.

### T3.3 Evaluation, coverage, figures

- **Build:** `ml/evaluate.py`: per-class report, confusion figure, coverage-vs-accuracy table and figure, feature-importance figure (AC-3.3); `ml/plots.py`.
- **Files:** `ml/evaluate.py`, `ml/plots.py`, `tests/test_evaluate.py`, `results/table_c_coverage.csv`, `results/fig1_coverage_vs_accuracy.png`, `results/fig2_confusion.png`, `results/fig3_feature_importance.png`, `results/per_class_seed42.csv`
- **Verify:** coverage at τ = 0 is 100 % and non-increasing with τ; accuracy at τ = 0 equals test accuracy; figures exist and are non-empty; `rule_label` appears in the top features.

### T3.4 Robustness over seeds

- **Build:** `ml/train.py::seeds_run(seeds)` → `results/table_b_seeds.csv` (AC-3.4).
- **Verify:** 5 rows + mean row; columns RF acc, rule acc, RF acc@0.8, coverage@0.8; deterministic on re-run.

### T3.5 Cost study

- **Build:** `ml/cost_study.py` (AC-3.5) → `results/table_d_cost.csv` with bill, oracle waste, and the three methods' claimed / correct savings, dangerous stops, recommendation counts.
- **Files:** `ml/cost_study.py`, `tests/test_cost_study.py`
- **Verify:** a 4-VM hand example (one per class plus one mispredicted Active→Idle) gives hand-computed dollars and dangerous = 1; claimed ≥ correct always; τ-gated method has ≤ recommendations than "all".

### T3.6 Save bundle, run_all, summary

- **Build:** `ml/save.py` (model.joblib, feature_names.json, thresholds.json - AC-3.6); `ml/run_all.py` CLI (AC-0.5) with caching and `run_info.json`; `ml/summary.py` → `results/summary.md` (AC-3.7).
- **Files:** `ml/save.py`, `ml/run_all.py`, `ml/summary.py`, `results/models/*`, `results/summary.md`, `tests/test_run_all.py`
- **Verify:** `python -m ml.run_all` twice from an empty `results/` → identical CSV/JSON except `run_info.json` (AC-0.4); total time under the AC-3.8 budgets; `summary.md` lists every §5 target with met / not met; `feature_names.json == FEATURE_NAMES`.

---

## Phase 4: Database and adapters (Part 2 foundation)

### T4.1 Schema

- **Build:** `db/models.py` (seven tables, constraints, enums - AC-4.1), `db/session.py` (engine from config URL), `db/init.py`.
- **Files:** `db/models.py`, `db/session.py`, `db/init.py`, `tests/test_db.py`
- **Verify:** schema creates on SQLite in-memory; duplicate `(resource_id, timestamp)` insert is rejected; status enum rejects unknown values. **Laptop (optional):** same test against a local PostgreSQL URL.

### T4.2 Adapter interface and simulated adapter

- **Build:** `cloudopt/aws/base.py::CloudAdapter` (AC-4.2); `cloudopt/aws/simulated.py` with the virtual clock, test-VM replay, the fixture inventory, type mapping, bundled `prices_us_east_1.json` (AC-4.3); `cloudopt/aws/__init__.py::get_adapter(config)`.
- **Files:** as named, `tests/test_simulated_adapter.py`
- **Verify:** inventory has 13 instances (1 protected), 2 volumes, 1 EIP, 1 RDS; `get_metrics` for 14 days returns ≈ 288 rows/day/instance in KB/s and %; advancing the clock one day adds one day of points; `stop_instance(dry_run=True)` changes nothing, `dry_run=False` sets state `stopped`; `delete_volume` removes it; seeded → identical output across runs.

### T4.3 Boto3 adapter (mock-tested)

- **Build:** `cloudopt/aws/boto3_adapter.py` per AC-4.4; `docs/iam_policy.json` (read-only block + commented action block).
- **Files:** as named, `tests/test_boto3_adapter.py`
- **Verify:** with `moto` (or stubbed clients where moto lacks a call): paginated `describe_instances` collects all pages; `available` volumes and unassociated addresses are flagged; `get_metric_data` is batched at ≤ 500 queries and NetworkIn converts to KB/s correctly for a known value; `DryRunOperation` maps to allowed; a missing `mem_used_percent` yields NULL (AC-4.5).

### T4.4-AWS Real adapter smoke - **AWS**

- **Build:** `scripts/aws_smoke.py`: lists instances, volumes and addresses, pulls 1 hour of CPU, prints one price via the Pricing API (bundled fallback with a note); no actions. **Written 2026-11-19** (T4.5) and verified read-only against moto server (`tests/test_localstack_e2e.py::test_smoke_script_is_read_only`).
- **Verify:** runs with `aws configure` credentials and the read-only IAM policy; outputs recorded in `docs/aws_smoke_output.md`. Real-account run deferred until an account exists.

### T4.5-LocalStack AWS-compatible endpoint, emulator seed and e2e (AC-4.6, F22)

- **Build:** `aws.endpoint_url` in `config.yaml` / `cloudopt/config.py`; `Boto3Adapter(endpoint_url=, metric_chunk_hours=)` (endpoint on every client; `test`/`test` only with an endpoint and no credentials; bundled-price fallback with `price_sources`; period-aligned metric reads; RDS errors tolerated); `get_adapter` wiring; `--adapter` / `--endpoint-url` on the platform commands, `demo` on Boto3 (`--seed`); `cloudopt/aws/localstack_seed.py` + `scripts/localstack_seed.py` + `python -m cloudopt localstack-seed` with the bundled replay extract `cloudopt/aws/localstack_replay.csv.gz` (+ MIT notice); `docker-compose.localstack.yml`; `docs/LOCALSTACK.md` (Windows options A and B, seed, dashboard, approve/execute/undo, troubleshooting, real vs emulated); README, HANDOVER, report Chapter 10 subsection.
- **Files:** as named, `scripts/aws_smoke.py`, `tests/test_localstack_e2e.py`, additions to `tests/test_boto3_adapter.py` and `tests/test_config.py`
- **Verify:** `pytest tests/test_localstack_e2e.py` (moto `ThreadedMotoServer` on a free port; skips without `moto[server]`): seed creates 6 instances + volume + EIP and ≥ 13 days of metrics, re-seed creates nothing and pushes 0 points; collect → analyse gives a prediction (not `collecting`) for every seeded instance; ≥ 1 actionable recommendation and none for the protected instance; approve → execute stop (dry run `DryRunOperation`, then real) → `stopped` in the emulator → undo → `running`; the smoke script changes nothing. Unit tests: endpoint on every client, dummy credentials only with an endpoint, price fallback and source, RDS tolerance, aligned + chunked metric reads, CLI flags. Seed refuses without an endpoint. Report rebuilt and `check_numbers.py` passes. **Laptop:** run `docs/LOCALSTACK.md` once on Windows (option A and/or B).

---

## Phase 5: Engine

### T5.1 Collector

- **Build:** `collector/collect.py::run(adapter, db)` (AC-5.1) and `python -m cloudopt collect`.
- **Files:** `collector/collect.py`, `cloudopt/__main__.py`, `tests/test_collector.py`
- **Verify:** first run inserts 14 days; second run inserts 0 new rows; advancing the simulated clock then running inserts exactly one more day; `resources` rows carry vcpu, memory_gb, hourly_price, tags.

### T5.2 Daily analysis and parity

- **Build:** `engine/analyse.py` (AC-5.2) using `daily_rows`, `build_features`, `label_window` and the saved bundle; `engine/model.py::load_bundle()` with the feature-list check (AC-2.3).
- **Files:** `engine/analyse.py`, `engine/model.py`, `tests/test_analyse.py`, `tests/test_parity.py`
- **Verify:** `test_parity.py` passes (AC-5.3: identical features to 1e-9, same rule label, same class and probability); a resource with 10 days → `collecting`; a volume → `idle`, confidence 1.0; a tampered `feature_names.json` → load refused.

### T5.3 Cost estimator

- **Build:** `engine/cost.py` (AC-5.4) and `cost_history` writer.
- **Files:** `engine/cost.py`, `tests/test_cost.py`
- **Verify:** hand cases: Idle m5.large → 730 × price; Underutilized → half; 100 GB unattached gp3 volume → 100 × gb-month price; realised saving pro-rates from execution date.

### T5.4 Recommendation engine

- **Build:** `engine/recommend.py` (AC-5.5) with the type ladder in `cloudopt/aws/type_ladder.json`.
- **Files:** `engine/recommend.py`, `cloudopt/aws/type_ladder.json`, `tests/test_recommend.py`
- **Verify:** one case per action type incl. `schedule_shutdown` (office-hours fixture), `monitor` for confidence 0.79, protected resource → no recommendation, volume younger than 7 days → none; re-running updates the existing open row instead of duplicating; risk levels per F16.

### T5.5 Executor and undo

- **Build:** `engine/execute.py::execute`, `undo` (AC-5.6).
- **Files:** `engine/execute.py`, `tests/test_execute.py`
- **Verify:** every branch on the simulated adapter: refuse unless approved; refuse protected; dry-run failure → no real call and status `failed`; stop → `stopped` + log with previous state; rightsize → type changed and instance running again; snapshot_delete → snapshot id in `undo_info`, volume gone; undo of each restores state; EIP undo reports unsupported.

### T5.6 Scheduler and demo command

- **Build:** `cloudopt/scheduler.py` (AC-5.7); `python -m cloudopt demo` = init DB → collect → analyse → cost → recommend → serve; `--fast-forward N` advances the virtual clock N days running the daily job each time.
- **Files:** `cloudopt/scheduler.py`, `cloudopt/__main__.py`, `tests/test_scheduler.py`
- **Verify:** scheduler registers the two jobs with the configured intervals; `demo --fast-forward 3` leaves 3 `cost_history` rows and predictions for every running instance.

---

## Phase 6: API

### T6.1 Endpoints

- **Build:** `api/main.py`, `api/routes/*.py`, `api/schemas.py` (AC-6.1), static serving of `results/` figures and `dashboard/dist` (AC-7.4).
- **Files:** as named, `tests/test_api.py`
- **Verify:** `TestClient` on a seeded demo DB: `/summary` totals equal SQL sums; `/resources` filters; approve → execute → `/actions` shows the log → undo → resource state restored (AC-6.2); `/model` returns Tables A–D parsed from `results/`; `/docs` renders.

---

## Phase 7: Dashboard

### T7.1 Scaffold and Overview page

- **Build:** Vite + React app, router, axios client with `API_BASE_URL`, dark futuristic theme (AC-7.2, palette from the dataviz skill), Overview cards, pie and daily-cost line (AC-7.1). **Laptop:** confirm Node 18+ and `npm install` on Windows.
- **Verify:** `npm run build` succeeds; Overview shows the demo numbers.

### T7.2 Resources and Recommendations pages

- **Build:** Resources table with state/prediction/confidence badges and the per-resource 14-day charts; Recommendations table sorted by saving with risk badge, approve / reject / execute buttons; job buttons.
- **Verify:** clicking a row opens charts fed by `/resources/{id}/metrics`; approve → execute updates the row status without reload.

### T7.3 History and Model pages, e2e smoke

- **Build:** History with undo; Model page rendering Tables A–D, Figures 1–3, per-class metrics and the interpretation paragraph; `tests/e2e/dashboard.spec.js` (AC-7.3); commit `dashboard/dist` (R7).
- **Verify:** Playwright run against `python -m cloudopt demo` passes all five pages and the approve → execute → undo flow; the built app is served at `/` by FastAPI.

---

## Phase 8: Documents

### T8.1 Abstract and slide corrections

- **Build:** `report/abstract_corrected.md`, `report/slide_updates.md` (AC-8.1).
- **Verify:** abstract names Piao et al. as base paper and keeps Rai et al. in the survey; slide list covers slides 10, 11, 12 and the dataset statement. **Students:** re-submit.

### T8.2 README and handover

- **Build:** `README.md` (AC-8.5, Mermaid architecture), `HANDOVER.md` (AC-8.4), `docs/iam_policy.json` referenced.
- **Verify:** a fresh clone following the README reproduces `results/` and runs the demo; HANDOVER's review-talking-points section includes the circular-accuracy and coverage points.

### T8.3 Report

- **Build:** `report/report.md` from a template filled by `report/build_report.py` with `results/` numbers; pandoc → `report/report.docx`; `report/check_numbers.py`; `report/number_sources.txt`; placeholder table for the live AWS results (AC-8.2, 8.3).
- **Verify:** `check_numbers.py` passes; the .docx round-trips through pandoc; references section carries the verification checklist. **Students:** verify references 3–6.

### T8.4 Final verification and delivery

- **Build:** full `pytest`; `ml.run_all` twice from empty `results/` and diff; `npm run build`; Playwright e2e; mirror the repo into `harnew3/`; save `openspec/cloudopt/` to the Claude project with the Progress section updated.
- **Verify:** all tests green; byte-identical second run; demo starts with one command on Ram's laptop (**Laptop**).

### T8.5-AWS Live test - **AWS**

- **Build:** follow Guide §9.10: 3–4 small instances (idle, stress-ng low, stress-ng high), one unattached volume, CloudWatch agent on each, billing alarm; switch `config.adapter: boto3`; run collect daily for ≥ 14 days (rule-based state visible earlier); screenshots into `report/aws/`; fill the placeholder table; terminate everything.
- **Verify:** each test resource is classified and costed as expected; executor stop/undo exercised once on the idle instance; no resources left running after the demo. Deferred until an account exists.
