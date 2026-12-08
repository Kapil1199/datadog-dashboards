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
CAP, OUT_P, REB = "capitation", "decline_outreach", "rebill"
LABEL = {CAP: "Capitation", OUT_P: "Outreach", REB: "Rebill"}
JENKINS = "source:jenkins service:claim-generator"
DD_APP = "https://app.datadoghq.com"

# ---------------------------------------------------------------- filters
def mf(*extra, payer=False, rebill=False):
    tags = ["$Environment"]
    if rebill:
        tags += ["$Payer-Contract", "pipeline:%s" % REB]
    else:
        tags += ["$Pipeline"] + (["$Payer", "$Contract"] if payer else [])
    tags += ["$Version", SVC, MWF] + list(extra)
    return "{%s}" % ",".join(tags)


def by(*tags):
    """by-clause plus the matching <tag>:* filters (guideline 3.2: no N/A rows)."""
    return [t + ":*" for t in tags], " by {%s}" % ",".join(tags)


def cnt(metric, *extra, group=(), payer=False, rebill=False, roll=None):
    filt, clause = by(*group) if group else ([], "")
    q = "sum:%s%s%s%s.as_count()" % (M, metric, mf(*(list(extra) + filt), payer=payer, rebill=rebill), clause)
    return q + (".rollup(sum, %d)" % roll if roll else "")


def dist(agg, metric, *extra, group=(), roll=None):
    filt, clause = by(*group) if group else ([], "")
    q = "%s:%s%s%s%s" % (agg, M, metric, mf(*(list(extra) + filt)), clause)
    return q + (".rollup(%s, %d)" % ("max" if agg in ("max", "p95") else "avg", roll) if roll else "")


LOGS = "%s %s $Environment $Version @attributes.pipeline:$Pipeline.value" % (LWF, SVC)
LOGS_PC = LOGS + " @attributes.payer:$Payer.value @attributes.contract:$Contract.value"


def ev(*names):
    return "%s:(%s)" % (EV, " OR ".join(names)) if len(names) > 1 else "%s:%s" % (EV, names[0])


