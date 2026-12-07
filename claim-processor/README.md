# Claim Processor Dashboard: Capitation & Outreach

A Datadog dashboard and its monitors for the `cmd-claim-processor` Glue job (`service:claim-generator`).
It covers the **Capitation** and **Outreach** pipelines, plus a section for **Rebill** worksheets.
They are built from *CLOS-4360 · cmd-claim-processor telemetry* (32 metrics, 12 log events) and the capitation and outreach requirement sheet.

Every log widget filters on **`@workflow:claim-processing`**. Every monitor is tagged **`workflow:claim-processing`**, and the alert widgets select monitors by that tag.

## Contents

| Path | What it is |
|---|---|
| `dashboard.json` | The dashboard: Run Overview, Files, Payables, Processing Time, Pipeline Health, Deployments, Alerts, Rebill Worksheets |
| `monitors/NN-*.json` | 21 monitors, one per file (7 for Capitation, 7 for Outreach, 7 for Rebill) |
| `monitors/create_all.sh` | Creates all the monitors through the Datadog API |
| `generate.py` | Writes `dashboard.json` and `monitors/`. Edit it, then run `python3 generate.py`, rather than hand-editing the JSON. |

## Install

1. **Monitors first.** The missed-run, availability and alert widgets read from them.
   ```bash
   cp monitors/.env.example monitors/.env   # fill in DD_API_KEY, DD_APP_KEY, DD_NOTIFY (and DD_SITE)
   ./monitors/create_all.sh
   ```
   You can also import one file at a time: Monitors → New Monitor → Import from JSON. Replace `__NOTIFY__` with your alert handles first.
2. **Dashboard.** Dashboards → New Dashboard → ⚙ → Import dashboard JSON → paste `dashboard.json`.
3. **Log facets and measures.** In Log Explorer, create:
   - facets: `@workflow`, `@event.name`, `@attributes.pipeline`, `@attributes.payer`, `@attributes.contract`, `@attributes.status`, `@attributes.failed_stage`, `@attributes.error_type`, `@attributes.reason`;
   - measures: `@attributes.duration_ms`, `@attributes.payables_generated`, `@attributes.files_generated`.

## Filters (template variables)

| Variable | Applies to | Notes |
|---|---|---|
| `Environment` | metrics and logs | `dev`, `qa`, `uat`, `prod` |
| `Pipeline` | metrics (`pipeline` tag), logs (`@attributes.pipeline`) | `capitation`, `outreach`, `rebill` |
| `Payer`, `Contract` | payer-contract metrics and the `PAYER_COUNTS` log | Run-level widgets (duration, status) have no payer, so these filters don't apply to them |
| `Payer-Contract` | Rebill metrics | Rebill tags `payer_contract` as one value |
| `Version` | run widgets | The code version (`version` tag) |
| `Run-ID` | every log widget | Set it to one trace ID to see a single run |
| Date range | everything | The dashboard time picker. Use 2 weeks or more for the per-day charts. |

## How each acceptance criterion is met

| # | Where | How |
|---|---|---|
| 1 | All sections | `Pipeline`, `Payer`, `Contract` filter every metric and log query that carries those tags or attributes |
| 2 | Run Overview | **Runs** table: run ID, pipeline, status, version, duration. **Run timeline**: `scheduled_start` vs actual start (`RUN_STARTED` time), end (`RUN_COMPLETED`/`RUN_FAILED` time), status, version |
| 3 | Files | Generated, placed, *Not placed* (red when ≠ 0), missing after upload, and write errors per pipeline / flow / payer / contract |
| 4 | Payables | **Payables per payer contract, per run** from `PAYER_COUNTS`. Zero rows are sent, so they show as 0 |
| 5 | Run Overview | Per-pipeline daily bars: a **red bar marks a day with no run**. Monitors 01 and 08 check for a start at 1:30 AM PT each day |
| 6 | Processing Time | Run and stage duration per day, stage duration per pipeline / stage / outcome, duration per run |
| 7 | Pipeline Health | Failures split into payable generation, file generation and bucket upload, plus failed runs by stage. The `RUN_FAILED` list opens each log with its trace. Per-run tables have **View run trace / View run logs** links |
| 8 | Deployments | Jenkins deployment history (status, duration, version), Jenkins markers on every timeseries, runs per day by version, version used by each run |
| 9 | Alerts | Open alerts per pipeline. Monitors group by `payer` and `contract` (or `payer_contract`), so each alert lists them |
| 10 | All | Only counts, durations, statuses, payer/contract codes, run IDs and versions are shown. Log lists pick their columns, so no message text, file names or exception-report links appear |
| 11 | See checklist below | |

## Test checklist (criteria 10 and 11)

Run the known test runs in `dev`, set `Run-ID` to each run's trace ID, and check:

- [ ] Run status, start, end, duration and version match the run.
- [ ] Files generated and placed per payer contract match the bucket contents.
- [ ] Payables per payer contract match the run's output, and contracts with none show 0.
- [ ] Stage durations add up to roughly the run duration.
- [ ] A forced failure shows under the right component and stage, and its trace link opens.
- [ ] A Jenkins deploy appears as a marker and in the deployment history, and later runs show the new version.
- [ ] Search every widget for the test run's known member values (names, IDs, DOBs). None appear.

## Assumptions to verify

- **Workflow tag on metrics.** Log widgets filter on `@workflow:claim-processing`. Metric widgets filter on `service:claim-generator` only, because the catalog does not list a `workflow` tag on metrics. If the metrics carry it, add it to `MF`, `MFP` and `MFR` in `generate.py`.
- **Outreach `pipeline` value.** It is assumed to be `outreach` (constant `OUT_P`). The event export only shows `capitation` and `rebill` so far. The catalog calls the pipeline Decline/Outreach, so the real value may be something like `decline_outreach`.
- **Event name attribute.** It is assumed to be `@event.name` (constant `EV`), as in the H3C dashboard.
- **Run ID.** The run ID is the trace ID (one trace per Glue run). If the job logs a run ID attribute, change `RUN`.
- **Run summary in one row.** `RUN_COMPLETED` has `status` and `duration_ms` but not `scheduled_start`, so the scheduled start is on the separate timeline list. Adding `scheduled_start`, `started_at` and a `start_delay_ms` measure to `RUN_COMPLETED` and `RUN_FAILED` would put the whole run on one row and allow a lateness chart. `RUN_FAILED` has no `status`, so failed runs don't appear in the **Runs** table. They appear in the timeline and in Pipeline Health.
- **Contracts with zero payables.** A payer with no payables is sent as `contract = NONE`, 0. A specific contract that had no payables in a run is only shown as 0 if the job sends it with a 0.
- **Tag values the catalog doesn't list:**
  - `stage` values;
  - `outcome:error` on call durations;
  - histograms assumed to be sent as distributions (`avg:` / `max:` / `p95:` / `count:`), as in the H3C dashboard.
- **Missed runs.** The bars count runs per UTC day, which is fine for a 12:30 AM PT run. The 1:30 AM PT monitors give the run 1 hour.
- **Jenkins.** The markers need the Datadog Jenkins plugin, with tags `service:claim-generator`, `env:<env>` and `version:<build>` on the deploy job. The history needs CI Visibility, and the pipeline name is assumed to match `*claim*processor*`.
- **Monitor settings.**
  - Monitors use `env:dev`, names start with `[Dev][Claims]`, and tags include `team:incident-response`.
  - The 60-minute run-duration threshold is a placeholder.
  - Links point to `app.datadoghq.com`. Change `DD_APP` in `generate.py` if you use another site.
