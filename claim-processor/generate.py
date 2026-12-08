#!/usr/bin/env python3
"""Generates dashboard.json and monitors/*.json in this folder. Edit here, then run: python3 generate.py"""
import json, os, sys

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
M = "ecm.cmd_claim_processor_glue_job."
SVC = "service:claim-generator"
EV = "@event.name"          # log attribute holding event_name (RUN_STARTED, ...)
RUN = "trace_id"            # one trace per Glue run = run ID
CAP, OUT_P, REB = "capitation", "decline_outreach", "rebill"   # pipeline tag values
LABEL = {CAP: "Capitation", OUT_P: "Outreach", REB: "Rebill"}
JENKINS = "source:jenkins service:claim-generator"
WF = "workflow:claim-processing"          # monitor tag (alerts widgets select on it)
LWF = "@workflow:claim-processing"        # log attribute every log widget filters on
DD_APP = "https://app.datadoghq.com"

MF = "{$Environment,$Pipeline,%s}" % SVC                       # run-level metrics
MFP = "{$Environment,$Pipeline,$Payer,$Contract,%s}" % SVC     # payer-contract metrics
MFR = "{$Environment,$Payer-Contract,pipeline:%s,%s}" % (REB, SVC)  # rebill metrics
LF = "%s %s $Environment @attributes.pipeline:$Pipeline.value" % (LWF, SVC)
LFP = LF + " @attributes.payer:$Payer.value @attributes.contract:$Contract.value"


def ev(*names):
    return "%s:(%s)" % (EV, " OR ".join(names)) if len(names) > 1 else "%s:%s" % (EV, names[0])


RED = [{"comparator": ">", "value": 0, "palette": "white_on_red"}]
MISMATCH = [{"comparator": ">", "value": 0, "palette": "white_on_red"},
            {"comparator": "<", "value": 0, "palette": "white_on_red"},
            {"comparator": "=", "value": 0, "palette": "white_on_green"}]
RUN_LINKS = [
    {"label": "View run trace", "link": DD_APP + "/apm/trace/{{%s.value}}" % RUN},
    {"label": "View run logs", "link": DD_APP + "/logs?query=%s%%3A{{%s.value}}" % (RUN, RUN)},
]


def mq(name, query, agg="sum"):
    return {"data_source": "metrics", "name": name, "query": query, "aggregator": agg}


def lq(name, search, agg="count", metric=None, group_by=(), limit=500):
    compute = {"aggregation": agg}
    if metric:
        compute["metric"] = metric
    q = {"data_source": "logs", "name": name, "search": {"query": search}, "indexes": ["*"],
         "compute": compute, "storage": "hot", "group_by": []}
    for f in group_by:
        q["group_by"].append({"facet": f, "limit": limit,
                              "sort": {"aggregation": agg, "order": "desc", **({"metric": metric} if metric else {})}})
    return q


def f(formula, alias, cf=None, limit=None, number_format=None):
    d = {"formula": formula, "alias": alias}
    if cf:
        d["conditional_formats"] = cf
    if limit:
        d["limit"] = {"count": limit, "order": "desc"}
    return d


def table(title, queries, formulas, w=12, h=4, links=None):
    d = {"title": title, "title_size": "16", "title_align": "left", "type": "query_table",
         "has_search_bar": "auto",
         "requests": [{"response_format": "scalar", "queries": queries, "formulas": formulas}]}
    if links:
        d["custom_links"] = links
    return d, w, h


def ts(title, requests, w=6, h=3, markers=None, events=True, legend=True):
    d = {"title": title, "title_size": "16", "title_align": "left", "type": "timeseries",
         "show_legend": legend, "legend_layout": "auto", "legend_columns": ["avg", "max", "sum", "value"],
         "requests": requests}
    if markers:
        d["markers"] = markers
    if events:
        d["events"] = [{"q": "%s $Environment" % JENKINS}]
    return d, w, h


