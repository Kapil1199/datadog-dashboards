#!/usr/bin/env python3
"""Generates one dashboard per pipeline (dashboard-ccah.json, dashboard-gvhc.json) and
monitors/NN-<pipeline>-*.json. The two pipelines differ only in the workflow value.

Edit this file, not the generated JSON, then run:  python3 ccah-gvhc-inbound/build.py

Signal names come from catalog.json (the observability FTR) and from what Datadog showed:
  logs:    env (tag), @workflow, @member_type, @component, @event_name, @operation,
           @error_code, @error_type, trace_id, status (log level)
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
    """No widget sets its own time: every widget follows the dashboard's time picker."""
    return {"title": title, "title_size": "16", "title_align": "left", "type": kind, **kw}


def query_value(title, queries, formula, fmt=None, width=3, height=2):
    d = titled("query_value", title, autoscale=True, precision=0, requests=[{
        "response_format": "scalar", "queries": queries,
        "formulas": [f(formula)], "conditional_formats": fmt or []}])
    return w(d, width, height)


def toplist(title, queries, formulas, width=4, height=3):
    d = titled("toplist", title, requests=[{"response_format": "scalar", "queries": queries,
                                            "formulas": formulas}])
    return w(d, width, height)


def table(title, queries, formulas, width=6, height=3):
    d = titled("query_table", title, requests=[{"response_format": "scalar", "queries": queries,
                                                "formulas": formulas}])
    return w(d, width, height)


def timeseries(title, queries, formulas, display="bars", width=6, height=3, deploy_events=True):
    d = titled("timeseries", title, show_legend=True, legend_layout="auto",
               legend_columns=["avg", "max", "sum", "value"],
               requests=[{"response_format": "timeseries", "queries": queries, "formulas": formulas,
                          "display_type": display, "style": {"palette": "dog_classic"}}])
    if deploy_events:
        d["events"] = [{"q": "tags:deployment $Environment"}]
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


FILE_NAME = "@attributes.log_filename"  # file name on download FILE_PROCESSED logs
# One pipeline run = one trace (FTR Section 3), so the trace ID identifies a run.
RUN_ID = "trace_id"


def ev(comp, events, extra=""):
    q = f"@component:{comp} @event_name:({' OR '.join(events)})" if isinstance(events, list) \
        else f"@component:{comp} @event_name:{events}"
    return f"{q} {extra}".strip()


# ----------------------------------------------------------------------- sections
# Each piece of data appears once, in the group it belongs to. Only two lists remain: the recent-files
# list the requirements ask for (File Activity) and the drill-down into one run (Trace-ID).

def sunburst(title, queries, formulas, width=3, height=3):
    """Parts of a whole (e.g. loaded / failed / unaccounted of received rows)."""
    return w(titled("sunburst", title, hide_total=False, legend={"type": "automatic"}, requests=[{
        "response_format": "scalar", "queries": queries, "formulas": formulas,
        "style": {"palette": "datadog16"}}]), width, height)


def bars(title, query, group_by, alias, limit=25, width=6, height=3, agg="count", measure=None):
    """Horizontal bars, one per group."""
    return toplist(title, [log_query("q1", query, agg, measure, group_by=group_by, limit=limit)],
                   [f("q1", alias, limit={"count": limit, "order": "desc"})], width=width, height=height)


def feed_overview():
    received = ev(DL, "FILE_PROCESSED")
    return group("Feed Overview", "vivid_blue", [
        query_value("Files received (red = none in the selected time range)",
                    [log_query("q1", received, "cardinality", FILE_NAME)], "q1", RED_IF_NONE, width=3, height=3),
        query_value("Files failed (any step)",
                    [log_query("q1", "@event_name:FILE_FAILED", "cardinality", RUN_ID)], "q1", RED_IF_ANY,
                    width=3, height=3),
        timeseries("Files received per day by member type",
                   [log_query("q1", received, "cardinality", FILE_NAME, group_by=["@member_type"])],
                   [f("q1", "files")], width=6),
        note("**Feed** = this pipeline's workflow, split by `member_type` where the run carries it (N/A = started "
             "outside the state machines). **Received** = distinct `@attributes.log_filename` on download "
             "`FILE_PROCESSED`. The last bar shows when the last file arrived; for the 35-day threshold, select 35 days "
             "or more."),
    ])


