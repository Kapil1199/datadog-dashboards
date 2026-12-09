#!/usr/bin/env python3
"""Generates dashboard.json and monitors/*.json in this folder. Edit here, then run: python3 generate.py

The dashboard follows the team's Datadog dashboard guidelines: pipeline-flow order, plain-language titles,
one row per entity with values as columns, text-only colors, blank for no data in tables, and 0 in tiles.
"""
import json, os, sys

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- names the telemetry uses
M = "ecm.cmd_claim_processor_glue_job."            # metric prefix
SVC = "service:claim-generator"
MWF = "workflow:claim-processing"                  # metric tag
LWF = "@workflow:claim-processing"                 # log attribute
WF = MWF                                           # monitor tag; the Alerts widgets select on it
EV = "@event.name"                                 # log attribute holding event_name
RUN = "trace_id"                                   # one trace per run = run ID
CAP, OUT_P = "capitation", "decline_outreach"
LABEL = {CAP: "Capitation", OUT_P: "Outreach"}
NOT_REBILL = "!pipeline:rebill"                 # the job also runs Rebill; this dashboard leaves it out
JENKINS = "source:jenkins service:claim-generator"
DD_APP = "https://app.datadoghq.com"

# ---------------------------------------------------------------- filters
def mf(*extra, payer=False):
    tags = ["$Environment", "$Pipeline"] + (["$Payer", "$Contract"] if payer else [])
    tags += ["$Version", SVC, MWF, NOT_REBILL] + list(extra)
    return "{%s}" % ",".join(tags)


def by(*tags):
    """by-clause plus the matching <tag>:* filters (guideline 3.2: no N/A rows)."""
    return [t + ":*" for t in tags], " by {%s}" % ",".join(tags)


def cnt(metric, *extra, group=(), payer=False, roll=None):
    filt, clause = by(*group) if group else ([], "")
    q = "sum:%s%s%s%s.as_count()" % (M, metric, mf(*(list(extra) + filt), payer=payer), clause)
    return q + (".rollup(sum, %d)" % roll if roll else "")


def dist(agg, metric, *extra, group=(), roll=None):
    filt, clause = by(*group) if group else ([], "")
    q = "%s:%s%s%s%s" % (agg, M, metric, mf(*(list(extra) + filt)), clause)
    return q + (".rollup(%s, %d)" % ("max" if agg == "max" else "avg", roll) if roll else "")


LOGS = "%s %s $Environment $Version @attributes.pipeline:$Pipeline.value -@attributes.pipeline:rebill" % (LWF, SVC)
LOGS_PC = LOGS + " @attributes.payer:$Payer.value @attributes.contract:$Contract.value"


def ev(*names):
    return "%s:(%s)" % (EV, " OR ".join(names)) if len(names) > 1 else "%s:%s" % (EV, names[0])


# ---------------------------------------------------------------- readable tag values (guideline 2.5)
NAMES = {
    "capitation": "Capitation", "decline_outreach": "Outreach",
    "completed": "Completed", "completed_with_errors": "Completed with errors",
    "completed_with_exceptions": "Completed with exceptions", "failed": "Failed",
    "el_portal_contract_mismatch": "EL portal contract mismatch",
    "accounts": "Accounts", "time_trackers": "Time trackers", "decline": "Decline", "outreach": "Outreach",
    "validation": "Validation", "runtime": "Runtime", "healthcloud": "HealthCloud", "ctt": "CTT",
    "missing_column": "Missing column", "unreadable": "Unreadable", "upload": "Upload", "manual": "Manual",
    "success": "Success", "error": "Error",
}
ENUM_KEYS = {"pipeline", "status", "reason", "source", "kind", "stage", "flow", "outcome", "trigger",
             "change_type", "@attributes.pipeline", "@attributes.status", "@event.name"}


def text_formats(keys):
    out = []
    for k in keys:
        if k not in ENUM_KEYS:
            out.append([])
            continue
        rules = [{"match": {"type": "is", "value": v}, "replace": {"type": "all", "with": n}} for v, n in NAMES.items()]
        rules.append({"match": {"type": "contains", "value": "_"},
                      "replace": {"type": "substring", "substring": "_", "with": " "}})
        out.append(rules)
    return out


# ---------------------------------------------------------------- colors (guidelines 4 and 5)
HIDE = {"comparator": "<=", "value": 0, "palette": "green_on_white", "hide_value": True}
PAL = {"fail": "red_on_white", "warn": "yellow_on_white", "ok": "green_on_white"}


def col(formula, alias, kind=None, show_zero=False):
    cf = [] if show_zero else [HIDE]
    if kind == "mismatch":
        cf += [{"comparator": ">", "value": 0, "palette": "red_on_white"},
               {"comparator": "<", "value": 0, "palette": "red_on_white"}]
    elif kind:
        cf += [{"comparator": ">", "value": 0, "palette": PAL[kind]}]
    return {"formula": formula, "alias": alias, "cell_display_mode": "number", "conditional_formats": cf}


def mq(name, query, agg="sum"):
    return {"data_source": "metrics", "name": name, "query": query, "aggregator": agg}


