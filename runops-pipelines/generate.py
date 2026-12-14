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

RED, GREEN = "#D32F2F", "#2E7D32"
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


def log_query(q):
    query = {"data_source": "logs", "name": "q1", "indexes": ["*"],
             "compute": {"aggregation": "count"}, "search": {"query": q}}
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
        "layout": {"x": x, "y": y, "width": 4, "height": 2}}


def group(title, color, widgets, y, height):
    return {"definition": {"title": title, "background_color": color, "show_title": True,
                           "type": "group", "layout_type": "ordered", "widgets": widgets},
            "layout": {"x": 0, "y": y, "width": 12, "height": height}}


def pipeline_group(short, name, wf, color, y):
    logs = f"@workflow:{wf} $Environment"
    w = [
        monitors("Alerts firing", f'tag:"workflow:{wf}"', "counts", 0, 0, 4, 2),
        count_tile("Jobs failed", f"{logs} {FAILED}", 4, 0),
        count_tile("Errors", f"{logs} status:error", 8, 0),
        monitors("Alerts to flag (red first)", f'tag:"workflow:{wf}"', "list", 0, 2, 12, 3),
    ]
    return group(f"{short}: {name}", color, w, y, 5)


def build():
    widgets = [note(
        "**Pipeline health.** One section per pipeline. **Green** = fine. **Red** = something "
        "failed: post the pipeline name, the red item and the time in the alerts chat. "
        "**No data** = nothing ran in the period.", 0, 0, 12, 1)]
    y = 1
    for short, name, wf, color in PIPELINES:
        widgets.append(pipeline_group(short, name, wf, color, y))
        y += 5
    return {
        "title": "RunOps: Pipeline Health",
        "description": "High-level view for RunOps to spot and flag pipeline failures.",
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
