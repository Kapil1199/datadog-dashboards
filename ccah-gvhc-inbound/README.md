# CCAH / GVHC Inbound Pipeline

Datadog dashboard and monitors for the CCAH and GVHC inbound member-file pipelines, built from
*FTR: CCAH and GVHC Inbound Pipeline Observability* (`clinnexus-common-observability` 0.1.1) and checked
against what Datadog showed in dev.

| Path | What it is |
|---|---|
| `dashboard-ccah.json`, `dashboard-gvhc.json` | One dashboard per pipeline, written for the RunOps team in plain language and laid out like the H3C operations dashboard. Two intro notes come first, then these groups in the order the data flows: Pipeline Overview, Needs Attention, Step 1–2: Files from the Partner, Step 3: Records Cleaned and Checked, Step 4a: HealthCloud (Salesforce), Step 4b: HealthLake, Retry of Failed Files (a separate process that retries files that failed the whole pipeline; left out of the pipeline numbers), Step Health, Troubleshooting. Value text uses Datadog's standard red (failure), yellow (business exception) and green (OK). The two dashboards differ only in the workflow value. |
| `monitors/NN-<ccah\|gvhc>-*.json` | 15 monitors per feed (30 files): the alerts the requirements and acceptance criteria ask for, plus failures, named `[DEV] CCAH : <alert>` / `[DEV] GVHC : <alert>`, mapped to the requirement sections and acceptance criteria |
| `monitors/create_all.sh` | Creates all monitors through the API (needs API keys; otherwise import them one by one) |
| `catalog.json` | Machine-readable catalog: components, event names, levels, error codes and metrics |

## Install

1. **Monitors first**, because the Alerts and availability widgets list them.
   For each file in `monitors/`: Monitors → New Monitor → Import from JSON. Paste the file. Every alert already notifies
   the Google Chat webhook `@webhook-Clinnexus-Dev-Alerts` (Integrations → Webhooks must have a webhook with that exact name).
   With API keys, `monitors/create_all.sh` does all of them; see `monitors/.env.example`.
2. **Dashboards.** For each of `dashboard-ccah.json` and `dashboard-gvhc.json`: Dashboards → New Dashboard → ⚙ →
   Import dashboard JSON → paste the file.
3. **Facets.** Log widgets group by `@workflow`, `@member_type`, `@component`, `@event_name`, `@operation`,
   `@error_code` and `@error_type`; runs are counted by `trace_id`. The operation-time table also needs `@duration_ms` as a
   **measure** (numeric facet). Create any that are missing from a log's side panel (⚙ → Create facet).

## Template variables

The workflow is fixed in every widget: `@workflow:<workflow>` on logs, `workflow:<workflow>` on metrics.

| Variable | Logs | Metrics | Values |
|---|---|---|---|
| `Environment` | `$Environment` (`env:<value>`) | `$Environment` (`env:<value>`) | `dev` (default), `qa`, `uat`, `prod` |
| `Version` | `version:<value>` | `version:<value>` | software version; applies to every widget (default `*` = all versions) |
| `Trace-ID` | `trace_id:<value>` | — | one run (one trace); used by the "Full history of one run" widget only |

## Assumptions to verify

- **Time range:** the dashboard opens on the past 1 month (`default_timeframe`). No widget has its own
  time range, so every widget follows the time picker. "Files received" turns red when no file arrived in the
  selected range; for the 35-day threshold, select 35 days or more.
- **Metric names use underscores** (`ecm.download_lambda_function.executions`), confirmed in Datadog.
- **Metric tags** `env` and `workflow` exist on every `ecm.*` metric (the FTR says every point carries `workflow`).
- **Feed** = workflow, split by `member_type`. Most dev logs have no `member_type` (runs started outside the
  state machines), so those rows show N/A.
- **File status** comes from step events: Received = download `FILE_PROCESSED`, File failed = `FILE_FAILED`,
  Skipped = `FILE_SKIPPED`, Run failed = a `JOB_FAILED` for the run's `trace_id`. The consolidator logs no
  success event.
