# CloudOpt - handover to Batch A7-16

For D Kanishka, Golla Prathyusha, Virupakshi Tagorenatha Reddy and Challa Harinadh Reddy.
This guide walks you from a fresh laptop to a confident review. Read it once from start to end, then keep §6 (demo script) and §7–8 (talking points and questions) open during practice.

Sections:

1. Setup
2. Get the data
3. Run Part 1 (the study)
4. Read `results/summary.md`
5. Start the demo
6. Demo script for the review (+ optional live-AWS-API demo on LocalStack)
7. Honest-results talking points
8. Likely examiner questions, with answers
9. Switch to real AWS (Boto3 adapter)
10. Live AWS test checklist (Guide §9.10)
11. What is still open
12. If something breaks

---

## 1. Setup (once, about 10 minutes)

You need Python 3.10+, Git, and (only to rebuild the dashboard) Node 18+.

Windows PowerShell:

```powershell
git clone <repo-url> cloudopt; cd cloudopt
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
pip install -r requirements-optional.txt     # LightGBM, XGBoost, moto; fine if it fails
python -m pytest -q tests/test_config.py     # quick check that the install works
```

Linux is the same with `python3 -m venv .venv` and `source .venv/bin/activate`. The full list of commands and environment variables is in `README.md`.

## 2. Get the data (once, about 1.3 GB)

```bash
python -c "from ml.data import download; download()"      # or: bash scripts/get_data.sh
```

You should end up with `data/bitbrains/201307`, `201308` and `201309`, each holding 500 CSV files. Both the study and the simulated AWS account read these files. The licence is MIT (`data/bitbrains/LICENSE`); cite Shen et al. 2015 and Christofidi et al. 2023.

## 3. Run Part 1, the study (about 4–5 minutes)

```bash
python -m ml.run_all                         # add --skip-optional-models if LightGBM/XGBoost did not install
```

The first run builds `data/daily.csv` and `data/windows.csv` (under a minute) and caches them. It then trains and evaluates everything and writes `results/`. The run is deterministic: a second run gives byte-identical tables. If your numbers differ from the committed `results/`, something in your setup is different (for example, a different scikit-learn version). Say so in the report rather than hiding it.

## 4. Read `results/summary.md`

Open it and read it in this order. It is written the way the Guide §8 "how to interpret honestly" asks:

1. **Data:** 44,339 VM-days, 32,946 windows, and a split of 350 train VMs / 150 test VMs.
2. **Model choice:** Random Forest, chosen by cross-validation and not by the test set.
3. **How to read the results honestly** (four points). These are your review sentences.
4. **Soft targets:** 15 of 15 met.
5. **Tables A–D, per-class table, figures.**

The same tables are on the dashboard's **Model** page.

Why our numbers differ slightly from the Guide's (you may be asked):
- The Guide reports 32,447 windows; we have 32,946. The difference, 499, is one window per VM: the Guide's code skipped each VM's last valid window.
- The Guide reports 12,759 training windows; we have 13,109. We count a training window by its first target day *t*, with *t* + 6 ≤ 31 Aug, so the target week ends by 31 August.
- The ranking and the coverage/accuracy trade-off are the same; the decimals differ, as the Guide (§9.2) says to expect.

## 5. Start the demo

```bash
python -m cloudopt demo --fast-forward 3 --start 2026-11-15
```

Then open <http://127.0.0.1:8000>.

- This exact command produced the screenshots in `docs/screenshots/`, so you will see the same numbers.
- It rebuilds the database from scratch every time, so you can practise as often as you like.
- Without `--start`, the clock starts on the latest Sunday ≤ today. That is also correct, but the numbers will be different.
- The API docs are at <http://127.0.0.1:8000/docs>.

To restart without resetting the state, use `python -m cloudopt serve`. It continues the same simulated account, which is saved next to the database as `cloudopt.sim.json`.

## 6. Demo script for the review (about 8 minutes)

Before the review:
- Run the command in §5 and keep the terminal open.
- Open the browser full screen and type your name in **Operator** (top right of every page). It is recorded as approver and executor.
- Have `results/summary.md` open in a second tab.

