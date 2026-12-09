#!/usr/bin/env python3
"""Generate the H3C inbound monitor JSON files in this folder.

Run:  python3 generate.py            (writes NN-*.json next to this script)
Every message notifies the Google Chat webhook, then __NOTIFY__, which create_all.sh
replaces with the optional extra recipients in DD_NOTIFY (for example email addresses).
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = "dev"
PREFIX = f"[{ENV.upper()}] H3C :"   # naming: [DEV] H3C : <alert name>
WF = "workflow:h3c-inbound-processing"
SETS = ["CCA", "GVH", "EPC"]
TZ = "America/Los_Angeles"
WEBHOOK = "@webhook-Clinnexus-Dev-Alerts"   # Google Chat: workspace alerts channel
M = f"env:{ENV},{WF}"                                   # metric filter
L = f"@workflow:h3c-inbound-processing env:{ENV}"       # log filter
DL = "ecm.download_lambda_function"
N = "ecm.raw_to_normalized_glue_job"
SF = "ecm.sales_force_glue_job"
HL = "ecm.health_lake_glue_job"
RC = "ecm.reconciliation_glue_job"
BASE_TAGS = [f"env:{ENV}", "team:incident-response", WF]
SET_LOG = "{{[@attributes.clnx.set].name}}"

CUT_OFF = {"custom_schedule": {"recurrences": [{
    "rrule": "FREQ=DAILY;INTERVAL=1;BYHOUR=15;BYMINUTE=0", "timezone": TZ}]}}

monitors = []


def add(name, mtype, query, message, check, ac, priority=2, threshold=0,
        warning=None, extra_tags=(), schedule=False, notify_no_data=False):
    opts = {"thresholds": {"critical": threshold}, "notify_audit": False,
            "include_tags": False}
    if warning is not None:
        opts["thresholds"]["warning"] = warning
    if mtype == "log alert":
        opts.update({"enable_logs_sample": False, "groupby_simple_monitor": False,
                     "on_missing_data": "default"})
    else:
        opts.update({"notify_no_data": notify_no_data, "require_full_window": False})
    if schedule:
        opts["scheduling_options"] = CUT_OFF
    monitors.append({
        "name": f"{PREFIX} {name}",
        "type": mtype,
        "query": query,
        "message": f"{message}\n\nAcceptance criterion: {ac}.\n\n{WEBHOOK} __NOTIFY__",
        "tags": BASE_TAGS + [f"check:{check}"] + list(extra_tags),
        "priority": priority,
        "options": opts,
    })


def logs(q, rollup='rollup("count")', by=None, window="1h", op="> 0"):
    s = f'logs("{q}").index("*").{rollup}'
    if by:
        s += f'.by("{by}")'
    return f'{s}.last("{window}") {op}'


def metric(expr, window="1d", op="> 0", agg="sum"):
    return f"{agg}(last_{window}):{expr} {op}"


def s(m, extra="", by=None):
    f = M + ("," + extra if extra else "")
    q = f"sum:{m}{{{f}}}"
    if by:
        q += f" by {{{by}}}"
    return q + ".as_count()"


# ---------------- Required: daily set status (xlsx + AC3, AC4) ----------------
for st in SETS:
    seen = f"@event.name:sftp_ingestion.file.seen @attributes.clnx.set:{st} {L}"
    add(f"{st} files missing at 3:00 PM cut-off", "log alert",
        logs(seen, 'rollup("cardinality", "@attributes.clnx.file.category")', window="1d", op="< 6"),
        f"Set {st} has fewer than 6 file types on the file server at the 3:00 PM Pacific cut-off. "
        "The dashboard's Expected file types missing table shows which file types are missing.",
        "daily-set-status", "AC3", threshold=6, extra_tags=[f"set:{st}"], schedule=True)
    add(f"{st} no files for 2 days", "log alert",
        logs(seen, window="2d", op="< 1"),
        f"Set {st} has sent no files for 2 days in a row. Contact H3C to confirm the delivery.",
        "daily-set-status", "AC4", priority=1, threshold=1, extra_tags=[f"set:{st}"])

# ---------------- Failures: data integrity ----------------
add("Roster row count mismatch", "query alert",
    metric(s(f"{N}.roster_consolidate.records.unaccounted", by="payer")),
    "Roster rows for set {{payer.name}} are not accounted for: the rows in the original file do "
    "not add up to loaded, rejected and skipped rows.",
    "record-count", "AC5 / AC6")
add("Final count check failed", "query alert",
    metric(s(f"{RC}.reconciliation.stages.runs", "!status:success", by="payer,stage")),
    "The final count check (reconciliation) step {{stage.name}} did not succeed for set {{payer.name}}.",
    "record-count", "AC5 / AC6")

# ---------------- Failures: files ----------------
add("File failed retrieval", "query alert",
    metric(s(f"{DL}.sftp.files.failed", by="payer,failed_step")),
    "A file for set {{payer.name}} could not be retrieved from the file server "
    "(failed at step {{failed_step.name}}).",
    "file-failure", "AC7 / AC12")
add("File held for layout change", "log alert",
    logs(f"@event.name:(rtn.file.layout_changed OR rtn_as.file.layout_changed OR "
         f"rtn_tx.file.layout_changed) {L}", by="@attributes.clnx.set", window="1d"),
    f"A file for set {SET_LOG} was held because its layout changed (columns or sheets added, "
    "missing or moved). See Input File Validation on the dashboard.",
    "layout", "AC8")
add("File failed processing", "query alert",
    metric(s(f"{N}.roster.files.failed", by="payer,reason")),
    "A file for set {{payer.name}} failed processing, reason {{reason.name}}.",
    "file-failure", "AC7")
add("HealthCloud copy failed", "log alert",
    logs(f"@event.name:sftp_ingestion.sf_upload.failed {L}", by="@attributes.clnx.set"),
    f"A storage file for set {SET_LOG} was saved to S3 but could not be copied to HealthCloud.",
    "storage", "AC9")

# ---------------- Failures: pipeline ----------------
add("File server login failed", "log alert",
    logs(f"@event.name:sftp_ingestion.sftp.connect_failed {L}"),
    "The pipeline could not connect or log in to the H3C file server, so no files were retrieved "
    "in that run.",
    "availability", "AC12", priority=1)
add("Job failed", "log alert",
    logs(f"(@attributes.clnx.status:FAILED OR @event.name:sftp_ingestion.failed) {L}", by="service"),
    "Job {{service.name}} failed. Open the run's trace and logs from the dashboard's Pipeline "
    "Overview to see the failing step.",
    "job-failure", "AC12")
add("Deployment failed", "event-v2 alert",
    'events("source:jenkins status:error h3c-inbound").rollup("count").last("30m") > 0',
    "A Jenkins deployment of the H3C inbound pipeline failed.",
    "deployment", "AC11")

# ---------------- Critical: member data ----------------
add("Member data found in logs", "log alert",
    logs(f"service:h3c-* env:{ENV} sensitive_data:*"),
    "Logs from the H3C pipeline contain member data (for example Member CIN) that should be "
    "redacted. Treat as a data incident.",
    "member-data", "AC13", priority=1)

# ---------------- write ----------------
for f in os.listdir(HERE):
    if re.match(r"\d\d-.*\.json$", f):
        os.remove(os.path.join(HERE, f))
for i, mon in enumerate(monitors, 1):
    slug = re.sub(r"[^a-z0-9]+", "-", mon["name"].lower()).strip("-")
    with open(os.path.join(HERE, f"{i:02d}-{slug}.json"), "w") as fh:
        json.dump(mon, fh, indent=2)
        fh.write("\n")
print(f"{len(monitors)} monitors written")