def tsreq(queries, formulas, display="bars", palette="dog_classic"):
    return {"response_format": "timeseries", "queries": queries, "formulas": formulas,
            "display_type": display, "style": {"palette": palette, "line_type": "solid", "line_width": "normal"}}


def qv(title, query, cf=RED, w=3, h=2, agg="sum", formula="q1"):
    return ({"title": title, "title_size": "16", "title_align": "left", "type": "query_value", "precision": 0,
             "autoscale": True,
             "requests": [{"response_format": "scalar", "queries": [mq("q1", query, agg)],
                           "formulas": [{"formula": formula, **({"conditional_formats": cf} if cf else {})}]}]},
            w, h)


def stream(title, query, cols, w=12, h=4):
    return ({"title": title, "title_size": "16", "title_align": "left", "type": "list_stream",
             "requests": [{"response_format": "event_list",
                           "query": {"data_source": "logs_stream", "query_string": query, "indexes": [],
                                     "storage": "hot", "sort": {"column": "timestamp", "order": "desc"}},
                           "columns": [{"field": "timestamp", "width": "auto"}] +
                                      [{"field": c, "width": "auto"} for c in cols]}]},
            w, h)


def note(text, w=12, h=1, color="gray"):
    return ({"type": "note", "content": text, "background_color": color, "font_size": "14",
             "text_align": "left", "vertical_align": "top", "show_tick": False, "has_padding": True}, w, h)


def status(title, query, w=6, h=3):
    return ({"title": title, "type": "manage_status", "display_format": "countsAndList",
             "color_preference": "text", "hide_zero_counts": True, "show_status": True,
             "last_triggered_format": "relative", "query": query, "sort": "status,asc", "count": 50,
             "start": 0, "summary_type": "monitors", "show_priority": True, "show_last_triggered": True,
             "show_investigation": False}, w, h)


def group(title, color, items):
    widgets, x, y, rowh = [], 0, 0, 0
    for d, w, h in items:
        if x + w > 12:
            x, y, rowh = 0, y + rowh, 0
        widgets.append({"definition": d, "layout": {"x": x, "y": y, "width": w, "height": h}})
        x += w
        rowh = max(rowh, h)
    return {"definition": {"title": title, "background_color": color, "show_title": True, "type": "group",
                           "layout_type": "ordered", "widgets": widgets},
            "layout": {"x": 0, "y": 0, "width": 12, "height": y + rowh + 1}}


DAY = ".rollup(sum, 86400)"

# ---------------------------------------------------------------- 1. Run overview
def missed_chart(p):
    q = "sum:%sexecutions{$Environment,pipeline:%s,%s}.as_count()%s" % (M, p, SVC, DAY)
    return ts("%s — runs per day (red bar = no run that day)" % LABEL[p], [
        tsreq([mq("q1", q)], [f("default_zero(q1)", "Runs")], palette="green"),
        tsreq([mq("q1", q)], [f("clamp_min(1 - default_zero(q1), 0)", "Missed run")], palette="red"),
    ], markers=[{"value": "y = 1", "display_type": "info dashed", "label": "1 run expected"}])

