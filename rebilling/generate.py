#!/usr/bin/env python3
"""Generates dashboard.json and monitors/*.json for GVHC HPSJ rebilling. Edit here, then run: python3 generate.py

Follows the team's Datadog dashboard guidelines, as the Capitation & Outreach dashboard does: pipeline-flow order,
plain-language titles, one row per entity, text-only colors, blank for none in tables, 0 in tiles.
"""
import json, os, sys

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- names the telemetry uses
M = "ecm.cmd_claim_processor_glue_job."            # metric prefix
SVC = "service:claim-generator"
MWF = "workflow:claim-processing"                  # metric tag
LWF = "@workflow:claim-processing"                 # log attribute
WF = MWF                                           # monitor tag; the Open Alerts widget selects on it
EV = "@event.name"                                 # log attribute holding event_name
FILE = "trace_id"                                  # one trace per worksheet = file ID
REB = "rebill"
JENKINS = "source:jenkins service:claim-generator"
DD_APP = "https://app.datadoghq.com"
GLUE_JOB = "jobname:cmd-claim-processor*"          # AWS Glue job name, for server health (AWS integration metrics)

# Held-record reasons, as RECORDS_HELD sends them in held_<reason> fields (one column each, in processing order).
HELD = [("authorization", "Authorization"), ("time_tracker", "Time tracker"), ("member_not_found", "Member not found"),
        ("duplicate_claim_in_file", "Duplicate claim in file"), ("already_generated", "Already generated"),
        ("charges", "Charges"), ("field_validation", "Field validation"), ("not_processed", "Not processed")]
# Rebill verification checks, sent as <check>_duration with outcome (response time and availability).
CHECKS = [("verification_member", "Member"), ("verification_authorization", "Authorization"),
          ("verification_time_trackers", "Time trackers"), ("verification_charges", "Charges"),
          ("verification_duplicates", "Duplicates"), ("verification_already_generated", "Already generated")]


# ---------------------------------------------------------------- filters
def mf(*extra, pc=False):
    tags = ["$Environment"] + (["$Payer-Contract"] if pc else []) + ["$Version", SVC, MWF, "pipeline:%s" % REB]
    return "{%s}" % ",".join(tags + list(extra))


def by(*tags):
    return [t + ":*" for t in tags], " by {%s}" % ",".join(tags)


def cnt(metric, *extra, group=(), pc=False, roll=None):
    filt, clause = by(*group) if group else ([], "")
    q = "sum:%s%s%s%s.as_count()" % (M, metric, mf(*(list(extra) + filt), pc=pc), clause)
    return q + (".rollup(sum, %d)" % roll if roll else "")


def dist(agg, metric, *extra, group=(), roll=None):
    filt, clause = by(*group) if group else ([], "")
    q = "%s:%s%s%s%s" % (agg, M, metric, mf(*(list(extra) + filt)), clause)
    return q + (".rollup(%s, %d)" % ("max" if agg == "max" else "avg", roll) if roll else "")


LOGS = "%s %s $Environment $Version @attributes.pipeline:%s" % (LWF, SVC, REB)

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



# ---------------------------------------------------------------- readable values for rebill
NAMES = {
    "completed": "Completed", "completed_with_exceptions": "Completed with exceptions",
    "completed_with_errors": "Completed with errors", "failed": "Failed",
    "healthcloud": "HealthCloud", "ctt": "CTT", "upload": "Upload", "manual": "Manual",
    "missing_column": "Missing column", "unreadable": "Unreadable", "success": "Success", "error": "Error",
}
NAMES.update(dict(HELD))
ENUM_KEYS |= {"@attributes.failed_stage", "@attributes.reason", "@attributes.trigger"}

FILE_LINKS = [
    {"label": "Open this file's trace", "link": DD_APP + "/apm/trace/{{%s.value}}" % FILE},
    {"label": "Open this file's logs", "link": DD_APP + "/logs?query=%s%%3A{{%s.value}}" % (FILE, FILE)},
    {"label": "Open the exception report link (held-records log)",
     "link": DD_APP + "/logs?query=%s%%3A{{%s.value}}%%20%s%%3ARECORDS_HELD" % (FILE, FILE, EV)},
]
HOUR = 3600
dz = lambda *qs: " + ".join("default_zero(%s)" % q for q in qs)

