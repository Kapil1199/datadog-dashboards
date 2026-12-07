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

No API keys? Use csv-matrix / csv-fields on CSV files downloaded from Log Explorer
(Table view and List view); they read local files only.

Credentials (fields / matrix only): DD_API_KEY, DD_APP_KEY and optional DD_SITE (default datadoghq.com),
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
    header = [f"- Query: `{args.query}`", f"- Range: `{args.frm}` to `{args.to}`"]
    write_fields_report(search_logs(args.query, args.frm, args.to, args.limit), header,
                        args.event_field, args.show_values, args.out)


def write_fields_report(records, header, event_field, show_values, out):
    """records: dicts shaped like a Datadog log: attributes, service, status, host, tags."""
    show_values = set(show_values or [])
    stats = defaultdict(FieldStats)
    tag_stats = defaultdict(FieldStats)
    reserved = defaultdict(FieldStats)
    per_event_paths = defaultdict(lambda: defaultdict(int))
    per_event_count = defaultdict(int)
    logs = []
    total = 0
    for log in records:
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
        sys.exit("No logs found in the input.")

    event_path = event_field.lstrip("@") if event_field else find_path(stats, ["event_name", "event.name"])
    comp_path = find_path(stats, ["component"])
    for flat, tags in logs:
        ev = flat.get(event_path) if event_path else None
        comp = flat.get(comp_path) if comp_path else tags.get("component")
        key = f"{comp or '?'} / {ev or '(no event name)'}"
        per_event_count[key] += 1
        for p in flat:
            per_event_paths[key][p] += 1
    universal = {p for p, s in stats.items() if s.count == total}

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# Log field inventory", ""] + header + [
             f"- Logs summarised: {total} (raw logs are not copied into this report)", ""]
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

    header = [f"- Query: `{query}`", f"- Range: `{args.frm}` to `{args.to}`",
              f"- Fields: workflow `{wf}`, component `{comp}`, event `{ev}`, error code `{err}`, level `status`"]
    write_matrix_report(rows, err_rows, workflows, header, catalog, args.out)


