#!/usr/bin/env python3
"""Summarise Datadog logs into a shareable field inventory, without exporting raw logs.

Two commands:

  fields  Pulls a sample of logs (kept in memory only) and writes which attribute
          paths and tags exist, their types, how often they appear, and which
          extra fields each event_name carries. Values are printed only for
          low-risk fields (event names, components, levels, error codes, ...);
          everything else shows "(hidden)" or a numeric min-max.

  matrix  Uses the Logs Aggregate API (counts only) to build
          workflow x component x event_name x status, plus error_code per event,
          and compares the result with a catalog JSON (for example
          ccah-gvhc-inbound/catalog.json).

Credentials: DD_API_KEY, DD_APP_KEY and optional DD_SITE (default datadoghq.com),
from the environment or from tools/.env (git-ignored). Standard library only.

Examples:
  python3 tools/log_inventory.py fields --query 'service:data-processing-service env:dev' --from now-7d
  python3 tools/log_inventory.py matrix --catalog ccah-gvhc-inbound/catalog.json --from now-30d
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Fields whose values are safe to print: enumerations, not data.
SAFE_LAST_SEGMENTS = {
    "event_name", "name", "component", "workflow", "member_type", "error_code", "error_type",
    "operation", "level", "status", "service", "env", "environment", "state_machine_name",
    "state_machine", "kind", "outcome", "result", "stage", "category", "sf_routing", "mode",
    "language", "version", "logger", "region", "source",
}
SAFE_PATH_RE = re.compile(r"(^|\.)(service\.name|deployment\.environment\.name|aws\.service\.name|"
                          r"pipeline\.status|pipeline\.name|telemetry\.sdk\.\w+|cloud\.\w+|logger\.\w+)$")
NEVER_SHOW_RE = re.compile(r"(^|\.|_)(message|msg|exception|stack|stacktrace|traceback|body|payload|"
                           r"file_name|filename|file|path|key|bucket|url|uri|host|ip|email|user|"
                           r"member|cin|ssn|dob|name_first|name_last|token|secret|password)(\.|$)", re.I)
ID_LIKE_RE = re.compile(r"(^|[._])(id|ids|uuid|arn|trace|span)$|_id$", re.I)
MAX_DISTINCT_TRACKED = 500
MAX_VALUES_SHOWN = 25


# --------------------------------------------------------------------------- API

def load_env(env_file):
    for candidate in [env_file, HERE / ".env"]:
        if candidate and Path(candidate).is_file():
            for line in Path(candidate).read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            break
    missing = [k for k in ("DD_API_KEY", "DD_APP_KEY") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing {', '.join(missing)}: export them or put them in tools/.env")


def dd_post(path, body):
    site = os.environ.get("DD_SITE", "datadoghq.com")
    url = f"https://api.{site}{path}"
    data = json.dumps(body).encode()
    for attempt in range(6):
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Content-Type": "application/json",
            "DD-API-KEY": os.environ["DD_API_KEY"],
            "DD-APPLICATION-KEY": os.environ["DD_APP_KEY"],
        })
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("x-ratelimit-reset") or 0) or 2 ** attempt * 5
                print(f"  {e.code} from Datadog, retrying in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            sys.exit(f"Datadog API {e.code} on {path}: {e.read().decode(errors='replace')[:2000]}")
    sys.exit(f"Datadog API kept failing on {path}")


def search_logs(query, frm, to, limit):
    """Yield up to `limit` log events (newest first). Nothing is written to disk."""
    body = {"filter": {"query": query, "from": frm, "to": to}, "sort": "-timestamp",
            "page": {"limit": min(1000, limit)}}
    got = 0
    while got < limit:
        resp = dd_post("/api/v2/logs/events/search", body)
        for item in resp.get("data", []):
            yield item.get("attributes", {})
            got += 1
            if got >= limit:
                return
        cursor = (resp.get("meta") or {}).get("page", {}).get("after")
        if not cursor or not resp.get("data"):
            return
        body["page"]["cursor"] = cursor
        print(f"  fetched {got} logs...", file=sys.stderr)


def aggregate(query, frm, to, group_by):
    """Return [(by_dict, count)] for the group_by facets, following cursors."""
    body = {
        "filter": {"query": query, "from": frm, "to": to},
        "compute": [{"aggregation": "count", "type": "total"}],
        "group_by": [{"facet": f, "limit": lim, "missing": "(missing)"} for f, lim in group_by],
    }
    out = []
    while True:
        resp = dd_post("/api/v2/logs/analytics/aggregate", body)
        for b in (resp.get("data") or {}).get("buckets", []):
            out.append((b.get("by", {}), int(next(iter(b.get("computes", {}).values()), 0) or 0)))
        cursor = ((resp.get("meta") or {}).get("page") or {}).get("after")
        if not cursor:
            return out
        body["page"] = {"cursor": cursor}


# ------------------------------------------------------------------------ fields

def flatten(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from flatten(v, f"{prefix}.{k}" if prefix else k)
    else:
        yield prefix, obj


def type_name(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, list):
        return "array"
    return "string"


def value_policy(path, show_values):
    if path in show_values:
        return "show"
    if NEVER_SHOW_RE.search(path):
        return "hide"
    last = path.rsplit(".", 1)[-1].lower()
    if last in SAFE_LAST_SEGMENTS or SAFE_PATH_RE.search(path):
        return "show"
    if ID_LIKE_RE.search(path):
        return "hide"
    return "range"  # numbers: min-max; strings: hidden


class FieldStats:
    def __init__(self):
        self.count = 0
        self.types = set()
        self.values = defaultdict(int)
        self.overflow = False
        self.num_min = None
        self.num_max = None

    def add(self, v):
        self.count += 1
        t = type_name(v)
        self.types.add(t)
        if t == "number":
            self.num_min = v if self.num_min is None else min(self.num_min, v)
            self.num_max = v if self.num_max is None else max(self.num_max, v)
        key = json.dumps(v, sort_keys=True) if t == "array" else str(v)
        if key in self.values or len(self.values) < MAX_DISTINCT_TRACKED:
            self.values[key] += 1
        else:
            self.overflow = True

    def distinct(self):
        return f"{len(self.values)}+" if self.overflow else str(len(self.values))

    def render_values(self, policy):
        if policy == "show":
            top = sorted(self.values.items(), key=lambda kv: -kv[1])[:MAX_VALUES_SHOWN]
            more = " …" if len(self.values) > MAX_VALUES_SHOWN or self.overflow else ""
            return ", ".join(f"`{k}` ({n})" for k, n in top) + more
        if policy == "range" and self.types == {"number"}:
            return f"min {self.num_min}, max {self.num_max}"
        return "(hidden)"


def find_path(paths, names):
    for name in names:
        for p in sorted(paths, key=len):
            if p == name or p.endswith("." + name):
                return p
    return None


def cmd_fields(args):
    show_values = set(args.show_values or [])
    stats = defaultdict(FieldStats)
    tag_stats = defaultdict(FieldStats)
    reserved = defaultdict(FieldStats)
    per_event_paths = defaultdict(lambda: defaultdict(int))
    per_event_count = defaultdict(int)
    logs = []
    total = 0
    for log in search_logs(args.query, args.frm, args.to, args.limit):
        total += 1
        flat = dict(flatten(log.get("attributes") or {}))
        for p, v in flat.items():
            stats[p].add(v)
        for k in ("service", "status", "host"):
            if k in log:
                reserved[k].add(log[k])
        for tag in log.get("tags") or []:
            k, _, v = tag.partition(":")
            tag_stats[k].add(v)
        logs.append((flat, {t.partition(":")[0]: t.partition(":")[2] for t in log.get("tags") or []}))
    if not total:
        sys.exit("No logs matched. Check --query and --from.")

    event_path = args.event_field.lstrip("@") if args.event_field else find_path(stats, ["event_name", "event.name"])
    comp_path = find_path(stats, ["component"])
    for flat, tags in logs:
        ev = flat.get(event_path) if event_path else None
        comp = flat.get(comp_path) if comp_path else tags.get("component")
        key = f"{comp or '?'} / {ev or '(no event name)'}"
        per_event_count[key] += 1
        for p in flat:
            per_event_paths[key][p] += 1
    universal = {p for p, s in stats.items() if s.count == total}

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"# Log field inventory", "",
             f"- Query: `{args.query}`", f"- Range: `{args.frm}` to `{args.to}`",
             f"- Logs sampled: {total} (newest first; raw logs were not saved)", ""]
    lines += ["## Detected key fields", "",
              "| Role | Path to use in Datadog |", "|---|---|"]
    for role, names in [("event name", ["event_name", "event.name"]), ("component", ["component"]),
                        ("workflow", ["workflow"]), ("member type", ["member_type"]),
                        ("error code", ["error_code"]), ("error type", ["error_type"]),
                        ("state machine", ["state_machine_name"]), ("operation", ["operation"])]:
        p = find_path(stats, names)
        tagged = next((n for n in names if n in tag_stats), None)
        where = f"`@{p}`" if p else (f"tag `{tagged}`" if tagged else "not found")
        lines.append(f"| {role} | {where} |")
    lines += ["", "## Reserved attributes", "", "| Attribute | Distinct | Values |", "|---|---|---|"]
    for k, s in sorted(reserved.items()):
        lines.append(f"| `{k}` | {s.distinct()} | {s.render_values('hide' if k == 'host' else 'show')} |")
    lines += ["", "## Tags", "", "| Tag key | In % of logs | Distinct | Values |", "|---|---|---|---|"]
    for k, s in sorted(tag_stats.items()):
        lines.append(f"| `{k}` | {100 * s.count / total:.0f}% | {s.distinct()} | {s.render_values(value_policy(k, show_values))} |")
    lines += ["", "## Attributes", "",
              "| Path (`@…`) | Type | In % of logs | Distinct | Values |", "|---|---|---|---|---|"]
    for p, s in sorted(stats.items()):
        lines.append(f"| `@{p}` | {'/'.join(sorted(s.types))} | {100 * s.count / total:.0f}% | "
                     f"{s.distinct()} | {s.render_values(value_policy(p, show_values))} |")
    lines += ["", "## Extra fields per component / event", "",
              f"Fields on every sampled log are left out: {', '.join(f'`@{p}`' for p in sorted(universal)) or 'none'}.", ""]
    for key in sorted(per_event_paths):
        extra = sorted(p for p in per_event_paths[key] if p not in universal)
        lines.append(f"- **{key}** ({per_event_count[key]} logs): " +
                     (", ".join(f"`@{p}`" for p in extra) or "no extra fields"))
    (out / "fields.md").write_text("\n".join(lines) + "\n")
    print(f"Wrote {out / 'fields.md'} from {total} logs.")
    print(f"Event-name path: {event_path or 'not found'}; component path: {comp_path or 'not found (tag?)'}")


# ------------------------------------------------------------------------ matrix

def norm_level(s):
    s = (s or "").upper()
    return {"WARNING": "WARN", "ERR": "ERROR", "EMERGENCY": "CRITICAL", "ALERT": "CRITICAL",
            "NOTICE": "INFO", "OK": "INFO"}.get(s, s)


def cmd_matrix(args):
    catalog = json.loads(Path(args.catalog).read_text()) if args.catalog else None
    wf, comp, ev, err, lvl = args.workflow_field, args.component_field, args.event_field, args.error_field, "status"
    query = args.query
    if not query:
        if catalog:
            query = f"{wf}:(" + " OR ".join(catalog["workflows"].values()) + ")"
        else:
            sys.exit("Give --query or --catalog")

    print(f"Query: {query}", file=sys.stderr)
    workflows = [b[wf] for b, _ in aggregate(query, args.frm, args.to, [(wf, 20)])]
    if not workflows:
        sys.exit("No logs matched. Check --query, --from and the field names (run `fields` first).")

    rows, err_rows = [], []
    for w in workflows:
        wq = f'{query} {wf}:"{w}"' if w != "(missing)" else f"{query} -{wf}:*"
        print(f"Workflow {w}: event x status", file=sys.stderr)
        for by, n in aggregate(wq, args.frm, args.to, [(comp, 30), (ev, 60), (lvl, 8)]):
            rows.append((w, by.get(comp), by.get(ev), norm_level(by.get(lvl)), n))
        comps = sorted({r[1] for r in rows if r[0] == w})
        for c in comps:
            cq = f'{wq} {comp}:"{c}"' if c != "(missing)" else f"{wq} -{comp}:*"
            print(f"  {c}: error codes", file=sys.stderr)
            for by, n in aggregate(f"{cq} {err}:*", args.frm, args.to, [(ev, 60), (err, 150)]):
                err_rows.append((w, c, by.get(ev), by.get(err), n))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "matrix.csv", "w", newline="") as f:
        wtr = csv.writer(f)
        wtr.writerow(["workflow", "component", "event_name", "status", "count"])
        wtr.writerows(sorted(rows))
    with open(out / "error_codes.csv", "w", newline="") as f:
        wtr = csv.writer(f)
        wtr.writerow(["workflow", "component", "event_name", "error_code", "count"])
        wtr.writerows(sorted(err_rows))

    lines = ["# Event matrix", "", f"- Query: `{query}`", f"- Range: `{args.frm}` to `{args.to}`",
             f"- Fields: workflow `{wf}`, component `{comp}`, event `{ev}`, error code `{err}`, level `status`", ""]
    for w in workflows:
        lines += [f"## {w}", ""]
        by_comp = defaultdict(lambda: defaultdict(dict))
        for rw, c, e, s, n in rows:
            if rw == w:
                by_comp[c][e][s] = n
        codes = defaultdict(lambda: defaultdict(dict))
        for rw, c, e, code, n in err_rows:
            if rw == w:
                codes[c][e][code] = n
        for c in sorted(by_comp):
            lines += [f"### {c}", "", "| event_name | levels (count) | error_code (count) |", "|---|---|---|"]
            for e in sorted(by_comp[c]):
                lv = ", ".join(f"{s} ({n})" for s, n in sorted(by_comp[c][e].items()))
                ec = ", ".join(f"`{k}` ({n})" for k, n in sorted(codes[c][e].items())) or "—"
                lines.append(f"| `{e}` | {lv} | {ec} |")
            lines.append("")
            if catalog:
                lines += compare(catalog, c, by_comp[c], codes[c])
    (out / "matrix.md").write_text("\n".join(lines) + "\n")
    print(f"Wrote {out / 'matrix.md'}, matrix.csv and error_codes.csv ({len(rows)} rows, {len(err_rows)} error-code rows).")


def compare(catalog, comp, seen_events, seen_codes):
    expected = catalog["components"].get(comp)
    if not expected:
        return [f"> Component `{comp}` is **not in the catalog**.", ""]
    exp_events = dict(expected["events"])
    exp_events.update(catalog.get("library_events", {}))
    notes = []
    for e in sorted(seen_events):
        if e not in exp_events:
            notes.append(f"- event `{e}` is not in the catalog for this component")
            continue
        exp_levels = set(exp_events[e]["levels"])
        extra = sorted(s for s in seen_events[e] if s not in exp_levels)
        if extra:
            notes.append(f"- `{e}`: level(s) {', '.join(extra)} not in the catalog ({'/'.join(sorted(exp_levels))})")
        exp_codes = set(exp_events[e].get("error_codes", {}))
        extra_codes = sorted(k for k in seen_codes.get(e, {}) if k not in exp_codes)
        if extra_codes:
            notes.append(f"- `{e}`: error_code(s) {', '.join(f'`{k}`' for k in extra_codes)} not in the catalog")
    unseen = sorted(e for e in expected["events"] if e not in seen_events)
    if unseen:
        notes.append(f"- catalog events not seen in this range: {', '.join(f'`{e}`' for e in unseen)}")
    return (["Compared with the catalog:", ""] + notes + [""]) if notes else ["Matches the catalog.", ""]


# -------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env-file", help="file with DD_API_KEY / DD_APP_KEY / DD_SITE (default tools/.env)")
    ap.add_argument("--from", dest="frm", default="now-7d", help="start, e.g. now-30d or an ISO time")
    ap.add_argument("--to", default="now")
    ap.add_argument("--out", default=str(HERE / "out"), help="output folder (default tools/out, git-ignored)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fields", help="sample logs and list fields, types and safe values")
    f.add_argument("--query", required=True, help="Datadog log query, e.g. 'service:data-processing-service'")
    f.add_argument("--limit", type=int, default=5000, help="logs to sample (default 5000)")
    f.add_argument("--event-field", help="event name path, e.g. @event_name (auto-detected if omitted)")
    f.add_argument("--show-values", nargs="*", help="extra attribute paths (without @) whose values may be shown")

    m = sub.add_parser("matrix", help="count workflow x component x event x level (+ error codes)")
    m.add_argument("--query", help="base query (default: the catalog's workflows)")
    m.add_argument("--catalog", help="catalog JSON to compare with, e.g. ccah-gvhc-inbound/catalog.json")
    m.add_argument("--workflow-field", default="@workflow")
    m.add_argument("--component-field", default="@component")
    m.add_argument("--event-field", default="@event_name")
    m.add_argument("--error-field", default="@error_code")

    args = ap.parse_args()
    load_env(args.env_file)
    {"fields": cmd_fields, "matrix": cmd_matrix}[args.cmd](args)


if __name__ == "__main__":
    main()
