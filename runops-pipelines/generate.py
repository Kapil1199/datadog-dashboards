#!/usr/bin/env python3
"""Generate dashboard.json: one plain-language dashboard for RunOps covering every pipeline.

Run:  python3 generate.py      (writes dashboard.json next to this script)

To add a pipeline, add an entry to PIPELINES and run the script again.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# One group per pipeline, taken from each pipeline's own dashboard and monitors in this repo
# (and, for SF-HL, its dashboard): name, group colour, monitor search, and failure tiles
# (title, "logs" or "metrics", query). $Environment is the template variable.
PIPELINES = [
    ("H3C (sets CCA, GVH, EPC)", "vivid_blue", 'tag:"workflow:h3c-inbound-processing"', [
        ("Jobs failed", "logs", "@workflow:h3c-inbound-processing $Environment "
         "(@attributes.clnx.status:FAILED OR @event.name:sftp_ingestion.failed)")]),
    ("CCAH", "blue", 'tag:"workflow:mif-ccah-data-processing-pipeline"', [
        ("Jobs or files failed", "logs", "@workflow:mif-ccah-data-processing-pipeline $Environment "
         "(@event_name:JOB_FAILED OR @event_name:FILE_FAILED) "
         "-@component:sftp-other-files-upload-lambda-function")]),
    ("GVHC", "purple", 'tag:"workflow:mif-gvhc-data-processing-pipeline"', [
        ("Jobs or files failed", "logs", "@workflow:mif-gvhc-data-processing-pipeline $Environment "
         "(@event_name:JOB_FAILED OR @event_name:FILE_FAILED) "
         "-@component:sftp-other-files-upload-lambda-function")]),
    ("CCAH HealthNet (monthly file)", "green", 'tag:"workflow:ecm-healthnet-data-processing-pipeline"', [
        ("Jobs or files failed", "logs", "@workflow:ecm-healthnet-data-processing-pipeline $Environment "
         "(@event_name:JOB_FAILED OR @event_name:FILE_FAILED OR @error_code:ALL_FILES_FAILED)")]),
    ("SF-HL sync (no alerts set up yet)", "orange", 'tag:"workflow:salesforce-healthlake-sync"', [
        ("Sync runs failed", "logs", "@workflow:salesforce-healthlake-sync $Environment "
         "@event_name:PIPELINE_COMPLETED @attributes.status:FAILED")]),
    ("Capitation & Outreach", "yellow",
     'tag:"workflow:claim-processing" NOT tag:"pipeline:rebill"', [
        ("Capitation runs failed", "metrics", "sum:ecm.cmd_claim_processor_glue_job.failures"
         "{$Environment,workflow:claim-processing,pipeline:capitation}.as_count()"),
        ("Outreach runs failed", "metrics", "sum:ecm.cmd_claim_processor_glue_job.failures"
         "{$Environment,workflow:claim-processing,pipeline:decline_outreach}.as_count()")]),
    ("GVHC HPSJ Rebilling", "pink", 'tag:"workflow:claim-processing" tag:"pipeline:rebill"', [
        ("Files failed", "logs", "@workflow:claim-processing $Environment "
         "@attributes.pipeline:rebill @event.name:RUN_FAILED")]),
]

RED, GREEN = "#D32F2F", "#2E7D32"


def note(content, x, y, w, h, color="white", size="14"):
    return {"definition": {"type": "note", "content": content, "background_color": color,
                           "font_size": size, "text_align": "left", "vertical_align": "top",
                           "show_tick": False, "tick_pos": "50%", "tick_edge": "left",
                           "has_padding": True},
            "layout": {"x": x, "y": y, "width": w, "height": h}}


def monitors(title, query, fmt, x, y, w, h):
    return {"definition": {"title": title, "title_size": "16", "title_align": "left",
                           "type": "manage_status", "display_format": fmt,
                           "color_preference": "background", "hide_zero_counts": True,
                           "show_status": True, "last_triggered_format": "relative",
                           "query": query, "sort": "status,asc", "count": 50, "start": 0,
                           "summary_type": "monitors", "show_priority": False,
                           "show_last_triggered": True, "show_investigation": False},
            "layout": {"x": x, "y": y, "width": w, "height": h}}


def query(source, q):
    if source == "metrics":
        return {"data_source": "metrics", "name": "q1", "query": q, "aggregator": "sum"}
    return {"data_source": "logs", "name": "q1", "indexes": ["*"],
            "compute": {"aggregation": "count"}, "search": {"query": q}}


def count_tile(title, source, q, x, y, w):
    return {"definition": {
        "title": title, "title_size": "16", "title_align": "left", "type": "query_value",
        "requests": [{"queries": [query(source, q)], "formulas": [{"formula": "default_zero(q1)"}],
                      "response_format": "scalar",
                      "conditional_formats": [
                          {"comparator": ">", "value": 0, "palette": "custom_bg",
                           "custom_bg_color": RED, "custom_fg_color": "#FFFFFF"},
                          {"comparator": "<=", "value": 0, "palette": "custom_bg",
                           "custom_bg_color": GREEN, "custom_fg_color": "#FFFFFF"}]}],
        "autoscale": True, "precision": 0},
        "layout": {"x": x, "y": y, "width": w, "height": 2}}


def group(title, color, widgets, y, height):
    return {"definition": {"title": title, "background_color": color, "show_title": True,
                           "type": "group", "layout_type": "ordered", "widgets": widgets},
            "layout": {"x": 0, "y": y, "width": 12, "height": height}}


def pipeline_group(name, color, search, tiles, y):
    w = 12 // (len(tiles) + 1)
    widgets = [monitors("Alerts firing", search, "counts", 0, 0, w, 2)]
    for i, (title, source, q) in enumerate(tiles, 1):
        widgets.append(count_tile(title, source, q, i * w, 0, w))
    widgets.append(monitors("Alerts to flag (red first)", search, "list", 0, 2, 12, 3))
    return group(name, color, widgets, y, 5)


def build():
    widgets = [note(
        "**Pipeline health.** One section per pipeline. **Green** = fine. **Red** = something "
        "failed: post the pipeline name, the red item and the time in the alerts chat. "
        "**No data** = nothing ran in the period.", 0, 0, 12, 1)]
    y = 1
    for name, color, search, tiles in PIPELINES:
        widgets.append(pipeline_group(name, color, search, tiles, y))
        y += 5
    return {
        "title": "RunOps: Pipeline Health",
        "description": "High-level view for RunOps to spot and flag pipeline failures.",
        "template_variables": [
            {"name": "Environment", "prefix": "env",
             "available_values": ["dev", "qa", "uat", "prod"],
             "data_source_mappings": {"metrics": "env"}, "default": "dev"}],
        "layout_type": "ordered",
        "reflow_type": "fixed",
        "notify_list": [],
        "widgets": widgets,
    }


if __name__ == "__main__":
    with open(os.path.join(HERE, "dashboard.json"), "w") as f:
        json.dump(build(), f, indent=2)
        f.write("\n")
    print("wrote dashboard.json")