run_overview = group("Run Overview", "vivid_blue", [
    note("**Schedule:** Capitation and Outreach start daily at **12:30 AM Pacific Time**. "
         "Rebill starts when a worksheet is uploaded, so it has no schedule or missed-run check. "
         "A run's ID is its trace ID. Set the **Run-ID** filter to one ID to see a single run in every section that shows logs. "
         "The bar charts below count runs per UTC day, so pick a range of 2 weeks or more.", h=1, color="blue"),
    qv("Runs completed", "sum:%sexecutions{$Environment,$Pipeline,status:completed,%s}.as_count()" % (M, SVC),
       cf=[{"comparator": ">", "value": 0, "palette": "white_on_green"}]),
    qv("Completed with errors", "sum:%sexecutions{$Environment,$Pipeline,status:completed_with_errors,%s}.as_count()" % (M, SVC),
       cf=[{"comparator": ">", "value": 0, "palette": "white_on_yellow"}]),
    qv("Failed runs", "sum:%sexecutions{$Environment,$Pipeline,status:failed,%s}.as_count()" % (M, SVC)),
    status("Missed-run checks (1:30 AM PT)", 'tag:"%s" tag:"check:daily-run"' % WF, w=3, h=2),
    missed_chart(CAP),
    missed_chart(OUT_P),
    table("Runs: ID, pipeline, status, version and duration (one row per run)",
          [lq("q1", "%s %s trace_id:$Run-ID.value version:$Version.value" % (ev("RUN_COMPLETED"), LF), "max",
              "@attributes.duration_ms", [RUN, "@attributes.pipeline", "@attributes.status", "version"])],
          [f("q1 / 60000", "Duration (min)")], w=12, h=4, links=RUN_LINKS),
    stream("Run timeline: scheduled vs actual start, end, status (RUN_STARTED = actual start, RUN_COMPLETED / RUN_FAILED = end)",
           "%s %s trace_id:$Run-ID.value version:$Version.value" % (ev("RUN_STARTED", "RUN_COMPLETED", "RUN_FAILED"), LF),
           [EV, "@attributes.pipeline", "trace_id", "@attributes.scheduled_start", "@attributes.status",
            "@attributes.duration_ms", "@attributes.failed_stage", "@attributes.trigger", "version"], h=5),
])

# ---------------------------------------------------------------- 2. Files
fg = "sum:%sfiles.generated%s by {pipeline,flow,payer,contract}.as_count()" % (M, MFP)
fp = "sum:%sfiles.placed%s by {pipeline,flow,payer,contract}.as_count()" % (M, MFP)
fm = "sum:%sfiles.missing%s by {pipeline,flow,payer,contract}.as_count()" % (M, MFP)
fe = "sum:%sfiles_errors%s by {pipeline,flow,payer,contract}.as_count()" % (M, MFP)
files = group("Files", "purple", [
    qv("Files generated", "sum:%sfiles.generated%s.as_count()" % (M, MFP), cf=None),
    qv("Files placed in bucket", "sum:%sfiles.placed%s.as_count()" % (M, MFP), cf=None),
    qv("Files missing from bucket", "sum:%sfiles.missing%s.as_count()" % (M, MFP)),
    qv("Files that could not be written", "sum:%sfiles_errors%s.as_count()" % (M, MFP)),
    table("Files generated vs placed per payer contract (Not placed ≠ 0 is a mismatch, shown red)",
          [mq("q1", fg), mq("q2", fp), mq("q3", fm), mq("q4", fe)],
          [f("default_zero(q1)", "Generated"), f("default_zero(q2)", "Placed"),
           f("default_zero(q1) - default_zero(q2)", "Not placed (mismatch)", MISMATCH),
           f("default_zero(q3)", "Missing after upload", RED), f("default_zero(q4)", "Write errors", RED)],
          h=4),
    ts("Files generated vs placed per day", [
        tsreq([mq("q1", "sum:%sfiles.generated%s by {pipeline}.as_count()%s" % (M, MFP, DAY))], [f("q1", "Generated")], palette="cool"),
        tsreq([mq("q1", "sum:%sfiles.placed%s by {pipeline}.as_count()%s" % (M, MFP, DAY))], [f("q1", "Placed")], palette="green"),
        tsreq([mq("q1", "sum:%sfiles.missing%s by {pipeline}.as_count()%s" % (M, MFP, DAY))], [f("q1", "Missing")], palette="red"),
    ]),
    stream("Files missing from the bucket after upload (counts only)",
           "%s %s trace_id:$Run-ID.value" % (ev("FILES_MISSING"), LF),
           ["@attributes.pipeline", "@attributes.folder", "@attributes.files_missing", "trace_id", "version"], w=6, h=3),
])