- **Record counts are per run** (metric totals), not per file: per-file row-count fields are not confirmed.
- **Storage:** Saved to S3 = other-documents `FILE_TRANSFER`; Copied to HealthCloud = `salesforce.route` lines.
- **File name** = `@attributes.log_filename` on download `FILE_PROCESSED` logs. The `version` column is empty until
  a version tag exists.
- **Deployments** need a `version` tag and one Datadog event per deploy tagged `deployment`, `env`, `service`, `version`.
- **35-day threshold.** Datadog monitor windows stop at about 30 days (metric) and 2 days (log), so the
  *Feed overdue* monitor alerts when `ecm.download_lambda_function.files_processed` has sent no data for 35 days
  (`no_data_timeframe` 50400 minutes). This works only if the metric is sent when files are saved, not as a 0 on
  empty runs.
- **No member data in alerts.** Log samples are off in every monitor, and alerts group only by component and error code.

## How the two pipelines differ

They emit the same components, metric names, span trees and event names. Only these differ:

| Field | CCAH | GVHC |
|---|---|---|
| `workflow` | `mif-ccah-data-processing-pipeline` | `mif-gvhc-data-processing-pipeline` |
| `member_type` | `ccah_new`, `ccah_eligible`, `ccah_enrolled` | `gvhc_new`, `gvhc_eligible`, `gvhc_enrolled` |
| State machine / root span | `ccah-{new,eligible,enrolled}-member-pipeline` | `gvhc-ccah-{new,eligible,enrolled}-member-pipeline` |

The download and validate Lambdas are shared and set `workflow` per invocation.
`member_type` is absent on Airflow runs and on the other-documents Lambda.
A few events only GVHC emits are marked below.

## Log conventions

- Confirmed in Datadog: `@component`, `@event_name`, `@error_code` and `@error_type` are top-level attributes.
- `error_type` values seen: `internal`, `dependency`, `validation`; WARN lines have none.

- `event_name` is one of the shared pipeline event names, plus the library's `OPERATION_COMPLETED`
  (DEBUG) and `OPERATION_FAILED` (ERROR, `error_code:OPERATION_FAILED`) on every component.
- WARN / ERROR / CRITICAL lines carry `error_code` and `error_type`, plus `exception` when logged in an
  `except` block. Filter monitors on `error_code`.
- INFO / DEBUG lines keep their detail in the message text.
  The download and other-documents Lambdas start it with the name, for example `INFO: TRANSFER_SUCCESS`.
- IDs on logs: `execution_id` (Lambda request ID or Glue `JOB_RUN_ID`), `correlation_id` / `pipeline_run_id`,
  and `state_machine_name`. The other-documents Lambda also adds `file_id`.

## Events by component

The log level is Datadog's `status`. Codes are ERROR unless a level is shown.

### `download-lambda-function` (step 1, metrics `ecm.download-lambda-function.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | DEBUG / INFO | — |
| `JOB_CONFIG` | INFO / ERROR | `ARCHIVE_PATH_MISSING` |
| `JOB_PROGRESS` | DEBUG | — |
| `JOB_FAILED` | INFO / ERROR | `LAMBDA_FAILED` |
| `RETRY` | WARN | `RETRY_ATTEMPT` (WARN) |
| `FILES_DISCOVERED` | DEBUG / INFO / ERROR | `LISTING_FAILED`, `LISTING_TIMEOUT` |
| `FILE_SKIPPED` | DEBUG / INFO | — |
| `FILE_PROCESSING` | DEBUG | — |
| `FILE_PROCESSED` | INFO | — |
| `FILE_FAILED` | ERROR | `FILE_PROCESSING_FAILED`, `RETRIEVAL_FAILED`, `TRANSFER_INITIATION_FAILED` |
| `FILE_TRANSFER` | INFO | — |
| `FILE_ARCHIVED` | ERROR | `ARCHIVE_FAILED`, `ARCHIVE_PATH_CREATION_FAILED` |
| `SFTP_CONNECTION` | INFO / ERROR | `PRIVATE_KEY_LOAD_FAILED`, `SFTP_CLIENT_FAILED`, `SFTP_CONNECT_FAILED`, `SFTP_CREDENTIALS_MISSING`, `SFTP_PASSWORD_MISSING`, `SFTP_PRIVATE_KEY_MISSING` |
| `PIPELINE_METADATA` | INFO / ERROR | `XCOM_METADATA_UPLOAD_FAILED` |
| `AUDIT_RECORD` | WARN / ERROR | `DB_PUT_FAILED`, `DB_STATUS_UPDATE_FAILED`, `DB_UPDATE_FAILED`, `DB_UPDATE_FAILED_AFTER_ARCHIVE_FAILURE`, `DUPLICATE_TRANSFER_ID` (WARN) |
| `NOTIFICATION` | DEBUG / INFO / WARN / ERROR | `NOTIFICATION_FAILED`, `NOTIFICATION_SKIPPED` (WARN) |