| # | Click | Say |
|---|---|---|
| 1 | **Overview** | "This is a cloud account with 17 resources: 13 EC2 instances, 2 EBS volumes, 1 Elastic IP and 1 RDS database. It is simulated: each instance replays a real VM from the Bitbrains trace that our model never saw in training. The same code runs on real AWS with one config switch." Point at the four headline figures: monthly cost ₹1,57,286, detected waste ₹76,703.09 (48.8 % of the bill), potential savings ₹6,598.07 from 4 actionable recommendations, realised savings ₹0.00 so far. "All amounts are in rupees. AWS prices are in US dollars, so the platform stores dollars and converts at a rate we set in config.yaml." |
| 2 | Point at the donut and the line chart | "The donut is the current state from the threshold rule: Idle, Underutilized or Active. Below it is next week's state predicted by the Random Forest. The line chart is the daily cost and waste history." |
| 3 | **Advance 1 day** (top right) *(optional; skip it if you want the numbers to match the screenshots exactly)* | "This moves the simulated clock by one day. It collects the new 5-minute metrics and runs the daily analysis, which is what the scheduler does every night at 00:30." |
| 4 | **Resources**; click the row **i-sim-85** | "Every instance shows its 7-day CPU and memory, current state, predicted state and the model's confidence. The tick on the bar is τ = 0.8. The drawer shows 14 days of CPU, memory and network: this one is flat, which is why it is Idle." |
| 5 | On Resources, point at **i-sim-34** (Underutilized, 68 %) and **i-sim-21** (Idle, 56 %) | "These are below the confidence threshold, so we do not act on them; they are only monitored. This is the confidence gate." |
| 6 | Point at **i-sim-101** (protected) and **vol-sim-0002** | "i-sim-101 is tagged Environment=production, so it never gets an automatic recommendation. vol-sim-0002 is unattached but only 2 days old; we wait 7 days before suggesting deletion." |
| 7 | **Recommendations** | "Four actionable recommendations, sorted by saving. Each has a confidence, a risk level and a monthly saving. A stop at 0.91 confidence is medium risk; i-sim-3 at 0.83 is high risk. The volume and the Elastic IP are low risk because they are waste by definition." |
| 8 | **Approve** on i-sim-85, then **Execute** | "Only approved items can run. Execution first calls AWS with DryRun=True. Only if that is allowed does it run for real, and it logs the previous state so it can be undone." Read out the message at the bottom right: *Dry run passed, logged as action 1.* |
| 9 | **History** | "Every action, who approved it, the result and the saving in effect." |
| 10 | **Undo** on the action, then **Resources** | "Undo starts the instance again. A rightsize returns to the old type, and a deleted volume is restored from its snapshot. Only a released Elastic IP cannot be undone; AWS does not allow it, and the UI says so." Show that i-sim-85 is running again. |
| 11 | **Model** | "This is the evidence: Tables A to D and Figures 1 to 3 from 500 real VMs. Now the honest part…" → use §7. |
| 12 | `/docs` (optional) | "The dashboard talks to a FastAPI backend; these are all its endpoints." |

### Dashboard look, if an examiner asks

- "Why does it look like this?" The design follows a 30-point checklist of things that make an interface look machine-generated: no gradients, glow, shadows or glass, no icon library or emoji, no rounded cards in a bento grid, no purple or neon. It is a light, flat page with hairline rules, one accent colour (oxblood) and real tables.
- Each state always has the same colour and a shape next to its name: Idle is an orange square, Underutilized a blue triangle, Active a green circle, Collecting a grey ring. The colours were checked for colour blindness with a palette validator.
- While data loads you see grey skeleton blocks in the place of each figure, chart and table. If the API stops, each page says so in plain words and offers "Try again".
- The footer links to **Terms of use** (`/terms`) and **Privacy** (`/privacy`): an academic demo, provided as is, actions only touch the simulated or emulator account unless real AWS credentials are configured, no personal data, no cookies or tracking, fonts bundled so no third-party requests, delete `cloudopt.db` to remove everything.
- The rules are checked automatically: `npm run audit` in `dashboard/` (also run before every build and by pytest) and the Playwright e2e test. Screenshots of every page, the drawer, both legal pages and a loading state are in `docs/screenshots/`.

### 6.1 Optional second demo: the live AWS API on LocalStack (about 4 minutes)

No AWS account is needed. This runs the **real Boto3 code path** (the same calls that would go to AWS) against a free AWS-compatible emulator on the laptop. Full guide: [`docs/LOCALSTACK.md`](docs/LOCALSTACK.md). Practise it once at home; it needs either Docker Desktop (option A, LocalStack, which may ask for a free LocalStack account/token - check localstack.cloud) or nothing at all (option B, moto server).

Before the review, in window 1:

```powershell
moto_server -p 4566                         # option B; or: docker compose -f docker-compose.localstack.yml up
```

In window 2:

```powershell
$env:CLOUDOPT_DB__URL = "sqlite:///localstack.db"
python -m cloudopt demo --endpoint-url http://localhost:4566 --seed --port 8001
```

| # | Click / run | Say |
|---|---|---|
| 1 | Window 2 output | "This is the same platform, switched to the Boto3 adapter, which is the code that talks to AWS. The AWS endpoint is an emulator on this laptop, LocalStack/moto, because we have no AWS account. The seed script created six EC2 instances that replay real Bitbrains VMs, a volume and an Elastic IP in the emulator, and wrote 14 days of CloudWatch metrics." |
| 2 | **Overview** on :8001 | "The clock is now the real clock, not a simulated one, so there is no Advance button. Collection called DescribeInstances, DescribeInstanceTypes, DescribeVolumes, DescribeAddresses and CloudWatch GetMetricData." |
| 3 | **Resources** | "Every instance gets a prediction, and they match the simulated adapter's for the same VMs." |
| 4 | **Recommendations** → Approve + Execute the `stop_instance` | "This sends StopInstances with DryRun=True first. The emulator answers DryRunOperation exactly as AWS does, and only then is the real call made." |
| 5 | Window 3: `python scripts/aws_smoke.py --endpoint-url http://localhost:4566` | "The instance is stopped *inside the emulator*, not only in our database." |
| 6 | **History** → Undo, then the smoke script again | "StartInstances, dry run first again; it is running." |

**What to say honestly** (and what not to): say *"the live AWS code path runs end to end against an AWS-compatible emulator; the account and its metrics are emulated, replayed from real VM traces; prices come from our bundled table because the emulator has no Pricing API; a test on a real AWS account is planned (report Chapter 10)."* Do **not** say "tested on AWS" or "running on AWS". If asked what the emulator does not prove: real IAM permissions, the real Pricing API, the CloudWatch agent on a real VM, and AWS's own metric timing.

If the examiner asks for the code: show `engine/rules.py` (the A3 thresholds, about 30 lines), `engine/features.py` (`FEATURE_NAMES`, 71 features) and `tests/test_parity.py`.

## 7. Honest-results talking points (Guide §4 and §8)

Learn these by heart. Every number is in `results/summary.md`.

1. **No circular accuracy.** "If we labelled resources with our thresholds and then 'detected' them with the same thresholds, we would always get 100 %. That is meaningless. We measure something harder: predicting *next week's* state for 150 VMs the model never saw, in a later month (September 2013), with the training data ending on 31 August."
2. **Raw accuracy ties with the rule.** "On those 3,401 test windows the Random Forest is 84.1 % accurate, the plain rule 'next week = last week' is 83.9 %, and always guessing the majority class gives 48.9 %. Across five different VM splits the model averages 82.7 % and the rule 82.9 %. Cloud usage is very persistent, so the rule is a strong baseline, and we say so."
3. **Coverage framing.** "The model's value is its confidence score. When it is at least 80 % confident (τ = 0.8) it is right 91.6 % of the time, and that covers 63.8 % of resources. At 95 % confidence it is right 96.7 % of the time on 31.7 %. Everything else is shown as 'monitor'. AWS Compute Optimizer also recommends only when it is confident. We never quote the high number without its coverage."
4. **Fewer dangerous mistakes.** "In the four September test weeks the rule would have told 16 busy VMs to stop. The model told 10, and with the 0.8 gate only 3. It still found ₹2,57,596.24 of correct savings, which is 45.6 % of the true waste of ₹5,64,866.72, on a ₹12,56,757.92 bill." (The study is in US dollars, $2,927.23 of $6,418.94 on $14,281.34, converted at ₹88 per dollar; say the rate if asked.)
5. **Weak class, stated openly.** "Underutilized is the hardest class (recall 0.579) because it sits between Idle and Active. That is also why it only claims 50 % waste (one size smaller), not 100 %."
6. **Why a public dataset.** "A student AWS account has too few resources and too little history to measure accuracy. So we use the public Bitbrains trace for accuracy and AWS to show the system working. Every Bitbrains column maps to a CloudWatch metric, so the model uses exactly the features the live system collects."
7. **Same code in study and platform.** "The study and the live engine import the same labelling and feature functions. A parity test feeds one VM through both and gets identical features, label and prediction."