# ---------------------------------------------------------------- 3. Payables
pay = lambda m: "sum:%s%s%s by {pipeline,flow,payer,contract}.as_count()" % (M, m, MFP)
payables = group("Payables", "green", [
    note("A payer with no payables is sent as **0 with contract = NONE**, so it appears in these tables as 0. "
         "Per-run counts come from the PAYER_COUNTS log (one per payer and flow per run, zero rows included).", color="green"),
    table("Payables per payer contract, per run",
          [lq("q1", "%s %s trace_id:$Run-ID.value" % (ev("PAYER_COUNTS"), LFP), "sum", "@attributes.payables_generated",
              [RUN, "@attributes.pipeline", "@attributes.payer", "@attributes.contract"]),
           lq("q2", "%s %s trace_id:$Run-ID.value" % (ev("PAYER_COUNTS"), LFP), "sum", "@attributes.files_generated",
              [RUN, "@attributes.pipeline", "@attributes.payer", "@attributes.contract"])],
          [f("default_zero(q1)", "Payables generated"), f("default_zero(q2)", "Files generated")], h=5, links=RUN_LINKS),
    table("Payables per payer contract (selected range)",
          [mq("q1", pay("payables.generated")), mq("q2", pay("claims.nonpayable")),
           mq("q3", pay("claims.aggregated")), mq("q4", pay("records.skipped"))],
          [f("default_zero(q1)", "Payables generated"), f("default_zero(q2)", "Non-payable (price 0)"),
           f("default_zero(q3)", "Aggregated into a claim group"), f("default_zero(q4)", "Records skipped")], w=7, h=4),
    ts("Payables per day by payer contract", [
        tsreq([mq("q1", "sum:%spayables.generated%s by {payer,contract}.as_count()%s" % (M, MFP, DAY))], [f("q1", "Payables")])],
        w=5, h=4),
    table("Records read from Salesforce vs failed",
          [mq("q1", "sum:%srecords.received%s by {pipeline,source}.as_count()" % (M, MF)),
           mq("q2", "sum:%srecords.failed%s by {pipeline,kind}.as_count()" % (M, MF))],
          [f("default_zero(q1)", "Received"), f("default_zero(q2)", "Failed", RED)], w=6, h=3),
    table("Records skipped by reason",
          [mq("q1", "sum:%srecords.skipped%s by {pipeline,payer,contract,reason}.as_count()" % (M, MFP))],
          [f("q1", "Skipped")], w=6, h=3),
])

# ---------------------------------------------------------------- 4. Processing time
proc = group("Processing Time", "vivid_orange", [
    ts("Run duration per day (minutes, longest run)", [
        tsreq([mq("q1", "max:%sduration%s by {pipeline}.rollup(max, 86400)" % (M, MF))], [f("q1 / 60000", "Run duration (min)")])]),
    ts("Stage duration per day (minutes, stacked)", [
        tsreq([mq("q1", "max:%sprocessing.duration%s by {stage}.rollup(max, 86400)" % (M, MF))], [f("q1 / 60000", "Stage (min)")])]),
    table("Stage duration per run (minutes)",
          [mq("q1", "avg:%sprocessing.duration%s by {pipeline,stage,outcome}" % (M, MF), "avg"),
           mq("q2", "max:%sprocessing.duration%s by {pipeline,stage,outcome}" % (M, MF), "max"),
           mq("q3", "p95:%sprocessing.duration%s by {pipeline,stage,outcome}" % (M, MF), "max")],
          [f("q1 / 60000", "Avg"), f("q3 / 60000", "p95"), f("q2 / 60000", "Max")], w=6, h=4),
    table("Run duration per run (minutes)",
          [lq("q1", "%s %s trace_id:$Run-ID.value" % (ev("RUN_COMPLETED"), LF), "max", "@attributes.duration_ms",
              [RUN, "@attributes.pipeline", "version"])],
          [f("q1 / 60000", "Duration (min)")], w=6, h=4, links=RUN_LINKS),
    ts("External call time, p95 (ms)", [
        tsreq([mq("q%d" % i, "p95:%s%s_duration%s" % (M, c, MF), "max")
               for i, c in enumerate(["salesforce_query", "s3_upload", "dynamodb_write", "dynamodb_query"], 1)],
              [f("q1", "Salesforce query"), f("q2", "S3 upload"), f("q3", "DynamoDB write"), f("q4", "DynamoDB query")],
              display="line")], w=12, h=3),
])