# ================================================================ Summary
summary = group("Summary", "blue", [
    tile("Files received", [mq("q1", cnt("files.received"))], "default_zero(q1)"),
    tile("Files completed", [mq("q1", cnt("files.completed", "status:completed"))], "default_zero(q1)", "ok"),
    tile("Files failed", [mq("q1", cnt("files.completed", "status:failed"))], "default_zero(q1)", "fail"),
    tile("Claims generated", [mq("q1", cnt("claims.generated", pc=True))], "default_zero(q1)"),
    tile("Records held", [mq("q1", cnt("records.held", pc=True))], "default_zero(q1)", "warn"),
    tile("Records unaccounted (must be 0)", [mq("q1", cnt("records.unaccounted", pc=True))], "default_zero(q1)", "fail"),
    chart("Files received and how they ended", [
        series([mq("q1", cnt("files.received", roll=HOUR))], [{"formula": "q1", "alias": "Received"}], palette="cool"),
        series([mq("q1", cnt("files.completed", "status:completed", roll=HOUR))], [{"formula": "q1", "alias": "Completed"}], palette="green"),
        series([mq("q1", cnt("files.completed", "status:completed_with_exceptions", roll=HOUR))],
               [{"formula": "q1", "alias": "Completed with exceptions"}], palette="orange"),
        series([mq("q1", cnt("files.completed", "status:failed", roll=HOUR))], [{"formula": "q1", "alias": "Failed"}], palette="red")]),
])

# ================================================================ File Activity (AC 1)
activity = group("File Activity", "vivid_blue", [
    note("A file's **ID** is its trace ID: every section uses it, so a file can be followed from pickup to claims. "
         "Click a row in a file table to open that file's trace or logs.", color="blue"),
    stream("Files received: file ID, who placed it and when",
           "%s %s" % (ev("FILE_RECEIVED"), LOGS),
           [FILE, "@attributes.file_name", "@attributes.placed_by_type", "@attributes.placed_at", "@attributes.trigger",
            "@attributes.size_bytes", "version"], h=4),
    table("Files processed: status, code version and duration (minutes)",
          [lq("q1", "%s %s" % (ev("RUN_COMPLETED"), LOGS), "max", "@attributes.duration_ms",
              [(FILE, 500), ("@attributes.status", 3), ("version", 3)])],
          [col("q1 / 60000", "Duration (min)")], w=8, h=4, links=FILE_LINKS),
    table("Files by how they were placed", [
        mq("q1", cnt("files.received", "trigger:upload", group=["source"])),
        mq("q2", cnt("files.received", "trigger:manual", group=["source"])),
        mq("q3", cnt("files.received", group=["source"]))],
        [col("default_zero(q1)", "Upload"), col("default_zero(q2)", "Manual"), col("default_zero(q3)", "Total")], w=4, h=4),
    stream("Duplicate files (identical to one already processed; still processed)",
           "%s %s" % (ev("FILE_DUPLICATE"), LOGS), [FILE, "@attributes.file_name", "version"]),
])

# ================================================================ Claims (AC 2)
PCG = ["payer_contract"]
claims = group("Claims", "green", [
    note("Every record in a file should become a claim or be held. **Unaccounted** (red) = records in file − claims "
         "generated − records held, and must be 0. Use **Open the exception report link** on a file's row to find its report.",
         color="green"),
    table("Claims per file (red = records not accounted for)",
          [lq("q%d" % i, "%s %s" % (ev("FILE_COMPLETED"), LOGS), "sum", "@attributes.%s" % m,
              [(FILE, 500), ("@attributes.status", 3)])
           for i, m in enumerate(["records_in_file", "claims_generated", "records_held"], 1)],
          [col("default_zero(q1)", "Records in file"), col("default_zero(q2)", "Claims generated"),
           col("default_zero(q3)", "Records held", "warn"),
           col("default_zero(q1) - default_zero(q2) - default_zero(q3)", "Unaccounted", "mismatch")],
          h=4, sort_by=0, links=FILE_LINKS),
    table("Claims per payer contract", [
        mq("q%d" % i, cnt(m, group=PCG, pc=True)) for i, m in enumerate(
            ["records.in_file", "claims.generated", "records.held", "records.unaccounted", "claims.placed",
             "claims.write_failed"], 1)],
        [col("default_zero(q1)", "Records in file"), col("default_zero(q2)", "Claims generated"),
         col("default_zero(q3)", "Records held", "warn"), col("default_zero(q4)", "Unaccounted", "fail"),
         col("default_zero(q5)", "Claims placed for pickup"),
         col("default_zero(q2) - default_zero(q5)", "Generated but not placed", "mismatch"),
         col("default_zero(q6)", "Could not be placed", "fail")], h=3, sort_by=0),
])