def lq(name, search, agg="count", measure=None, group=()):
    """Log query. group = [(facet, limit), ...]. Datadog rejects a query whose group limits multiply to more than
    10,000, so each facet gets a small limit (a run has one pipeline, status and version)."""
    compute = {"aggregation": agg}
    if measure:
        compute["metric"] = measure
    sort = {"aggregation": agg, "order": "desc"}
    if measure:
        sort["metric"] = measure
    return {"data_source": "logs", "name": name, "indexes": ["*"], "search": {"query": search},
            "compute": compute,
            "group_by": [{"facet": g, "limit": n, "sort": sort} for g, n in group]}


def keys_of(queries):
    q = queries[0]
    if q["data_source"] == "logs":
        return [g["facet"] for g in q["group_by"]]
    if " by {" in q["query"]:
        return q["query"].split(" by {")[1].split("}")[0].split(",")
    return []


def table(title, queries, cols, w=12, h=3, sort_by=None, links=None):
    req = {"queries": queries, "response_format": "scalar", "formulas": cols,
           "sort": {"count": 500, "order_by": [{"type": "formula", "index": len(cols) - 1 if sort_by is None else sort_by,
                                                "order": "desc"}]}}
    keys = keys_of(queries)
    if any(k in ENUM_KEYS for k in keys):
        req["text_formats"] = text_formats(keys)
    d = {"title": title, "title_size": "16", "title_align": "left", "type": "query_table",
         "requests": [req], "has_search_bar": "auto"}
    if links:
        d["custom_links"] = links
    return d, w, h


def tile(title, queries, formula, kind=None, w=2, h=2, unit=None):
    """Query value tile: shows 0, never blank (guideline 5.2)."""
    cf = []
    if kind in ("fail", "warn"):
        cf = [{"comparator": "<=", "value": 0, "palette": "green_on_white"},
              {"comparator": ">", "value": 0, "palette": PAL[kind]}]
    elif kind == "ok":
        cf = [{"comparator": ">", "value": 0, "palette": "green_on_white"}]
    fm = {"formula": formula}
    if unit:
        fm["number_format"] = {"unit": {"type": "custom_unit_label", "label": unit}}
    req = {"queries": queries, "formulas": [fm], "response_format": "scalar"}
    if cf:
        req["conditional_formats"] = cf
    return ({"title": title, "title_size": "16", "title_align": "left", "type": "query_value",
             "requests": [req], "autoscale": True, "precision": 0}, w, h)


def series(queries, formulas, display="bars", palette="dog_classic"):
    return {"queries": [{k: v for k, v in q.items() if k != "aggregator"} for q in queries],
            "formulas": formulas, "response_format": "timeseries", "style": {"palette": palette},
            "display_type": display}


def chart(title, requests, w=12, h=3, duration=False, markers=None):
    d = {"title": title, "title_size": "16", "title_align": "left", "show_legend": True, "legend_layout": "auto",
         "legend_columns": ["avg", "max"] if duration else ["avg", "sum", "value"],
         "type": "timeseries", "requests": requests,
         "events": [{"q": "%s $Environment" % JENKINS}]}
    if markers:
        d["markers"] = markers
    return d, w, h


def toplist(title, query, alias, w=4, h=3):
    return ({"title": title, "title_size": "16", "title_align": "left", "type": "toplist",
             "requests": [{"queries": [mq("q1", query)], "response_format": "scalar",
                           "formulas": [{"formula": "q1", "alias": alias, "limit": {"count": 25, "order": "desc"}}]}],
             "style": {"display": {"type": "stacked", "legend": "automatic"}}}, w, h)


def stream(title, query, cols, w=12, h=3):
    return ({"title": title, "title_size": "16", "title_align": "left", "type": "list_stream",
             "requests": [{"query": {"data_source": "logs_stream", "query_string": query, "indexes": [],
                                     "sort": {"column": "timestamp", "order": "desc"}, "storage": "hot"},
                           "columns": [{"field": "status_line", "width": "auto"}, {"field": "timestamp", "width": "auto"}] +
                                      [{"field": c, "width": "auto"} for c in cols],
                           "response_format": "event_list"}]}, w, h)


def note(text, w=12, h=1, color="white"):
    return ({"type": "note", "content": text, "background_color": color, "font_size": "14", "text_align": "left",
             "vertical_align": "top", "show_tick": False, "tick_pos": "50%", "tick_edge": "left",
             "has_padding": True}, w, h)


def status(title, query, w=4, h=3):
    return ({"title": title, "type": "manage_status", "display_format": "countsAndList",
             "color_preference": "text", "hide_zero_counts": True, "show_status": True,
             "last_triggered_format": "relative", "query": query, "sort": "status,asc", "count": 50, "start": 0,
             "summary_type": "monitors", "show_priority": True, "show_last_triggered": True,
             "show_investigation": False}, w, h)


def place(items):
    widgets, x, y, rowh = [], 0, 0, 0
    for d, w, h in items:
        if x + w > 12:
            x, y, rowh = 0, y + rowh, 0
        widgets.append({"definition": d, "layout": {"x": x, "y": y, "width": w, "height": h}})
        x += w
        rowh = max(rowh, h)
    return widgets, y + rowh


def group(title, color, items):
    widgets, height = place(items)
    return {"definition": {"title": title, "background_color": color, "show_title": True, "type": "group",
                           "layout_type": "ordered", "widgets": widgets},
            "layout": {"x": 0, "y": 0, "width": 12, "height": height + 1}}


