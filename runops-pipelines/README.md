# RunOps: Pipeline Health

One small dashboard for RunOps to spot and flag failures in every pipeline: green is fine, red
needs flagging.

## Layout

A one-line note, then one group per pipeline. Each group has:

- **Alerts firing**: count of the pipeline's monitors by state.
- **Failed tile(s)**: green at 0, red above 0, using the pipeline's own failure signal.
- **Alerts to flag**: the pipeline's monitors, red first.

| Group | Monitors shown | Failed tile |
|---|---|---|
| H3C (CCA, GVH, EPC) | `workflow:h3c-inbound-processing` | logs `@attributes.clnx.status:FAILED` or `sftp_ingestion.failed` |
| CCAH | `workflow:mif-ccah-data-processing-pipeline` | logs `JOB_FAILED` / `FILE_FAILED` |
| GVHC | `workflow:mif-gvhc-data-processing-pipeline` | logs `JOB_FAILED` / `FILE_FAILED` |
| CCAH HealthNet (monthly file) | `workflow:ecm-healthnet-data-processing-pipeline` | logs `JOB_FAILED` / `FILE_FAILED` / `ALL_FILES_FAILED` |
| SF-HL sync | `workflow:salesforce-healthlake-sync` (none exist yet) | logs `PIPELINE_COMPLETED` with status `FAILED` |
| Capitation & Outreach | `workflow:claim-processing`, not `pipeline:rebill` | metric `ecm.cmd_claim_processor_glue_job.failures` per pipeline |
| GVHC HPSJ Rebilling | `workflow:claim-processing` and `pipeline:rebill` | logs `RUN_FAILED` for `pipeline:rebill` |

Tags and failure signals come from each pipeline's own dashboard and monitors
(`h3c-inbound/`, `ccah-gvhc-inbound/`, `ccah-healthnet-inbound/`, `claim-processor/`,
`rebilling/`, and the SF-HL dashboard).

## Install

Import the monitors of each pipeline first, then: Dashboards → New Dashboard → ⚙ →
Import dashboard JSON → paste `dashboard.json`.

## Change it

Edit `PIPELINES` in `generate.py` and run `python3 runops-pipelines/generate.py`.

## Check before use

- SF-HL has no monitors yet, so its alert widgets stay empty; only its failed tile works.
- Capitation & Outreach uses the monitor search `NOT tag:"pipeline:rebill"`. If the widget
  shows rebilling alerts or nothing, change the search in `PIPELINES`.