def file_activity():
    file_events = ["FILE_PROCESSED", "FILE_FAILED", "FILE_SKIPPED", "FILE_ARCHIVED"]
    return group("File Activity", "vivid_purple", [
        stream("Recent files", ev(DL, file_events),
               [FILE_NAME, "@member_type", "@event_name", "status", "@error_code", RUN_ID, "version"]),
        timeseries("End-to-end pipeline duration (avg, minutes)",
                   [met_query("q1", CONS, "pipeline.duration", "avg", by=["operation"], count=False)],
                   [f("q1 / 60000", "minutes")], display="line"),
        timeseries("File download time and file size (avg)",
                   [met_query("q1", DL, "sftp-download-duration", "avg", count=False),
                    met_query("q2", DL, "file-size", "avg", count=False)],
                   [f("q1", "download ms"), f("q2 / 1024", "size KiB")], display="line"),
        stream("Every line of one run (set the Trace-ID variable)",
               "$Trace-ID $Environment -@event_name:OPERATION_COMPLETED",
               ["@component", "@event_name", "status", "@operation", "@error_code", "@error_type"], scope=False),
    ])


def record_counts():
    def rows(title, comp, failed=True):
        qs = [met_query("rec", comp, "records.received"), met_query("ok", comp, "records.processed")]
        fs = [f("ok", "Loaded")]
        if failed:
            qs.append(met_query("bad", comp, "records.failed"))
            fs += [f("default_zero(bad)", "Failed"), f("rec - ok - default_zero(bad)", "Unaccounted")]
        else:
            fs.append(f("rec - ok", "Not loaded"))
        return sunburst(title, qs, fs, width=4)

    return group("Record Counts", "vivid_green", [
        rows("Raw → normalized rows (total = rows in files)", RTN),
        rows("Salesforce rows (total = rows received)", SF),
        rows("HealthLake rows (total = rows received)", HL, failed=False),
        sunburst("Raw → normalized files sent to Salesforce Inbound",
                 [met_query("a", RTN, "salesforce.files-uploaded"), met_query("b", RTN, "salesforce.files-upload-failed")],
                 [f("a", "Uploaded"), f("default_zero(b)", "Upload failed")], width=4),
        sunburst("Salesforce job files routed",
                 [met_query("a", SF, "salesforce.files-uploaded"), met_query("b", SF, "salesforce.files-upload-failed")],
                 [f("a", "Routed"), f("default_zero(b)", "Upload failed")], width=4),
        query_value("Failed-records files sent to Salesforce",
                    [met_query("a", RTN, "salesforce.failed-records-files-uploaded"),
                     met_query("b", SF, "salesforce.failed-records-files-uploaded")],
                    "default_zero(a) + default_zero(b)", YELLOW_IF_ANY, width=4, height=3),
        note("Row counts are **per run** (job totals), summed over the time range; the ring total is the rows "
             "received and **Unaccounted** (received − loaded − failed) should be 0. HealthLake records no "
             "`records.failed`, so its second slice is rows not loaded."),
    ])