# ---------------------------------------------------------------- 5. Pipeline health
def errs(call):
    return "count:%s%s_duration{$Environment,$Pipeline,outcome:error,%s} by {pipeline}.as_count()" % (M, call, SVC)

health = group("Pipeline Health", "vivid_pink", [
    table("Failures by component",
          [mq("q1", "sum:%srecords.failed%s by {pipeline}.as_count()" % (M, MF)),
           mq("q2", "sum:%sfiles_errors%s by {pipeline}.as_count()" % (M, MFP)),
           mq("q3", "sum:%sfiles.missing%s by {pipeline}.as_count()" % (M, MFP)),
           mq("q4", errs("s3_upload")),
           mq("q5", "sum:%sfailures%s by {pipeline}.as_count()" % (M, MF))],
          [f("default_zero(q1)", "Payable generation (records failed)", RED),
           f("default_zero(q2)", "File generation (files not written)", RED),
           f("default_zero(q3) + default_zero(q4)", "Bucket upload (missing + upload errors)", RED),
           f("default_zero(q5)", "Failed runs", RED)], w=7, h=3),
    table("Failed runs by stage",
          [mq("q1", "sum:%sfailures%s by {pipeline,stage}.as_count()" % (M, MF))],
          [f("q1", "Failed runs", RED)], w=5, h=3),
    stream("Failed runs: stage and error (open a row for its trace and logs)",
           "%s %s trace_id:$Run-ID.value" % (ev("RUN_FAILED"), LF),
           ["@attributes.pipeline", "@attributes.failed_stage", "@attributes.error_type", "trace_id", "version"], h=3),
    table("Server and database availability: failed calls by dependency",
          [mq("q%d" % i, errs(c)) for i, c in enumerate(
              ["salesforce_auth", "salesforce_query", "salesforce_update", "s3_upload", "s3_read", "s3_list",
               "dynamodb_read", "dynamodb_write", "dynamodb_query", "secrets_read", "sns_publish"], 1)],
          [f("default_zero(q1) + default_zero(q2) + default_zero(q3)", "Salesforce", RED),
           f("default_zero(q4) + default_zero(q5) + default_zero(q6)", "S3", RED),
           f("default_zero(q7) + default_zero(q8) + default_zero(q9)", "DynamoDB", RED),
           f("default_zero(q10)", "Secrets Manager", RED),
           f("default_zero(q11)", "SNS", RED)], w=7, h=3),
    status("Availability alerts", 'tag:"%s" tag:"check:availability"' % WF, w=5, h=3),
    ts("Runs by status per day", [
        tsreq([mq("q1", "sum:%sexecutions%s by {pipeline,status}.as_count()%s" % (M, MF, DAY))], [f("q1", "Runs")])], w=12, h=3),
])