Do **not** say: "97 % accuracy" (without coverage), "AI detects idle resources with X % accuracy", or "tested on AWS" (until §10 is done). You **may** say "the AWS code path was validated end to end on an AWS-compatible emulator (LocalStack/moto)" (§6.1, report Chapter 10).

## 8. Likely examiner questions, with answers

**Q: What is your base paper and how is your work different?**
Piao, Kim & Lee, IEEE Access 2026. They schedule Kubernetes pods to save *power*: they benchmark nodes, solve an ILP and re-schedule idle-but-powered nodes, cutting cluster power by 18.46 % on 4 lab VMs. They never forecast, never define "low utilisation" numerically, never convert waste to money, never stop or resize anything, and have no dashboard or approval step. CloudOpt fills those seven gaps for cost on plain cloud VMs and storage.

**Q: Why Random Forest?**
We compared Logistic Regression, Random Forest, LightGBM and XGBoost with 5-fold cross-validation grouped by VM. Random Forest had the best CV accuracy (91.05 %), so it was chosen *before* looking at the test set. It also gives class probabilities, which we use as confidence, and it needs no feature scaling.

**Q: Your CV accuracy is 91 % but test is 84 %. Why?**
The test set is harder: new VMs *and* a later month. The rule drops the same way (89.0 % → 83.9 %), so the gap is the cost of predicting forward in time, not overfitting of the model.

**Q: The model does not beat the rule. Why use ML at all?**
Because the rule gives no confidence. With the model we can act only on confident predictions (91.6 % correct at 63.8 % coverage), and we make far fewer dangerous stops (3 vs 16). For an automated system, avoiding stopping a busy server matters more than one point of raw accuracy.

**Q: How do you prevent data leakage?**
We split by VM ID (70/30, seed 42), so no VM is in both sets. Training windows must have their whole target week end by 31 August; test windows start on or after 1 September. Cross-validation uses GroupKFold by VM. There are tests for all of this.

**Q: What are the 71 features?**
There are 11 daily metrics (CPU mean/p95/max/std, memory mean/max, network mean/p95, disk mean/p95, busy fraction). For each we take the 14-day mean, max and min, the last-7-day mean, the trend and yesterday's value: 66 features. On top of that come idle-day count, cores, memory GB, day of week and the rule label of the last 7 days. The rule label is the strongest single feature (Figure 3).

**Q: What exactly are your thresholds?**
Over 7 days:
- **Idle** if the highest daily 95th-percentile CPU is below 5 % and average network is below 5 KB/s.
- **Underutilized** if not idle, p95 CPU stays below 40 %, peak memory below 50 %, and the VM has at least 2 vCPUs.
- **Active** otherwise.

The 95th percentile ignores single spikes.

**Q: How do you compute cost and savings?**
Monthly cost = hourly price × 730 hours. Waste fraction is 100 % for Idle (stop), 50 % for Underutilized (one size smaller), 0 for Active. Unattached volumes and unused Elastic IPs are 100 % waste. In the study we priced VMs at $0.048 per vCPU-hour, as the Guide does. The live system reads real prices from the AWS Pricing API. All prices are in US dollars, so CloudOpt stores dollars and shows rupees at the rate in `config.yaml` (§13).

**Q: What if the system stops a production server?**
It cannot do so automatically:
- Only approved recommendations run.
- Every call is a DryRun first.
- Resources tagged `Environment=production` are refused in code, and also denied in the IAM policy.
- Volumes are snapshotted before deletion.
- Every action can be undone, except releasing an Elastic IP.

**Q: Memory is not in CloudWatch by default. What happens?**
You must install the CloudWatch agent. Without it the resource is flagged "no memory agent" and memory is filled with the training median, so the prediction still works, with less information.

**Q: Is the simulated AWS just fake data?**
No. It replays real Bitbrains VMs (from the test split, so unseen by the model) through the same interface as the real Boto3 adapter. The Boto3 adapter is unit-tested with `moto`, and it has been run end to end against an AWS-compatible emulator (§6.1). The live AWS test (§10) is the final step.

**Q: Did you run it on AWS?**
Not on a real AWS account; we do not have one. We ran the real AWS SDK code path end to end on LocalStack/moto, an emulator that answers the same API calls: inventory, CloudWatch metrics, a dry-run stop and undo. The account and its metrics are emulated (replayed from real VM traces) and prices come from our bundled table, because the emulator has no Pricing API. The real-account test is planned in report Chapter 10 with a billing alarm.