RUN_LINKS = [
    {"label": "Open this run's trace", "link": DD_APP + "/apm/trace/{{%s.value}}" % RUN},
    {"label": "Open this run's logs", "link": DD_APP + "/logs?query=%s%%3A{{%s.value}}" % (RUN, RUN)},
]
HOUR, DAY = 3600, 86400
dz = lambda *qs: " + ".join("default_zero(%s)" % q for q in qs)

# ================================================================ 1 · Summary
def runs_req(p, palette, missed=False):
    q = mq("q1", cnt("executions", "pipeline:%s" % p, roll=DAY).replace("$Pipeline,", ""))
    if missed:
        return series([q], [{"formula": "clamp_min(1 - default_zero(q1), 0)", "alias": "%s: no run" % LABEL[p]}], palette=palette)
    return series([q], [{"formula": "default_zero(q1)", "alias": "%s: runs" % LABEL[p]}], palette=palette)


summary = group("1 · Summary", "blue", [
    tile("Runs completed", [mq("q1", cnt("executions", "status:completed"))], "default_zero(q1)", "ok"),
    tile("Runs needing attention", [mq("q1", cnt("executions", "status:completed_with_errors")),
                                    mq("q2", cnt("executions", "status:failed"))], dz("q1", "q2"), "fail"),
    tile("Payables generated", [mq("q1", cnt("payables.generated", payer=True))], "default_zero(q1)"),
    tile("Claim files generated", [mq("q1", cnt("files.generated", payer=True))], "default_zero(q1)"),
    tile("Claim files not in the bucket", [mq("q1", cnt("files.missing", payer=True)),
                                           mq("q2", cnt("files_errors", payer=True))], dz("q1", "q2"), "fail"),
    tile("Records failed", [mq("q1", cnt("records.failed"))], "default_zero(q1)", "fail"),
    chart("Runs per day (red bar = no run that day; schedule is 12:30 AM PT)", [
        runs_req(CAP, "green"), runs_req(OUT_P, "cool"),
        runs_req(CAP, "red", missed=True), runs_req(OUT_P, "orange", missed=True)],
        markers=[{"value": "y = 1", "display_type": "info dashed", "label": "1 run expected per pipeline"}]),
    chart("Runs needing attention", [series(
        [mq("q1", cnt("executions", "status:completed_with_errors", group=["pipeline"], roll=HOUR)),
         mq("q2", cnt("executions", "status:failed", group=["pipeline"], roll=HOUR))],
        [{"formula": "q1", "alias": "Completed with errors"}, {"formula": "q2", "alias": "Failed"}], palette="warm")]),
    chart("Run duration (minutes)", [series(
        [mq("q1", dist("max", "duration", group=["pipeline"], roll=HOUR))],
        [{"formula": "q1 / 60000", "alias": "Run duration"}])], duration=True),
    chart("Payables generated per run", [series(
        [mq("q1", cnt("payables.generated", group=["pipeline"], payer=True, roll=HOUR))],
        [{"formula": "q1", "alias": "Payables"}])]),
])

# ================================================================ 2 · Daily Runs
daily = group("2 · Daily Runs", "vivid_blue", [
    note("Capitation and Outreach are scheduled daily at **12:30 AM Pacific Time**. A run's **ID** is its trace ID. "
         "Click a row in the runs table to open that run's trace or logs. The missed-run check alerts at 1:30 AM PT "
         "if a run has not started.", h=1, color="blue"),
    table("Runs by status", [mq("q1", cnt("executions", "status:completed", group=["pipeline"])),
                             mq("q2", cnt("executions", "status:completed_with_errors", group=["pipeline"])),
                             mq("q3", cnt("executions", "status:failed", group=["pipeline"])),
                             mq("q4", cnt("executions", group=["pipeline"]))],
          [col("default_zero(q1)", "Completed", "ok"), col("default_zero(q2)", "Completed with errors", "warn"),
           col("default_zero(q3)", "Failed", "fail"), col("default_zero(q4)", "Total")], w=8, h=3),
    status("Missed-run checks (1:30 AM PT)", 'tag:"%s" tag:"check:daily-run"' % WF, w=4, h=3),
    table("Runs: ID, pipeline, status, code version and duration (minutes)",
          [lq("q1", "%s %s" % (ev("RUN_COMPLETED"), LOGS), "max", "@attributes.duration_ms",
              [(RUN, 500), ("@attributes.pipeline", 2), ("@attributes.status", 3), ("version", 3)])],
          [col("q1 / 60000", "Duration (min)")], h=4, links=RUN_LINKS),
    stream("Run starts: actual start (time) vs scheduled start",
           "%s %s" % (ev("RUN_STARTED"), LOGS),
           ["@attributes.pipeline", "@attributes.scheduled_start", "@attributes.trigger", "trace_id", "version"], w=6, h=4),
    stream("Run ends: end time, status and duration (ms)",
           "%s %s" % (ev("RUN_COMPLETED", "RUN_FAILED"), LOGS),
           ["@attributes.pipeline", "@attributes.status", "@attributes.duration_ms", "@attributes.failed_stage",
            "trace_id", "version"], w=6, h=4),
])

