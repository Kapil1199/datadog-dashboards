# Claim Processor: Capitation & Outreach Operations

A Datadog dashboard and its monitors for the `cmd-claim-processor` job (`service:claim-generator`).
It covers the **Capitation** and **Outreach** (`decline_outreach`) daily runs only.
The same job also runs Rebill. Every query excludes it (`!pipeline:rebill` on metrics, `-@attributes.pipeline:rebill` on logs).

Sources:
- *CLOS-4360 · cmd-claim-processor telemetry* (32 metrics, 12 log events);
- the capitation and outreach requirement sheet;
- the team's *Datadog Dashboard Guidelines*;
- the *H3C Inbound Pipeline: Operations* dashboard, used as the reference for layout and style.

**Workflow filter:**
- Metric widgets and metric monitors filter on the tag `workflow:claim-processing`.
- Log widgets and log monitors filter on `@workflow:claim-processing`.
- Every monitor is tagged `workflow:claim-processing`, and the alert widgets select monitors by that tag.

## Contents

| Path | What it is |
|---|---|
| `dashboard.json` | The dashboard (import this) |
| `monitors/NN-*.json` | 16 alerts, one per file, named `[DEV] Capitation & Outreach : <alert name>` (see **Alerts** below) |
| `monitors/create_all.sh` | Creates all the monitors through the Datadog API |
| `generate.py` | Writes `dashboard.json` and `monitors/`. Edit it, then run `python3 generate.py`. Don't hand-edit the JSON. |

## Layout (follows the pipeline flow)

| Group | Shows |
|---|---|
| 1 · Summary | Headline tiles. Runs per day, with a red bar for a day with no run. Runs needing attention, run duration and payables per run. |
| 2 · Daily Runs | Runs by status per pipeline. Each run with its ID, status, code version and duration. Actual vs scheduled start, and end time. Missed-run checks. |
| 3 · Records Retrieved from HealthCloud | Records retrieved per source; HealthCloud connection failures |
| 4 · Business Validation Exceptions | Records skipped by rule per payer contract (yellow); records failed (red) |
| 5 · Payables | Payables per payer contract, per run and in total, with zero shown as 0 |
| 6 · Claim Files | Generated vs placed in the bucket per payer contract; mismatches in red |
| 7 · Processing Time | Run and stage duration, duration per run, time per external call |
| 8 · Pipeline Health | Failures by component (payable generation, file generation, bucket upload), failed runs by stage, server and database availability, failed-run list |
| 9 · Deployments | Code version per environment, runs per version, Jenkins deployment history, version used by each run |
| 10 · Open Alerts | Open alerts for Capitation and Outreach |
| 11 · Activity Log | Recent run and missing-file events (counts only) |

## Install

1. **Monitors first.** The missed-run, availability and alert widgets read from them.
   ```bash
   cp monitors/.env.example monitors/.env   # fill in DD_API_KEY, DD_APP_KEY, DD_NOTIFY (and DD_SITE)
   ./monitors/create_all.sh
   ```
2. **Dashboard.** Dashboards → New Dashboard → ⚙ → Import dashboard JSON → paste `dashboard.json`.
   Import into a copy first. Then check for N/A, zeros and colors with a time range that covers a real run.
3. **Log facets and measures.** In Log Explorer, create:
   - facets: `@workflow`, `@event.name`, `@attributes.pipeline`, `@attributes.payer`, `@attributes.contract`, `@attributes.status`, `@attributes.failed_stage`, `@attributes.error_type`;
   - measures: `@attributes.duration_ms`, `@attributes.payables_generated`, `@attributes.files_generated`.
4. **Saved views.** The JSON includes one saved view per pipeline (Capitation, Outreach). If the import drops them, create them in the UI: select the pipeline, then Saved views → Save selections as view.

## Alerts

| # | Alert | Priority | Fires when | Serves |
|---|---|---|---|---|
| 01, 03 | Capitation / Outreach run did not start by 1:30 AM PT | P1 | No `RUN_STARTED` in the 2 hours before 1:30 AM PT (checked daily) | AC 5, Run overview |
| 02, 04 | Capitation / Outreach run did not finish by 2:30 AM PT | P1 | No `RUN_COMPLETED` or `RUN_FAILED` in the 2 hours before 2:30 AM PT (checked daily) | AC 2, Run overview |
| 05 | Run failed - pipeline at stage | P1 | A failed run, by pipeline and stage | AC 7, Pipeline health |
| 06 | Run completed with errors - pipeline | P2 | A run ends `completed_with_errors` | AC 2 |
| 07 | Run took longer than 60 minutes - pipeline | P3 | Run duration over 60 minutes | AC 6, Processing time |
| 08 | Claim files missing from the bucket - pipeline payer contract | P1 | The placement check finds files missing after upload | AC 3, Files |
| 09 | Claim files generated and placed do not match - pipeline payer contract | P2 | Generated − placed > 0 over the last day (15-minute evaluation delay) | AC 3, Files |
| 10 | Claim files could not be written - pipeline payer contract | P1 | File generation errors | AC 7 |
| 11 | Records failed during payable generation - pipeline | P2 | Records failed, by kind | AC 7 |
| 12 | No payables generated - pipeline | P3 | A pipeline's runs in the last day generated 0 payables | AC 4, Payables |
| 13 | Bucket upload failures - pipeline | P2 | Failed bucket uploads in the last hour | AC 7, Pipeline health |
| 14 | HealthCloud unavailable - pipeline | P2 | Failed HealthCloud sign-in, query or update calls in the last hour | Pipeline health (availability) |
| 15 | Database unavailable - pipeline | P2 | Failed database read, write or query calls in the last hour | Pipeline health (availability) |
| 16 | Jenkins deployment failed | P2 | A Jenkins event for `service:claim-generator` with status error | AC 8, Deployments |