# ---------------------------------------------------------------- readable tag values (guideline 2.5)
NAMES = {
    "capitation": "Capitation", "decline_outreach": "Outreach", "rebill": "Rebill",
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
    compute = {"aggregation": agg}
    if measure:
        compute["metric"] = measure
    sort = {"aggregation": agg, "order": "desc"}
    if measure:
        sort["metric"] = measure
    return {"data_source": "logs", "name": name, "indexes": ["*"], "search": {"query": search},
            "compute": compute, "storage": "hot",
            "group_by": [{"facet": g, "limit": 500, "sort": sort} for g in group]}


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
              [RUN, "@attributes.pipeline", "@attributes.status", "version"])],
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
              [RUN, "@attributes.pipeline", "@attributes.payer", "@attributes.contract"]),
           lq("q2", "%s %s" % (ev("PAYER_COUNTS"), LOGS_PC), "sum", "@attributes.files_generated",
              [RUN, "@attributes.pipeline", "@attributes.payer", "@attributes.contract"])],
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
        mq("q2", dist("p95", "processing.duration", group=["pipeline", "stage"]), "max"),
        mq("q3", dist("max", "processing.duration", group=["pipeline", "stage"]), "max")],
        [col("q1 / 60000", "Average"), col("q2 / 60000", "95th percentile"), col("q3 / 60000", "Longest")], w=6, h=4),
    table("Run duration per run (minutes)",
          [lq("q1", "%s %s" % (ev("RUN_COMPLETED"), LOGS), "max", "@attributes.duration_ms",
              [RUN, "@attributes.pipeline", "version"])],
          [col("q1 / 60000", "Duration (min)")], w=6, h=4, links=RUN_LINKS),
    chart("Time per external call, 95th percentile (seconds)", [series(
        [mq("q%d" % i, dist("p95", "%s_duration" % c), "max") for i, (c, _) in enumerate(CALLS, 1)],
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

# ================================================================ 9 · Rebill Worksheets
REBILL_LOGS = "%s %s $Environment $Version @attributes.pipeline:%s" % (LWF, SVC, REB)
rebill = group("9 · Rebill Worksheets", "vivid_purple", [
    note("Rebill starts when a worksheet is uploaded, not on a schedule. It reports per payer contract "
         "(filter: **Payer-Contract**). Worksheet names and exception-report links are not shown.", color="purple"),
    tile("Worksheets received", [mq("q1", cnt("files.received", rebill=True))], "default_zero(q1)", w=3),
    tile("Worksheets completed", [mq("q1", cnt("files.completed", "status:completed", rebill=True))], "default_zero(q1)", "ok", w=3),
    tile("Worksheets failed", [mq("q1", cnt("files.completed", "status:failed", rebill=True))], "default_zero(q1)", "fail", w=3),
    tile("Rows unaccounted (must be 0)", [mq("q1", cnt("records.unaccounted", rebill=True))], "default_zero(q1)", "fail", w=3),
    table("Worksheet rows to replacement claims, per payer contract", [
        mq("q%d" % i, cnt(m, group=["payer_contract"], rebill=True)) for i, m in enumerate(
            ["records.in_file", "claims.generated", "records.held", "records.unaccounted", "claims.placed",
             "claims.write_failed"], 1)],
        [col("default_zero(q1)", "Rows in worksheet"), col("default_zero(q2)", "Claims generated"),
         col("default_zero(q3)", "Held", "warn"), col("default_zero(q4)", "Unaccounted", "fail"),
         col("default_zero(q5)", "Claims placed"), col("default_zero(q2) - default_zero(q5)", "Not placed (mismatch)", "mismatch"),
         col("default_zero(q6)", "Could not be placed", "fail")], w=8, h=4, sort_by=0),
    table("Held rows by reason", [mq("q1", cnt("records.held", group=["reason"], rebill=True))],
          [col("default_zero(q1)", "Rows", "warn")], w=4, h=4),
    table("Worksheet checks", [
        mq("q1", cnt("files.duplicate", rebill=True)), mq("q2", cnt("claims.repeat_rebill", rebill=True)),
        mq("q3", cnt("files.layout_failed", rebill=True)), mq("q4", cnt("verification.unavailable", rebill=True)),
        mq("q5", cnt("exception_report.failed", rebill=True))],
        [col("default_zero(q1)", "Duplicate worksheets", "warn"), col("default_zero(q2)", "Rows already rebilled", "warn"),
         col("default_zero(q3)", "Layout check failed", "fail"), col("default_zero(q4)", "HealthCloud or CTT unavailable", "fail"),
         col("default_zero(q5)", "Exception report not stored", "fail")], w=12, h=2, sort_by=0),
    chart("Time from worksheet upload to pickup (minutes)", [series(
        [mq("q1", "p95:%sprocessing.lag%s by {trigger}" % (M, mf("trigger:*", rebill=True)), "max")],
        [{"formula": "q1 / 60000", "alias": "Wait"}], display="line")], duration=True),
])

# ================================================================ 10 · Deployments
deploy = group("10 · Deployments", "gray", [
    table("Code version per environment and pipeline",
          [lq("q1", "%s %s %s" % (ev("RUN_STARTED", "FILE_RECEIVED"), LWF, SVC), "count", None,
              ["env", "@attributes.pipeline", "version"])],
          [col("q1", "Runs started")], w=5, h=3),
    chart("Runs per code version (markers = Jenkins deployments)", [series(
        [mq("q1", cnt("executions", group=["version"], roll=HOUR))], [{"formula": "q1", "alias": "Runs"}])], w=7, h=3),
    ({"title": "Deployment history from Jenkins: status, duration and version", "title_size": "16", "title_align": "left",
      "type": "list_stream",
      "requests": [{"query": {"data_source": "ci_pipeline_stream",
                              "query_string": "ci_level:pipeline @ci.provider.name:jenkins @ci.pipeline.name:*claim*processor* $Environment",
                              "indexes": []},
                    "columns": [{"field": "timestamp", "width": "auto"}, {"field": "@ci.status", "width": "auto"},
                                {"field": "@duration", "width": "auto"}, {"field": "@ci.pipeline.name", "width": "auto"},
                                {"field": "@ci.pipeline.number", "width": "auto"}, {"field": "version", "width": "auto"},
                                {"field": "@git.commit.sha", "width": "auto"}],
                    "response_format": "event_list"}]}, 7, 4),
    stream("Code version used by each run", "%s %s" % (ev("RUN_STARTED"), LOGS),
           ["@attributes.pipeline", "trace_id", "version"], w=5, h=4),
])

# ================================================================ 11 · Alerts
open_q = 'tag:"%s" tag:"pipeline:%s" status:(alert OR warn OR "no data")'
alerts = group("11 · Open Alerts", "red", [
    status("Capitation (each alert shows payer and contract)", open_q % (WF, CAP)),
    status("Outreach (each alert shows payer and contract)", open_q % (WF, OUT_P)),
    status("Rebill (each alert shows payer contract)", open_q % (WF, REB)),
])

# ================================================================ 12 · Activity Log
activity = group("12 · Activity Log", "white", [
    stream("Run events", "%s %s" % (ev("RUN_STARTED", "RUN_COMPLETED", "RUN_FAILED"), LOGS),
           [EV, "@attributes.pipeline", "@attributes.status", "@attributes.duration_ms", "trace_id", "version"], h=4),
    stream("Claim files missing from the bucket (counts only)", "%s %s" % (ev("FILES_MISSING"), LOGS),
           ["@attributes.pipeline", "@attributes.folder", "@attributes.files_missing", "trace_id", "version"]),
    stream("Rebill worksheet events (counts only)",
           "%s %s" % (ev("FILE_RECEIVED", "FILE_COMPLETED", "FILE_DUPLICATE", "LAYOUT_CHECK_FAILED", "REPEAT_REBILL",
                         "RECORDS_HELD", "RECORDS_UNACCOUNTED"), REBILL_LOGS),
           [EV, "@attributes.status", "@attributes.records_in_file", "@attributes.claims_generated",
            "@attributes.records_held", "@attributes.records_unaccounted", "@attributes.reason", "trace_id"]),
])

# ================================================================ dashboard
intro = note(
    "**Claim processor operations: Capitation and Outreach** (Rebill at the end). Follows each daily run from records "
    "retrieved from HealthCloud, to payables, to claim files placed in the bucket. Filters: Environment, Pipeline, "
    "Payer, Contract, Version (Payer-Contract applies to Rebill only). Generated by `claim-processor/generate.py`. "
    "Edits made in the Datadog UI are lost on the next import.\n\n"
    "**How to read it.** **Red** = a failure that needs action; **green** = none. **Yellow** = a business exception "
    "that is reported but does not stop processing. In tables, a blank cell means none. Payable tables are the "
    "exception: they show 0. Pick a time range that covers at least one run. **No member data** is shown on this dashboard.",
    h=3)
top = [{"definition": intro[0], "layout": {"x": 0, "y": 0, "width": 12, "height": intro[2]}}]
y = intro[2]
for g in [summary, daily, retrieval, exceptions, payables, files, proc, health, rebill, deploy, alerts, activity]:
    g["layout"]["y"] = y
    y += g["layout"]["height"]
    top.append(g)

TV = lambda name, prefix, vals=(), default="*": {"name": name, "prefix": prefix, "available_values": list(vals), "default": default}
dash = {
    "title": "Claim Processor: Capitation & Outreach Operations",
    "description": "cmd-claim-processor daily runs (Capitation, Outreach) against the 12:30 AM PT schedule: records retrieved, payables per payer contract, claim files generated and placed in the bucket, processing time, failures by component, Jenkins deployments and open alerts. Rebill worksheets at the end. No member data.",
    "widgets": top,
    "template_variables": [
        TV("Environment", "env", [], "dev"),
        TV("Pipeline", "pipeline", [CAP, OUT_P, REB]),
        TV("Payer", "payer"),
        TV("Contract", "contract"),
        TV("Payer-Contract", "payer_contract"),
        TV("Version", "version"),
    ],
    "template_variable_presets": [
        {"name": LABEL[p], "template_variables": [{"name": "Pipeline", "values": [p]}]} for p in (CAP, OUT_P, REB)
    ],
    "layout_type": "ordered", "notify_list": [], "pause_auto_refresh": False, "reflow_type": "fixed",
}
os.makedirs(os.path.join(OUT, "monitors"), exist_ok=True)
with open(os.path.join(OUT, "dashboard.json"), "w") as fh:
    json.dump(dash, fh, indent=2, ensure_ascii=False)
    fh.write("\n")

# ---------------------------------------------------------------- monitors
BASE_TAGS = [WF, "env:dev", "team:incident-response"]


def metric_mon(name, query, msg, pipeline, check, crit=0, prio=2, extra_tags=()):
    return {"name": name, "type": "query alert", "query": query, "message": msg + "\n\n__NOTIFY__",
            "tags": BASE_TAGS + ["pipeline:%s" % pipeline, "check:%s" % check] + list(extra_tags), "priority": prio,
            "options": {"thresholds": {"critical": crit}, "notify_audit": False, "on_missing_data": "default",
                        "include_tags": True, "require_full_window": False}}


def log_mon(name, query, msg, pipeline, check, crit=0, prio=2, options=None):
    o = {"thresholds": {"critical": crit}, "notify_audit": False, "on_missing_data": "default",
         "include_tags": True, "enable_logs_sample": False, "groupby_simple_monitor": False}
    o.update(options or {})
    return {"name": name, "type": "log alert", "query": query, "message": msg + "\n\n__NOTIFY__",
            "tags": BASE_TAGS + ["pipeline:%s" % pipeline, "check:%s" % check], "priority": prio, "options": o}


D = "[Dev][Claims]"
E = "env:dev,%s,%s" % (SVC, MWF)
mons = []
for p in (CAP, OUT_P):
    P = LABEL[p]
    mons += [
        ("%s-did-not-start-by-1-30-am-pt" % P.lower(), log_mon(
            "%s[%s] Run did not start by 1:30 AM PT" % (D, P),
            'logs("%s @attributes.pipeline:%s %s @workflow:claim-processing env:dev").index("*").rollup("count").last("2h") < 1' % (ev("RUN_STARTED"), p, SVC),
            "%s did not start its 12:30 AM PT run. Mark the day as a missed run. See Claim Processor dashboard > Run Overview." % P,
            p, "daily-run", crit=1, prio=1,
            options={"include_tags": False, "scheduling_options": {"custom_schedule": {"recurrences": [
                {"rrule": "FREQ=DAILY;INTERVAL=1;BYHOUR=1;BYMINUTE=30", "timezone": "America/Los_Angeles"}]}}})),
        ("%s-run-failed" % P.lower(), metric_mon(
            "%s[%s] Run failed at stage {{stage.name}}" % (D, P),
            "sum(last_1h):sum:%sfailures{%s,pipeline:%s} by {stage}.as_count() > 0" % (M, E, p),
            "%s run failed at stage {{stage.name}}. Open the RUN_FAILED log on the dashboard (Pipeline Health) for the trace and error type." % P,
            p, "job-failure", prio=1)),
        ("%s-files-missing-from-bucket" % P.lower(), metric_mon(
            "%s[%s] Claim files missing from bucket for {{payer.name}} / {{contract.name}}" % (D, P),
            "sum(last_1d):sum:%sfiles.missing{%s,pipeline:%s} by {payer,contract,folder}.as_count() > 0" % (M, E, p),
            "{{value}} claim file(s) not found in {{folder.name}} after upload. Payer {{payer.name}}, contract {{contract.name}}.",
            p, "file-placement", prio=1)),
        ("%s-file-write-errors" % P.lower(), metric_mon(
            "%s[%s] Claim files not written for {{payer.name}} / {{contract.name}}" % (D, P),
            "sum(last_1d):sum:%sfiles_errors{%s,pipeline:%s} by {payer,contract}.as_count() > 0" % (M, E, p),
            "{{value}} claim file(s) could not be written. Payer {{payer.name}}, contract {{contract.name}}.",
            p, "file-generation")),
        ("%s-records-failed" % P.lower(), metric_mon(
            "%s[%s] Records failed during payable generation" % (D, P),
            "sum(last_1d):sum:%srecords.failed{%s,pipeline:%s} by {kind}.as_count() > 0" % (M, E, p),
            "{{value}} record(s) failed ({{kind.name}}) during payable generation.", p, "payable-generation", prio=3)),
        ("%s-run-took-longer-than-60-min" % P.lower(), metric_mon(
            "%s[%s] Run took longer than 60 minutes" % (D, P),
            "max(last_1d):max:%sduration{%s,pipeline:%s} > 3600000" % (M, E, p),
            "%s run took longer than 60 minutes ({{value}} ms). See Processing Time on the dashboard." % P,
            p, "duration", crit=3600000, prio=3)),
        ("%s-dependency-errors" % P.lower(), metric_mon(
            "%s[%s] Salesforce / S3 / DynamoDB call errors" % (D, P),
            "sum(last_1h):default_zero(count:%ssalesforce_auth_duration{%s,pipeline:%s,outcome:error}.as_count()) + default_zero(count:%ss3_upload_duration{%s,pipeline:%s,outcome:error}.as_count()) + default_zero(count:%sdynamodb_write_duration{%s,pipeline:%s,outcome:error}.as_count()) > 0" % (M, E, p, M, E, p, M, E, p),
            "%s could not reach Salesforce, S3 or DynamoDB. See Pipeline Health > availability." % P,
            p, "availability")),
    ]
R = "pipeline:%s" % REB
mons += [
    ("rebill-records-unaccounted", metric_mon(
        "%s[Rebill] P1: worksheet records unaccounted for {{payer_contract.name}}" % D,
        "sum(last_1d):sum:%srecords.unaccounted{%s,%s} by {payer_contract}.as_count() > 0" % (M, E, R),
        "{{value}} worksheet record(s) are not accounted for (in file ≠ generated + held) for {{payer_contract.name}}. This is a P1.",
        REB, "reconciliation", prio=1)),
    ("rebill-records-held", metric_mon(
        "%s[Rebill] Worksheet records held for {{payer_contract.name}}" % D,
        "sum(last_1d):sum:%srecords.held{%s,%s} by {payer_contract}.as_count() > 0" % (M, E, R),
        "{{value}} worksheet record(s) did not become a claim for {{payer_contract.name}}. Check the exception report.",
        REB, "reconciliation", prio=3)),
    ("rebill-claims-write-failed", metric_mon(
        "%s[Rebill] Replacement claims failed to place for {{payer_contract.name}}" % D,
        "sum(last_1d):sum:%sclaims.write_failed{%s,%s} by {payer_contract}.as_count() > 0" % (M, E, R),
        "{{value}} replacement claim(s) could not be placed in the Mirth pickup folder for {{payer_contract.name}}.",
        REB, "file-placement", prio=1)),
    ("rebill-run-failed", metric_mon(
        "%s[Rebill] Run failed at stage {{stage.name}}" % D,
        "sum(last_1h):sum:%sfailures{%s,%s} by {stage}.as_count() > 0" % (M, E, R),
        "Rebill run failed at stage {{stage.name}}.", REB, "job-failure", prio=1)),
    ("rebill-layout-check-failed", log_mon(
        "%s[Rebill] Worksheet layout check failed" % D,
        'logs("%s @attributes.pipeline:%s %s @workflow:claim-processing env:dev").index("*").rollup("count").by("@attributes.reason").last("1h") > 0' % (ev("LAYOUT_CHECK_FAILED"), REB, SVC),
        "A rebill worksheet failed its layout check: {{[@attributes.reason].name}}.", REB, "layout")),
    ("rebill-verification-unavailable", metric_mon(
        "%s[Rebill] {{source.name}} unavailable during verification" % D,
        "sum(last_1h):sum:%sverification.unavailable{%s,%s} by {source}.as_count() > 0" % (M, E, R),
        "Rebill could not reach {{source.name}} (HealthCloud or CTT).", REB, "availability")),
    ("rebill-duplicate-worksheet", log_mon(
        "%s[Rebill] Duplicate worksheet received" % D,
        'logs("%s @attributes.pipeline:%s %s @workflow:claim-processing env:dev").index("*").rollup("count").last("1h") > 0' % (ev("FILE_DUPLICATE"), REB, SVC),
        "A worksheet identical to one already processed was received. It was still processed. This is a heads-up.", REB, "duplicate", prio=4)),
]
for i, (slug, body) in enumerate(mons, 1):
    with open(os.path.join(OUT, "monitors", "%02d-%s.json" % (i, slug)), "w") as fh:
        json.dump(body, fh, indent=2, ensure_ascii=False)
print(len(mons), "monitors")