# ================================================================ 3 · Record Retrieval
retrieval = group("3 · Records Retrieved from HealthCloud", "vivid_green", [
    table("Records retrieved by source", [
        mq("q1", cnt("records.received", "source:accounts", group=["pipeline"])),
        mq("q2", cnt("records.received", "source:time_trackers", group=["pipeline"])),
        mq("q3", cnt("records.received", "source:decline", group=["pipeline"])),
        mq("q4", cnt("records.received", "source:outreach", group=["pipeline"])),
        mq("q5", cnt("records.received", group=["pipeline"]))],
        [col("default_zero(q1)", "Accounts"), col("default_zero(q2)", "Time trackers"),
         col("default_zero(q3)", "Decline"), col("default_zero(q4)", "Outreach"), col("default_zero(q5)", "Total")],
        w=8, h=3),
    tile("HealthCloud connection failures", [
        mq("q1", "count:%ssalesforce_auth_duration%s.as_count()" % (M, mf("outcome:error"))),
        mq("q2", "count:%ssalesforce_query_duration%s.as_count()" % (M, mf("outcome:error")))],
        dz("q1", "q2"), "fail", w=4, h=3),
])

# ================================================================ 4 · Business Validation Exceptions
exceptions = group("4 · Business Validation Exceptions", "orange", [
    note("**Yellow** = records left out by a business rule (reported, processing continues). "
         "**Red** = records that failed and need action.", color="yellow"),
    table("Records skipped by rule, per payer contract", [
        mq("q1", cnt("records.skipped", "reason:el_portal_contract_mismatch", group=["pipeline", "payer", "contract"], payer=True)),
        mq("q2", cnt("records.skipped", group=["pipeline", "payer", "contract"], payer=True))],
        [col("default_zero(q1)", "EL portal contract mismatch", "warn"), col("default_zero(q2)", "Total", "warn")], w=7),
    table("Records failed", [
        mq("q1", cnt("records.failed", "kind:validation", group=["pipeline"])),
        mq("q2", cnt("records.failed", "kind:runtime", group=["pipeline"])),
        mq("q3", cnt("records.failed", group=["pipeline"]))],
        [col("default_zero(q1)", "Validation", "fail"), col("default_zero(q2)", "Runtime", "fail"),
         col("default_zero(q3)", "Total", "fail")], w=5),
])

# ================================================================ 5 · Payables
PC = ["pipeline", "payer", "contract"]
payables = group("5 · Payables", "green", [
    note("A payer with no payables is sent as **0 with contract NONE**. Payable tables show **0** rather than blank, "
         "so a contract with no payables reads as 0 (acceptance criterion 4).", color="green"),
    table("Payables per payer contract, per run",
          [lq("q1", "%s %s" % (ev("PAYER_COUNTS"), LOGS_PC), "sum", "@attributes.payables_generated",
              [(RUN, 30), ("@attributes.payer", 30), ("@attributes.contract", 10)]),
           lq("q2", "%s %s" % (ev("PAYER_COUNTS"), LOGS_PC), "sum", "@attributes.files_generated",
              [(RUN, 30), ("@attributes.payer", 30), ("@attributes.contract", 10)])],
          [col("default_zero(q1)", "Payables generated", show_zero=True),
           col("default_zero(q2)", "Claim files generated", show_zero=True)], h=4, sort_by=0, links=RUN_LINKS),
    table("Payables per payer contract", [
        mq("q1", cnt("payables.generated", group=PC, payer=True)),
        mq("q2", cnt("claims.nonpayable", group=PC, payer=True)),
        mq("q3", cnt("claims.aggregated", group=PC, payer=True))],
        [col("default_zero(q1)", "Payables generated", show_zero=True),
         col("default_zero(q2)", "Not payable (price 0)", show_zero=True),
         col("default_zero(q3)", "Added to an existing claim group", show_zero=True)], h=4, sort_by=0),
    chart("Payables generated per run, by payer", [series(
        [mq("q1", cnt("payables.generated", group=["payer"], payer=True, roll=HOUR))],
        [{"formula": "q1", "alias": "Payables"}])], w=8, h=3),
    toplist("Payables by payer contract (total)",
            cnt("payables.generated", group=["payer", "contract"], payer=True), "Payables", w=4, h=3),
])

