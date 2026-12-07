#!/usr/bin/env python3
"""Generates one dashboard per pipeline (dashboard-ccah.json, dashboard-gvhc.json) and
monitors/NN-<pipeline>-*.json. The two pipelines differ only in the workflow value.

Edit this file, not the generated JSON, then run:  python3 ccah-gvhc-inbound/build.py

Signal names come from catalog.json (the observability FTR) and from what Datadog showed:
  logs:    @env, @workflow, @member_type, @component, @event_name, @operation,
           @error_code, @error_type, @correlation_id, status (log level)
  metrics: ecm.<component>.<name>, tagged env / workflow / member_type / operation
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Datadog replaces characters it does not allow in metric names ("-") with "_".
# The H3C metrics from the same library show up that way. If Metrics -> Summary shows
# hyphens for these metrics instead, set this to False and run the script again.
METRIC_UNDERSCORES = True

ENV_DEFAULT = "dev"
WORKFLOWS = {"CCAH": "mif-ccah-data-processing-pipeline", "GVHC": "mif-gvhc-data-processing-pipeline"}
PIPELINE_TAG = "pipeline:ccah-gvhc-inbound"

# Set per pipeline by build_pipeline(); every widget and monitor reads these.
LABEL, WF = "CCAH", WORKFLOWS["CCAH"]

DL, VAL, RTN, SF, HL, CONS, OTHER = (
    "download-lambda-function", "validation-lambda-function", "raw-to-normalized-glue-job",
    "sales-force-glue-job", "health-lake-glue-job", "consolidation-lambda-function",
    "sftp-other-files-upload-lambda-function")
COMPONENTS = [DL, VAL, RTN, SF, HL, CONS, OTHER]
SHORT = {DL: "Download", VAL: "Validate", RTN: "Raw→normalized", SF: "Salesforce", HL: "HealthLake",
         CONS: "Consolidator", OTHER: "Other documents"}

# ----------------------------------------------------------------------- queries

LOG_SCOPE = MET_SCOPE = None  # set by build_pipeline()


def metric(comp, name):
    m = f"ecm.{comp}.{name}"
    return m.replace("-", "_") if METRIC_UNDERSCORES else m


def lq(query, scope=True):
    return f"({query}) {LOG_SCOPE}" if scope else query


def log_query(name, query, agg="count", measure=None, group_by=(), limit=10, scope=True):
    compute = {"aggregation": agg}
    if measure:
        compute["metric"] = measure
    return {"data_source": "logs", "name": name, "search": {"query": lq(query, scope)}, "indexes": ["*"],
            "compute": compute, "storage": "hot",
            "group_by": [{"facet": f, "limit": limit, "sort": {"aggregation": agg, "order": "desc",
                                                              **({"metric": measure} if measure else {})}}
                         for f in group_by]}


def met_query(name, comp, mname, agg="sum", by=(), count=True, extra=""):
    scope = MET_SCOPE + (f",{extra}" if extra else "")
    q = f"{agg}:{metric(comp, mname)}{{{scope}}}"
    if by:
        q += " by {" + ",".join(by) + "}"
    if count:
        q += ".as_count()"
    return {"data_source": "metrics", "name": name, "query": q, "aggregator": "sum" if count else "avg"}


def f(formula, alias=None, **kw):
    d = {"formula": formula}
    if alias:
        d["alias"] = alias
    d.update(kw)
    return d


RED_IF_ANY = [{"comparator": ">", "value": 0, "palette": "white_on_red"},
              {"comparator": "<=", "value": 0, "palette": "white_on_green"}]
YELLOW_IF_ANY = [{"comparator": ">", "value": 0, "palette": "white_on_yellow"},
                 {"comparator": "<=", "value": 0, "palette": "white_on_green"}]
RED_IF_NONE = [{"comparator": "<=", "value": 0, "palette": "white_on_red"},
               {"comparator": ">", "value": 0, "palette": "white_on_green"}]

# ----------------------------------------------------------------------- widgets


def w(defn, width, height):
    return {"definition": defn, "_w": width, "_h": height}


def titled(kind, title, **kw):
    """Data widgets show the last month unless a caller passes another time."""
    return {"title": title, "title_size": "16", "title_align": "left", "type": kind, "time": dict(MONTH), **kw}


def query_value(title, queries, formula, fmt=None, time=None, width=3, height=2):
    d = titled("query_value", title, autoscale=True, precision=0, requests=[{
        "response_format": "scalar", "queries": queries,
        "formulas": [f(formula)], "conditional_formats": fmt or []}])
    if time:
        d["time"] = time
    return w(d, width, height)


def toplist(title, queries, formulas, time=None, width=4, height=3):
    d = titled("toplist", title, requests=[{"response_format": "scalar", "queries": queries,
                                            "formulas": formulas}])
    if time:
        d["time"] = time
    return w(d, width, height)


def table(title, queries, formulas, time=None, width=6, height=3):
    d = titled("query_table", title, requests=[{"response_format": "scalar", "queries": queries,
                                                "formulas": formulas}])
    if time:
        d["time"] = time
    return w(d, width, height)


def timeseries(title, queries, formulas, display="bars", width=6, height=3, deploy_events=True):
    d = titled("timeseries", title, show_legend=True, legend_layout="auto",
               legend_columns=["avg", "max", "sum", "value"],
               requests=[{"response_format": "timeseries", "queries": queries, "formulas": formulas,
                          "display_type": display, "style": {"palette": "dog_classic"}}])
    if deploy_events:
        d["events"] = [{"q": "tags:deployment env:$Environment.value"}]
    return w(d, width, height)


def stream(title, query, columns, width=12, height=4, scope=True):
    return w(titled("list_stream", title, requests=[{
        "response_format": "event_list",
        "query": {"data_source": "logs_stream", "query_string": lq(query, scope), "indexes": [], "storage": "hot"},
        "columns": [{"field": c, "width": "auto"} for c in ["timestamp"] + columns]}]), width, height)


def monitors_widget(title, query, summary="monitors", width=6, height=4):
    return w({"title": title, "type": "manage_status", "display_format": "countsAndList",
              "color_preference": "text", "hide_zero_counts": True, "show_status": True,
              "last_triggered_format": "relative", "query": query, "sort": "status,asc", "count": 50,
              "start": 0, "summary_type": summary, "show_priority": False, "show_last_triggered": True}, width, height)


def note(text, width=12, height=1):
    return w({"type": "note", "content": text, "background_color": "gray", "font_size": "14",
              "text_align": "left", "vertical_align": "top", "show_tick": False, "has_padding": True},
             width, height)


def group(title, color, widgets):
    x = y = row_h = 0
    out = []
    for item in widgets:
        wd, ht = item["_w"], item["_h"]
        if x + wd > 12:
            x, y, row_h = 0, y + row_h, 0
        out.append({"definition": item["definition"], "layout": {"x": x, "y": y, "width": wd, "height": ht}})
        x += wd
        row_h = max(row_h, ht)
    return {"definition": {"title": title, "background_color": color, "show_title": True, "type": "group",
                           "layout_type": "ordered", "widgets": out}}


DAY = {"live_span": "1d"}
MONTH = {"live_span": "1mo"}
DAYS_35 = {"type": "live", "unit": "day", "value": 35}
FILE_NAME = "@attributes.log_filename"  # file name on download FILE_PROCESSED logs
RUN_COLS = ["@member_type", "@component", "@event_name", "status", "@error_code", "@correlation_id"]


def ev(comp, events, extra=""):
    q = f"@component:{comp} @event_name:({' OR '.join(events)})" if isinstance(events, list) \
        else f"@component:{comp} @event_name:{events}"
    return f"{q} {extra}".strip()


# ----------------------------------------------------------------------- sections

def feed_overview():
    received = ev(DL, "FILE_PROCESSED")
    items = []
    items.append(query_value(
        "Files received in the last 35 days (red = none, threshold breached)",
        [log_query("q1", received, "cardinality", FILE_NAME)], "q1", RED_IF_NONE, time=DAYS_35, width=6))
    items.append(query_value(
        "Pipeline runs failed",
        [log_query("q1", "@event_name:JOB_FAILED", "cardinality", "@correlation_id")], "q1", RED_IF_ANY, width=6))
    status_queries = [
        log_query("received", received, "cardinality", FILE_NAME, group_by=["@member_type"]),
        log_query("failed", "@event_name:FILE_FAILED", group_by=["@member_type"]),
        log_query("skipped", "@event_name:FILE_SKIPPED", group_by=["@member_type"]),
        log_query("runs_failed", "@event_name:JOB_FAILED", "cardinality", "@correlation_id",
                  group_by=["@member_type"]),
    ]
    status_formulas = [f("received", "Received"), f("failed", "File failed"), f("skipped", "Skipped"),
                       f("runs_failed", "Runs failed")]
    items.append(table("Files by status per feed: last 24 h", status_queries, status_formulas, DAY))
    items.append(table("Files by status per feed: last month", status_queries, status_formulas))
    items.append(stream("Last files received (newest first)", received,
                        [FILE_NAME, "@member_type", "@correlation_id", "version"], height=3))
    items.append(note(
        "**Feed** = this pipeline's workflow, split by `member_type` where the run carries it. "
        "**Received** = distinct file names (`@attributes.log_filename`) on download Lambda `FILE_PROCESSED` (the file reached S3). **File failed** = `FILE_FAILED` in any "
        "step. **Runs failed** = distinct `correlation_id` with a `JOB_FAILED`. Runs started outside the state machines "
        "have no `member_type` (shown as N/A)."))
    return group("Feed Overview", "vivid_blue", items)


def file_activity():
    file_events = ["FILE_PROCESSED", "FILE_FAILED", "FILE_SKIPPED", "FILE_ARCHIVED"]
    return group("File Activity", "vivid_purple", [
        stream("Recent files: download step", ev(DL, file_events),
               [FILE_NAME, "@member_type", "@event_name", "status", "@error_code", "@correlation_id", "version"]),
        stream("Run outcome per step (start / complete / fail)",
               "@event_name:(JOB_STARTED OR JOB_COMPLETED OR JOB_FAILED)", RUN_COLS),
        stream("Every line of one run (set the Correlation-ID variable)",
               "$Correlation-ID @env:$Environment.value -@event_name:OPERATION_COMPLETED",
               ["@component", "@event_name", "status", "@operation", "@error_code", "@error_type"], scope=False),
        timeseries("End-to-end pipeline duration (avg, minutes)",
                   [met_query("q1", CONS, "pipeline.duration", "avg", by=["operation"], count=False)],
                   [f("q1 / 60000", "minutes")], display="line"),
        timeseries("File download time and file size (avg)",
                   [met_query("q1", DL, "sftp-download-duration", "avg", count=False),
                    met_query("q2", DL, "file-size", "avg", count=False)],
                   [f("q1", "download ms"), f("q2 / 1024", "size KiB")], display="line"),
    ])


def record_counts():
    def step_table(title, comp, failed=True):
        qs = [met_query("rec", comp, "records.received"),
              met_query("ok", comp, "records.processed")]
        fs = [f("rec", "Received"), f("ok", "Loaded")]
        if failed:
            qs.append(met_query("bad", comp, "records.failed"))
            fs += [f("bad", "Failed"), f("rec - ok - bad", "Unaccounted (0 = all matched)",
                                         conditional_formats=RED_IF_ANY)]
        else:
            fs.append(f("rec - ok", "Not loaded (0 = all matched)", conditional_formats=RED_IF_ANY))
        qs.append(met_query("files", comp, "files-processed"))
        fs.append(f("files", "Files"))
        return table(title, qs, fs, width=6)

    return group("Record Counts", "vivid_green", [
        step_table("Raw → normalized: rows in file vs loaded vs rejected", RTN),
        step_table("Salesforce: rows received vs upserted vs failed", SF),
        step_table("HealthLake: rows received vs loaded", HL, failed=False),
        table("Validate: expected S3 files found / missing",
              [met_query("rec", VAL, "records.received"),
               met_query("ok", VAL, "records.processed"),
               met_query("bad", VAL, "records.failed")],
              [f("rec", "Checked"), f("ok", "Found"), f("bad", "Missing", conditional_formats=RED_IF_ANY)]),
        table("Member files sent to Salesforce",
              [met_query("a", RTN, "salesforce.files-uploaded"), met_query("b", RTN, "salesforce.files-upload-failed"),
               met_query("c", RTN, "salesforce.failed-records-files-uploaded"),
               met_query("d", SF, "salesforce.files-uploaded"), met_query("e", SF, "salesforce.files-upload-failed"),
               met_query("g", SF, "salesforce.failed-records-files-uploaded")],
              [f("a", "Raw→normalized: uploaded to Inbound"),
               f("default_zero(b)", "Raw→normalized: upload failed", conditional_formats=RED_IF_ANY),
               f("c", "Raw→normalized: failed-records files"),
               f("d", "Salesforce job: routed"),
               f("default_zero(e)", "Salesforce job: upload failed", conditional_formats=RED_IF_ANY),
               f("g", "Salesforce job: failed-records files")], width=12, height=2),
        timeseries("Rows loaded per day by step",
                   [met_query("q1", RTN, "records.processed"), met_query("q2", SF, "records.processed"),
                    met_query("q3", HL, "records.processed")],
                   [f("q1", "Raw→normalized"), f("q2", "Salesforce"), f("q3", "HealthLake")], width=12),
        note("Counts are **per run** (the metric totals each job records when it finishes), summed over the time "
             "range. A run normally carries one member file. Per-file counts need the row-count fields on "
             "`FILE_PROCESSED` / `RECORDS_LOADED` logs, which are not confirmed yet. HealthLake records no `records.failed`."),
    ])


def data_quality():
    rtn_warn = ev(RTN, "VALIDATION", "status:warn")
    file_level = ("@error_code:(NO_FILES_FOUND OR NO_MATCHED_FILES OR S3_FILES_MISSING OR S3_FILE_MISSING OR "
                  "ALL_FILES_FAILED OR UNSUPPORTED_FILE_EXTENSION OR SF_ROUTING_INBOUND OR FILE_EMPTY OR "
                  "PARQUET_CORRUPT OR FILE_READ_FAILED OR FILE_NOT_FOUND OR FILE_PROCESSING_FAILED)")
    return group("Data Quality", "vivid_orange", [
        toplist("Raw → normalized validation findings by reason code",
                [log_query("q1", rtn_warn, group_by=["@error_code"], limit=25)],
                [f("q1", "Runs with this finding", limit={"count": 25, "order": "desc"})]),
        toplist("HealthLake rejected records by member type",
                [log_query("q1", ev(HL, "RECORD_REJECTED"), group_by=["@member_type"])],
                [f("q1", "Rejected", limit={"count": 10, "order": "desc"})]),
        toplist("Decryption / encryption warnings by code",
                [log_query("q1", "@event_name:ENCRYPTION status:(warn OR error OR critical)",
                           group_by=["@component", "@error_code"])],
                [f("q1", "Lines", limit={"count": 25, "order": "desc"})]),
        table("File-level validation failures by step and reason",
              [log_query("q1", file_level, group_by=["@component", "@error_code"], limit=25)],
              [f("q1", "Lines")], width=12),
        stream("Validation findings and rejected files",
               f"({rtn_warn}) OR ({file_level})", ["@member_type", "@component", "@event_name", "status", "@error_code",
                                                   "@correlation_id"]),
    ])


def storage():
    other = f"@component:{OTHER}"
    sf_errors = "@error_code:(SF_*)"
    return group("Storage (Other Documents)", "vivid_yellow", [
        query_value("Files processed (S3 or Salesforce)",
                    [met_query("q1", OTHER, "files-processed")], "q1"),
        query_value("Saved to S3",
                    [log_query("q1", f"{other} @event_name:FILE_TRANSFER")], "q1"),
        query_value("Copied to HealthCloud (Salesforce routing)",
                    [log_query("q1", f"{other} @event_name:SALESFORCE_CALL @operation:salesforce.route status:info")],
                    "q1"),
        query_value("HealthCloud copy failures",
                    [log_query("q1", f"{other} ({sf_errors} OR @event_name:FILE_FAILED)")], "q1", RED_IF_ANY),
        toplist("Other-documents errors by code",
                [log_query("q1", f"{other} status:(warn OR error OR critical)", group_by=["@error_code"], limit=25)],
                [f("q1", "Lines", limit={"count": 25, "order": "desc"})], width=4),
        timeseries("Files and errors per day",
                   [met_query("q1", OTHER, "files-processed"), met_query("q2", OTHER, "files-errors")],
                   [f("q1", "processed"), f("q2", "errors")], width=8),
        stream("Other-documents file lines",
               f"{other} @operation:(other_file.process OR salesforce.route OR salesforce.upload)",
               ["@event_name", "status", "@operation", "@file_id", "@error_code"]),
        note("The other-documents Lambda runs on its own schedule and carries no `member_type`. **Saved to S3** = "
             "`FILE_TRANSFER`; **Copied to HealthCloud** = Salesforce routing lines (`salesforce.route`). Confirm both "
             "against the Lambda's INFO message names."),
    ])


def exceptions():
    return group("Exceptions", "vivid_pink", [
        query_value("Files skipped / set aside", [log_query("q1", "@event_name:FILE_SKIPPED")], "q1", YELLOW_IF_ANY),
        query_value("Duplicates (CIN or transfer ID)",
                    [log_query("q1", "@error_code:(DUPLICATE_CIN_RECORDS OR DUPLICATE_TRANSFER_ID)")], "q1",
                    YELLOW_IF_ANY),
        query_value("Expected files not found",
                    [log_query("q1", "@error_code:(NO_FILES_FOUND OR NO_MATCHED_FILES OR S3_FILES_MISSING)")],
                    "q1", YELLOW_IF_ANY),
        query_value("Runs with no consolidator result (approx.)",
                    [log_query("a", ev(DL, "FILE_PROCESSED"), "cardinality", "@correlation_id"),
                     log_query("b", ev(CONS, "JOB_STARTED"), "cardinality", "@correlation_id")],
                    "a - b", YELLOW_IF_ANY),
        query_value("Members parked in TMPI",
                    [log_query("q1", "@error_code:(ALL_ROWS_TMPI_PARKED OR TMPI_PARKING_FAILED)")], "q1",
                    YELLOW_IF_ANY),
        query_value("Runs failed", [log_query("q1", "@event_name:JOB_FAILED", "cardinality", "@correlation_id")],
                    "q1", RED_IF_ANY),
        stream("Exceptions that need action",
               "@event_name:(FILE_SKIPPED OR JOB_FAILED OR FILE_FAILED) OR @error_code:(DUPLICATE_CIN_RECORDS OR "
               "DUPLICATE_TRANSFER_ID OR NO_FILES_FOUND OR NO_MATCHED_FILES OR S3_FILES_MISSING OR "
               "ALL_ROWS_TMPI_PARKED OR TMPI_PARKING_FAILED)", RUN_COLS),
        note("**Runs with no consolidator result** = runs whose download step received a file minus runs "
             "the consolidator started (distinct `correlation_id`). Runs still in progress and download runs started "
             "outside the state machines also count, so treat it as a pointer, not an exact number."),
    ])


def pipeline_health():
    jobs = [log_query("started", "@event_name:JOB_STARTED", group_by=["@component"]),
            log_query("failed", "@event_name:JOB_FAILED", group_by=["@component"]),
            log_query("opfail", "@event_name:OPERATION_FAILED", group_by=["@component"]),
            log_query("warn", "status:warn", group_by=["@component"]),
            log_query("err", "status:(error OR critical)", group_by=["@component"])]
    tiles = [query_value(f"{SHORT[c]} failures", [met_query("q1", c, "failures")], "default_zero(q1)", RED_IF_ANY,
                         width=3 if i < 4 else 4) for i, c in enumerate(COMPONENTS)]
    return group("Pipeline Health", "vivid_red", tiles + [
        table("Jobs and errors by component (log lines)", jobs,
              [f("started", "JOB_STARTED lines"), f("failed", "Job failed", conditional_formats=RED_IF_ANY),
               f("opfail", "Operation failed", conditional_formats=RED_IF_ANY),
               f("warn", "Warnings"), f("err", "Errors", conditional_formats=RED_IF_ANY)]),
        table("Failed operations by component and operation",
              [log_query("q1", "@event_name:OPERATION_FAILED", group_by=["@component", "@operation", "@error_type"])],
              [f("q1", "Failures", conditional_formats=RED_IF_ANY)]),
        timeseries("Failures by component (metric; 0 when none)",
                   [met_query(f"q{i}", c, "failures") for i, c in enumerate(COMPONENTS)],
                   [f(f"default_zero(q{i})", SHORT[c]) for i, c in enumerate(COMPONENTS)]),
        timeseries("Run duration by component (avg, seconds)",
                   [met_query(f"q{i}", c, "duration", "avg", count=False) for i, c in enumerate(COMPONENTS)],
                   [f(f"q{i} / 1000", SHORT[c]) for i, c in enumerate(COMPONENTS)], display="line"),
        timeseries("Executions by component",
                   [met_query(f"q{i}", c, "executions") for i, c in enumerate(COMPONENTS)],
                   [f(f"q{i}", SHORT[c]) for i, c in enumerate(COMPONENTS)]),
        table("Operation time by component and operation (ms)",
              [log_query("avg", "@event_name:OPERATION_COMPLETED", "avg", "@duration_ms",
                         group_by=["@component", "@operation"], limit=25),
               log_query("max", "@event_name:OPERATION_COMPLETED", "max", "@duration_ms",
                         group_by=["@component", "@operation"], limit=25),
               log_query("n", "@event_name:OPERATION_COMPLETED", group_by=["@component", "@operation"], limit=25)],
              [f("avg", "Avg ms"), f("max", "Max ms"), f("n", "Calls")]),
        toplist("SFTP errors by code",
                [log_query("q1", "@event_name:(SFTP_CONNECTION OR FILE_ARCHIVED) status:(error OR critical)",
                           group_by=["@component", "@error_code"])],
                [f("q1", "Lines", limit={"count": 25, "order": "desc"})]),
        toplist("Retries by operation",
                [log_query("q1", "@event_name:RETRY", group_by=["@component", "@operation"])],
                [f("q1", "Retries", limit={"count": 10, "order": "desc"})]),
        timeseries("SFTP connect and DynamoDB write time (avg, ms)",
                   [met_query("q1", DL, "sftp-connect-duration", "avg", count=False),
                    met_query("q2", OTHER, "sftp-connect-duration", "avg", count=False),
                    met_query("q3", DL, "dynamodb-write-duration", "avg", count=False)],
                   [f("q1", "SFTP connect: download"), f("q2", "SFTP connect: other documents"),
                    f("q3", "DynamoDB write: download")], display="line", width=4),
        monitors_widget("SFTP, server and database availability",
                        f'tag:"{PIPELINE_TAG}" tag:"workflow:{WF}" tag:"check:availability"', width=6),
        query_value("Steps that lost the trace context",
                    [log_query("q1", "@error_code:TRACE_CONTEXT_MISSING")], "q1", YELLOW_IF_ANY, width=3, height=4),
        query_value("Database (DynamoDB) errors",
                    [log_query("q1", f"@component:{DL} (@event_name:AUDIT_RECORD status:(error OR critical) OR "
                                     "@operation:dynamodb.write @event_name:OPERATION_FAILED)")],
                    "q1", RED_IF_ANY, width=3, height=4),
    ])


def deployments():
    return group("Deployments", "gray", [
        table("Version seen per component",
              [log_query("q1", "*", group_by=["@component", "version"], limit=25)], [f("q1", "Log lines")]),
        timeseries("Executions with deployment markers",
                   [met_query(f"q{i}", c, "executions") for i, c in enumerate(COMPONENTS)],
                   [f(f"q{i}", SHORT[c]) for i, c in enumerate(COMPONENTS)]),
        note("Needs a `version` tag on logs and metrics, and one Datadog event per deploy tagged `deployment`, `env`, "
             "`service` and `version` (from CI/CD). Until both exist this section stays empty. Deployment history with "
             "status and duration comes from those events."),
    ])


def alerts():
    return group("Alerts", "vivid_blue", [
        monitors_widget(f"Open alerts: {LABEL} (by component)", f'tag:"{PIPELINE_TAG}" tag:"workflow:{WF}"',
                        summary="groups"),
        monitors_widget(f"All {LABEL} monitors", f'tag:"{PIPELINE_TAG}" tag:"workflow:{WF}"'),
    ])


def dashboard():
    return {
        "title": f"{LABEL} Inbound Pipeline",
        "description": f"{LABEL} inbound member-file pipeline (workflow {WF}). "
                       "Built from ccah-gvhc-inbound/catalog.json by build.py.",
        "layout_type": "ordered",
        "reflow_type": "fixed",
        "template_variables": [
            {"name": "Environment", "prefix": "env", "available_values": ["dev", "qa", "uat", "prod"],
             "data_source_mappings": {"metrics": "env"}, "default": ENV_DEFAULT},
            {"name": "Correlation-ID", "prefix": "@correlation_id", "available_values": [], "default": "*"},
        ],
        "widgets": [feed_overview(), file_activity(), record_counts(), data_quality(), storage(), exceptions(),
                    pipeline_health(), deployments(), alerts()],
        "notify_list": [],
    }


# ---------------------------------------------------------------------- monitors

def log_monitor(name, query, message, check, window="15m", by="@component", priority=2):
    by_part = f'.by("{by}")' if by else ""
    q = f'logs("@env:{ENV_DEFAULT} @workflow:{WF} ({query})").index("*").rollup("count"){by_part}.last("{window}") > 0'
    return {
        "name": f"[{ENV_DEFAULT.capitalize()}][{LABEL}] {name}",
        "type": "log alert",
        "query": q,
        "message": f"{message}\n\nSee the {LABEL} Inbound Pipeline dashboard.\n\n__NOTIFY__",
        "tags": [PIPELINE_TAG, f"workflow:{WF}", f"env:{ENV_DEFAULT}", f"check:{check}", "team:incident-response"],
        "priority": priority,
        "options": {"thresholds": {"critical": 0}, "enable_logs_sample": True, "notify_audit": False,
                    "on_missing_data": "default", "include_tags": True, "groupby_simple_monitor": False},
    }


def monitors():
    return [
        log_monitor("Job failed", "@event_name:JOB_FAILED",
                    "A pipeline step logged JOB_FAILED. The log sample shows the error_code.", "failures", priority=1),
        log_monitor("File failed", "@event_name:FILE_FAILED",
                    "A file failed in a pipeline step (FILE_FAILED).", "failures", priority=1),
        log_monitor("SFTP connection errors",
                    "@error_code:(SFTP_CONNECT_FAILED OR SFTP_CLIENT_FAILED OR SFTP_CLIENT_UNAVAILABLE OR "
                    "PRIVATE_KEY_LOAD_FAILED OR SFTP_CREDENTIALS_MISSING OR SFTP_PASSWORD_MISSING OR "
                    "SFTP_PRIVATE_KEY_MISSING OR SFTP_SECRET_READ_FAILED OR SFTP_SECRET_EMPTY)",
                    "The pipeline could not connect to SFTP.", "availability", priority=1),
        log_monitor("Secrets Manager read failures", "@event_name:OPERATION_FAILED @operation:secrets.read",
                    "Reading credentials from Secrets Manager failed.", "availability"),
        log_monitor("DynamoDB errors",
                    "(@event_name:AUDIT_RECORD status:(error OR critical)) OR "
                    "(@event_name:OPERATION_FAILED @operation:dynamodb.write)",
                    "Writing transfer records to DynamoDB failed.", "availability"),
        log_monitor("Expected files missing",
                    "@component:validation-lambda-function @error_code:(NO_FILES_FOUND OR NO_MATCHED_FILES OR "
                    "S3_FILES_MISSING)", "The validate step did not find the expected files in S3.", "files",
                    window="1h", by=""),
        log_monitor("Salesforce upload failures",
                    "@error_code:(SF_UPLOAD_FAILED OR SF_UPLOAD_EXCEPTION OR SF_ROUTING_FAILED OR "
                    "SALESFORCE_ROUTING_FAILED OR SF_FOLDER_MOVE_FAILED OR SF_CONTENT_VERSION_CREATE_FAILED OR "
                    "CPA_LOOKUP_FAILED)", "A file or record could not be sent to Salesforce.", "storage"),
        log_monitor("Archive failures",
                    "@error_code:(ARCHIVE_FAILED OR FILE_ARCHIVE_FAILED OR S3_ARCHIVE_FAILED OR SFTP_ARCHIVE_FAILED "
                    "OR ARCHIVE_DIR_NOT_FOUND OR ARCHIVE_DIR_CREATE_FAILED)",
                    "A file could not be archived (SFTP or S3).", "storage"),
        log_monitor("File layout changed (schema columns missing)",
                    "@component:raw-to-normalized-glue-job @error_code:SCHEMA_COLUMNS_MISSING",
                    "An incoming file is missing expected columns.", "data-quality", window="1h", by="",
                    priority=3),
    ]


def build_pipeline(label):
    global LABEL, WF, LOG_SCOPE, MET_SCOPE
    LABEL, WF = label, WORKFLOWS[label]
    LOG_SCOPE = f"@env:$Environment.value @workflow:{WF}"
    MET_SCOPE = f"$Environment,workflow:{WF}"
    return dashboard(), monitors()


def main():
    mdir = HERE / "monitors"
    mdir.mkdir(exist_ok=True)
    for old in list(mdir.glob("[0-9][0-9]-*.json")) + [HERE / "dashboard.json"]:
        old.unlink(missing_ok=True)
    n = 0
    for label in WORKFLOWS:
        dash, mons = build_pipeline(label)
        (HERE / f"dashboard-{label.lower()}.json").write_text(json.dumps(dash, indent=2) + "\n")
        for mon in mons:
            n += 1
            slug = re.sub(r"[^a-z0-9]+", "-", mon["name"].split("] ", 1)[-1].lower()).strip("-")
            (mdir / f"{n:02d}-{label.lower()}-{slug}.json").write_text(json.dumps(mon, indent=2) + "\n")
    print(f"Wrote dashboard-ccah.json, dashboard-gvhc.json and {n} monitors "
          f"(metric names with {'underscores' if METRIC_UNDERSCORES else 'hyphens'}).")


if __name__ == "__main__":
    main()
