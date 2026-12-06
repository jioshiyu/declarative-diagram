# Task 1: install and render

Timebox: 10 minutes.

1. Install `declarative-diagram` from PyPI.
2. Make `ddiag doctor` pass.
3. Create `first-flow.yaml` with exactly this content:

```yaml
schema: diagram/v1
kind: flowchart
title: First diagram
direction: TB
nodes:
  - {id: start, kind: start, label: Start}
  - {id: process, kind: process, label: Process}
  - {id: end, kind: end, label: End}
edges:
  - {id: e1, from: {node: start}, to: {node: process}}
  - {id: e2, from: {node: process}, to: {node: end}}
```

4. Run:

```bash
ddiag check first-flow.yaml
ddiag render first-flow.yaml --out first-flow.svg
```

5. Open the SVG and confirm it contains a start, one process and an end.

This task does **not** need a source checkout; everything is in this file.
Do not use `examples/` because a PyPI install does not include that directory.

Record:

- install command;
- time to a passing `ddiag doctor`;
- any package/Node/elkjs error;
- the exact `doctor` output;
- whether `check` and `render` passed;
- whether the SVG opened.