# ================================================================ Exceptions (AC 3)
exceptions = group("Exceptions: Held Records", "orange", [
    table("Held records per file, by reason",
          [lq("q%d" % i, "%s %s" % (ev("RECORDS_HELD"), LOGS), "sum", "@attributes.held_%s" % r, [(FILE, 500)])
           for i, (r, _) in enumerate(HELD, 1)] +
          [lq("q%d" % (len(HELD) + 1), "%s %s" % (ev("RECORDS_HELD"), LOGS), "sum", "@attributes.records_held", [(FILE, 500)])],
          [col("default_zero(q%d)" % i, n, "warn") for i, (_, n) in enumerate(HELD, 1)] +
          [col("default_zero(q%d)" % (len(HELD) + 1), "Total", "warn")], h=4, links=FILE_LINKS),
    table("Held records by reason (selected range)",
          [mq("q1", cnt("records.held", group=["reason"], pc=True))], [col("default_zero(q1)", "Records held", "warn")], w=4),
    chart("Held records over time, by reason", [series(
        [mq("q1", cnt("records.held", group=["reason"], pc=True, roll=HOUR))], [{"formula": "q1", "alias": "Held"}])], w=8),
    stream("Exception reports (one per file with held records)", "%s %s" % (ev("RECORDS_HELD"), LOGS),
           [FILE, "@attributes.records_in_file", "@attributes.claims_generated", "@attributes.records_held",
            "@attributes.exception_report", "version"]),
])

# ================================================================ Repeat Rebills (AC 4)
repeats = group("Repeat Rebills", "purple", [
    tile("Claims rebilled again", [mq("q1", cnt("claims.repeat_rebill"))], "default_zero(q1)", "warn", w=3, h=3),
    table("Repeat rebills per file",
          [lq("q1", "%s %s" % (ev("REPEAT_REBILL"), LOGS), "sum", "@attributes.records", [(FILE, 500)])],
          [col("default_zero(q1)", "Claims rebilled again", "warn")], w=9, h=3, links=FILE_LINKS),
    chart("Claims rebilled again over time", [series(
        [mq("q1", cnt("claims.repeat_rebill", roll=HOUR))], [{"formula": "q1", "alias": "Rebilled again"}])]),
])

# ================================================================ Processing Time (AC 5)
proc = group("Processing Time", "vivid_orange", [
    chart("File processing duration (minutes)", [series(
        [mq("q1", dist("max", "duration", roll=HOUR))], [{"formula": "q1 / 60000", "alias": "File"}])], duration=True),
    chart("Stage duration (minutes)", [series(
        [mq("q1", dist("max", "processing.duration", group=["stage"], roll=HOUR))],
        [{"formula": "q1 / 60000", "alias": "Stage"}])], duration=True),
    table("Stage duration (minutes)", [
        mq("q1", dist("avg", "processing.duration", group=["stage"]), "avg"),
        mq("q2", dist("max", "processing.duration", group=["stage"]), "max")],
        [col("q1 / 60000", "Average"), col("q2 / 60000", "Longest")], w=6),
    chart("Wait from upload to pickup (minutes)", [series(
        [mq("q1", dist("max", "processing.lag", group=["trigger"]), "max")],
        [{"formula": "q1 / 60000", "alias": "Wait"}], display="line")], w=6, duration=True),
])