# ---------------------------------------------------------------- 6. Rebill
rb = lambda m: "sum:%s%s%s by {payer_contract}.as_count()" % (M, m, MFR)
rebill = group("Rebill Worksheets", "vivid_purple", [
    note("Rebill is not part of the Capitation/Outreach scope. It starts when a worksheet is uploaded and reports per "
         "`payer_contract`. Filter it with **Payer-Contract**. Worksheet file names and exception-report links are left out because they could point to member data.", color="purple"),
    qv("Worksheets received", "sum:%sfiles.received%s.as_count()" % (M, MFR), cf=None),
    qv("Worksheets completed", "sum:%sfiles.completed{$Environment,pipeline:%s,status:completed,%s}.as_count()" % (M, REB, SVC),
       cf=[{"comparator": ">", "value": 0, "palette": "white_on_green"}]),
    qv("Worksheets failed", "sum:%sfiles.completed{$Environment,pipeline:%s,status:failed,%s}.as_count()" % (M, REB, SVC)),
    qv("Records unaccounted (must be 0)", "sum:%srecords.unaccounted%s.as_count()" % (M, MFR)),
    table("Worksheet rows → claims per payer contract",
          [mq("q1", rb("records.in_file")), mq("q2", rb("claims.generated")), mq("q3", rb("records.held")),
           mq("q4", rb("records.unaccounted")), mq("q5", rb("claims.placed")), mq("q6", rb("claims.write_failed"))],
          [f("default_zero(q1)", "Rows in worksheet"), f("default_zero(q2)", "Claims generated"),
           f("default_zero(q3)", "Held"), f("default_zero(q4)", "Unaccounted", RED),
           f("default_zero(q5)", "Claims placed"),
           f("default_zero(q2) - default_zero(q5)", "Generated − placed", MISMATCH),
           f("default_zero(q6)", "Write failed", RED)], w=8, h=4),
    table("Held rows by reason",
          [mq("q1", "sum:%srecords.held%s by {reason}.as_count()" % (M, MFR))], [f("q1", "Held")], w=4, h=4),
    table("Worksheet checks",
          [mq("q1", "sum:%sfiles.duplicate{$Environment,pipeline:%s,%s}.as_count()" % (M, REB, SVC)),
           mq("q2", "sum:%sclaims.repeat_rebill{$Environment,pipeline:%s,%s}.as_count()" % (M, REB, SVC)),
           mq("q3", "sum:%sfiles.layout_failed{$Environment,pipeline:%s,%s}.as_count()" % (M, REB, SVC)),
           mq("q4", "sum:%sverification.unavailable{$Environment,pipeline:%s,%s}.as_count()" % (M, REB, SVC)),
           mq("q5", "sum:%sexception_report.failed{$Environment,pipeline:%s,%s}.as_count()" % (M, REB, SVC))],
          [f("default_zero(q1)", "Duplicate worksheets"), f("default_zero(q2)", "Rows already rebilled"),
           f("default_zero(q3)", "Layout check failed", RED), f("default_zero(q4)", "HealthCloud/CTT unavailable", RED),
           f("default_zero(q5)", "Exception report not stored", RED)], w=6, h=2),
    ts("Upload-to-pickup lag, p95 (minutes)", [
        tsreq([mq("q1", "p95:%sprocessing.lag{$Environment,pipeline:%s,%s} by {trigger}" % (M, REB, SVC), "max")],
              [f("q1 / 60000", "Lag (min)")], display="line")], w=6, h=2),
    stream("Worksheet events (counts only)",
           "%s %s %s $Environment @attributes.pipeline:%s trace_id:$Run-ID.value" % (
               ev("FILE_RECEIVED", "FILE_COMPLETED", "FILE_DUPLICATE", "LAYOUT_CHECK_FAILED", "REPEAT_REBILL",
                  "RECORDS_HELD", "RECORDS_UNACCOUNTED"), LWF, SVC, REB),
           [EV, "@attributes.trigger", "@attributes.status", "@attributes.records_in_file",
            "@attributes.claims_generated", "@attributes.records_held", "@attributes.records_unaccounted",
            "@attributes.reason", "trace_id", "version"], h=4),
])