def data_quality():
    rtn_warn = ev(RTN, "VALIDATION", "status:warn")
    file_level = ("@error_code:(NO_FILES_FOUND OR NO_MATCHED_FILES OR S3_FILES_MISSING OR S3_FILE_MISSING OR "
                  "ALL_FILES_FAILED OR UNSUPPORTED_FILE_EXTENSION OR SF_ROUTING_INBOUND OR FILE_EMPTY)")
    return group("Data Quality", "vivid_orange", [
        bars("Rejected rows: raw → normalized findings by reason code", rtn_warn, ["@error_code"], "Runs",
             width=6),
        bars("File-level validation failures by step and reason", file_level, ["@component", "@error_code"],
             "Lines", width=6),
        sunburst("Validate: expected S3 files",
                 [met_query("ok", VAL, "records.processed"), met_query("bad", VAL, "records.failed")],
                 [f("ok", "Found"), f("default_zero(bad)", "Missing")], width=4),
        query_value("HealthLake records rejected", [log_query("q1", ev(HL, "RECORD_REJECTED"))], "q1",
                    YELLOW_IF_ANY, width=4, height=3),
        bars("Decryption / encryption warnings by code",
             "@event_name:ENCRYPTION status:(warn OR error OR critical)", ["@component", "@error_code"], "Lines",
             width=4),
    ])


def storage():
    other = f"@component:{OTHER}"
    return group("Storage (Other Documents)", "vivid_yellow", [
        query_value("Saved to S3", [log_query("q1", f"{other} @event_name:FILE_TRANSFER")], "q1", width=4),
        query_value("Copied to HealthCloud (Salesforce routing)",
                    [log_query("q1", f"{other} @event_name:SALESFORCE_CALL @operation:salesforce.route status:info")],
                    "q1", width=4),
        query_value("HealthCloud copy failures",
                    [log_query("q1", f"{other} (@error_code:SF_* OR @event_name:FILE_FAILED)")], "q1", RED_IF_ANY,
                    width=4),
        timeseries("Files processed and errors per day",
                   [met_query("q1", OTHER, "files-processed"), met_query("q2", OTHER, "files-errors")],
                   [f("q1", "processed"), f("default_zero(q2)", "errors")], width=8),
        bars("Other-documents warnings and errors by code", f"{other} status:(warn OR error OR critical)",
             ["@error_code"], "Lines", width=4),
        note("The other-documents Lambda runs on its own schedule and carries no `member_type`. **Saved to S3** = "
             "`FILE_TRANSFER`; **Copied to HealthCloud** = Salesforce routing lines (`salesforce.route`)."),
    ])


def exceptions():
    return group("Exceptions", "vivid_pink", [
        query_value("Unknown / skipped files held", [log_query("q1", "@event_name:FILE_SKIPPED")], "q1",
                    YELLOW_IF_ANY),
        query_value("Duplicates (CIN or transfer ID)",
                    [log_query("q1", "@error_code:(DUPLICATE_CIN_RECORDS OR DUPLICATE_TRANSFER_ID)")], "q1",
                    YELLOW_IF_ANY),
        query_value("Runs with no final status (approx.)",
                    [log_query("a", ev(DL, "FILE_PROCESSED"), "cardinality", RUN_ID),
                     log_query("b", ev(CONS, "JOB_STARTED"), "cardinality", RUN_ID)],
                    "a - b", YELLOW_IF_ANY),
        query_value("Members parked in TMPI",
                    [log_query("q1", "@error_code:(ALL_ROWS_TMPI_PARKED OR TMPI_PARKING_FAILED)")], "q1",
                    YELLOW_IF_ANY),
        note("**Runs with no final status** = runs whose download step received a file minus runs the consolidator "
             "started (distinct `trace_id`). Runs still in progress also count, so treat it as a pointer."),
    ])


