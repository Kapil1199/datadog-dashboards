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


# ---------------- Daily set status (req: Daily set status, Alerts) ----------------
for st in SETS:
    seen = f"@event.name:sftp_ingestion.file.seen @attributes.clnx.set:{st} {L}"
    add(f"{st} files missing at 3:00 PM cut-off", "log alert",
        logs(seen, 'rollup("cardinality", "@attributes.clnx.file.category")', window="1d", op="< 6"),
        f"Set {st} has fewer than 6 file types on the file server at the 3:00 PM Pacific cut-off. "
        "See which file types are missing in the dashboard's Expected file types missing table, "
        f"and in the {PREFIX} Expected file type missing at 3:00 PM cut-off alert.",
        "daily-set-status", "AC3", threshold=6, extra_tags=[f"set:{st}"], schedule=True)
    add(f"{st} no files for 2 days", "log alert",
        logs(seen, window="2d", op="< 1"),
        f"Set {st} has sent no files for 2 days in a row. Contact H3C to confirm the delivery.",
        "daily-set-status", "AC4", priority=1, threshold=1, extra_tags=[f"set:{st}"])

add("Expected file type missing at 3:00 PM cut-off", "query alert",
    metric(s(f"{DL}.sftp.set.file_types_missing", by="payer,category"), window="1h"),
    "Set {{payer.name}} has not sent its {{category.name}} file by the 3:00 PM Pacific cut-off.",
    "daily-set-status", "AC3", schedule=True)

# ---------------- Record counts (req: Record counts) ----------------
add("Roster row count mismatch", "query alert",
    metric(s(f"{N}.roster_consolidate.records.unaccounted", by="payer")),
    "Roster rows for set {{payer.name}} are not accounted for: the rows in the original file do "
    "not add up to loaded, rejected and skipped rows.",
    "record-count", "AC5 / AC6")
for ft in ["assessment", "transaction"]:
    add(f"{ft.title()} row count mismatch", "query alert",
        metric(f"abs({s(f'{N}.{ft}.records.input', by='payer')} - "
               f"{s(f'{N}.{ft}.records.valid', by='payer')} - "
               f"{s(f'{N}.{ft}.records.invalid', by='payer')})"),
        f"{ft.title()} rows for set {{{{payer.name}}}} do not add up: rows in the original file "
        "differ from valid plus rejected rows.",
        "record-count", "AC6", priority=3)
add("Final count check failed", "query alert",
    metric(s(f"{RC}.reconciliation.stages.runs", "!status:success", by="payer,stage")),
    "The final count check (reconciliation) step {{stage.name}} did not succeed for set {{payer.name}}.",
    "record-count", "AC5 / AC6")

# ---------------- Data quality (req: Data quality) ----------------
add("Roster, Phone or Enrolled rows rejected", "query alert",
    metric(" + ".join(s(f"{N}.{f}.records.failed", by="payer,reason")
                      for f in ["roster_file", "phone_file", "enrolled_file"])),
    "Rows were rejected for set {{payer.name}}, reason {{reason.name}}. "
    "See Business Validation Exceptions on the dashboard.",
    "data-quality", "AC7", priority=3)
for ft in ["assessment", "transaction"]:
    add(f"{ft.title()} rows rejected", "query alert",
        metric(s(f"{N}.{ft}.records.failed", by="payer")),
        f"{ft.title()} rows were rejected for set {{{{payer.name}}}}. "
        "See the validation exceptions by rule on the dashboard.",
        "data-quality", "AC7", priority=3)
add("File failed processing", "query alert",
    metric(s(f"{N}.roster.files.failed", by="payer,reason")),
    "A file for set {{payer.name}} failed processing, reason {{reason.name}}.",
    "data-quality", "AC7")
add("File failed retrieval", "query alert",
    metric(s(f"{DL}.sftp.files.failed", by="payer,failed_step")),
    "A file for set {{payer.name}} could not be retrieved from the file server "
    "(failed at step {{failed_step.name}}).",
    "data-quality", "AC7 / AC12")

# ---------------- Layout changes ----------------
add("File held for layout change", "log alert",
    logs(f"@event.name:(rtn.file.layout_changed OR rtn_as.file.layout_changed OR "
         f"rtn_tx.file.layout_changed) {L}", by="@attributes.clnx.set", window="1d"),
    f"A file for set {SET_LOG} was held because its layout changed (columns or sheets added, "
    "missing or moved). See Input File Validation on the dashboard.",
    "layout", "AC8")

# ---------------- Storage ----------------
add("HealthCloud copy failed", "log alert",
    logs(f"@event.name:sftp_ingestion.sf_upload.failed {L}", by="@attributes.clnx.set"),
    f"A storage file for set {SET_LOG} was saved to S3 but could not be copied to HealthCloud.",
    "storage", "AC9")

# ---------------- Exceptions ----------------
add("Unknown file on file server", "log alert",
    logs(f"@event.name:sftp_ingestion.file.unknown {L}", by="@attributes.clnx.file.name", window="1d"),
    "File {{[@attributes.clnx.file.name].name}} could not be matched to a set or file type and is held.",
    "exception", "AC10", priority=3)
add("Duplicate rows found", "query alert",
    metric(" + ".join(s(f"{N}.{f}.records.duplicate", by="payer")
                      for f in ["roster", "assessment", "transaction"])),
    "Duplicate rows were found for set {{payer.name}}. See Duplicate records on the dashboard.",
    "exception", "AC10", priority=3)
add("Files with no final status", "query alert",
    metric(f"{s(f'{DL}.sftp.files.discovered', 'match:matched', by='payer')} - "
           f"{s(f'{DL}.sftp.files.downloaded', by='payer')} - "
           f"{s(f'{DL}.sftp.files.failed', by='payer')}"),
    "Files for set {{payer.name}} were found on the file server but were neither retrieved nor "
    "marked as failed.",
    "exception", "AC10", priority=3)

# ---------------- Pipeline health ----------------
JOBS = [("File retrieval", f"{DL}.sftp"),
        ("Roster processing", f"{N}.roster_consolidate"),
        ("Assessment processing", f"{N}.assessment"),
        ("Transaction processing", f"{N}.transaction"),
        ("Roster to HealthCloud", f"{SF}.roster"),
        ("Assessment to HealthCloud", f"{SF}.assessment"),
        ("Transaction to HealthCloud", f"{SF}.transaction"),
        ("Roster to HealthLake", f"{HL}.roster"),
        ("Assessment to HealthLake", f"{HL}.assessment"),
        ("Transaction to HealthLake", f"{HL}.transaction")]
for label, p in JOBS:
    add(f"{label} run did not succeed", "query alert",
        metric(s(f"{p}.job.runs", "!status:success", by="status")),
        f"{label} finished with status {{{{status.name}}}}. Open the run's trace and logs from the "
        "dashboard's Pipeline Overview to see the failing step.",
        "job-failure", "AC12")
add("File server connection problems", "query alert",
    metric(s(f"{DL}.sftp.connection.errors", by="error.type"), window="1h"),
    "Could not connect to the H3C file server ({{error.type.name}}).",
    "availability", "AC12", priority=1)

# ---------------- Deployments (needs Jenkins events in Datadog) ----------------
add("Deployment failed", "event-v2 alert",
    'events("source:jenkins status:error h3c-inbound").rollup("count").last("30m") > 0',
    "A Jenkins deployment of the H3C inbound pipeline failed.",
    "deployment", "AC11")

# ---------------- Member data (needs Sensitive Data Scanner) ----------------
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
