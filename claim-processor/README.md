# Claim Processor: Capitation & Outreach Operations

A Datadog dashboard and its monitors for the `cmd-claim-processor` job (`service:claim-generator`).
It covers the **Capitation** and **Outreach** (`decline_outreach`) daily runs, with **Rebill** worksheets near the end.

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
| `monitors/NN-*.json` | 21 monitors, one per file (7 for Capitation, 7 for Outreach, 7 for Rebill) |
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
| 9 · Rebill Worksheets | Worksheet rows → replacement claims per payer contract, held rows, worksheet checks |
| 10 · Deployments | Code version per environment, runs per version, Jenkins deployment history, version used by each run |
| 11 · Open Alerts | Open alerts for Capitation, Outreach and Rebill |
| 12 · Activity Log | Recent run, missing-file and worksheet events (counts only) |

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
4. **Saved views.** The JSON includes one saved view per pipeline (Capitation, Outreach, Rebill). If the import drops them, create them in the UI: select the pipeline, then Saved views → Save selections as view.

## Filters

| Variable | Applies to |
|---|---|
| `Environment`, `Version` | everything |
| `Pipeline` | metrics (`pipeline`) and logs (`@attributes.pipeline`): `capitation`, `decline_outreach`, `rebill` |
| `Payer`, `Contract` | payer-contract metrics and the `PAYER_COUNTS` log (run-level widgets have no payer) |
| `Payer-Contract` | Rebill only (`payer_contract`) |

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
| 5 | 1 · Summary: the runs-per-day chart (red bar = no run). Monitors 01 and 08 check for a start at 1:30 AM PT. |
| 6 | 7 · Processing Time |
| 7 | 8 · Pipeline Health: failures by component and by stage. The failed-run list and the run-table links open each run's trace and logs. |
| 8 | 10 · Deployments: Jenkins history and markers on every chart; runs per version |
| 9 | 11 · Open Alerts: monitors group by payer and contract, so each alert names them |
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
  - The deployment history needs CI Visibility; the pipeline name is assumed to match `*claim*processor*`.
- **Monitors.**
  - They use `env:dev`, names start with `[Dev][Claims]`, and the 60-minute run-duration threshold is a placeholder.
  - Links use `app.datadoghq.com`. Change `DD_APP` for another site.