# ================================================================ 6 · Claim Files
files = group("6 · Claim Files: Generated and Placed in the Bucket", "purple", [
    tile("Generated", [mq("q1", cnt("files.generated", payer=True))], "default_zero(q1)", w=3),
    tile("Placed in the bucket", [mq("q1", cnt("files.placed", payer=True))], "default_zero(q1)", "ok", w=3),
    tile("Missing from the bucket", [mq("q1", cnt("files.missing", payer=True))], "default_zero(q1)", "fail", w=3),
    tile("Could not be written", [mq("q1", cnt("files_errors", payer=True))], "default_zero(q1)", "fail", w=3),
    table("Claim files per payer contract (red = generated and placed don't match)", [
        mq("q1", cnt("files.generated", group=PC, payer=True)),
        mq("q2", cnt("files.placed", group=PC, payer=True)),
        mq("q3", cnt("files.missing", group=PC, payer=True)),
        mq("q4", cnt("files_errors", group=PC, payer=True))],
        [col("default_zero(q1)", "Generated"), col("default_zero(q2)", "Placed in the bucket"),
         col("default_zero(q1) - default_zero(q2)", "Not placed (mismatch)", "mismatch"),
         col("default_zero(q3)", "Missing after upload", "fail"), col("default_zero(q4)", "Could not be written", "fail")],
        h=4, sort_by=0),
    chart("Claim files generated vs placed", [
        series([mq("q1", cnt("files.generated", payer=True, roll=HOUR))], [{"formula": "q1", "alias": "Generated"}], palette="cool"),
        series([mq("q1", cnt("files.placed", payer=True, roll=HOUR))], [{"formula": "q1", "alias": "Placed"}], palette="green"),
        series([mq("q1", cnt("files.missing", payer=True, roll=HOUR))], [{"formula": "q1", "alias": "Missing"}], palette="red")],
        w=8, h=3),
    toplist("Claim files generated by payer contract (total)",
            cnt("files.generated", group=["payer", "contract"], payer=True), "Files", w=4, h=3),
])

# ================================================================ 7 · Processing Time
CALLS = [("salesforce_query", "HealthCloud query"), ("s3_upload", "Bucket upload"),
         ("dynamodb_write", "Database write"), ("dynamodb_query", "Database query")]
proc = group("7 · Processing Time", "vivid_orange", [
    chart("Run duration (minutes)", [series(
        [mq("q1", dist("max", "duration", group=["pipeline"], roll=HOUR))],
        [{"formula": "q1 / 60000", "alias": "Run"}])], duration=True),
    chart("Stage duration (minutes)", [series(
        [mq("q1", dist("max", "processing.duration", group=["stage"], roll=HOUR))],
        [{"formula": "q1 / 60000", "alias": "Stage"}])], duration=True),
    table("Stage duration (minutes)", [
        mq("q1", dist("avg", "processing.duration", group=["pipeline", "stage"]), "avg"),
        mq("q2", dist("max", "processing.duration", group=["pipeline", "stage"]), "max")],
        [col("q1 / 60000", "Average"), col("q2 / 60000", "Longest")], w=6, h=4),
    table("Run duration per run (minutes)",
          [lq("q1", "%s %s" % (ev("RUN_COMPLETED"), LOGS), "max", "@attributes.duration_ms",
              [(RUN, 500), ("@attributes.pipeline", 2), ("version", 3)])],
          [col("q1 / 60000", "Duration (min)")], w=6, h=4, links=RUN_LINKS),
    chart("Time per external call (seconds)", [series(
        [mq("q%d" % i, dist("avg", "%s_duration" % c), "avg") for i, (c, _) in enumerate(CALLS, 1)],
        [{"formula": "q%d / 1000" % i, "alias": n} for i, (_, n) in enumerate(CALLS, 1)], display="line")],
        duration=True),
])

# ================================================================ 8 · Pipeline Health
def call_errors(name, call):
    return mq(name, "count:%s%s_duration%s by {pipeline}.as_count()" % (M, call, mf("outcome:error", "pipeline:*")))


health = group("8 · Pipeline Health", "vivid_pink", [
    table("Failures by component", [
        mq("q1", cnt("records.failed", group=["pipeline"])),
        mq("q2", cnt("files_errors", group=["pipeline"], payer=True)),
        mq("q3", cnt("files.missing", group=["pipeline"], payer=True)),
        call_errors("q4", "s3_upload"),
        mq("q5", cnt("failures", group=["pipeline"]))],
        [col("default_zero(q1)", "Payable generation", "fail"), col("default_zero(q2)", "File generation", "fail"),
         col(dz("q3", "q4"), "Bucket upload", "fail"), col("default_zero(q5)", "Failed runs", "fail")], w=7),
    table("Failed runs by stage", [mq("q1", cnt("failures", group=["pipeline", "stage"]))],
          [col("default_zero(q1)", "Failed runs", "fail")], w=5),
    table("Server and database availability: failed calls", [
        call_errors("q1", "salesforce_auth"), call_errors("q2", "salesforce_query"), call_errors("q3", "salesforce_update"),
        call_errors("q4", "s3_upload"), call_errors("q5", "s3_read"), call_errors("q6", "s3_list"),
        call_errors("q7", "dynamodb_read"), call_errors("q8", "dynamodb_write"), call_errors("q9", "dynamodb_query"),
        call_errors("q10", "secrets_read"), call_errors("q11", "sns_publish")],
        [col(dz("q1", "q2", "q3"), "HealthCloud", "fail"), col(dz("q4", "q5", "q6"), "Bucket", "fail"),
         col(dz("q7", "q8", "q9"), "Database", "fail"), col("default_zero(q10)", "Credentials store", "fail"),
         col("default_zero(q11)", "Notifications", "fail"),
         col(dz(*["q%d" % i for i in range(1, 12)]), "Total", "fail")], w=8),
    status("Availability alerts", 'tag:"%s" tag:"check:availability"' % WF, w=4, h=3),
    stream("Failed runs: stage and error (open a row for the run's trace and logs)",
           "%s %s" % (ev("RUN_FAILED"), LOGS),
           ["@attributes.pipeline", "@attributes.failed_stage", "@attributes.error_type", "trace_id", "version"]),
])

