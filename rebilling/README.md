# Claim Processor: GVHC HPSJ Rebilling Operations

A Datadog dashboard and its alerts for **rebill files** handled by the `cmd-claim-processor` job (`service:claim-generator`, `pipeline:rebill`).

Sources:
- *CLOS-4360 · cmd-claim-processor telemetry*;
- the rebilling requirement sheet and its acceptance criteria;
- the team's *Datadog Dashboard Guidelines*.

It is laid out like the Capitation & Outreach dashboard in [`../claim-processor`](../claim-processor): unnumbered groups, each widget shown once. The Summary tiles are the one deliberate repeat, because they are the headline numbers.

**Filters on every query:**
- Metric widgets: `workflow:claim-processing` and `pipeline:rebill`.
- Log widgets: `@workflow:claim-processing` and `@attributes.pipeline:rebill`.

## Contents

| Path | What it is |
|---|---|
| `dashboard.json` | The dashboard (import this) |
| `monitors/NN-*.json` | 6 alerts, one per file, named `[DEV] GVHC HPSJ Rebilling : <alert name>` |
| `monitors/create_all.sh` | Creates all the alerts through the Datadog API |
| `generate.py` | Writes `dashboard.json` and `monitors/`. Edit it, then run `python3 generate.py`. Don't hand-edit the JSON. |

## Layout (follows the file's flow)

| Group | Shows | AC |
|---|---|---|
| Summary | Files received, completed, failed; claims generated; records held; records unaccounted; files over time by outcome | |
| File Activity | Each file's ID, name, who placed it (type), when, trigger and size; status, code version and duration per file; files by how they were placed; duplicate files | 1 |
| Claims | Per file: records in file, claims generated, records held, and **Unaccounted** in red, with a link to the exception report. Per payer contract: the same plus claims placed for pickup | 2 |
| Exceptions: Held Records | Held records per file by reason (including **duplicate claim in file**), by reason in total and over time; the exception-report link for each file | 3 |
| Repeat Rebills | Claims rebilled again, per file and over time | 4 |
| Processing Time | File and stage duration over time, stage duration table, wait from upload to pickup | 5 |
| Pipeline Health | Failures by component (layout check, HealthCloud, HealthLake, claim placement, exception report, failed files). Failed files with stage and error, with links to the file's trace and logs. Failures by stage, failed calls by dependency, response times, server health | 6 |
| Deployments | Code version per environment, files per version with Jenkins markers, Jenkins deployment history | 7 |
| Open Alerts | Open rebilling alerts; each names its file and reason | 8 |

**File ID.** A file's ID is its trace ID (one run per file). Every per-file table groups by it and has links:
- **Open this file's trace**;
- **Open this file's logs**;
- **Open the exception report link**, which opens the file's `RECORDS_HELD` log, where the report link is.

## Alerts (failures and critical conditions only)

| # | Alert | Priority | Fires when | Names | AC |
|---|---|---|---|---|---|
| 01 | File processing failed at stage | P1 | A `RUN_FAILED` log | file ID and failed stage | 6, 8 |
| 02 | P1: Records unaccounted in file | P1 | A `RECORDS_UNACCOUNTED` log | file ID | 2, 8 |
| 03 | File layout check failed | P1 | A `LAYOUT_CHECK_FAILED` log | file ID and reason | 6, 8 |
| 04 | HealthCloud or HealthLake unavailable during verification | P1 | `verification.unavailable` | source | 6 |
| 05 | Replacement claims could not be placed | P1 | `claims.write_failed` | payer contract | 6 |
| 06 | Exception report not stored | P2 | `exception_report.failed` | | 3 |

**Not alerted:** records held, duplicate files and repeat rebills are business exceptions, so they show on the dashboard (yellow) instead of alerting.

**Notifications:** every alert notifies `@webhook-Clinnexus-Dev-Alerts` (Google Chat) and is tagged `workflow:claim-processing`, `env:dev`, `pipeline:rebill`, a `check:` tag and an `ac:` tag. The Jenkins deployment-failed alert lives with the Capitation & Outreach alerts, because one Jenkins job deploys all pipelines.

## Install

1. **Alerts:**
   ```bash
   cp monitors/.env.example monitors/.env   # fill in DD_API_KEY, DD_APP_KEY (and DD_SITE)
   ./monitors/create_all.sh
   ```
2. **Dashboard.** Dashboards → New Dashboard → ⚙ → Import dashboard JSON → paste `dashboard.json`.
3. **Log facets and measures.** In Log Explorer, create:
   - facets: `@workflow`, `@event.name`, `@attributes.pipeline`, `@attributes.status`, `@attributes.failed_stage`, `@attributes.reason`, `@attributes.file_name`, `@attributes.placed_by_type`;
   - measures: `@attributes.duration_ms`, `@attributes.records_in_file`, `@attributes.claims_generated`, `@attributes.records_held`, `@attributes.records`, and one per `@attributes.held_<reason>`.

## Test checklist (criteria 9 and 10)

- [ ] For each known test file, records in file, claims generated, records held, status and version match the file.
- [ ] Unaccounted is 0 for a clean file and red for a file with a known gap.
- [ ] Held reasons, including duplicate claims in a file, match the exception report.
- [ ] A file with claims rebilled in an earlier month shows its repeat-rebill count.
- [ ] A forced failure shows against its stage and component, and its trace and log links open.
- [ ] Search every widget for the test files' known member values. None appear.

## Assumptions to verify

- **File ID** is the trace ID. Only `FILE_RECEIVED` and `FILE_DUPLICATE` carry `file_name`. To name the file itself in every table and alert, add `file_name` to `FILE_COMPLETED`, `RECORDS_HELD`, `REPEAT_REBILL`, `RUN_FAILED`, `LAYOUT_CHECK_FAILED` and `RECORDS_UNACCOUNTED`.
- **One row per file in File Activity.** `FILE_RECEIVED` has who placed the file and when. `RUN_COMPLETED` has the status and duration. Adding `placed_by_type`, `placed_at` and `duration_ms` to `FILE_COMPLETED` would put the whole file on one row.
- **Who placed it.** The telemetry sends `placed_by_type` (for example user or system), not a person's name.
- **File names and the exception report.** File names are assumed to hold no member data; check them. The exception-report link is shown, not the report. The report itself does contain member data and stays behind its storage access controls.
- **Held reasons per file** come from `held_<reason>` fields on `RECORDS_HELD`. The names are assumed to be `held_authorization`, `held_time_tracker`, `held_member_not_found`, `held_duplicate_claim_in_file`, `held_already_generated`, `held_charges`, `held_field_validation` and `held_not_processed` (list `HELD` in `generate.py`). The metric `records.held` by `reason` is used for totals.
- **HealthLake.** The telemetry reports `verification.unavailable` with `source` = `healthcloud` or `ctt`. The dashboard assumes `ctt` is the HealthLake-side check. Confirm, or add a `healthlake` source.
- **Verification response times** use metrics assumed to be named `verification_<check>_duration` (list `CHECKS` in `generate.py`).
- **Server health** uses AWS Glue integration metrics (`aws.glue.glue_driver_jvm_heap_usage`, `aws.glue.glue_all_system_cpu_system_load`) with `jobname:cmd-claim-processor*`. It needs the AWS integration and Glue job metrics turned on.
- **Jenkins:** deployment markers and history read Jenkins events tagged `service:claim-generator`.
- **Alerts:** log alerts group by `trace_id`. If Datadog won't group by it, switch `FILE` to the file ID attribute your logs carry.