**Q: Why not just use moto in the unit tests?**
We do, for each API call in isolation. The emulator test goes further: the whole platform (collector, model, recommendations, executor, API, dashboard) runs over HTTP against it, exactly as it would against AWS.

**Q: Why SQLite and not MySQL/PostgreSQL as on your slide?**
SQLite needs no server for the demo. The code uses SQLAlchemy, so PostgreSQL is a one-line connection-string change (`CLOUDOPT_DB__URL`).

**Q: What is the realised saving?**
It is the saving from actions actually executed, pro-rated from the execution date. It is ₹0 until you execute something, and an action stops counting once it is undone.

**Q: Have you published anything?**
Not yet. A paper on "confidence-gated next-week state prediction for cloud cost optimisation" could follow the live test.

## 9. Switch to real AWS (Boto3 adapter)

1. **IAM.** Create a user `cloudopt` with programmatic access only. Attach a customer-managed policy made from `docs/iam_policy.json`, which is read-only: Describe*, CloudWatch GetMetricData/ListMetrics, Pricing GetProducts. Read `docs/README_iam.md`.
2. **Credentials.** Run `aws configure` with that user's key. Never put keys in the repo; `tests/test_no_secrets.py` fails if one appears. Then run `python scripts/aws_smoke.py` (read-only: lists instances/volumes/addresses, one hour of CPU, one Pricing API price) and paste its output into `docs/aws_smoke_output.md` (T4.4-AWS).
3. **Config.** Set `aws.adapter: boto3` and `aws.region: <your region>` in `config.yaml`, or set `CLOUDOPT_AWS__ADAPTER=boto3`. Keep `aws.endpoint_url: null` (that setting is only for LocalStack / moto, §6.1).
4. **Database.** Use a fresh database so simulated rows do not mix in: `CLOUDOPT_DB__URL=sqlite:///aws.db`, then `python -m cloudopt init`.
5. **Run.** Run `python -m cloudopt collect`, `python -m cloudopt analyse`, `python -m cloudopt serve`. For continuous operation run `python -m cloudopt scheduler` (collection hourly, analysis at 00:30) in a second terminal.
6. **Executor.** Only when you are ready to test actions, attach `docs/iam_policy_actions.json`. Detach it afterwards.

Simulated-only features: `demo --fast-forward`, "Advance 1 day" (`demo` itself works on Boto3: fresh DB → collect → analyse → serve). With fewer than 12 days of data a resource shows **collecting**; the rule-based current state appears earlier.

## 10. Live AWS test checklist (Guide §9.10) - **AWS task**

Do this once, over about 15 days, and put the results into the report's placeholder table (`report/template.md`, chapter "Live AWS Validation", Table 10.2; Table 10.1 already holds the emulator validation), then rebuild the report.

**Before you start**

- [ ] Check the current AWS Free Tier terms for your account type. Instances and EBS beyond the free allowance cost money.
- [ ] **Billing alarm:** in CloudWatch (region us-east-1) create a *Billing → Total Estimated Charge* alarm at, for example, $5 with an email notification. Also create an AWS Budgets budget of $10 with an email alert at 80 %. (These two stay in US dollars: the CloudWatch billing metric is in USD. At ₹88 per dollar they are about ₹440 and ₹880.) Confirm the subscription email.
- [ ] Tag every test resource `Project=cloudopt-test` so you can find and delete them all.
- [ ] Note today's date and the resource IDs in a table.

**Resources (smallest sizes, e.g. t3.micro / t2.micro, Ubuntu)**

- [ ] **idle**: one instance, left alone.
- [ ] **underutilized**: one instance with 2 vCPUs (e.g. t3.small) running `stress-ng --cpu 1 --cpu-load 20` (low, steady). Underutilized needs at least 2 vCPUs.
- [ ] **active**: one instance running `stress-ng --cpu 0 --cpu-load 80` (high).
- [ ] **unattached volume**: one small gp3 EBS volume (1 GB), never attached.
- [ ] Optional: tag one instance `Environment=production` and check that it gets no recommendation.
- [ ] Install the **CloudWatch agent** on each instance with `mem_used_percent` and `append_dimensions: {"InstanceId": "${aws:InstanceId}"}`. Attach `CloudWatchAgentServerPolicy` to the instance role.

**Run**