# ================================================================ 9 · Deployments
deploy = group("9 · Deployments", "gray", [
    table("Code version per environment and pipeline",
          [lq("q1", "%s %s %s -@attributes.pipeline:rebill" % (ev("RUN_STARTED"), LWF, SVC), "count", None,
              [("env", 5), ("@attributes.pipeline", 2), ("version", 20)])],
          [col("q1", "Runs started")], w=5, h=3),
    chart("Runs per code version (markers = Jenkins deployments)", [series(
        [mq("q1", cnt("executions", group=["version"], roll=HOUR))], [{"formula": "q1", "alias": "Runs"}])], w=7, h=3),
    ({"title": "Deployment history from Jenkins: status, duration and version", "title_size": "16", "title_align": "left",
      "type": "list_stream",
      "requests": [{"query": {"data_source": "event_stream", "query_string": "%s" % JENKINS, "event_size": "l"},
                    "columns": [{"field": "stream", "width": "auto"}],
                    "response_format": "event_list"}]}, 7, 4),
    stream("Code version used by each run", "%s %s" % (ev("RUN_STARTED"), LOGS),
           ["@attributes.pipeline", "trace_id", "version"], w=5, h=4),
])

# ================================================================ 11 · Alerts
open_q = 'tag:"%s" tag:"pipeline:%s" status:(alert OR warn OR "no data")'
alerts = group("10 · Open Alerts", "red", [
    status("Capitation (each alert shows payer and contract)", open_q % (WF, CAP), w=6),
    status("Outreach (each alert shows payer and contract)", open_q % (WF, OUT_P), w=6),
])

# ================================================================ 11 · Activity Log
activity = group("11 · Activity Log", "white", [
    stream("Run events", "%s %s" % (ev("RUN_STARTED", "RUN_COMPLETED", "RUN_FAILED"), LOGS),
           [EV, "@attributes.pipeline", "@attributes.status", "@attributes.duration_ms", "trace_id", "version"], h=4),
    stream("Claim files missing from the bucket (counts only)", "%s %s" % (ev("FILES_MISSING"), LOGS),
           ["@attributes.pipeline", "@attributes.folder", "@attributes.files_missing", "trace_id", "version"]),
])

# ================================================================ dashboard
intro = note(
    "**Claim processor operations: Capitation and Outreach.** Follows each daily run from records "
    "retrieved from HealthCloud, to payables, to claim files placed in the bucket. Filters: Environment, Pipeline, "
    "Payer, Contract, Version. Generated by `claim-processor/generate.py`. "
    "Edits made in the Datadog UI are lost on the next import.\n\n"
    "**How to read it.** **Red** = a failure that needs action; **green** = none. **Yellow** = a business exception "
    "that is reported but does not stop processing. In tables, a blank cell means none. Payable tables are the "
    "exception: they show 0. Pick a time range that covers at least one run. **No member data** is shown on this dashboard.",
    h=3)
top = [{"definition": intro[0], "layout": {"x": 0, "y": 0, "width": 12, "height": intro[2]}}]
y = intro[2]
for g in [summary, daily, retrieval, exceptions, payables, files, proc, health, deploy, alerts, activity]:
    g["layout"]["y"] = y
    y += g["layout"]["height"]
    top.append(g)

TV = lambda name, prefix, vals=(), default="*": {"name": name, "prefix": prefix, "available_values": list(vals), "default": default}
dash = {
    "title": "Claim Processor: Capitation & Outreach Operations",
    "description": "cmd-claim-processor daily runs (Capitation, Outreach) against the 12:30 AM PT schedule: records retrieved, payables per payer contract, claim files generated and placed in the bucket, processing time, failures by component, Jenkins deployments and open alerts. No member data.",
    "widgets": top,
    "template_variables": [
        TV("Environment", "env", [], "dev"),
        TV("Pipeline", "pipeline", [CAP, OUT_P]),
        TV("Payer", "payer"),
        TV("Contract", "contract"),
        TV("Version", "version"),
    ],
    "template_variable_presets": [
        {"name": LABEL[p], "template_variables": [{"name": "Pipeline", "values": [p]}]} for p in (CAP, OUT_P)
    ],
    "layout_type": "ordered", "notify_list": [], "pause_auto_refresh": False, "reflow_type": "fixed",
}
os.makedirs(os.path.join(OUT, "monitors"), exist_ok=True)
with open(os.path.join(OUT, "dashboard.json"), "w") as fh:
    json.dump(dash, fh, indent=2, ensure_ascii=False)
    fh.write("\n")

# ---------------------------------------------------------------- monitors
# Named "[DEV] Capitation & Outreach : <alert name>". Each one names the acceptance criterion (AC) or requirement-sheet
# section it serves. Multi-alert monitors group by pipeline (and payer / contract where the metric has them), so every
# alert says which pipeline and payer contract it is about (AC 9).
PREFIX = "[DEV] Capitation & Outreach : "
NOTIFY = "@webhook-Clinnexus-Dev-Alerts"            # Google Chat webhook for the dev workspace
ENV = "env:dev"
MON_F = "{%s,%s,%s,%s}" % (ENV, SVC, MWF, NOT_REBILL)
MON_LOGS = "%s %s %s" % (SVC, LWF, ENV)
BOTH = ["pipeline:%s" % CAP, "pipeline:%s" % OUT_P]
DASH = "See the **Claim Processor: Capitation & Outreach Operations** dashboard"
WHO = "Pipeline: {{pipeline.name}}"
WHO_PC = "Pipeline: {{pipeline.name}} | Payer: {{payer.name}} | Contract: {{contract.name}}"