# ================================================================ Pipeline Health (AC 6)
def call_err(name, call):
    return mq(name, "count:%s%s_duration%s.as_count()" % (M, call, mf("outcome:error")))


hc_calls = ["salesforce_auth", "salesforce_query", "salesforce_update"]
health = group("Pipeline Health", "vivid_pink", [
    tile("Layout check failed", [mq("q1", cnt("files.layout_failed"))], "default_zero(q1)", "fail", w=3),
    tile("HealthCloud or HealthLake unavailable", [mq("q1", cnt("verification.unavailable"))], "default_zero(q1)", "fail", w=3),
    tile("Claims could not be placed", [mq("q1", cnt("claims.write_failed", pc=True))], "default_zero(q1)", "fail", w=3),
    tile("Exception reports not stored", [mq("q1", cnt("exception_report.failed"))], "default_zero(q1)", "fail", w=3),
    table("Failed files: stage and error",
          [lq("q1", "%s %s" % (ev("RUN_FAILED", "LAYOUT_CHECK_FAILED"), LOGS), "count", None,
              [(FILE, 500), ("@attributes.failed_stage", 3), ("@attributes.reason", 3)])],
          [col("q1", "Events", "fail")], w=7, h=4, links=FILE_LINKS),
    table("Failures by stage", [mq("q1", cnt("failures", group=["stage"]))], [col("default_zero(q1)", "Failed files", "fail")],
          w=5, h=4),
    table("HealthCloud and HealthLake availability", [
        mq("q1", cnt("verification.unavailable", group=["source"]))],
        [col("default_zero(q1)", "Could not be reached", "fail")], w=4, h=3),
    table("Failed calls by dependency",
          [call_err("q%d" % i, c) for i, c in enumerate(hc_calls, 1)] +
          [call_err("q%d" % (i + 3), c) for i, (c, _) in enumerate(CHECKS, 1)] +
          [call_err("q10", "s3_read"), call_err("q11", "s3_upload"),
           call_err("q12", "dynamodb_read"), call_err("q13", "dynamodb_write")],
          [col(dz("q1", "q2", "q3"), "HealthCloud", "fail"),
           col(dz(*["q%d" % i for i in range(4, 10)]), "Verification checks", "fail"),
           col(dz("q10", "q11"), "Bucket", "fail"), col(dz("q12", "q13"), "Database", "fail")], w=8, h=3),
    chart("Response time: HealthCloud and verification checks (seconds)", [series(
        [mq("q1", dist("avg", "salesforce_query_duration"), "avg")] +
        [mq("q%d" % i, dist("avg", "%s_duration" % c), "avg") for i, (c, _) in enumerate(CHECKS, 2)],
        [{"formula": "q1 / 1000", "alias": "HealthCloud query"}] +
        [{"formula": "q%d / 1000" % i, "alias": "Check: %s" % n} for i, (_, n) in enumerate(CHECKS, 2)],
        display="line")], duration=True),
    chart("Server health: job memory and CPU", [series(
        [{"data_source": "metrics", "name": "q1", "query": "avg:aws.glue.glue_driver_jvm_heap_usage{%s}" % GLUE_JOB},
         {"data_source": "metrics", "name": "q2", "query": "avg:aws.glue.glue_all_system_cpu_system_load{%s}" % GLUE_JOB}],
        [{"formula": "q1 * 100", "alias": "Memory used (%)"}, {"formula": "q2 * 100", "alias": "CPU load (%)"}],
        display="line")], duration=True),
])

# ================================================================ Deployments (AC 7)
deploy = group("Deployments", "gray", [
    table("Code version per environment",
          [lq("q1", "%s %s %s @attributes.pipeline:%s" % (ev("FILE_RECEIVED"), LWF, SVC, REB), "count", None,
              [("env", 5), ("version", 20)])],
          [col("q1", "Files received")], w=5, h=3),
    chart("Files processed per code version (markers = Jenkins deployments)", [series(
        [mq("q1", cnt("files.completed", group=["version"], roll=HOUR))], [{"formula": "q1", "alias": "Files"}])], w=7),
    ({"title": "Deployment history from Jenkins: status, duration and version", "title_size": "16", "title_align": "left",
      "type": "list_stream",
      "requests": [{"query": {"data_source": "event_stream", "query_string": "%s" % JENKINS, "event_size": "l"},
                    "columns": [{"field": "stream", "width": "auto"}],
                    "response_format": "event_list"}]}, 12, 4),
])

