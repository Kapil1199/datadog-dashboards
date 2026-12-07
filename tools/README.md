# tools

## `log_inventory.py`: field inventory without sharing raw logs

It reads logs through the Datadog API and keeps them in memory only. It writes summaries to
`tools/out/` (git-ignored), and those summaries are what you share.
It needs Python 3.8+ with the standard library only.

```bash
cp tools/.env.example tools/.env   # fill in DD_API_KEY, DD_APP_KEY (and DD_SITE)
```

**1. Find the real field paths.** This command samples up to 5000 logs. It lists every attribute and tag
with its type and how often it appears. It shows values only for enumeration-like fields
(event name, component, workflow, level, error code, ...). Message text, IDs, file names and other
strings show as `(hidden)`, and numbers as min–max.

```bash
python3 tools/log_inventory.py --from now-7d fields --query 'service:data-processing-service'
```

Read `tools/out/fields.md`. Its "Detected key fields" table gives the paths to use in step 2,
for example `@event_name`, or `@attributes.event_name` if the fields are nested.
To sample one workflow, add `@workflow:mif-ccah-data-processing-pipeline` to the query.

**2. Count every workflow × component × event × level × error_code.** This step uses the Logs Aggregate API,
which returns counts only, and compares the result with the catalog.

```bash
python3 tools/log_inventory.py --from now-30d matrix --catalog ccah-gvhc-inbound/catalog.json \
  --workflow-field @workflow --component-field @component \
  --event-field @event_name --error-field @error_code
```

Output:
- `tools/out/matrix.md`: one table per workflow and component, with notes on anything not in the catalog
  (an unknown event, level or error code) and catalog events not seen in the range;
- `matrix.csv` and `error_codes.csv`.

Grouping needs **facets**. If a field shows as `(missing)` everywhere, create a facet for it in
Log Explorer (open a log → hover the attribute → ⚙ → *Create facet*). A new facet only covers logs
indexed after it was created. If `component` or `workflow` is a tag rather than an attribute, pass it
without `@`, for example `--component-field component`.

Check `fields.md` before sharing it. If a field you consider sensitive shows values, tell me and I'll
add it to the hidden list. To show values for a field that is hidden, use `--show-values <path>`.
