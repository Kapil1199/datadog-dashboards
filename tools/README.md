# tools

## `log_inventory.py`: field inventory without sharing raw logs

There are two ways to run it:

- **No API keys:** download CSV files from Log Explorer and run `csv-matrix` / `csv-fields`. This is the next section.
- **With API keys:** `fields` / `matrix` read Datadog directly. See [With API keys](#with-api-keys).

Both write summaries to `tools/out/` (git-ignored), and those summaries are what you share.
It needs Python 3.8+ with the standard library only.

## Without API keys (Log Explorer CSV downloads)

Datadog's **Download as CSV** works on any Log Explorer view: up to 100,000 rows from the List view,
or the rows of a Table view. The script reads those files locally.

### 1. Events, levels and error codes per component (counts only)

1. **Logs → Explorer.** Query `@workflow:mif-ccah-data-processing-pipeline`
   (use the real path, which may be `@attributes.workflow`). Pick the longest time range you can,
   for example *Past 30 Days*, so rare error events show up.
2. **Visualize as → Table.** Measure: *Count of logs*.
   **Group by**, in this order: `component` → `event_name` → `Status` → `error_code`.
   Raise each group's *top* limit (component 20, event_name 50, status 10, error_code 100) so nothing is cut off.
3. **Download as CSV** (the export / download icon above the table). Save it as `ccah.csv`.
4. Repeat with the GVHC workflow and save it as `gvhc.csv`.

```bash
python3 tools/log_inventory.py csv-matrix ccah.csv gvhc.csv --catalog ccah-gvhc-inbound/catalog.json
```

The result is `tools/out/matrix.md` (plus CSV files): one table per workflow and component.
It flags any event, level or `error_code` the catalog doesn't list, and catalog events with no logs in the range.
The file name is used as the workflow label. To use one file for both workflows instead,
add `workflow` as the first group-by.
This file holds only names and counts, so it is safe to share as it is.

A field can only be grouped on if it is a **facet**. If `component`, `event_name` or `error_code` is missing
from the Group-by list, open any log, hover the attribute in the side panel → ⚙ → *Create facet*.
You may need a Datadog admin for this. A facet only covers logs indexed after it was created.

### 2. Which fields each event carries

1. Same query, **List** view. Open one log and look at its attributes in the side panel. Note the
   object that holds the custom fields, for example `attributes`, and any important fields.
2. **Options → Columns → add a column.** Either:
   - add the **whole object** (for example `@attributes`), which the script expands into all its sub-fields; or
   - add one column per field you care about (`@event_name`, `@component`, `@error_code`, `@records.count`, ...).
   The script also expands the Message column when the message is itself a JSON log line.
3. **Download as CSV** (up to 100,000 rows). The newest logs are mostly INFO, so make a second export with
   `status:(warn OR error OR critical)` added to the query, which captures the error fields.

```bash
python3 tools/log_inventory.py csv-fields ccah-list.csv ccah-errors.csv
```

The result is `tools/out/fields.md`. It lists every field path with its type, the share of logs that have it,
and its distinct values, and then the **extra fields each component / event_name carries**.
Values are shown only for enumeration-like fields: event name, component, workflow, level, error code, ...
Message text, exceptions, IDs, file names and other strings show as `(hidden)`; numbers show as min–max.
The CSV files themselves stay on your machine: share only `tools/out/fields.md` and `matrix.md`.

## With API keys

It reads logs through the Datadog API and keeps them in memory only. It writes summaries to `tools/out/`.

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

## Before sharing

Check `fields.md` before sharing it. If a field you consider sensitive shows values, tell me and I'll
add it to the hidden list. To show values for a field that is hidden, use `--show-values <path>`.