# ================================================================ Open Alerts (AC 8)
alerts = group("Open Alerts", "red", [
    status("Open alerts for GVHC HPSJ rebilling (each alert shows its file and reason)",
           'tag:"%s" tag:"pipeline:%s" status:(alert OR warn OR "no data")' % (WF, REB), w=12, h=4),
])

# ================================================================ dashboard
intro = note(
    "**GVHC HPSJ rebilling operations.** Follows each rebill file from pickup, to claims generated or held, to "
    "replacement claims placed for pickup. Filters: Environment, Payer-Contract, Version. Generated by "
    "`rebilling/generate.py`. Edits made in the Datadog UI are lost on the next import.\n\n"
    "**How to read it.** **Red** = a failure that needs action; **green** = none. **Yellow** = held records or "
    "repeat rebills: reported, and processing continues. In tables, a blank cell means none. Pick a time range that "
    "covers at least one file. **No member data** is shown: files are identified by file ID and name only.",
    h=3)
top = [{"definition": intro[0], "layout": {"x": 0, "y": 0, "width": 12, "height": intro[2]}}]
y = intro[2]
for g in [summary, activity, claims, exceptions, repeats, proc, health, deploy, alerts]:
    g["layout"]["y"] = y
    y += g["layout"]["height"]
    top.append(g)

TV = lambda name, prefix, vals=(), default="*": {"name": name, "prefix": prefix, "available_values": list(vals), "default": default}
dash = {
    "title": "Claim Processor: GVHC HPSJ Rebilling Operations",
    "description": "cmd-claim-processor rebill files: who placed each file and how it went, records regenerated or held (with exception reports), repeat rebills, processing time, failures by component, HealthCloud and HealthLake availability, Jenkins deployments and open alerts. No member data.",
    "widgets": top,
    "template_variables": [TV("Environment", "env", [], "dev"), TV("Payer-Contract", "payer_contract"), TV("Version", "version")],
    "layout_type": "ordered", "notify_list": [], "pause_auto_refresh": False, "reflow_type": "fixed",
}
os.makedirs(os.path.join(OUT, "monitors"), exist_ok=True)
with open(os.path.join(OUT, "dashboard.json"), "w") as fh:
    json.dump(dash, fh, indent=2, ensure_ascii=False)
    fh.write("\n")

# ---------------------------------------------------------------- monitors
# Named "[DEV] GVHC HPSJ Rebilling : <alert name>". Only failures and critical conditions alert. Log alerts group by
# file ID and reason, so each alert names its file and reason (AC 8).
PREFIX = "[DEV] GVHC HPSJ Rebilling : "
NOTIFY = "@webhook-Clinnexus-Dev-Alerts"            # Google Chat webhook for the dev workspace
ENV = "env:dev"
MON_LOGS = "%s %s %s @attributes.pipeline:%s" % (SVC, LWF, ENV, REB)
MON_M = "{%s,%s,%s,pipeline:%s" % (ENV, SVC, MWF, REB)
DASH = "See the **Claim Processor: GVHC HPSJ Rebilling Operations** dashboard"
FILE_VAR = "{{[%s].name}}" % FILE


def message(what, where, action, who):
    return ("{{#is_alert}}%s{{/is_alert}}\n{{#is_recovery}}Resolved: this alert has cleared.{{/is_recovery}}\n\n%s\n\n"
            "**Where to look:** %s > %s.\n**What to do:** %s\n\n%s") % (what, who, DASH, where, action, NOTIFY)


