# CloudOpt: guide for Claude (and humans) joining this project

Read this file first. It is the handover from the session that built the project. It is written so a fresh Claude with no memory of that session can continue the work without breaking anything. Then read `openspec/cloudopt/spec.md` (the contract) and `openspec/cloudopt/tasks.md` (the plan and what is done). `docs/PROJECT_HISTORY.md` tells the story of how it was built.

## 1. What this project is

CloudOpt: "A Predictive Analytics Framework for Cloud Resource Efficiency and Cost Management". B.Tech CSE capstone, Batch A7-16, Mohan Babu University, Tirupati, 2026-27. Guide: Ms. V. Jyothi. Students: D Kanishka, Golla Prathyusha, Virupakshi Tagorenatha Reddy, Challa Harinadh Reddy. Built by Ram (sole developer) with Claude.

It is two things:

- **Part 1, the study (`ml/`).** Labels every VM Idle, Underutilized or Active with explicit thresholds, then predicts next week's class with a confidence-gated Random Forest. Trained on the public Bitbrains trace (500 real VMs, Jul to Sep 2013), tested on 150 VMs the model never saw, in a later month. Produces Tables A to D and Figures 1 to 3 for the report.
- **Part 2, the platform (`collector/`, `engine/`, `db/`, `api/`, `dashboard/`).** Collects metrics from a cloud account, runs the same labelling and model, estimates the money wasted, recommends actions (stop, rightsize, schedule shutdown, snapshot and delete, release IP), executes approved actions safely with undo, and shows everything on a web dashboard.

