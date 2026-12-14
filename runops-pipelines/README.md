# RunOps: Pipeline Health (all pipelines)

One dashboard for RunOps (non-technical operators) to spot and flag failures in every
pipeline. It has no technical detail to interpret: green is fine, red needs flagging.

## Layout

A one-line note on how to read and flag, then one group per pipeline (CCAH, GVHC, SFHL, H3C),
each with four widgets:

| Widget | Source |
|---|---|
| Alerts firing | monitors tagged `workflow:<workflow>` (counts) |
| Jobs failed | logs: `@attributes.clnx.status:FAILED` or an `@event.name` ending in `failed` |
| Errors | logs with `status:error` |
| Alerts to flag (red first) | monitors tagged `workflow:<workflow>` (list) |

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