### `validation-lambda-function` (step 2, metrics `ecm.validation-lambda-function.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | INFO | — |
| `JOB_FAILED` | ERROR | `VALIDATOR_FAILED` |
| `VALIDATION` | INFO / WARN / ERROR | `NO_FILES_FOUND` (WARN), `NO_MATCHED_FILES` (WARN), `S3_FILES_MISSING`, `S3_FILE_MISSING` |
| `PIPELINE_METADATA` *(seen in Datadog; FTR Section 3 trace fallback)* | WARN | `TRACE_CONTEXT_MISSING` (WARN) |

### `raw-to-normalized-glue-job` (step 3, metrics `ecm.raw-to-normalized-glue-job.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | INFO | — |
| `JOB_CONFIG` | DEBUG / INFO | — |
| `JOB_PROGRESS` | INFO | — |
| `JOB_COMPLETED` | INFO / WARN | `ALL_FILES_FAILED` (WARN) |
| `JOB_FAILED` | ERROR | `AWS_CLIENTS_INIT_FAILED`, `JOB_FAILED`, `SPARK_CONTEXT_INIT_FAILED` |
| `FILES_DISCOVERED` | DEBUG / INFO / ERROR | `LANDING_SCAN_FAILED`, `S3_INPUT_PATH_PARSE_FAILED` |
| `FILE_SKIPPED` *(GVHC only)* | WARN | `UNSUPPORTED_FILE_EXTENSION` (WARN) |
| `FILE_PROCESSING` | DEBUG / INFO | — |
| `FILE_PROCESSED` | INFO | — |
| `FILE_FAILED` | ERROR | `FILE_PROCESSING_FAILED` |
| `FILE_TRANSFER` | DEBUG / INFO / WARN / ERROR | `H3C_UPLOAD_FAILED`, `H3C_UPLOAD_SKIPPED_NO_SFTP` (WARN), `S3_COPY_TO_IN_FOLDER_FAILED`, `SFTP_UPLOAD_FAILED` |
| `FILE_ARCHIVED` | INFO / ERROR | `FILE_MOVE_AFTER_ERROR_FAILED`, `INVALID_FILE_MOVE_FAILED` |
| `VALIDATION` | DEBUG / INFO / WARN | `ALL_RECORDS_QUARANTINED` (WARN), `DUPLICATE_CIN_RECORDS` (WARN), `MANDATORY_VALIDATION_FAILED_RECORDS` (WARN), `MISSING_CIN_RECORDS` (WARN), `SCHEMA_COLUMNS_MISSING` (WARN) |
| `DATA_TRANSFORM` | DEBUG / INFO | — |
| `MEMBER_MATCHING` | INFO / WARN / ERROR | `ALL_ROWS_TMPI_PARKED` (WARN), `TMPI_PARKING_FAILED` |
| `SFTP_CONNECTION` | DEBUG / INFO / WARN / ERROR | `SFTP_CLIENT_UNAVAILABLE` (WARN), `SFTP_CONNECT_FAILED`, `SFTP_CREDENTIALS_MISSING`, `SFTP_SECRET_READ_FAILED` |
| `SALESFORCE_CALL` | DEBUG / INFO / ERROR | `SALESFORCE_ROUTING_FAILED` |
| `ENCRYPTION` | INFO / WARN / ERROR | `KMS_ENCRYPTION_FAILED`, `ORIGINAL_RECORD_JSON_PARSE_FAILED` (WARN) |
| `STORAGE` | DEBUG / INFO / ERROR | `H3C_EXCLUSIONS_WRITE_FAILED` |
| `PIPELINE_METADATA` | INFO / ERROR | `XCOM_METADATA_WRITE_FAILED` |
| `NOTIFICATION` | DEBUG / INFO / ERROR | `SFTP_UPLOAD_FAILURE_ALERT_FAILED`, `SNS_SUMMARY_FAILED` |