- [ ] Steps 1–5 of §9; `python -m cloudopt scheduler` running, or `collect` + `analyse` once a day.
- [ ] Day 1–7: screenshot Resources. You should see current state by rule and prediction "collecting".
- [ ] Day 14+: check each instance is classified as expected (idle → Idle, low load → Underutilized, high load → Active) and costed with the Pricing API price. Check the volume appears as Idle with a snapshot-and-delete recommendation once it is older than 7 days.
- [ ] Executor once, on the **idle** instance: attach the actions policy → Approve → Execute (watch the DryRun pass) → check the console shows *stopped* → Undo → *running* again. Detach the actions policy.
- [ ] Screenshots of every dashboard page into `report/aws/`.
- [ ] Fill the placeholder table: resource, expected state, observed state, confidence, monthly cost, recommendation, executed/undone. Rebuild with `python report/build_report.py` and `python report/check_numbers.py`. Add the new numbers to `report/number_sources.txt` with "live AWS test, <date>".

**Teardown (same day as the demo)**

- [ ] Terminate all instances; delete the EBS volume **and** any snapshots CloudOpt created; release any Elastic IP.
- [ ] Check every region you used: EC2 → Instances, Volumes, Snapshots, Elastic IPs all empty for `Project=cloudopt-test`.
- [ ] Detach/delete the IAM policies, or at least deactivate the access key.
- [ ] Look at the Billing dashboard the next day to confirm charges stopped.

## 11. What is still open

**Students**
- Re-submit the corrected abstract (`report/abstract_corrected.md`).
- Apply the slide changes in `report/slide_updates.md`.
- Verify references [3]–[6] (written from memory in the Guide) and the checklist at the end of the report.
- Fill in the live AWS table after §10.
- On the day of the review, set `display.usd_to_inr` in `config.yaml` to the current USD to INR rate (it is an approximate placeholder, 88.0), then rebuild the report (§13).

**AWS** (needs an account)
- Read-only smoke test of the Boto3 adapter on a real account: `python scripts/aws_smoke.py`, task T4.4-AWS. The script is written and verified against the emulator; record the real-account output in `docs/aws_smoke_output.md`.
- The §10 live test (T8.5-AWS).
- Real Pricing API prices.

**Laptop** (Ram)
- `pip install -r requirements-optional.txt` on Windows. Record whether LightGBM and XGBoost install.
- Node 18+ / `npm install` on Windows.
- Optional PostgreSQL run of the DB tests.
- Check that `python -m cloudopt demo` starts with one command on the laptop.
- Run the LocalStack demo once on Windows (`docs/LOCALSTACK.md`, option A and/or B) - T4.5-LocalStack Laptop step.

## 12. If something breaks

| Symptom | Fix |
|---|---|
| `demo` says the data is missing | Run §2; check that `data/bitbrains/201309/1.csv` exists |
| Port 8000 in use | `python -m cloudopt demo --fast-forward 3 --port 8001` |
| Dashboard shows "API offline" | The Python process stopped; start `serve` again |
| No new data after many "Advance 1 day" clicks | The trace ends 15 days after the start; run `demo` again |
| LightGBM/XGBoost will not install | `python -m ml.run_all --skip-optional-models`; quote the committed Table A for them |
| `npm run dev` shows a blank page | Start the API first; Vite proxies `/api` to port 8000 |
| LocalStack / moto demo problems | See the troubleshooting table in `docs/LOCALSTACK.md` §5 |

## 13. Currency: rupees at a configured rate (decision F24)

- Everything the examiners see (dashboard, API, CLI, report) is in **Indian rupees** with Indian digit grouping.
- The rate is `display.usd_to_inr` in `config.yaml`. **It is 88.0, an approximate placeholder assumed on 2026-11-19, not a live rate. Before the review, set it to that day's rate** (RBI reference rate), restart `python -m cloudopt serve` and run `python report/build_report.py` (then `python report/check_numbers.py`). Or set `CLOUDOPT_DISPLAY__USD_TO_INR=<rate>` for one run.
- Internal storage is US dollars: AWS list prices are USD, and the database, engine, price tables and the Part 1 study (`results/`) never change. The conversion is one multiplication at display time; a test checks it happens exactly once.
- `display.currency: USD` shows dollars again (for comparing with the Guide's $14,394 / $6,564).
- Real AWS in Mumbai (`ap-south-1`) has its own prices. The Boto3 adapter reads them from the Pricing API in USD, so they are stored in USD and shown in rupees the same way.

**Q: Why rupees if AWS prices are in dollars?** "We built it in India for India. The engine works in the provider's currency, dollars, and we convert only for display at a rate set in config, so the study still matches the Guide exactly and the rate can be updated in one place."