def mfilt(*extra):
    return "{%s}" % ",".join([ENV, SVC, MWF, NOT_REBILL] + list(extra))


def msum(metric, *extra, group=()):
    g = list(group)
    return "sum:%s%s%s%s.as_count()" % (M, metric, mfilt(*(list(extra) + [t + ":*" for t in g])),
                                      " by {%s}" % ",".join(g) if g else "")


def message(what, where, action, who):
    return ("{{#is_alert}}%s{{/is_alert}}\n{{#is_recovery}}Resolved: this alert has cleared.{{/is_recovery}}\n\n%s\n\n"
            "**Where to look:** %s > %s.\n**What to do:** %s\n\n%s") % (what, who, DASH, where, action, NOTIFY)


def monitor(slug, name, mtype, query, msg, tags, crit, prio, options=None):
    o = {"thresholds": {"critical": crit}, "notify_audit": False, "include_tags": True,
         "require_full_window": False, "notify_no_data": False, "renotify_interval": 0}
    if mtype == "log alert":
        o.update({"enable_logs_sample": False, "groupby_simple_monitor": False})
        o.pop("require_full_window")
    o.update(options or {})
    return slug, {"name": PREFIX + name, "type": mtype, "query": query, "message": msg,
                  "tags": [WF, ENV, "service:claim-generator", "team:incident-response"] + tags,
                  "priority": prio, "options": o}


def daily_check(hour, minute):
    return {"scheduling_options": {"custom_schedule": {"recurrences": [
        {"rrule": "FREQ=DAILY;INTERVAL=1;BYHOUR=%d;BYMINUTE=%d" % (hour, minute), "timezone": "America/Los_Angeles"}]}},
        "include_tags": False}


mons = []


