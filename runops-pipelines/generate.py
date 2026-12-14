#!/usr/bin/env python3
"""Generate dashboard.json: one plain-language dashboard for RunOps covering every pipeline.

Run:  python3 generate.py      (writes dashboard.json next to this script)

To add a pipeline, add a line to PIPELINES and run the script again.
Each pipeline needs:
  - its monitors tagged  workflow:<workflow>
  - its logs carrying    @workflow:<workflow>   (as H3C does today)
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# (short name, full name for people, workflow tag value, group colour)
# Only H3C's workflow tag is confirmed. Check the others against your monitors and logs.
PIPELINES = [
    ("CCAH", "CCAH pipeline", "ccah-inbound-processing", "blue"),
    ("GVHC", "GVHC pipeline", "gvhc-inbound-processing", "purple"),
    ("SFHL", "SFHL pipeline", "sfhl-inbound-processing", "orange"),
    ("H3C", "H3C pipeline (sets CCA, GVH, EPC)", "h3c-inbound-processing", "vivid_blue"),
]

RED, GREEN, AMBER = "#D32F2F", "#2E7D32", "#F9A825"
# A job that failed: the summary line says FAILED, or file retrieval logged a failure.
FAILED = "(@attributes.clnx.status:FAILED OR @event.name:*failed)"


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


def log_query(q, group_by=None):
    query = {"data_source": "logs", "name": "q1", "indexes": ["*"],
             "compute": {"aggregation": "count"}, "search": {"query": q}}
    if group_by:
        query["group_by"] = [{"facet": group_by, "limit": 10,
                              "sort": {"aggregation": "count", "order": "desc"}}]
    return query


def count_tile(title, q, x, y, bad_color=RED):
    return {"definition": {
        "title": title, "title_size": "16", "title_align": "left", "type": "query_value",
        "requests": [{"queries": [log_query(q)], "formulas": [{"formula": "default_zero(q1)"}],
                      "response_format": "scalar",
                      "conditional_formats": [
                          {"comparator": ">", "value": 0, "palette": "custom_bg",
                           "custom_bg_color": bad_color, "custom_fg_color": "#FFFFFF"},
                          {"comparator": "<=", "value": 0, "palette": "custom_bg",
                           "custom_bg_color": GREEN, "custom_fg_color": "#FFFFFF"}]}],
        "autoscale": True, "precision": 0},
        "layout": {"x": x, "y": y, "width": 3, "height": 2}}


def bars(title, q, x, y):
    return {"definition": {
        "title": title, "title_size": "16", "title_align": "left", "type": "timeseries",
        "show_legend": False,
        "requests": [{"queries": [log_query(q)], "formulas": [{"formula": "q1"}],
                      "response_format": "timeseries", "display_type": "bars",
                      "style": {"palette": "warm"}}]},
        "layout": {"x": x, "y": y, "width": 6, "height": 3}}


def top_list(title, q, facet, x, y):
    return {"definition": {
        "title": title, "title_size": "16", "title_align": "left", "type": "toplist",
        "requests": [{"queries": [log_query(q, facet)], "formulas": [{"formula": "q1"}],
                      "response_format": "scalar"}]},
        "layout": {"x": x, "y": y, "width": 6, "height": 3}}


def log_list(title, q, x, y):
    cols = ["status_line", "timestamp", "service", "@attributes.clnx.set", "message"]
    return {"definition": {
        "title": title, "title_size": "16", "title_align": "left", "type": "list_stream",
        "requests": [{"query": {"data_source": "logs_stream", "query_string": q, "indexes": [],
                                "sort": {"column": "timestamp", "order": "desc"},
                                "storage": "hot"},
                      "columns": [{"field": c, "width": "auto"} for c in cols],
                      "response_format": "event_list"}]},
        "layout": {"x": x, "y": y, "width": 12, "height": 4}}


def group(title, color, widgets, y, height):
    return {"definition": {"title": title, "background_color": color, "show_title": True,
                           "type": "group", "layout_type": "ordered", "widgets": widgets},
            "layout": {"x": 0, "y": y, "width": 12, "height": height}}


def pipeline_group(short, name, wf, color, y):
    logs = f"@workflow:{wf} $Environment"
    errors = f"{logs} status:error"
    failed = f"{logs} {FAILED}"
    w = [
        note(f"**{name}.** Green everywhere means nothing to do. If any box is **red**, "
             f"flag it: post the red box's title, the time and the {short} alert name "
             "(click the alert to copy its link) in the alerts chat, and tag the on-call engineer. "
             "Amber is a warning to mention, not an emergency.", 0, 0, 12, 1, "gray", "12"),
        monitors(f"{short} alerts now", f'tag:"workflow:{wf}"', "counts", 0, 1, 3, 2),
        count_tile("Jobs failed", failed, 3, 1),
        count_tile("Errors logged", errors, 6, 1),
        count_tile("Warnings logged", f"{logs} status:warn", 9, 1, AMBER),
        monitors(f"{short} alerts (red first)", f'tag:"workflow:{wf}"', "list", 0, 3, 12, 4),
        bars("Errors over time", errors, 0, 7),
        top_list("Which step is failing", errors, "service", 6, 7),
        log_list(f"Latest {short} errors (newest first)", f"{errors}", 0, 10),
    ]
    return group(f"{short}: {name}", color, w, y, 14)


def build():
    widgets = [note(
        "**Pipeline health for RunOps.** One section per pipeline. Use the time picker (top "
        "right) to choose the period; the default is the last 24 hours.\n\n"
        "**How to read it.** **Green** = fine. **Red** = something failed and needs flagging. "
        "**Amber** = a warning to mention. **No data** = nothing ran in the period (normal at "
        "weekends; flag it if a daily file is expected).\n\n"
        "**How to flag.** Post in the alerts chat: the pipeline, the red box's title, the time "
        "and the alert link. You do not need to fix anything or read the technical details.",
        0, 0, 12, 3)]
    # Traffic-light row: one alert summary per pipeline.
    width = 12 // len(PIPELINES)
    lights = [monitors(short, f'tag:"workflow:{wf}"', "counts", i * width, 0, width, 2)
              for i, (short, _, wf, _) in enumerate(PIPELINES)]
    widgets.append(group("All pipelines at a glance", "red", lights, 3, 3))
    y = 6
    for short, name, wf, color in PIPELINES:
        widgets.append(pipeline_group(short, name, wf, color, y))
        y += 15
    return {
        "title": "RunOps: Pipeline Health (all pipelines)",
        "description": "Plain-language view for RunOps to spot and flag pipeline failures. "
                       "Generated by runops-pipelines/generate.py.",
        "template_variables": [
            {"name": "Environment", "prefix": "env",
             "available_values": ["dev", "qa", "uat", "prod"], "default": "dev"}],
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