def monitor(slug, name, mtype, query, msg, check, ac, prio, crit=0):
    o = {"thresholds": {"critical": crit}, "notify_audit": False, "include_tags": True, "notify_no_data": False,
         "renotify_interval": 0}
    if mtype == "log alert":
        o.update({"enable_logs_sample": False, "groupby_simple_monitor": False})
    else:
        o["require_full_window"] = False
    return slug, {"name": PREFIX + name, "type": mtype, "query": query, "message": msg,
                  "tags": [WF, ENV, "service:claim-generator", "team:incident-response", "pipeline:%s" % REB,
                           "check:%s" % check, "ac:%s" % ac], "priority": prio, "options": o}


def logmon(event, by_):
    return 'logs("%s %s").index("*").rollup("count").by("%s").last("1h") > 0' % (ev(event), MON_LOGS, ",".join(by_))


def metmon(metric, group):
    return "sum(last_1h):sum:%s%s%s,%s} by {%s}.as_count() > 0" % (
        M, metric, MON_M, ",".join(t + ":*" for t in group), ",".join(group))


mons = [
    monitor("file-processing-failed", "File processing failed at stage {{[@attributes.failed_stage].name}}", "log alert",
            logmon("RUN_FAILED", [FILE, "@attributes.failed_stage"]),
            message("A rebill file failed at stage **{{[@attributes.failed_stage].name}}**.", "Pipeline Health (Failed files)",
                    "Open the file's trace and logs from the dashboard, fix the cause, and re-place the file.",
                    "File ID: %s | Reason: failed at {{[@attributes.failed_stage].name}}" % FILE_VAR),
            "job-failure", 6, 1),
    monitor("records-unaccounted", "P1: Records unaccounted in file", "log alert",
            logmon("RECORDS_UNACCOUNTED", [FILE]),
            message("Records in a rebill file are not accounted for (in file ≠ claims generated + records held), even if the file says completed.",
                    "Claims (Claims per file)", "Compare the file with its claims and exception report, and re-process the missing records.",
                    "File ID: %s | Reason: records unaccounted" % FILE_VAR),
            "reconciliation", 2, 1),
    monitor("layout-check-failed", "File layout check failed: {{[@attributes.reason].name}}", "log alert",
            logmon("LAYOUT_CHECK_FAILED", [FILE, "@attributes.reason"]),
            message("A rebill file failed its layout check and was not processed.", "Pipeline Health (Failed files)",
                    "Fix the file's layout (missing column or unreadable file) and place it again.",
                    "File ID: %s | Reason: {{[@attributes.reason].name}}" % FILE_VAR),
            "layout", 6, 1),
    monitor("healthcloud-or-healthlake-unavailable", "{{source.name}} unavailable during verification", "query alert",
            metmon("verification.unavailable", ["source"]),
            message("Rebill could not reach **{{source.name}}** while verifying records.", "Pipeline Health (HealthCloud and HealthLake availability)",
                    "Check that service's status. Files processed meanwhile may have held records; re-process them once it is back.",
                    "Reason: {{source.name}} unavailable"),
            "availability", 6, 1),
    monitor("claims-could-not-be-placed", "Replacement claims could not be placed for {{payer_contract.name}}", "query alert",
            metmon("claims.write_failed", ["payer_contract"]),
            message("{{value}} replacement claim(s) could not be placed in the claim pickup folder.", "Claims (Claims per payer contract)",
                    "Check the pickup folder's availability and permissions, then re-place the claims.",
                    "Payer contract: {{payer_contract.name}} | Reason: claims could not be placed"),
            "file-placement", 2, 1),
    monitor("exception-report-not-stored", "Exception report not stored", "query alert",
            "sum(last_1h):sum:%sexception_report.failed%s}.as_count() > 0" % (M, MON_M),
            message("An exception report for held records could not be stored, so the held records have no report.",
                    "Exceptions: Held Records", "Check the report folder's availability and permissions, then re-run the file.",
                    "Reason: exception report not stored"),
            "exception-report", 3, 2),
]

mdir = os.path.join(OUT, "monitors")
for f in os.listdir(mdir):
    if f[:2].isdigit() and f.endswith(".json"):
        os.remove(os.path.join(mdir, f))
for i, (slug, body) in enumerate(mons, 1):
    with open(os.path.join(mdir, "%02d-%s.json" % (i, slug)), "w") as fh:
        json.dump(body, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
print(len(mons), "monitors")