def pipeline_monitors(p):
    """Every alert for one pipeline. Filters to pipeline:<p> and is tagged only with that pipeline, so it shows in
    that pipeline's Open Alerts widget only."""
    L = LABEL[p]
    P = "pipeline:%s" % p
    tags = lambda check, ac: [P, "check:%s" % check, "ac:%s" % ac]
    who = "Pipeline: %s" % L
    who_pc = "Pipeline: %s | Payer: {{payer.name}} | Contract: {{contract.name}}" % L
    s = L.lower()

    def ms(metric, *extra, group=()):
        return msum(metric, P, *extra, group=group)

    def call_err(calls):
        return " + ".join("default_zero(count:%s%s_duration%s.as_count())" % (M, c, mfilt(P, "outcome:error")) for c in calls)

    out = [
        # ---- Run overview: did the pipeline run and complete? (AC 2, 5)
        monitor("%s-run-did-not-start" % s, "%s - Run did not start by 1:30 AM PT" % L, "log alert",
                'logs("%s @attributes.pipeline:%s %s").index("*").rollup("count").last("2h") < 1' % (ev("RUN_STARTED"), p, MON_LOGS),
                message("%s did not start its 12:30 AM PT run. Today counts as a missed run." % L,
                        "1 · Summary (Runs per day) and 2 · Daily Runs",
                        "Check the job's schedule and trigger, then start the run manually if needed.", who),
                tags("daily-run", 5), 1, 1, daily_check(1, 30)),
        monitor("%s-run-did-not-finish" % s, "%s - Run did not finish by 2:30 AM PT" % L, "log alert",
                'logs("%s @attributes.pipeline:%s %s").index("*").rollup("count").last("2h") < 1' % (ev("RUN_COMPLETED", "RUN_FAILED"), p, MON_LOGS),
                message("%s has not reported a completed or failed run since 12:30 AM PT. The run may be stuck or may not have started." % L,
                        "2 · Daily Runs", "Check whether the job is still running and look at its latest logs.", who),
                tags("daily-run", 2), 1, 1, daily_check(2, 30)),
        monitor("%s-run-failed" % s, "%s - Run failed at stage {{stage.name}}" % L, "query alert",
                "sum(last_1d):%s > 0" % ms("failures", group=["stage"]),
                message("A %s run failed at stage **{{stage.name}}**." % L, "8 · Pipeline Health (Failed runs: stage and error)",
                        "Open the failed run's trace and logs from the dashboard, fix the cause, and re-run.", who),
                tags("job-failure", 7), 0, 1),
        monitor("%s-run-completed-with-errors" % s, "%s - Run completed with errors" % L, "query alert",
                "sum(last_1d):%s > 0" % ms("executions", "status:completed_with_errors"),
                message("A %s run completed but reported errors." % L, "2 · Daily Runs and 4 · Business Validation Exceptions",
                        "Review the failed records and claim files for this run.", who),
                tags("job-failure", 2), 0, 2),
        monitor("%s-run-took-longer-than-60-minutes" % s, "%s - Run took longer than 60 minutes" % L, "query alert",
                "max(last_4h):max:%sduration%s > 3600000" % (M, mfilt(P)),
                message("A %s run took longer than 60 minutes ({{value}} ms)." % L, "7 · Processing Time",
                        "Check which stage slowed down and whether HealthCloud, the bucket or the database were slow.", who),
                tags("duration", 6), 3600000, 3),
        # ---- Files: did every file reach the bucket? (AC 3)
        monitor("%s-claim-files-missing-from-bucket" % s,
                "%s - Claim files missing from the bucket for {{payer.name}} {{contract.name}}" % L, "query alert",
                "sum(last_1d):%s > 0" % ms("files.missing", group=["payer", "contract", "folder"]),
                message("{{value}} %s claim file(s) were not found in the bucket folder {{folder.name}} after upload." % L,
                        "6 · Claim Files", "Re-upload the missing files and confirm they are in the folder.", who_pc),
                tags("file-placement", 3), 0, 1),
        monitor("%s-claim-files-generated-and-placed-do-not-match" % s,
                "%s - Claim files generated and placed do not match for {{payer.name}} {{contract.name}}" % L, "query alert",
                "sum(last_1d):default_zero(%s) - default_zero(%s) > 0" % (
                    ms("files.generated", group=["payer", "contract"]), ms("files.placed", group=["payer", "contract"])),
                message("{{value}} more %s claim file(s) were generated than were placed in the bucket." % L,
                        "6 · Claim Files (Not placed column)",
                        "Compare the run's generated files with the bucket folder and place any missing ones.", who_pc),
                tags("file-placement", 3), 0, 2, {"evaluation_delay": 900}),
        monitor("%s-claim-files-could-not-be-written" % s,
                "%s - Claim files could not be written for {{payer.name}} {{contract.name}}" % L, "query alert",
                "sum(last_1d):%s > 0" % ms("files_errors", group=["payer", "contract"]),
                message("{{value}} %s claim file(s) could not be written." % L,
                        "8 · Pipeline Health (Failures by component: File generation)",
                        "Check the run's logs for the file-generation error and re-run for this payer contract.", who_pc),
                tags("file-generation", 7), 0, 1),
        # ---- Payables (AC 4, 7)
        monitor("%s-records-failed-during-payable-generation" % s, "%s - Records failed during payable generation" % L, "query alert",
                "sum(last_1d):%s > 0" % ms("records.failed", group=["kind"]),
                message("{{value}} %s record(s) failed ({{kind.name}}) during payable generation." % L,
                        "8 · Pipeline Health (Failures by component: Payable generation)",
                        "Review the failed records in the run's logs. Validation failures need a data fix; runtime failures need a re-run.", who),
                tags("payable-generation", 7), 0, 2),
        monitor("%s-no-payables-generated" % s, "%s - No payables generated" % L, "query alert",
                "sum(last_1d):%s < 1" % ms("payables.generated"),
                message("The latest %s run generated no payables for any payer contract." % L, "5 · Payables",
                        "Confirm this is expected (for example, no eligible records this period). If not, check records retrieved from HealthCloud.", who),
                tags("payable-generation", 4), 1, 3),
    ]
    # ---- Pipeline health: server and database availability (requirement sheet)
    for slug, name, calls, action in [
            ("bucket-upload-failures", "Bucket upload failures", ["s3_upload"],
             "Check the bucket's permissions and availability, then re-upload the run's files."),
            ("healthcloud-unavailable", "HealthCloud unavailable", ["salesforce_auth", "salesforce_query", "salesforce_update"],
             "Check HealthCloud status and the job's HealthCloud credentials."),
            ("database-unavailable", "Database unavailable", ["dynamodb_read", "dynamodb_write", "dynamodb_query"],
             "Check the database's availability and throttling.")]:
        out.append(monitor("%s-%s" % (s, slug), "%s - %s" % (L, name), "query alert",
                           "sum(last_1h):%s > 0" % call_err(calls),
                           message("%s: {{value}} failed call(s) from the %s run in the last hour." % (name, L),
                                   "8 · Pipeline Health (Server and database availability)", action, who),
                           tags("availability", 7), 0, 2))
    return out


for p in (CAP, OUT_P):
    mons += pipeline_monitors(p)

# ---- Deployments (AC 8). One job serves both pipelines, so one deployment alert covers both.
mons.append(monitor(
    "jenkins-deployment-failed", "Jenkins deployment failed", "event-v2 alert",
    'events("%s status:error").rollup("count").last("1h") > 0' % JENKINS,
    message("A Jenkins deployment of the claim processor failed. It affects both Capitation and Outreach.", "9 · Deployments",
            "Check the Jenkins build log. Runs keep using the previously deployed version until a deployment succeeds.",
            "Pipelines: Capitation and Outreach"),
    ["pipeline:%s" % CAP, "pipeline:%s" % OUT_P, "check:deployment", "ac:8"], 0, 2))

mdir = os.path.join(OUT, "monitors")
for f in os.listdir(mdir):
    if f[:2].isdigit() and f.endswith(".json"):
        os.remove(os.path.join(mdir, f))
for i, (slug, body) in enumerate(mons, 1):
    with open(os.path.join(mdir, "%02d-%s.json" % (i, slug)), "w") as fh:
        json.dump(body, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
print(len(mons), "monitors")
