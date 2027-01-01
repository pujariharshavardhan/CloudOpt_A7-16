# How CloudOpt was built: project history

This is the story of the session that produced the project, written so a team member (or their Claude) can see why things are the way they are. For the rules to follow now, read `CLAUDE.md`. For requirements, read `openspec/cloudopt/spec.md`.

## Starting point (2026-11-19)

Ram opened a new folder (`harnew3`) holding four documents: the students' abstract, their review slides, a 13-page project Guide written for them, and the base paper (Piao et al., IEEE Access 2026). Ram asked for the work to be analysed and categorised, an OpenSpec and a working plan written, and then implemented.

The Guide already contained the whole research design: gaps in the base paper, the proposed method, the Bitbrains dataset, expected results (Tables A to D) and a step-by-step coding guide in two parts. Two earlier capstones by Ram (harnew and harnew2) had used the same spec-driven method, so the same structure was reused: a `spec.md` of requirements with numbered acceptance criteria and a decision log, and a `tasks.md` of ordered tasks each with a "Verify" line.

## Decisions taken up front

Four questions were put to Ram. His answers shaped everything:

- AWS access: build offline first with a simulated AWS. (Later refined, see below.)
- Dashboard: React + FastAPI, as the Guide and slides say.
- Database: SQLite for development, PostgreSQL by connection string.
- Deadline: none fixed.

## Phases and how they were built

Ram asked for agents so there is a flow. The work was split into phases, each built by a separate Opus agent with the spec and tasks as its contract, and each required to run real tests and report deviations. The main session reviewed each report, kept the plan in sync and moved the repository forward. Phases 3 and 4 ran in parallel.

| Phase | Tasks | Result |
|---|---|---|
| 1 and 2 | skeleton, config, data loader, labelling rule, 71-feature windows | Real data: 44,339 VM-days (41,962 after the 200-sample drop), 32,946 windows. Found that the Guide's 32,447 equals ours minus each VM's last window |
| 3 | split, models, evaluation, seeds, cost study, model bundle, `run_all` | Reproduced the Guide's pattern. RF 84.09 %, rule 83.89 %, 91.6 % at 63.8 % coverage, dangerous stops 16 / 10 / 3. Deterministic |
| 4 | database schema, adapter interface, simulated AWS, Boto3 adapter | Simulated adapter replays 12 unseen test VMs plus a protected instance, volumes, an Elastic IP and an RDS entry. Boto3 adapter tested against moto |
| 5 | collector, analysis engine, cost, recommendations, executor with undo, scheduler, demo command | Parity test: identical features, label and prediction through both paths for all 13 VMs |
| 6 and 7 | FastAPI and the React dashboard, Playwright e2e | Five pages, approve, execute, undo flow, screenshots |
| 8 | corrected abstract, slide updates, README, HANDOVER, report | 39-page report, every number traced to `results/` by a checker script |

Missing-input incident: the Phase 8 agent first stopped because the extracted source texts existed only on Ram's laptop, not in the cloud workspace. They were staged across and extracted, and the agent resumed. Lesson: files on the laptop are invisible to the cloud workspace until staged.

## Later changes

1. **No AWS account (T4.5).** Ram has no AWS account and wants nothing paid. Options were weighed (university AWS Academy, new-account free plan, LocalStack, Azure for Students). Ram chose LocalStack. The Boto3 adapter gained `endpoint_url` support, a seed script that creates a small account and replays Bitbrains metrics into CloudWatch, a read-only smoke script, and an end-to-end test on a moto server. Docker Hub was unreachable from the cloud workspace, so the LocalStack image itself was not run; the moto server (which LocalStack's EC2 and CloudWatch emulation is built on) was. The report gained a chapter on emulator validation.
2. **Design rules (F23).** Ram's earlier message ("harsh gradients, lucide icons, pure white") turned out to be the start of a 30-point list of what makes a UI look AI-generated, photographed from a notebook. It was first misread as a request to add those things; Ram corrected it ("our UI should not have those"). The dashboard was redesigned from a dark glass and glow look to a flat, warm off-white, ruled, editorial one, with an automated audit script that fails the build on any banned item.
3. **Rupees (F24).** Ram asked for rupees because the project is built in India for India. Storage and the study stay in US dollars; conversion happens once at the API boundary at a configurable rate, shown with Indian digit grouping. The rate in `config.yaml` is a placeholder because no live rate could be looked up.
4. **Cleanup and handover (2026-11-20).** Leftover em dashes removed from the docs, this guide and history written, and everything zipped for the team.

## Verification, in numbers

- pytest: 232 passing. UI audit: 0 problems. Playwright e2e: 11 of 11. Report check: 690 numbers traced.
- `ml.run_all` twice from empty folders: byte-identical except the timing file.
- Moto-server end-to-end: the emulator-seeded account produced the same classes as the simulated one, within 0.015 confidence.

## What was not verified

- The demo on Ram's Windows laptop (the first try failed because the emulator server window had been closed).
- The LocalStack Docker image.
- A real AWS account (deliberately dropped).
- PostgreSQL.
- LightGBM and XGBoost on Windows (they run on Linux; the study works without them).

## Things that went wrong and were fixed (so nobody repeats them)

- Windows git lock files blocked an update until delete permission was granted for the folder; a stray `.git/index.lock` was removed.
- A transfer of the repository by tar refused to overwrite existing spec files; they were overwritten explicitly.
- The first LocalStack demo attempt ran in the same PowerShell window as the emulator after it was stopped, giving "connection refused". Two windows are needed, and `$env:` settings do not carry between them.
- The rupee sign rendered wrongly until the latin-ext font subset was declared.
- A summed-rounding mismatch (Overview and Recommendations differing by one paisa) was fixed by summing the rounded rows.
- The Phase 3 agent's data counts differed from the spec's early estimate because of the `window_start` definition; the code and the spec's explanation now agree (see `CLAUDE.md` section 8).
