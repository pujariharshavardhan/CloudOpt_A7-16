# CloudOpt

**A predictive analytics framework for cloud resource efficiency and cost management.**
B.Tech capstone, Batch A7-16, Dept. of CSE, Mohan Babu University, Tirupati (2026–2027). Guide: Ms. V. Jyothi.
Base paper: Piao, Kim & Lee, *Optimizing Cloud Service Efficiency With Infrastructure-Aware Scheduling*, IEEE Access 14 (2026), 24686–24699, doi:10.1109/ACCESS.2026.3663565.

CloudOpt finds cloud resources that cost money without doing useful work. For each VM it:

1. collects metrics (CPU, memory, network, disk);
2. labels the VM **Idle / Underutilized / Active** with explicit thresholds;
3. **predicts next week's state** with a confidence-gated Random Forest;
4. turns the waste into money, shown in Indian rupees (built in India for India; see [Currency](#currency));
5. recommends stop, rightsize, schedule shutdown, snapshot-and-delete or release-address;
6. runs approved actions safely (dry-run first, snapshot before delete, protected tag, undo);
7. shows everything on a React dashboard.

The project has two parts that share one code path:

| Part | What | Where |
|---|---|---|
| 1. Study | Trains and evaluates the model on the public **Bitbrains** trace (500 real VMs, Jul–Sep 2013) and produces Tables A–D and Figures 1–3 | `ml/`, `results/` |
| 2. Platform | Collector → database → daily engine → API → dashboard. Runs against a **simulated AWS account** that replays real Bitbrains VMs, or against **real AWS** through Boto3 (one config switch); the Boto3 path can be shown without an AWS account on LocalStack / moto server ([docs/LOCALSTACK.md](docs/LOCALSTACK.md)) | `collector/`, `engine/`, `db/`, `api/`, `dashboard/`, `cloudopt/` |

Headline results (seed 42, 150 VMs the model never saw, September 2013; details in [`results/summary.md`](results/summary.md)):

- Random Forest 84.1 % vs. threshold rule 83.9 % vs. majority class 48.9 %. On raw accuracy the model ties with the rule.
- When the model is at least 80 % confident, it is right 91.6 % of the time, on 63.8 % of the windows.
- Busy VMs wrongly told to stop over four test weeks: 16 for the rule, 3 for the model at τ = 0.8.

Spec and task plan: [`openspec/cloudopt/spec.md`](openspec/cloudopt/spec.md), [`openspec/cloudopt/tasks.md`](openspec/cloudopt/tasks.md). Student walkthrough: [`HANDOVER.md`](HANDOVER.md). Report: [`report/`](report/).

![Overview page](docs/screenshots/overview.png)

---

## Architecture

```mermaid
flowchart LR
  subgraph P1["Part 1 - study (ml/)"]
    BB[("Bitbrains CSVs<br/>500 VMs, 5-min")] --> D["daily.csv<br/>daily_rows()"]
    D --> W["windows.csv<br/>build_features() + label_window()"]
    W --> S["VM split<br/>seed 42, 70/30"]
    S --> M["LR / RF / LightGBM / XGBoost<br/>GroupKFold CV"]
    M --> R[("results/<br/>Tables A-D, Figs 1-3")]
    M --> B[("results/models/<br/>model.joblib, feature_names.json,<br/>thresholds.json")]
  end

  subgraph SH["shared code (engine/)"]
    RU["rules.py<br/>label_window()"]
    FE["features.py<br/>FEATURE_NAMES, build_features()"]
  end

  subgraph P2["Part 2 - platform"]
    AD{{"CloudAdapter<br/>simulated | boto3"}} --> C["collector/<br/>hourly"]
    C --> DB[("SQLite / PostgreSQL<br/>7 tables")]
    DB --> A["engine/analyse.py<br/>daily: features, rule, RF + confidence"]
    A --> CO["engine/cost.py"]
    A --> RE["engine/recommend.py<br/>tau = 0.8"]
    RE --> DB
    API["api/ FastAPI<br/>/api, /docs"] --> DB
    UI["dashboard/<br/>React + Recharts"] --> API
    API --> EX["engine/execute.py<br/>approved only, dry-run,<br/>snapshot, undo"]
    EX --> AD
  end

  RU -.-> W
  FE -.-> W
  RU -.-> A
  FE -.-> A
  B --> A
  R --> API
```

The study and the live engine use the same `daily_rows()`, `build_features()`, `label_window()` and the same saved feature order. `tests/test_parity.py` checks that one VM gives identical features, label and prediction through both paths.

---

## Install

You need Python 3.10 or newer, Git, and Node 18 or newer (Node is only needed to rebuild the dashboard). The built dashboard is committed in `dashboard/dist`, so the demo runs from Python alone.

### Linux / macOS

```bash
git clone <your-repo-url> cloudopt && cd cloudopt
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
pip install -r requirements-optional.txt     # optional: LightGBM, XGBoost, moto
```

### Windows (PowerShell)

```powershell
git clone <your-repo-url> cloudopt; cd cloudopt
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
pip install -e .
pip install -r requirements-optional.txt   # optional; if LightGBM/XGBoost fail, use --skip-optional-models
```

Everything below works the same on both systems. Use `python` (Windows) or `python3` (Linux) inside the activated venv.

---

## Get the data

```bash
bash scripts/get_data.sh                               # Linux / macOS / Git Bash
python -c "from ml.data import download; download()"   # any OS (needs git on PATH)
```

This does a sparse checkout of only `bitbrains/201307`, `201308` and `201309` (500 CSVs each, about 1.3 GB on disk) into `data/bitbrains/`. It skips the download if the data is already there. `data/` is gitignored. Both the study and the simulated AWS account need this data.

Note: the CSV header says `Timestamp [ms]`, but the values are Unix **seconds**. The loader handles this.

---

## Run the study (Part 1)

```bash
python -m ml.run_all                                    # seeds 42 1 2 3 4, all models, writes results/
python -m ml.run_all --seeds 42 1 2 3 4 --skip-optional-models --results results_check --n-jobs 2
python -m ml.split                                      # only the seed-42 VM split -> results/split_seed42.json
python -m ml.data [--force]                             # only data/daily.csv
python -m ml.features [--force]                         # only data/windows.csv
```

| Flag | Meaning |
|---|---|
| `--seeds 42 1 2 3 4` | VM-split seeds for Table B (default as shown; the first seed drives Tables A, C, D) |
| `--skip-optional-models` | do not train LightGBM / XGBoost (Table A marks them as not run) |
| `--results DIR` | output folder (default `results/`) |
| `--n-jobs N` | parallel jobs for the forests / boosting (default −1 = all cores) |

`daily.csv` and `windows.csv` are cached in `data/` and reused. The run is deterministic: two runs give byte-identical CSV/JSON, except `run_info.json`, which holds timings. Read the outcome in [`results/summary.md`](results/summary.md).

Outputs: `table_a_models.csv`, `table_b_seeds.csv`, `table_c_coverage.csv`, `table_d_cost.csv` (+ `_by_week`), `per_class_seed42.csv`, `feature_importance.csv`, `fig1_coverage_vs_accuracy.png`, `fig2_confusion.png`, `fig3_feature_importance.png`, `model_choice.json`, `data_summary.json`, `split_seed42.json`, `run_info.json`, `summary.md`, and `models/` (`model.joblib`, `feature_names.json`, `thresholds.json`). The platform loads the files in `models/`.

### Timings

Measured in the cloud build: 2 vCPU Linux VM, Python 3.13, scikit-learn 1.9.1 (`results/run_info.json`).

| Step | Time |
|---|---|
| Daily table (500 VMs → 44,339 VM-days) | 39.8 s |
| Sliding windows (32,946 windows) | 8.5 s |
| Study: 4 models + 2 baselines with 5-fold CV, evaluation, 5 seeds, cost study | 183.6 s |

The spec budgets are 10 min, 10 min and 20 min on a laptop CPU. A 4-core laptop should be at least this fast.

---

## Run the demo (Part 2)

```bash
python -m cloudopt demo --fast-forward 3               # fresh DB, 3 simulated days, then serve on :8000
python -m cloudopt demo --fast-forward 3 --start 2026-11-15 --port 8000   # the exact run behind docs/screenshots
```

Open <http://127.0.0.1:8000>. The dashboard is served at `/`, the JSON API under `/api`, and interactive API docs at `/docs`.

What `demo` does:
1. drops and recreates the database;
2. starts a simulated AWS account with 13 EC2 instances replaying Bitbrains test VMs (one tagged `Environment=production`), 2 unattached EBS volumes, 1 unused Elastic IP and 1 RDS instance;
3. collects 14 days of 5-minute metrics;
4. runs the daily job (analysis → recommendations → cost);
5. advances the simulated clock `N` days, collecting and analysing each day;
6. starts the API.

All commands:

| Command | What it does |
|---|---|
| `python -m cloudopt init [--drop]` | create the schema (and forget a saved simulated account) |
| `python -m cloudopt collect` | one collection pass: inventory + new metrics |
| `python -m cloudopt analyse` | daily job for today: analysis + recommendations + cost |
| `python -m cloudopt demo [--fast-forward N] [--start YYYY-MM-DD] [--no-serve] [--host H] [--port P]` | the demo above |
| `python -m cloudopt serve [--host H] [--port P]` | start the API + built dashboard (default 127.0.0.1:8000) |
| `python -m cloudopt scheduler` | blocking scheduler: collection hourly, daily job at 00:30 |
| `python -m cloudopt localstack-seed [--endpoint-url URL] [--reset]` | seed LocalStack / moto server with a demo account (never real AWS); see below |
| `python scripts/aws_smoke.py [--endpoint-url URL]` | read-only smoke test of the Boto3 adapter (T4.4-AWS) |

Every platform command (`init`, `collect`, `analyse`, `demo`, `serve`, `scheduler`) also accepts `--adapter simulated|boto3` and `--endpoint-url URL` (implies `--adapter boto3`).

How the simulated account behaves:
- **Clock.** The simulated clock starts on a week-aligned day (`aligned_start`, the latest day ≤ today with the same weekday as the trace anchor, 15 Sep 2013), so weekdays and office hours match the real trace. `--start` overrides it; pick a Sunday to keep the alignment.
- **Persistence.** The account (clock, stopped instances, snapshots, deleted volumes) is saved next to the SQLite file as `<db>.sim.json`, so `serve` and `scheduler` continue where `demo` left off.
- **End of data.** The trace ends on 29 Sep 2013. No new metrics arrive after start + 15 days; run `demo` again to reset.
- **Dashboard buttons.** On the Overview page, "Run collection", "Run analysis" and "Advance 1 day" call `POST /api/jobs/collect`, `/api/jobs/analyse` and `/api/jobs/advance`. `advance` works only in simulated mode.

![Recommendations page](docs/screenshots/recommendations.png)

More screenshots: [Resources](docs/screenshots/resources.png), [resource drawer with 14-day charts](docs/screenshots/resource-drawer.png), [History](docs/screenshots/history.png), [Model](docs/screenshots/model.png), [loading state](docs/screenshots/loading.png), [Terms of use](docs/screenshots/terms.png), [Privacy](docs/screenshots/privacy.png).

---

## Live AWS API without an AWS account (LocalStack / moto server)

The Boto3 adapter can talk to any AWS-compatible endpoint (`aws.endpoint_url` in `config.yaml`, `CLOUDOPT_AWS__ENDPOINT_URL`, or `--endpoint-url`). This runs the **real AWS SDK code path** - describe calls, CloudWatch `GetMetricData`, `DryRun` actions - against a free emulator on your laptop. Full step-by-step guide for Windows: **[docs/LOCALSTACK.md](docs/LOCALSTACK.md)**.

```powershell
# Option A (Docker Desktop):  docker compose -f docker-compose.localstack.yml up
# Option B (no Docker):       pip install "moto[server]";  moto_server -p 4566
# then, in a second window:
$env:CLOUDOPT_DB__URL = "sqlite:///localstack.db"
python -m cloudopt demo --endpoint-url http://localhost:4566 --seed     # seed, collect, analyse, serve on :8000
```

- `localstack-seed` creates 6 instances replaying Bitbrains test VMs (2 Idle, 1 Underutilized, 2 Active, 1 protected), an unattached volume and an unused Elastic IP, and writes 14 days of 5-minute CloudWatch metrics. It works on a fresh clone (bundled 0.5 MB extract `cloudopt/aws/localstack_replay.csv.gz`) and is idempotent (resources tagged `CloudOpt=seed`).
- Prices come from the bundled table because the emulators do not implement the Pricing API; the source is recorded per type. With an endpoint and no credentials configured, the dummy `test`/`test` credentials are used.
- Recent LocalStack releases may require a free LocalStack account / auth token (`LOCALSTACK_AUTH_TOKEN`) - check localstack.cloud for the current terms. Option B needs nothing.
- Verified in the cloud build with moto server: `tests/test_localstack_e2e.py` (seed → collect → analyse → recommend → approve → dry-run stop → undo). Results: report Chapter 10.

---

## Dashboard development

```bash
cd dashboard
npm install
npm run dev          # Vite on http://localhost:5173; proxies /api and /static to http://localhost:8000
npm run audit        # design rules check (also runs automatically before every build)
npm run build        # -> dashboard/dist, served by FastAPI at / (commit it for the review)
npm run test:e2e     # Playwright smoke test (see Tests)
```

Pages: `/` Overview, `/resources`, `/recommendations`, `/history`, `/model`, plus `/terms` (terms of use) and `/privacy` (privacy notice), both linked in the footer of every page.

### Dashboard look and design rules

The dashboard is a light, flat, editorial layout on a warm paper background (page `#f4f1ea`, panels `#faf8f3`, never pure white), with ink text `#1d1c1a` and one accent colour, oxblood `#8d3329`. Structure comes from 1px hairlines and spacing. The rules come from Ram's 30-point checklist of things that make a UI look AI-generated (spec AC-7.2, decision F23):

- no shadows, gradients, blur, glass, glow, background orbs or dot grids; corners at most 2px;
- no icon library and no emoji: words everywhere, plus one hand-drawn chevron and cross in `src/glyphs.jsx`;
- fonts bundled with the build (Source Serif 4 for titles and headline figures, IBM Plex Sans for the interface, IBM Plex Mono for resource ids); no request leaves the host;
- state colours Idle `#c4561d`, Underutilized `#2a78d6`, Active `#1f8a5e`, Collecting grey `#8a8579`, validated with the dataviz palette script on both surfaces, and always shown with a label and a shape (square, triangle, circle, ring);
- no decorative motion: hover changes colour or underline only, keyboard focus shows a 2px accent outline, and the only animation is the skeleton pulse (off under reduced motion);
- every data region shows a skeleton while loading, and a plain error message with a "Try again" button if the API fails;
- plain, specific copy in sentence case, with no em dashes.

`npm run audit` (`dashboard/scripts/ui_audit.mjs`, no dependencies) checks the static half of these rules in `src/`, `index.html` and `public/` and fails the build on any violation. `tests/test_ui_audit.py` runs it from pytest (skipped without Node) and also checks that it catches injected violations. The e2e test checks the built page in the browser: computed styles, focus outlines, skeletons and network requests.

Start the API in another terminal first, for example `python -m cloudopt demo --fast-forward 3`. `CLOUDOPT_API_PROXY` changes the proxy target. `VITE_API_BASE` (in `dashboard/.env`, see `.env.example`) is needed only when the built dashboard is hosted somewhere other than the API.

---

## Tests

```bash
python -m pytest -q                 # unit, integration, API and parity tests
cd dashboard && npm run build && npm run test:e2e
```

- **`pytest`** covers config, data loading, labels, features, split, models, evaluation, cost study, `run_all` determinism, DB schema, both adapters (Boto3 with `moto`/stubs), the Boto3 path end to end against a moto server (`tests/test_localstack_e2e.py`, skipped without `moto[server]`), collector, analysis, the **parity test**, cost, recommendations, executor/undo, scheduler and every API endpoint. It also greps the tree for leaked AWS keys. Tests that need the Bitbrains data skip when it is missing.
- **`npm run test:e2e`** (`tests/e2e/dashboard.spec.js`) does the following:
  1. starts `python -m cloudopt demo --fast-forward 3 --start 2026-11-15` on port `E2E_PORT` (default 8765), against a throw-away database;
  2. visits all five pages;
  3. runs approve → execute → undo through the UI;
  4. holds every API answer back by 500 ms and checks that each page, and the resource drawer, shows a skeleton first;
  5. checks the design rules on the built page: no shadow, backdrop filter, gradient, transition or pure white background on any element, a visible 2px focus outline on every button, link and input reached with Tab, and no request to another host;
  6. opens Terms of use and Privacy from the footer;
  7. writes the screenshots in `docs/screenshots/` (all pages, the drawer, both legal pages and `loading.png`).

  It needs the `playwright` npm package with Chromium: `npm i -g playwright && npx playwright install chromium`. Other variables: `PYTHON` (interpreter) and `E2E_KEEP_DB=1` (keep the temp folder).

---

## Configuration

All tunable values are in [`config.yaml`](config.yaml): thresholds, window lengths, τ, prices, split, AWS region and adapter, protected tag, database URL, schedule and the display currency.

| Variable | Effect |
|---|---|
| `CLOUDOPT_<SECTION>__<KEY>` | overrides any `config.yaml` value, parsed as YAML; e.g. `CLOUDOPT_MODEL__TAU=0.9`, `CLOUDOPT_AWS__ADAPTER=boto3` |
| `CLOUDOPT_AWS__ENDPOINT_URL` | AWS-compatible endpoint for the Boto3 adapter (LocalStack / moto server), e.g. `http://localhost:4566`; unset = real AWS |
| `CLOUDOPT_DB__URL` | database, default `sqlite:///cloudopt.db`; PostgreSQL: `postgresql://user:pw@localhost/cloudopt` (install a driver such as `psycopg2-binary`) |
| `CLOUDOPT_DISPLAY__CURRENCY` | `INR` (default) or `USD`: the currency the API, dashboard, CLI and report show |
| `CLOUDOPT_DISPLAY__USD_TO_INR` | rupees per US dollar used for display, e.g. `CLOUDOPT_DISPLAY__USD_TO_INR=84.5` |
| `CLOUDOPT_CONFIG` | path to a different YAML file |
| `CLOUDOPT_CORS_ORIGINS` | comma-separated allowed origins (default the Vite dev server on 5173) |
| `VITE_API_BASE` | dashboard build: API base URL (empty = same origin) |
| `CLOUDOPT_API_PROXY` | `npm run dev`: where Vite proxies `/api` and `/static` (default `http://localhost:8000`) |
| `E2E_PORT`, `PYTHON`, `E2E_KEEP_DB` | e2e test settings |

On Windows PowerShell: `$env:CLOUDOPT_DB__URL = "sqlite:///demo.db"`. On Linux: `export CLOUDOPT_DB__URL=sqlite:///demo.db`.

### Currency

CloudOpt is built in India for India, so every amount on the dashboard, in the API, in the command line output and in the report is shown in **Indian rupees**, with Indian digit grouping (₹12,34,567.89; headline figures from ₹1 lakh up drop the paise; chart axes read ₹10k, ₹1L, ₹1Cr). Decision F24.

- **The rate is a setting, not a live quote.** `config.yaml`:

  ```yaml
  display:
    currency: INR      # INR | USD
    usd_to_inr: 88.0   # approximate placeholder assumed on 2026-11-19
  ```

  `88.0` is an approximate placeholder. **Set it to the current rate (for example the RBI reference rate) before the review**, in `config.yaml` or with `CLOUDOPT_DISPLAY__USD_TO_INR=<rate>`, then restart `serve` and rebuild the report (`python report/build_report.py`). Nothing else changes: no data is rewritten.
- **Storage stays in US dollars.** AWS list prices are USD, so `resources.hourly_price`, `recommendations.est_monthly_saving`, `cost_history.*`, the engine, the bundled price tables and the Part 1 study all stay in USD. Amounts are converted once, at the presentation boundary (`api/money.py` for the API, `cloudopt/money.py` for the CLI and the report). Every API response that carries money says so: `currency` (`"INR"`), `symbol` (`"₹"`) and `usd_to_inr`. The field names did not change.
- **The study is in US dollars.** `results/` is computed from the Guide's assumed $0.048 per vCPU-hour and stays byte-identical, so it still reproduces the Guide's figures. `/api/model` serves Table D in USD as computed plus a `*_inr` twin of each money column; the Model page and the report show the rupee figures, and the report's Guide-comparison table keeps the USD figures beside them.
- **Dollars back:** `display.currency: USD` (or `CLOUDOPT_DISPLAY__CURRENCY=USD`) shows US dollars everywhere and ignores the rate, for a side-by-side check with the Guide.
- **Real AWS in Mumbai.** `ap-south-1` has its own on-demand prices (different from the bundled `us-east-1` table). The Boto3 adapter reads them from the AWS Pricing API, which quotes them in USD, so they are stored in USD like every other price and shown in rupees at the configured rate. An Indian account billed by AISPL in rupees can differ from that by the bank's exchange rate and GST.

---

## Switching to real AWS (Boto3 adapter)

The Boto3 adapter (`cloudopt/aws/boto3_adapter.py`) implements the same `CloudAdapter` interface. Its unit tests use `moto` and stubbed clients. It has **not been run against a live AWS account yet** (that is the AWS task in `HANDOVER.md`), but it has been run end to end against an AWS-compatible emulator (see the LocalStack section above).

1. Create an IAM user with the read-only policy [`docs/iam_policy.json`](docs/iam_policy.json). Add [`docs/iam_policy_actions.json`](docs/iam_policy_actions.json) only for the executor test. See [`docs/README_iam.md`](docs/README_iam.md).
2. Run `aws configure`. Never commit keys; a test greps for `AKIA`. Then `python scripts/aws_smoke.py` (read-only: lists resources, one hour of CPU, one Pricing API price).
3. Set `aws.adapter: boto3` and `aws.region` in `config.yaml`, or `CLOUDOPT_AWS__ADAPTER=boto3`. Leave `aws.endpoint_url` null.
4. Install the CloudWatch agent on instances to get memory. Without it the resource shows a "no memory agent" flag, and memory is imputed with the training median.
5. Run `python -m cloudopt init`, then `collect`, `analyse`, `serve` and `scheduler` (or `demo`, which on Boto3 does init → collect → analyse → serve on the wall clock). `--fast-forward` and "Advance 1 day" are simulated-only.

Prices come from the AWS Pricing API (`us-east-1` endpoint) and are cached in `resources.hourly_price`; if the Pricing API fails or has no price, the bundled table is used and `collect` reports the source per type. In simulated mode they come from the bundled, illustrative table `cloudopt/aws/prices_us_east_1.json`.

---

## Project layout

```
cloudopt/         shared package: config, CLI (__main__), scheduler, clock, AWS adapters (aws/)
  aws/            base.py (interface), simulated.py, boto3_adapter.py, price table, type ladder, sim fixture,
                  localstack_seed.py + localstack_replay.csv.gz (emulator seed and its 6-VM replay extract)
ml/               Part 1: data.py, features.py, split.py, models.py, train.py, evaluate.py, plots.py,
                  cost_study.py, save.py, summary.py, run_all.py
engine/           shared + live: rules.py (A3), features.py (71 features), model.py (bundle), analyse.py,
                  cost.py, recommend.py, execute.py (dry-run, snapshot, undo), service.py
collector/        collect.py (inventory + metrics, idempotent)
db/               SQLAlchemy models (7 tables), session, init
api/              FastAPI app (main.py), routes/, schemas.py
dashboard/        React 18 + Vite + Recharts; dist/ is committed
results/          study outputs (tables, figures, summary, models/)
report/           corrected abstract, slide updates, report generator and report.docx
docs/             IAM policies, screenshots, LOCALSTACK.md (live API demo on an emulator)
scripts/          get_data.sh, aws_smoke.py (read-only AWS check), localstack_seed.py
docker-compose.localstack.yml   LocalStack (EC2 + CloudWatch) on port 4566
tests/            pytest suite, fixtures, e2e/dashboard.spec.js
openspec/cloudopt spec.md, tasks.md
```

---

## Dataset, licence and citations

- **Data:** Bitbrains GWA-T-12 "Rnd" trace from the Grid Workloads Archive (TU Delft). It has 500 VMs of a managed-hosting provider, 5-minute samples, July–September 2013.
  - S. Shen, V. van Beek and A. Iosup, "Statistical Characterization of Business-Critical Workloads Hosted in Cloud Datacenters," *Proc. IEEE/ACM CCGrid*, 2015.
- **Copy used:** [muse-research-lab/cloud-forecast-data-persistence](https://github.com/muse-research-lab/cloud-forecast-data-persistence), folder `bitbrains`.
  - G. Christofidi, K. Papaioannou and T. D. Doudali, "Is Machine Learning Necessary for Cloud Resource Usage Forecasting?" *Proc. ACM SoCC*, 2023.
- **Licence: MIT** (Copyright (c) 2023 muse-research-lab). This is confirmed from the repository's root `LICENSE`, which `get_data.sh` copies to `data/bitbrains/LICENSE`. The dataset is not redistributed in this repo, except a 0.5 MB extract of six VMs (`cloudopt/aws/localstack_replay.csv.gz`, trace days 1–29 Sep 2013) used by the emulator seed, shipped with the MIT notice in `cloudopt/aws/localstack_replay.LICENSE.txt`.
- **Base paper:** C. Piao, E. Kim and C. Lee, "Optimizing Cloud Service Efficiency With Infrastructure-Aware Scheduling," *IEEE Access*, vol. 14, pp. 24686–24699, 2026, doi:10.1109/ACCESS.2026.3663565.
- **Model:** L. Breiman, "Random Forests," *Machine Learning* 45, 5–32, 2001 (scikit-learn implementation).

Full reference list with a verification checklist: `report/report.md`, chapter "References".
