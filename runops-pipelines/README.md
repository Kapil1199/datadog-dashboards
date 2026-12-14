# RunOps: Pipeline Health (all pipelines)

One dashboard for RunOps (non-technical operators) to spot and flag failures in every
pipeline. It has no technical detail to interpret: green is fine, red needs flagging, amber is a
warning.

## Layout

1. **How to read and flag**: a short note at the top.
2. **All pipelines at a glance**: one alert-count tile per pipeline, side by side.
3. **One group per pipeline** (CCAH, GVHC, SFHL, H3C), each with the same widgets:

| Widget | Source |
|---|---|
| What to do if something is red | note |
| `<pipeline>` alerts now | monitors tagged `workflow:<workflow>` |
| Jobs failed | logs: `@attributes.clnx.status:FAILED` or an `@event.name` ending in `failed` |
| Errors logged / Warnings logged | logs with `status:error` / `status:warn` |
| `<pipeline>` alerts (red first) | monitors tagged `workflow:<workflow>` |
| Errors over time | error logs, bars |
| Which step is failing | error logs by `service` |
| Latest errors | error log list |

Each widget filters on `@workflow:<workflow>` and the `Environment` template variable
(default `dev`).

## Install

Dashboards → New Dashboard → ⚙ → Import dashboard JSON → paste `dashboard.json`.

## Change it

Edit `PIPELINES` in `generate.py` (name, workflow tag, colour) and run:

```bash
python3 runops-pipelines/generate.py
```

## Check before use

- Only H3C's workflow tag (`h3c-inbound-processing`) is confirmed. CCAH, GVHC and SFHL are
  assumed to be `ccah-inbound-processing`, `gvhc-inbound-processing` and
  `sfhl-inbound-processing`. Change them in `PIPELINES` if they differ.
- Alert widgets only show monitors that exist and carry `workflow:<workflow>`. Only H3C has
  monitors in this repo today, so the CCAH, GVHC and SFHL alert widgets stay empty until
  theirs are created.
- Log widgets assume each pipeline logs `@workflow` and `@attributes.clnx.status` the way H3C
  does.
- "The alerts chat" in the notes means the Google Chat space behind
  `@webhook-Clinnexus-Dev-Alerts`. Name the space and the on-call contact in the notes if
  RunOps need it spelt out.