def write_matrix_report(rows, err_rows, workflows, header, catalog, out):
    """rows: (workflow, component, event, level, count); err_rows: (workflow, component, event, code, count)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "matrix.csv", "w", newline="") as f:
        wtr = csv.writer(f)
        wtr.writerow(["workflow", "component", "event_name", "status", "count"])
        wtr.writerows(sorted(rows))
    with open(out / "error_codes.csv", "w", newline="") as f:
        wtr = csv.writer(f)
        wtr.writerow(["workflow", "component", "event_name", "error_code", "count"])
        wtr.writerows(sorted(err_rows))

    lines = ["# Event matrix", ""] + header + [""]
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
        extra = sorted(s for s in seen_events[e] if exp_levels and s not in exp_levels)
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


# --------------------------------------------------------------- local CSV files

csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))
EMPTY = {"", "n/a", "na", "null", "none", "(missing)", "-", "—"}
RESERVED_COLS = {"date": None, "timestamp": None, "host": "host", "service": "service",
                 "status": "status", "level": "status", "tags": "tags"}
MESSAGE_COLS = {"message", "content", "log"}


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        sys.exit(f"{path} is empty")
    return [h.strip() for h in rows[0]], rows[1:]


def pick_col(headers, wanted, required=True, exclude=()):
    """Index of the first header containing one of `wanted` (case-insensitive)."""
    low = [h.lower().lstrip("@") for h in headers]
    for w in wanted:
        for i, h in enumerate(low):
            if i not in exclude and (h == w or h.endswith("." + w) or w in h):
                return i
    if required:
        sys.exit(f"No column for {wanted[0]!r} in {headers}. Rename the CSV header or add that group-by.")
    return None


def to_number(text):
    try:
        return int(float(text.replace(",", "").strip()))
    except ValueError:
        return None


def cmd_csv_matrix(args):
    """Table-view CSV(s): group by component, event_name, status (+ error_code, workflow) with Count."""
    catalog = json.loads(Path(args.catalog).read_text()) if args.catalog else None
    rows, err_rows, workflows = [], [], []
    for path in args.table:
        headers, data = read_csv(path)
        c_comp = pick_col(headers, ["component"])
        c_ev = pick_col(headers, ["event_name", "event.name", "event"], exclude={c_comp})
        c_st = pick_col(headers, ["status", "level"], exclude={c_comp, c_ev})
        c_err = pick_col(headers, ["error_code", "error.code"], required=False, exclude={c_comp, c_ev, c_st})
        c_wf = pick_col(headers, ["workflow"], required=False, exclude={c_comp, c_ev, c_st})
        used = {c_comp, c_ev, c_st, c_err, c_wf}
        c_n = pick_col(headers, ["count"], required=False, exclude=used)
        if c_n is None:
            c_n = max(i for i in range(len(headers)) if i not in used)
        print(f"{path}: component={headers[c_comp]!r} event={headers[c_ev]!r} status={headers[c_st]!r} "
              f"error_code={headers[c_err] if c_err is not None else None!r} "
              f"workflow={headers[c_wf] if c_wf is not None else None!r} count={headers[c_n]!r}", file=sys.stderr)
        default_wf = Path(path).stem
        levels = defaultdict(int)
        for r in data:
            if len(r) < len(headers) or to_number(r[c_n]) is None:
                continue
            n = to_number(r[c_n])
            w = r[c_wf].strip() if c_wf is not None and r[c_wf].strip().lower() not in EMPTY else default_wf
            comp, ev, st = r[c_comp].strip() or "(missing)", r[c_ev].strip() or "(missing)", norm_level(r[c_st].strip())
            if w not in workflows:
                workflows.append(w)
            levels[(w, comp, ev, st)] += n
            if c_err is not None and r[c_err].strip().lower() not in EMPTY:
                err_rows.append((w, comp, ev, r[c_err].strip(), n))
        rows += [(*k, n) for k, n in levels.items()]
    if not rows:
        sys.exit("No count rows found. Is this a Table-view CSV with a Count column?")
    header = [f"- Source: {', '.join(Path(p).name for p in args.table)} (Log Explorer table export)"]
    write_matrix_report(rows, err_rows, workflows, header, catalog, args.out)


def parse_tags(text):
    out = {}
    for t in re.split(r"[,\s]+", text.strip().strip("[]")):
        t = t.strip().strip('"\'')
        if t:
            k, _, v = t.partition(":")
            out[k] = v
    return out


def set_path(d, path, value):
    parts = path.split(".")
    for p in parts[:-1]:
        nxt = d.get(p)
        if not isinstance(nxt, dict):
            nxt = d[p] = {}
        d = nxt
    d[parts[-1]] = value


def maybe_json(text):
    t = text.strip()
    if t[:1] in "{[":
        try:
            return json.loads(t)
        except ValueError:
            return None
    return None


def list_csv_records(paths):
    """Yield Datadog-shaped log dicts from List-view CSV exports.

    Every column becomes an attribute (header `@a.b` -> path a.b). A cell holding a JSON
    object (for example an `@attributes` column, or a message that is the whole JSON log)
    is expanded into its sub-fields.
    """
    for path in paths:
        headers, data = read_csv(path)
        print(f"{path}: {len(data)} rows, columns {headers}", file=sys.stderr)
        for r in data:
            log = {"attributes": {}, "tags": []}
            for h, cell in zip(headers, r):
                if cell.strip().lower() in EMPTY:
                    continue
                key = h.strip().lower()
                if key in RESERVED_COLS:
                    target = RESERVED_COLS[key]
                    if target == "tags":
                        log["tags"] = [f"{k}:{v}" for k, v in parse_tags(cell).items()]
                    elif target:
                        log[target] = cell.strip()
                    continue
                obj = maybe_json(cell)
                if key in MESSAGE_COLS:
                    if isinstance(obj, dict):   # message holds the whole JSON log line
                        inner = obj.get("attributes") if isinstance(obj.get("attributes"), dict) and "content" in obj else obj
                        for p, v in flatten(inner):
                            if p and p.split(".")[0] not in ("message", "msg"):
                                set_path(log["attributes"], p, v)
                    continue
                attr = h.strip().lstrip("@")
                if isinstance(obj, dict):
                    for p, v in flatten(obj, attr):
                        set_path(log["attributes"], p, v)
                else:
                    num = to_number(cell) if re.fullmatch(r"-?[\d,]+(\.\d+)?", cell.strip()) else None
                    set_path(log["attributes"], attr, num if num is not None else cell.strip())
            yield log


def cmd_csv_fields(args):
    header = [f"- Source: {', '.join(Path(p).name for p in args.list)} (Log Explorer list export)"]
    write_fields_report(list_csv_records(args.list), header, args.event_field, args.show_values, args.out)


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

    t = sub.add_parser("csv-matrix", help="no API: summarise Log Explorer Table-view CSV export(s)")
    t.add_argument("table", nargs="+", help="CSV file(s); without a workflow column the file name is used")
    t.add_argument("--catalog", help="catalog JSON to compare with, e.g. ccah-gvhc-inbound/catalog.json")

    l = sub.add_parser("csv-fields", help="no API: summarise Log Explorer List-view CSV export(s)")
    l.add_argument("list", nargs="+", help="CSV file(s) exported from the List view")
    l.add_argument("--event-field", help="event name path, e.g. @event_name (auto-detected if omitted)")
    l.add_argument("--show-values", nargs="*", help="extra attribute paths (without @) whose values may be shown")

    args = ap.parse_args()
    if args.cmd in ("fields", "matrix"):
        load_env(args.env_file)
    {"fields": cmd_fields, "matrix": cmd_matrix,
     "csv-matrix": cmd_csv_matrix, "csv-fields": cmd_csv_fields}[args.cmd](args)


if __name__ == "__main__":
    main()