Base paper: Piao, Kim and Lee (2026), "Optimizing Cloud Service Efficiency With Infrastructure-Aware Scheduling", IEEE Access 14. The originals of the four source documents (project Guide, students' abstract, review slides, base paper) are in `source_documents/` in the zip, or in the project folder on Ram's laptop.

## 2. Status (2026-11-20)

v1 is implemented and verified in the cloud build:

- `python -m pytest -q`: 232 passed.
- `npm run audit` (dashboard design rules): 0 problems.
- `npm run test:e2e` (Playwright on the real demo): 11 of 11 steps.
- `python -m ml.run_all` run twice into empty folders gives byte-identical outputs except `run_info.json`.
- `python report/check_numbers.py`: every number in the report traces to `results/` or `report/number_sources.txt`.

Headline results (test = 150 unseen VMs, September 2013, seed 42): Random Forest 84.09 % accuracy vs threshold rule 83.89 % vs majority class 48.93 %. At confidence 0.8 or higher: 91.6 % correct on 63.8 % of VMs. Busy servers wrongly told to stop, over 4 test weeks: rule 16, model (all) 10, model (confident only) 3. The honest message of the study: the model does not beat the rule on raw accuracy; its value is the confidence gate and fewer dangerous stops. Never quote a high accuracy without its coverage.

Not yet confirmed on Ram's Windows laptop: the one-command demo. See section 9 (open items).

## 3. Architecture and data flow

```
Part 1   Bitbrains CSVs -> daily.csv -> windows.csv (71 features) -> VM-level split -> models
         -> Tables A-D, Figures 1-3 -> results/models/{model.joblib, feature_names.json, thresholds.json}

Part 2   CloudAdapter (simulated | boto3 | boto3 + endpoint_url) -> collector -> metrics table
         -> daily engine: daily_rows -> prepare_daily -> build_features -> label_window + model.predict_proba
         -> cost -> recommendations -> API (/api) -> React dashboard -> approve -> executor
         (dry run, snapshot, undo log) -> actions_log -> realised savings
```

The single most important design rule: **Part 1 and Part 2 share the same code** for `daily_rows`, `prepare_daily`, `build_features`, `FEATURE_NAMES` and `label_window`. `tests/test_parity.py` proves a VM gives identical features, label and prediction through both paths. Do not fork these functions.

## 4. Repository map

| Path | What it holds |
|---|---|
| `ml/` | The study: `data.py` (load, daily aggregation), `features.py` (windows), `split.py`, `models.py`, `train.py`, `evaluate.py`, `cost_study.py`, `save.py`, `summary.py`, `run_all.py` (the one command) |
| `engine/` | `rules.py` (label_window, shared), `features.py` (FEATURE_NAMES, build_features, shared), `analyse.py`, `cost.py`, `recommend.py`, `execute.py` (executor and undo), `model.py`, `service.py` (the layer the API and CLI call) |
| `collector/collect.py` | Idempotent inventory and metrics collection |
| `cloudopt/` | `config.py`, `money.py`, `clock.py`, `scheduler.py`, `__main__.py` (the CLI), `aws/` (adapters, price table, type ladder, LocalStack seed) |
| `db/` | SQLAlchemy models (seven tables), session, init. SQLite by default, PostgreSQL by URL |
| `api/` | FastAPI under `/api`, `money.py` (the only place money is converted), routes |
| `dashboard/` | React + Vite app. `src/`, `scripts/ui_audit.mjs`, built output in `dist/` (committed on purpose) |
| `results/` | Study outputs. Committed. Treat as read-only (see section 7) |
| `report/` | Report generator, `report.docx`, corrected abstract, slide updates, number tracing |
| `docs/` | `LOCALSTACK.md`, IAM policies, screenshots, `PROJECT_HISTORY.md` |
| `openspec/cloudopt/` | `spec.md` (ACs F1-F24 decisions) and `tasks.md` (plan and Progress) |
| `tests/` | pytest suite and `tests/e2e/dashboard.spec.js` (Playwright) |
| `data/` | Bitbrains CSVs (1.3 GB, not in git, not in the zip). Fetch with `bash scripts/get_data.sh` |

## 5. Commands

Install (Python 3.10+, Node 18+):

```
pip install -r requirements.txt
pip install -e .
cd dashboard && npm install
```

The study (needs `data/`; about 3 minutes on 2 vCPUs with cached tables):

```
bash scripts/get_data.sh
python -m ml.run_all [--seeds 42 1 2 3 4] [--skip-optional-models] [--results DIR] [--n-jobs N]
```

The demo on the built-in simulated cloud (no account needed, no data needed):

```
python -m cloudopt demo --fast-forward 3        # dashboard at http://127.0.0.1:8000, API docs at /docs
python -m cloudopt serve                         # continue the same simulated account
```

The demo on the AWS-compatible emulator (real Boto3 code path, free, no account):

```
# window 1, leave open:
pip install "moto[server]"
moto_server -p 4566
# window 2, in the repo folder (PowerShell):
$env:CLOUDOPT_DB__URL = "sqlite:///localstack.db"
python -m cloudopt demo --endpoint-url http://127.0.0.1:4566 --seed
```

Details, the Docker/LocalStack variant and troubleshooting are in `docs/LOCALSTACK.md`. Other CLI subcommands: `init`, `collect`, `analyse`, `scheduler`, `localstack-seed`.

Verification (run all before saying anything is done):

```
python -m pytest -q
cd dashboard && npm run audit && npm run build && npm run test:e2e
python report/build_report.py && python report/check_numbers.py
```

Playwright for the e2e test is the globally installed copy. On a new machine: `npm i -g playwright && npx playwright install chromium`.

Config: one file, `config.yaml`. Override any value with `CLOUDOPT_<SECTION>__<KEY>`, for example `CLOUDOPT_DB__URL`, `CLOUDOPT_DISPLAY__USD_TO_INR`, `CLOUDOPT_AWS__ENDPOINT_URL`. Other env vars: `CLOUDOPT_CONFIG`, `CLOUDOPT_CORS_ORIGINS`, `VITE_API_BASE`, `CLOUDOPT_API_PROXY`, `E2E_PORT`.

## 6. Decisions that are settled (do not reopen without asking Ram)

The full list is `openspec/cloudopt/spec.md` section 7 (F1 to F24). The ones that matter most:

- **Offline first, no AWS account (F19, F22).** Ram has no AWS account and wants nothing paid. The platform runs on a simulated AWS that replays real Bitbrains VMs, and on an AWS-compatible emulator (moto server, or LocalStack) for the real Boto3 code path. The real-account test (Guide section 9.10) is optional and was dropped.
- **Stack (F17, F18).** React + Vite + Recharts, FastAPI, SQLAlchemy on SQLite (PostgreSQL by URL), APScheduler, boto3.
- **Money (F24).** Everything stored and computed in US dollars (AWS list prices, the Guide's $0.048 per vCPU-hour). Conversion to rupees happens once, in `api/money.py`, at the API boundary. The dashboard formats with Indian grouping (₹12,34,567.89). `display.usd_to_inr` in `config.yaml` is an approximate placeholder (88.0). It must be set to the current rate before the review. `display.currency: USD` restores dollars.
- **No machine learning beyond Random Forest comparison (spec section 2).** No deep learning, no Kubernetes, no multi-cloud, no authentication.
- **Safety of automated actions (O7).** Approved-only, dry run first, snapshot before delete, protected-tag resources refused, undo log. Each branch has a test. Never weaken these.

## 7. Rules for changing things

1. **Do not touch `results/` or the outputs of `ml/` casually.** The study is deterministic (seed 42, byte-identical re-runs) and reproduces the Guide's numbers. If you change anything under `ml/`, `engine/rules.py` or `engine/features.py`, re-run `python -m ml.run_all` twice into temp folders and diff.
2. **One code path for features and labels** (section 3). Feature order is `FEATURE_NAMES`; the saved model refuses to load if the list differs.
3. **Convert money once** (section 6). Never convert in the dashboard or the engine.
4. **No real AWS credentials in the repo, ever.** `tests/test_no_secrets.py` greps for key patterns. Use `aws configure` or environment variables.
5. **Dashboard design rules are enforced by `npm run audit`**, which runs before every build. They come from Ram's 30-point checklist of what makes a UI look AI-generated. The UI must not have: harsh gradients, Lucide (or any icon library), pure white background, rainbow colouring, drop shadows, emojis, liquid glass, em dashes, Inter / Geist / Space Grotesk, coloured left stripes, fake testimonials, bento grids, terminal-window mockups, "it's not X, it's Y" copy, checkmark bullets, pricing tiers, soft large corner radius, purple and black, radial orbs, dot grids, sparkle icons, animated arrows, hover animations, neon colours, basic pastels. It must have: a real working demo, skeleton loaders, Terms and Privacy pages. Item 8 of Ram's list is unknown (cut off in his photo). If Ram supplies it, add it to `dashboard/scripts/ui_audit.mjs`. Current look: warm off-white page, one oxblood accent, state colours with shape plus label, Source Serif 4 and IBM Plex bundled locally, 2px corners, hairline rules, no motion except a skeleton pulse.
6. **No em dashes** in anything you write for the dashboard, README, HANDOVER, spec, tasks or report. Use commas, colons, periods or a plain hyphen. (`results/summary.md` and `ml/summary.py` still contain some; they are frozen by rule 1.)
7. **Commits:** one logical change per commit, explicit paths, message prefix with the task or decision id (T5.4, F24). Do not commit `data/`, `*.db`, `*.sim.json`, `node_modules`. `dashboard/dist` and `results/models/model.joblib` are committed on purpose.
8. **Update `openspec/cloudopt/tasks.md` Progress and `spec.md` decision log** when you finish something. The plan is the memory of the project.
9. Windows PowerShell does not carry `$env:` variables between windows. Remind users of that when they run the demo.

## 8. Gotchas that cost time once

- **`window_start` means t, the first day of the target week** (history is t-14 to t-1, future t to t+6). The train filter is `window_start + 6 days <= 2013-08-31`; test is `window_start >= 2013-09-01`. Result: about 13,109 train and 3,401 test windows. The spec's early wording ("+ 20 days") assumed the other reading; the code is right.
- **Guide count differences are explained, not bugs.** 44,339 VM-days is the count before dropping days with fewer than 200 samples (41,962 after). Our 32,946 windows vs the Guide's 32,447: the Guide's code skipped each VM's last window (499 windows).
- **Bitbrains timestamps are Unix seconds** even though the header says `[ms]`.
- **Simulated adapter clock.** It maps trace days onto the calendar so 14 days of history exist on day one. The start is week-aligned (`aligned_start`) so the `dow` feature matches the trace, otherwise the parity test cannot be exact. State is saved in `<db>.sim.json`. Data runs out after start + 15 days. `advance(hours=6)` also adds a day unless you pass `advance(0, hours=6)`.
- **The simulated instances' vCPU and memory come from the trace**, not the instance type, to keep parity exact.
- **Emulator gaps** (documented in `docs/LOCALSTACK.md` and the report): a volume's creation date cannot be back-dated, so `snapshot_delete` only appears once the volume is 7 days old; no Pricing API, so the bundled table is used and the price source is recorded; moto is slow on long metric ranges, so reads are chunked; real CloudWatch forbids the `AWS/` namespace and old points, so the seed script only works against an emulator.
- **The LocalStack Docker image was never run** during the build (Docker Hub was unreachable). The moto server path was tested end to end; the LocalStack path needs one try on a laptop with Docker Desktop.
- **The rupee sign needs the latin-ext font subset.** `dashboard/src/fonts.css` declares it for the bundled fonts. If a rupee ever renders as a box, check that file.
- **The report's contents come from `results/`.** Never hand-edit `report/report.md`; edit `report/template.md` or `build_report.py` and rebuild. The table of contents in `report.docx` is a Word field: open in Word and update it.
- **Memory and metrics units.** CloudWatch bytes per 5 minutes are converted to KB/s (divide by 300 and 1024). Memory needs the CloudWatch agent; without it `mem_pct` is NULL, the model imputes the training median, and the resource is flagged.
- **Windows: git needs delete permission** to write its lock files when this folder is managed through Claude's connected-folder bridge. A stray `.git/index.lock` can be removed once no git process is running.
- **Commit trailers differ** (Fable 5.1, Opus 5.5, Sonnet 5.5) because different Claude models did different phases. That is expected.

## 9. Open items

For Ram (laptop):

- Run the demo on the laptop and confirm the dashboard and approve, execute, undo flow work. The first attempt failed only because the moto server window had been closed. It must stay open in its own window.
- Set `display.usd_to_inr` to the current rate; rebuild the report with `python report/build_report.py`.
- Optional: check LightGBM and XGBoost install on Windows (everything works without them); try the Docker LocalStack variant; run `tests/test_db.py` against a local PostgreSQL.
- Push the repository to a remote (nothing is pushed yet).
- Supply item 8 of the design checklist.

For the students:

- Re-submit the corrected abstract (`report/abstract_corrected.md`). The old one named the wrong base paper.
- Apply `report/slide_updates.md` to the review slides.
- Verify references [3] to [11] using the checklist at the end of the report (they were written without database access).
- Update the table of contents in `report/report.docx`.
- Present the study honestly (HANDOVER.md has the talking points and examiner questions).

Deferred on purpose: a real AWS account test (Guide section 9.10), real Pricing API prices (the Boto3 adapter supports them), PostgreSQL deployment, authentication, multi-cloud.

## 10. How to work well here

- Ask what the goal of a change is, then find the acceptance criterion (AC-x.y) it touches in `spec.md`. If none, it is probably out of scope.
- Prefer small verified steps: change, run the nearest test, then the full suite.
- When the numbers change, say so plainly and update `summary.md` consumers through the build, not by hand.
- Report honestly. A missed soft target is reported, not tuned away on the test set. This project's credibility rests on that.