### `sales-force-glue-job` (step 4a, metrics `ecm.sales-force-glue-job.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | INFO | — |
| `JOB_CONFIG` | INFO / ERROR | `SECRET_READ_FAILED` |
| `JOB_PROGRESS` | INFO | — |
| `JOB_COMPLETED` | DEBUG | — |
| `JOB_FAILED` | ERROR / CRITICAL | `JOB_FAILED` (ERROR/CRITICAL) |
| `FILES_DISCOVERED` | INFO / WARN | `NO_FILES_RESOLVED` (WARN) |
| `FILE_SKIPPED` | INFO / WARN | `FILE_EMPTY` (WARN) |
| `FILE_PROCESSING` | DEBUG / INFO | — |
| `FILE_PROCESSED` | INFO | — |
| `FILE_FAILED` | DEBUG / ERROR | `FILE_NOT_FOUND`, `FILE_PROCESSING_FAILED`, `FILE_READ_FAILED`, `PARQUET_CORRUPT` |
| `FILE_ARCHIVED` | DEBUG / INFO / WARN | `S3_ARCHIVE_FAILED` (WARN) |
| `DATA_TRANSFORM` | DEBUG / INFO | — |
| `MEMBER_MATCHING` | INFO / WARN / ERROR | `AUDIT_WRITE_FAILED` (WARN), `TMPI_PARKING_FAILED` (ERROR/CRITICAL) |
| `RECORDS_LOADED` | DEBUG / INFO | — |
| `SALESFORCE_CALL` | DEBUG / INFO / WARN / ERROR | `CPA_LOOKUP_FAILED`, `SF_ROUTING_FAILED`, `SF_ROUTING_INBOUND` (WARN) |
| `ENCRYPTION` | DEBUG / INFO / ERROR / CRITICAL | `BATCH_DECRYPT_VALUE_FAILED`, `KMS_DECRYPTION_FAILED` |
| `STORAGE` | DEBUG / INFO / ERROR | `AUDIT_SAVE_FAILED` |
| `PIPELINE_METADATA` | INFO / WARN / ERROR | `KMS_FAILURE_METADATA_WRITE_FAILED`, `NO_FILES_METADATA_WRITE_FAILED`, `RTN_OUTPUT_EMPTY` (WARN), `RTN_OUTPUT_LITERAL_PARSE_FAILED` (WARN), `RTN_OUTPUT_NO_PROCESSED_FILES` (WARN), `RTN_OUTPUT_PARSE_FAILED` (WARN), `XCOM_METADATA_WRITE_FAILED`, `RTN_OUTPUT_S3_FETCH_FAILED` (WARN (GVHC only)) |
| `NOTIFICATION` | ERROR | `SNS_NOTIFICATION_FAILED` |

### `health-lake-glue-job` (step 4b, metrics `ecm.health-lake-glue-job.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | INFO | — |
| `JOB_CONFIG` | INFO | — |
| `JOB_PROGRESS` | INFO | — |
| `JOB_COMPLETED` | INFO | — |
| `JOB_FAILED` | ERROR | `JOB_FAILED` |
| `FILES_DISCOVERED` | INFO / WARN | `S3_SCAN_FALLBACK` (WARN) |
| `FILE_PROCESSING` | INFO / WARN | `FILE_TYPE_DETECT_FAILED` (WARN) |
| `FILE_FAILED` | ERROR | `FILE_PROCESSING_FAILED` |
| `RECORDS_LOADED` | INFO | — |
| `RECORD_REJECTED` | DEBUG / ERROR | `RECORD_FAILED` |
| `ENCRYPTION` | INFO / WARN | `DECRYPT_COLUMN_MISSING` (WARN) |
| `STORAGE` | INFO / WARN / ERROR | `ORG_ID_MAP_LOAD_FAILED` (WARN), `ORG_ID_MAP_NOT_FOUND` (WARN), `ORG_ID_MAP_SAVE_FAILED` |
| `PIPELINE_METADATA` | INFO / WARN / ERROR | `RTN_OUTPUT_MISSING` (WARN), `RTN_OUTPUT_NOT_DICT` (WARN), `RTN_OUTPUT_PARSE_FAILED` (WARN), `XCOM_METADATA_WRITE_FAILED` |
| `NOTIFICATION` | INFO / ERROR | `SNS_SUMMARY_FAILED` |