Every alert is tagged:
- `workflow:claim-processing`, `env:dev`, `service:claim-generator`, `team:incident-response`;
- its pipeline(s);
- a `check:` tag (the dashboard's missed-run and availability widgets select on it);
- an `ac:` tag naming the acceptance criterion it serves.

Messages say what happened, which pipeline / payer / contract it is about, where to look on the dashboard and what to do. `__NOTIFY__` is replaced with `DD_NOTIFY` by `create_all.sh`. When importing one at a time, replace it by hand.

## Filters

| Variable | Applies to |
|---|---|
| `Environment`, `Version` | everything |
| `Pipeline` | metrics (`pipeline`) and logs (`@attributes.pipeline`): `capitation`, `decline_outreach` |
| `Payer`, `Contract` | payer-contract metrics and the `PAYER_COUNTS` log (run-level widgets have no payer) |

To see one run, click its row in a run table and choose **Open this run's trace** or **Open this run's logs**.

## Where the dashboard departs from the guidelines

- **Payable tables show 0, not blank.** Acceptance criterion 4 requires contracts with no payables to show 0, so those tables don't hide zeros. Everywhere else, a blank cell in a table means none.
- **Runs per day uses daily bars** (`.rollup(sum, 86400)`), not hourly. A day with no run can only be marked on a daily bar.
- **Stage, reason and payer-contract values become rows, not columns.** The telemetry catalog doesn't list their values, so they can't be fixed columns. The known values (pipeline, status, source, kind, skip reason) are columns.

## How each acceptance criterion is met

| # | Where |
|---|---|
| 1 | The `Pipeline`, `Payer` and `Contract` filters apply to every query that carries those tags or attributes |
| 2 | 2 · Daily Runs: the runs table (ID, pipeline, status, version, duration) and the start and end lists (scheduled vs actual start, end) |
| 3 | 6 · Claim Files: generated and placed per payer contract, with *Not placed* in red when they differ |
| 4 | 5 · Payables: per payer contract per run, with zeros shown as 0 |
| 5 | 1 · Summary: the runs-per-day chart (red bar = no run). Alerts 01 and 03 check for a start at 1:30 AM PT. |
| 6 | 7 · Processing Time |
| 7 | 8 · Pipeline Health: failures by component and by stage. The failed-run list and the run-table links open each run's trace and logs. |
| 8 | 9 · Deployments: Jenkins history and markers on every chart; runs per version |
| 9 | 10 · Open Alerts: alerts group by pipeline (and payer and contract where the metric has them), so each alert names them |
| 10 | Every widget shows counts, durations, statuses, codes, run IDs and versions only. Log lists pick their columns explicitly. |
| 11 | Test checklist below |

## Test checklist (criteria 10 and 11)

- [ ] Each known test run's status, start, end, duration and version match.
- [ ] Files generated and placed per payer contract match the bucket.
- [ ] Payables per payer contract match, and contracts with none show 0.
- [ ] A forced failure shows under the right component and stage, and its trace link opens.
- [ ] A Jenkins deploy shows as a marker and in the history, and later runs show the new version.
- [ ] Search every widget for the test run's known member values. None appear.

## Assumptions to verify

- **Workflow tag.** Metrics are assumed to carry `workflow:claim-processing` (as H3C metrics carry `workflow:h3c-inbound-processing`). Logs are assumed to carry the `@workflow:claim-processing` attribute. If either is missing, the matching widgets will be empty. Change `MWF` or `LWF` in `generate.py`.
- **Event name and run ID.** The event name is in `@event.name`, and the run ID is `trace_id` (one trace per run).
- **Tag values.** `source:decline` / `source:outreach`, the `stage` values, `outcome:error` on call durations, and histograms sent as distributions are all taken from the catalog's wording.
- **Rows missing from the run table.**
  - `RUN_FAILED` has no `status` or `duration_ms`, so failed runs are not in the runs table. They are in the run-ends list and in Pipeline Health.
  - `RUN_COMPLETED` has no `scheduled_start`, so the start comparison is a separate list.
- **Contracts with zero payables.** A payer with no payables is sent as contract `NONE`, 0. A specific contract shows 0 only if the job sends it.
- **Jenkins.**
  - Markers need the Datadog Jenkins plugin, with `service:claim-generator`, `env` and `version` tags on the deploy job.
  - The deployment history lists the same Jenkins events.
- **Monitors.**
  - They use `env:dev` and names start with `[DEV] Capitation & Outreach : `. The 60-minute run-duration threshold and the 1:30 / 2:30 AM PT check times are placeholders.
  - The Jenkins alert assumes Jenkins events carry `service:claim-generator` and report failures as `status:error`.
  - Links use `app.datadoghq.com`. Change `DD_APP` for another site.