# ---------------------------------------------------------------- 7. Deployments
deploy = group("Deployments", "gray", [
    table("Deployed version per environment and pipeline (last 24h)",
          [lq("q1", "%s %s %s" % (ev("RUN_STARTED", "FILE_RECEIVED"), LWF, SVC), "count", None, ["env", "@attributes.pipeline", "version"])],
          [f("q1", "Runs started")], w=5, h=3),
    ts("Runs per day by code version (markers = Jenkins deployments)", [
        tsreq([mq("q1", "sum:%sexecutions%s by {version}.as_count()%s" % (M, MF, DAY))], [f("q1", "Runs")])], w=7, h=3),
    stream("Version used by each run",
           "%s %s trace_id:$Run-ID.value version:$Version.value" % (ev("RUN_STARTED"), LF),
           ["@attributes.pipeline", "trace_id", "version", "@attributes.trigger"], w=5, h=4),
    ({"title": "Jenkins deployment history (status, duration, version)", "title_size": "16", "title_align": "left",
      "type": "list_stream",
      "requests": [{"response_format": "event_list",
                    "query": {"data_source": "ci_pipeline_stream",
                              "query_string": "ci_level:pipeline @ci.provider.name:jenkins @ci.pipeline.name:*claim*processor* $Environment",
                              "indexes": []},
                    "columns": [{"field": "timestamp", "width": "auto"}, {"field": "@ci.status", "width": "auto"},
                                {"field": "@duration", "width": "auto"}, {"field": "@ci.pipeline.name", "width": "auto"},
                                {"field": "@ci.pipeline.number", "width": "auto"}, {"field": "version", "width": "auto"},
                                {"field": "@git.commit.sha", "width": "auto"}]}]}, 7, 4),
    note("**Deployment markers** on every timeseries come from Jenkins events (`%s`). They need the Datadog Jenkins plugin, "
         "with `service:claim-generator`, `env:<env>` and `version:<build>` added as tags on the deploy job. "
         "**Deployment history** needs CI Visibility for Jenkins. Runs show the version from the `version` tag (OTel `service.version`)." % JENKINS),
])

# ---------------------------------------------------------------- 8. Alerts
open_q = 'tag:"%s" tag:"pipeline:%s" status:(alert OR warn OR "no data")'
alerts = group("Alerts", "red", [
    status("Open alerts — Capitation (groups show payer and contract)", open_q % (WF, CAP), w=4, h=4),
    status("Open alerts — Outreach (groups show payer and contract)", open_q % (WF, OUT_P), w=4, h=4),
    status("Open alerts — Rebill (groups show payer_contract)", open_q % (WF, REB), w=4, h=4),
])

privacy = group("About this dashboard", "white", [
    note("**No member data.** Every section shows counts, durations, statuses, payer/contract codes, run IDs and versions only. "
         "Log tables pick their columns explicitly, so they never show the raw log message, file names or exception-report links. "
         "Before adding a column, check that it cannot hold member values. A Sensitive Data Scanner rule on `service:claim-generator` is the backstop.", h=1),
])

TV = lambda name, prefix, vals=(), default="*": {"name": name, "prefix": prefix, "available_values": list(vals), "default": default}
dash = {
    "title": "Claim Processor — Capitation & Outreach",
    "description": "cmd-claim-processor Glue job: daily runs vs the 12:30 AM PT schedule, files generated vs placed, payables per payer contract, processing time, failures by component, Jenkins deployments and open alerts. Rebill worksheets included. No member data.",
    "template_variables": [
        TV("Environment", "env", ["dev", "qa", "uat", "prod"], "dev"),
        TV("Pipeline", "pipeline", [CAP, OUT_P, REB]),
        TV("Payer", "payer"),
        TV("Contract", "contract"),
        TV("Payer-Contract", "payer_contract"),
        TV("Version", "version"),
        TV("Run-ID", "trace_id"),
    ],
    "layout_type": "ordered", "notify_list": [], "reflow_type": "fixed", "pause_auto_refresh": False,
    "widgets": [run_overview, files, payables, proc, health, deploy, alerts, rebill, privacy],
}
_y = 0
for g in dash["widgets"]:
    g["layout"]["y"] = _y
    _y += g["layout"]["height"]
os.makedirs(os.path.join(OUT, "monitors"), exist_ok=True)
with open(os.path.join(OUT, "dashboard.json"), "w") as fh:
    json.dump(dash, fh, indent=1, ensure_ascii=False)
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
E = "env:dev,%s" % SVC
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
