# H3C Inbound Dashboard

Datadog dashboard and monitors for the H3C inbound pipeline (sets CCA, GVH, EPC).
They are built from the H3C Telemetry Catalog and the H3C Datadog Signals Guide.

## Contents

| Path | What it is |
|---|---|
| `dashboard.json` | Dashboard with 11 sections: daily set status, file activity, record counts, incremental trend, data quality, layout changes, storage, exceptions, pipeline health, deployments and alerts |
| `monitors/NN-*.json` | 21 monitors, one per file |
| `monitors/create_all.sh` | Creates all the monitors through the Datadog API |

## Install

1. **Monitors first.** The set-status and alert widgets read from them.
   - One at a time: Monitors → New Monitor → Import from JSON, then paste one file.
     First replace `__NOTIFY__` in its `message` with your alert handles, for example
     `@webhook-<your-webhook> @someone@example.com`.
   - All at once:
     ```bash
     cp monitors/.env.example monitors/.env   # fill in DD_API_KEY, DD_APP_KEY, DD_NOTIFY (and DD_SITE)
     ./monitors/create_all.sh
     ```
     `monitors/.env` is git-ignored. You can also `export` the variables instead.
2. **Dashboard.** Dashboards → New Dashboard → ⚙ → Import dashboard JSON → paste `dashboard.json`.
3. **Log facets.** In Log Explorer, create facets for `@attributes.clnx.set`,
   `@attributes.clnx.set.state`, `@attributes.clnx.file.category` and
   `@attributes.clnx.status`. Log widgets need these to group results.

## Template variables

| Variable | Applies to | Values |
|---|---|---|
| `Environment` | metrics and logs | `dev` (telemetry is only on in dev today), `qa`, `uat`, `prod` |
| `Payer` | metrics | `cca`, `gvh`, `epc` (metric tag values are lowercase) |
| `Set-Logs` | logs | `CCA`, `GVH`, `EPC` |
| `Version`, `Trace-ID`, `File-ID` | logs | `File-ID` example: `CCA-ROSTER-*` |

## Assumptions to verify

- **TG3 transaction → HealthLake metrics** are assumed to mirror TG2 (`ecm.health_lake_glue_job.transaction.*`).
- **Tag values the catalog cut off:**
  - `status:failed` on `*.job.runs`;
  - the HealthLake `outcome` values `skipped` and `failed`;
  - `result:changed` on `files.layout_checked`.
- **"Unaccounted" formulas** for Assessment, Transaction, Salesforce and HealthLake assume read = loaded + failed (+ skipped). Only roster has a real `records.unaccounted` metric.
- **Monitor settings:**
  - environment is `env:dev`, names start with `[Dev]`, tags include `team:incident-response`;
  - the 3:00 PM cut-off runs daily at 15:00 `America/Los_Angeles` and counts the last 24 hours;
  - alert recipients come from `DD_NOTIFY` (the `__NOTIFY__` placeholder), so no addresses are committed.
- **Deployment history and markers** need one Datadog event per deploy, tagged `deployment`, `env`, `service` and `version`.
