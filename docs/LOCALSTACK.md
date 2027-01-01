# Live AWS API demo without an AWS account (LocalStack / moto server)

CloudOpt has two adapters behind one interface: the **simulated** adapter (default, offline replay) and the **Boto3** adapter (real AWS API calls). This guide runs the **Boto3 adapter** - the same code that would talk to AWS - against a free AWS-compatible emulator on your own laptop, so the live system can be shown without an AWS account, credentials or cost.

Two ways to run the emulator:

| | Option A: LocalStack | Option B: moto server |
|---|---|---|
| Needs | Docker Desktop | nothing beyond Python |
| Start | `docker compose -f docker-compose.localstack.yml up` | `moto_server -p 4566` |
| Account / token | recent LocalStack releases may require a free LocalStack account and an auth token (`LOCALSTACK_AUTH_TOKEN`); check [localstack.cloud](https://localstack.cloud) for the current terms | none |
| Tested in the cloud build | no (Docker Hub was not reachable there) | **yes**: `tests/test_localstack_e2e.py`, and the manual run below |

LocalStack's EC2 and CloudWatch emulation is built on moto, so both behave the same for CloudOpt. If option A gives you any trouble, use option B; it is what the automated test uses.

Every command below is for **Windows PowerShell** inside the project venv (see README → Install). On Linux/macOS use `export NAME=value` instead of `$env:NAME = "value"`.

---

## 1. Start the emulator (leave this window open)

### Option A: LocalStack with Docker Desktop

1. Install and start Docker Desktop.
2. In the project folder:

   ```powershell
   # only if LocalStack asks for a token (see the table above):
   # $env:LOCALSTACK_AUTH_TOKEN = "<your token>"
   docker compose -f docker-compose.localstack.yml up
   ```

3. In a **second** PowerShell window, check it is ready (`ec2` and `cloudwatch` should say `available` or `running`):

   ```powershell
   Invoke-RestMethod http://localhost:4566/_localstack/health
   ```

`docker-compose.localstack.yml` starts only EC2 and CloudWatch on port 4566. Stop it with Ctrl+C (or `docker compose -f docker-compose.localstack.yml down`). Nothing is kept between runs.

### Option B: moto server (no Docker, no account)

```powershell
pip install "moto[server]"
moto_server -p 4566
```

If `moto_server` is "not recognized", use `python -m moto.server -p 4566`. Stop it with Ctrl+C. Nothing is kept between runs.

---

## 2. Seed the emulated account (second PowerShell window)

```powershell
.\.venv\Scripts\Activate.ps1
python -m cloudopt localstack-seed --endpoint-url http://localhost:4566
```

(`python scripts/localstack_seed.py --endpoint-url http://localhost:4566` does the same.) It takes about 10–20 seconds and creates, all tagged `CloudOpt=seed`:

| Resource | What it is |
|---|---|
| `bitbrains-vm-84`, `bitbrains-vm-85` (t3.large) | replay two **Idle** Bitbrains test VMs |
| `bitbrains-vm-1` (t3.large) | replays an **Underutilized** VM |
| `bitbrains-vm-73`, `bitbrains-vm-78` (m5.2xlarge) | replay two **Active** VMs |
| `bitbrains-vm-101` (t3.medium) | an Idle VM tagged `Environment=production` → **protected**, never acted on |
| `old-build-cache` | an unattached 100 GB gp3 volume |
| `unused-eip` | an unassociated Elastic IP |

plus **14 days of 5-minute CloudWatch metrics** per instance (`AWS/EC2` CPUUtilization, NetworkIn/Out, EBSReadBytes/WriteBytes and `CWAgent mem_used_percent`), replayed from the real Bitbrains traces with the same week-aligned date mapping the simulated adapter uses. You do **not** need the 1.3 GB dataset: without `data/bitbrains` the seed uses the bundled 0.5 MB extract `cloudopt/aws/localstack_replay.csv.gz`.

Re-running the seed is safe: it finds the existing resources by their tag and only adds the metric points that became due since the last run. `--reset` removes the seeded resources first. The seed **refuses to run without an endpoint**; it never touches real AWS.

Optional read-only check (lists everything, one hour of CPU, one price):

```powershell
python scripts/aws_smoke.py --endpoint-url http://localhost:4566
```

---

## 3. Collect, analyse and open the dashboard

Use a separate database so the simulated demo's `cloudopt.db` is kept:

```powershell
$env:CLOUDOPT_DB__URL = "sqlite:///localstack.db"
python -m cloudopt demo --endpoint-url http://localhost:4566 --no-serve
python -m cloudopt serve --endpoint-url http://localhost:4566
```

(`python -m cloudopt demo --endpoint-url http://localhost:4566 --seed` does steps 2 and 3 in one go and then serves.) `demo` on the Boto3 adapter = fresh database → one collection → the daily job (analysis, recommendations, cost) on today's date. `--endpoint-url` implies `--adapter boto3`. Instead of the flags you can set it once for the window:

```powershell
$env:CLOUDOPT_AWS__ADAPTER = "boto3"
$env:CLOUDOPT_AWS__ENDPOINT_URL = "http://localhost:4566"
python -m cloudopt collect; python -m cloudopt analyse; python -m cloudopt serve
```

Open <http://127.0.0.1:8000>. The dashboard is the same as in the simulated demo; the clock chip says "Clock" (the wall clock) instead of "Simulated clock", and there is no "Advance 1 day" button because time is real now. "Run collection" and "Run analysis" call the emulator through Boto3.

What you should see (from the cloud-build run on 2026-11-19; confidences shift a little with the day of the week because the 14-day window moves):

- **Overview:** 6 EC2 instances, 7 EBS volumes (6 root volumes + the unattached one), 1 Elastic IP; states Idle / Underutilized / Active as in the table above; monthly cost ≈ ₹69,500, waste ≈ ₹17,060 (about $790 and $194 in the stored US dollars, shown at the configured `display.usd_to_inr`, 88.0 by default).
- **Resources:** every instance has a prediction (13–14 valid days, not "collecting").
- **Recommendations:** `stop_instance` for bitbrains-vm-85 (≈ ₹5,345/month, $60.74; on some weekdays also or instead vm-84), `release_address` for the Elastic IP, `monitor` for the others below τ = 0.8, nothing for the protected vm-101. The volume gets no `snapshot_delete` yet: the emulator stamps it as created today, and CloudOpt only proposes deleting volumes unattached for more than 7 days.

## 4. Approve → execute → undo (the part to show examiners)

1. **Recommendations** → `stop_instance` row → **Approve** → **Execute**.
   - The executor first calls `StopInstances` with `DryRun=True`; the emulator answers `DryRunOperation` ("would have succeeded"), exactly like AWS. Only then is the real call made.
2. **History** shows the action with both steps (dry run, then real).
3. Prove the state changed in the emulator, not just in CloudOpt's database:

   ```powershell
   python scripts/aws_smoke.py --endpoint-url http://localhost:4566     # vm-85 now "stopped"
   ```

4. **History** → **Undo** → `StartInstances` (dry run first again) → run the smoke script again: `running`.
5. Optional: approve and execute `release_address`; its undo is reported as unsupported, as on AWS (a released address cannot be re-allocated).

## 5. Troubleshooting

| Symptom | Fix |
|---|---|
| `Could not connect to the endpoint URL` | The emulator is not running or not on port 4566. Check the first window; for LocalStack run the health check above. |
| LocalStack container exits asking for a license / auth token | Create a free account and set `LOCALSTACK_AUTH_TOKEN` (check localstack.cloud for the current terms), or use option B. |
| Port 4566 already in use | Stop the other emulator, or use another port everywhere (`moto_server -p 4577`, `--endpoint-url http://localhost:4577`). |
| `moto_server` not recognized | `python -m moto.server -p 4566`, or reinstall with `pip install "moto[server]"` inside the activated venv. |
| Predictions say "collecting" | Fewer than 12 valid days of metrics: seed again (`localstack-seed`), then `collect` and `analyse`. |
| No new metrics after about two weeks | The replayed trace ends 14 days after the replay start day. Run `localstack-seed --reset`, then `demo` again. |
| Everything gone after restarting the emulator | Expected: neither emulator keeps data by default. Seed again and run `demo` again. |
| "RDS inventory skipped" in the log | Expected with `SERVICES=ec2,cloudwatch`; RDS is inventory-only in CloudOpt. |
| You have real AWS keys configured (`aws configure`) | Harmless: with an endpoint set, requests go only to the emulator. Without keys CloudOpt uses the dummy `test`/`test` credentials, and only when an endpoint is set. |

## 6. What is real and what is not

| Real | Emulated or replayed |
|---|---|
| The Boto3 adapter and every AWS API call it makes: `describe_instances` (paginated), `describe_instance_types`, `describe_volumes`, `describe_addresses`, CloudWatch `get_metric_data` (batched, 5-minute period, unit conversion), `stop_instances` / `start_instances` / `release_address` with `DryRun` | The AWS account: instances, volumes and addresses exist only inside the emulator; nothing runs or is billed |
| The whole platform on top: collector, the same features, rules and Random Forest as the study, cost, recommendations, executor with dry run, protection and undo, API and dashboard | The CloudWatch metrics: written by the seed script from **real Bitbrains VM traces** (the same VMs the simulated adapter replays), not measured on a running machine |
| The instance-type specs (vCPU, memory) returned by the API | Prices: the emulators do not implement the AWS Pricing API, so the adapter uses the bundled table `cloudopt/aws/prices_us_east_1.json` (the price source is logged and shown by `collect`) |

**Emulator gaps found and how they are handled** (none changes what CloudOpt computes):

1. A volume's creation time cannot be back-dated, so the simulated account's "30-day-old" volume cannot be reproduced; CloudOpt correctly waits 7 days before proposing `snapshot_delete`.
2. No Pricing API → bundled prices, with the source recorded (`pricing-api` / `bundled`).
3. moto's `GetMetricData` gets very slow for long time ranges, so with an endpoint the adapter reads metrics in one-hour chunks (`metric_chunk_hours`; also valid on AWS, just more calls).
4. Real CloudWatch reserves the `AWS/` namespace for AWS itself and accepts data points at most two weeks old; that is why only the seed script (emulator-only) writes them.

The honest sentence for the review: *"The live system runs the real AWS SDK code path end to end against an AWS-compatible emulator; the account and its metrics are emulated, replayed from real VM traces. A test on a real AWS account is planned (report Chapter 10, Table 10.2)."*
