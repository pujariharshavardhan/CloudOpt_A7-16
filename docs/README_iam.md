# IAM policies for the Boto3 adapter

CloudOpt ships **read-only by default** (spec R5, AC-4.4). JSON cannot hold comments, so the
"commented-out" action block of the Guide is a separate file that you attach only when you want
the executor to act.

| File | What it allows | When to attach |
|---|---|---|
| `iam_policy.json` | Describe EC2 instances / types / volumes / snapshots / addresses, RDS `DescribeDBInstances`, CloudWatch `GetMetricData` (+ `GetMetricStatistics`, `ListMetrics`), Pricing `GetProducts` | Always. Enough for `collect`, `analyse`, cost and recommendations. |
| `iam_policy_actions.json` | `StopInstances`, `StartInstances`, `ModifyInstanceAttribute` (rightsize), `CreateSnapshot` + `CreateTags` (snapshot before delete), `DeleteVolume`, `CreateVolume` (undo: restore a volume from its snapshot), `ReleaseAddress` | **Disabled by default.** Attach only for the Guide §9.10 live test, after the dashboard approve → dry-run flow works. Detach again afterwards. |

`iam_policy_actions.json` also contains an explicit **Deny** on stop/start/modify/delete for any
resource tagged `Environment=production` - the same protected tag CloudOpt's executor checks in
code (`config.yaml` → `aws.protected_tag`), so production is safe even if the code check were bypassed.
`CreateSnapshot` is left out of the Deny because it is non-destructive, and `ReleaseAddress` because
only *unassociated* Elastic IPs are ever candidates. Check the condition keys in the IAM policy
simulator when you set this up.

## Setup (AWS task, not run in the cloud build)

1. IAM → Users → create `cloudopt` (programmatic access only) → attach a customer-managed
   policy created from `iam_policy.json`.
2. `aws configure` on the laptop with that user's key (never commit keys; `tests/test_no_secrets.py`
   greps for `AKIA`).
3. `config.yaml`: `aws.adapter: boto3` (or `CLOUDOPT_AWS__ADAPTER=boto3`), `aws.region` as needed.
4. For memory metrics install the CloudWatch agent with `append_dimensions: {"InstanceId": "${aws:InstanceId}"}`;
   instances without it show "no memory agent" (AC-4.5). The agent's role also needs
   `CloudWatchAgentServerPolicy`.
5. Only for the live executor test: create a second policy from `iam_policy_actions.json`,
   attach it, run, detach.

Every action call is made with `DryRun=True` first; AWS answers `DryRunOperation` when the
permission is present (the adapter reports this as "allowed") and `UnauthorizedOperation` when
it is not, so a missing action policy stops the executor before anything changes.