def pipeline_health():
    tiles = [query_value(f"{SHORT[c]} failures", [met_query("q1", c, "failures")], "default_zero(q1)", RED_IF_ANY,
                         width=3 if i < 4 else 4) for i, c in enumerate(COMPONENTS)]
    return group("Pipeline Health", "vivid_red", tiles + [
        timeseries("Executions by component",
                   [met_query(f"q{i}", c, "executions") for i, c in enumerate(COMPONENTS)],
                   [f(f"q{i}", SHORT[c]) for i, c in enumerate(COMPONENTS)]),
        timeseries("Run duration by component (avg, seconds)",
                   [met_query(f"q{i}", c, "duration", "avg", count=False) for i, c in enumerate(COMPONENTS)],
                   [f(f"q{i} / 1000", SHORT[c]) for i, c in enumerate(COMPONENTS)], display="line"),
        bars("Failed operations by component and operation", "@event_name:OPERATION_FAILED",
             ["@component", "@operation"], "Failures", width=4),
        bars("Retries by operation", "@event_name:RETRY", ["@component", "@operation"], "Retries", width=4),
        bars("Slowest operations (avg ms)", "@event_name:OPERATION_COMPLETED", ["@component", "@operation"],
             "Avg ms", agg="avg", measure="@duration_ms", width=4),
        timeseries("SFTP connect and DynamoDB write time (avg, ms)",
                   [met_query("q1", DL, "sftp-connect-duration", "avg", count=False),
                    met_query("q2", OTHER, "sftp-connect-duration", "avg", count=False),
                    met_query("q3", DL, "dynamodb-write-duration", "avg", count=False)],
                   [f("q1", "SFTP connect: download"), f("q2", "SFTP connect: other documents"),
                    f("q3", "DynamoDB write: download")], display="line", width=6),
        query_value("Database (DynamoDB) errors",
                    [log_query("q1", f"@component:{DL} @event_name:AUDIT_RECORD status:(error OR critical)")],
                    "q1", RED_IF_ANY, width=3, height=3),
        query_value("Steps that lost the trace context",
                    [log_query("q1", "@error_code:TRACE_CONTEXT_MISSING")], "q1", YELLOW_IF_ANY, width=3, height=3),
    ])


def deployments():
    return group("Deployments", "gray", [
        bars("Version seen per component", "*", ["@component", "version"], "Log lines", width=6),
        note("Needs a `version` tag on logs and metrics, and one Datadog event per deploy tagged `deployment`, `env`, "
             "`service` and `version` (from CI/CD); deploys then show as markers on every timeseries. Until both exist "
             "this section stays empty.", width=6, height=3),
    ])


def alerts():
    return group("Alerts", "vivid_blue", [
        monitors_widget(f"{LABEL} monitors: open alerts first, SFTP / server / database availability included",
                        f'tag:"{PIPELINE_TAG}" tag:"workflow:{WF}"', summary="groups", width=12),
    ])


def dashboard():
    return {
        "title": f"{LABEL} Inbound Pipeline",
        "description": f"{LABEL} inbound member-file pipeline (workflow {WF}). "
                       "Built from ccah-gvhc-inbound/catalog.json by build.py.",
        "layout_type": "ordered",
        "reflow_type": "fixed",
        # Dashboard-wide time range when it opens; widgets set none of their own.
        "default_timeframe": {"type": "live", "unit": "month", "value": 1},
        "template_variables": [
            {"name": "Environment", "prefix": "env", "available_values": ["dev", "qa", "uat", "prod"],
             "data_source_mappings": {"metrics": "env"}, "default": ENV_DEFAULT},
            {"name": "Trace-ID", "prefix": RUN_ID, "available_values": [], "default": "*"},
        ],
        "widgets": [feed_overview(), file_activity(), record_counts(), data_quality(), storage(), exceptions(),
                    pipeline_health(), deployments(), alerts()],
        "notify_list": [],
    }


# ---------------------------------------------------------------------- monitors

def log_monitor(name, query, message, check, window="15m", by="@component", priority=2):
    by_part = f'.by("{by}")' if by else ""
    q = f'logs("env:{ENV_DEFAULT} @workflow:{WF} ({query})").index("*").rollup("count"){by_part}.last("{window}") > 0'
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
    LOG_SCOPE = f"$Environment @workflow:{WF}"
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