### `consolidation-lambda-function` (step 5, metrics `ecm.consolidation-lambda-function.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | INFO | — |
| `JOB_CONFIG` | ERROR | `SSM_READ_FAILED` |
| `JOB_FAILED` | ERROR | `CONSOLIDATION_FAILED` |
| `FILE_ARCHIVED` | INFO / WARN | `FILE_ARCHIVE_FAILED` (WARN) |
| `PIPELINE_METADATA` | INFO / WARN | `METADATA_FETCH_FAILED` (WARN) |
| `NOTIFICATION` | ERROR | `SNS_PUBLISH_FAILED` |

### `sftp-other-files-upload-lambda-function` (step scheduled (outside the state machines), metrics `ecm.sftp-other-files-upload-lambda-function.*`)

| event_name | Levels | error_code (level if not ERROR) |
|---|---|---|
| `JOB_STARTED` | INFO | — |
| `JOB_CONFIG` | INFO / ERROR | `ARCHIVE_PATH_MISSING` |
| `JOB_COMPLETED` | INFO | — |
| `JOB_FAILED` | INFO / ERROR | `LAMBDA_FAILED` |
| `RETRY` | WARN | `RETRY_ATTEMPT` (WARN) |
| `FILES_DISCOVERED` | INFO / ERROR | `SFTP_LIST_FAILED` |
| `FILE_SKIPPED` | DEBUG / INFO | — |
| `FILE_PROCESSING` | INFO | — |
| `FILE_FAILED` | ERROR | `FILE_PROCESSING_FAILED`, `OTHER_PAYER_FILE_FAILED` |
| `FILE_TRANSFER` | INFO | — |
| `FILE_ARCHIVED` | DEBUG / INFO / ERROR | `ARCHIVE_DIR_CREATE_FAILED`, `ARCHIVE_DIR_NOT_FOUND`, `SFTP_ARCHIVE_FAILED` |
| `SFTP_CONNECTION` | INFO / ERROR | `PRIVATE_KEY_LOAD_FAILED`, `SFTP_CLIENT_UNAVAILABLE`, `SFTP_CONNECT_FAILED`, `SFTP_SECRET_EMPTY` |
| `SALESFORCE_CALL` | DEBUG / INFO / ERROR | `SF_CONTENT_DOCUMENT_ID_MISSING`, `SF_CONTENT_VERSION_CREATE_FAILED`, `SF_CONTENT_VERSION_FETCH_FAILED`, `SF_FOLDER_ID_NOT_CONFIGURED`, `SF_FOLDER_MEMBER_NOT_FOUND`, `SF_FOLDER_MEMBER_QUERY_FAILED`, `SF_FOLDER_MOVE_FAILED`, `SF_LIBRARY_ID_NOT_CONFIGURED`, `SF_UPLOAD_EXCEPTION`, `SF_UPLOAD_FAILED` |
| `STORAGE` | DEBUG | — |
| `AUDIT_RECORD` | DEBUG / WARN / ERROR | `AUDIT_RECORD_WRITE_FAILED`, `DUPLICATE_TRANSFER_ID` (WARN), `STATUS_UPDATE_FAILED` |

## Check against real logs

The catalog says what *should* be emitted. Before building widgets, confirm the exact attribute paths
and what is actually in Datadog. See [`../tools/README.md`](../tools/README.md): it works from Log Explorer CSV downloads, so no API keys are needed.
