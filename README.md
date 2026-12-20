# declarative-diagram

English | [简体中文](README.zh-CN.md)

[![ci](https://github.com/jioshiyu/declarative-diagram/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jioshiyu/declarative-diagram/actions/workflows/ci.yml)
[![pypi](https://img.shields.io/pypi/v/declarative-diagram.svg)](https://pypi.org/project/declarative-diagram/)

Describe **what the diagram means**, not where the boxes go.

`declarative-diagram` turns a small YAML/JSON model into a deterministic,
orthogonally routed SVG. The input contains nodes, ports, relations and
semantic constraints; it contains no coordinates. Layout and routing are
derived data.

```
diagram/v1  ->  measurement  ->  ELK layout  ->  orthogonal routing  ->  SVG
```

![Flowchart rendered from a declarative IR](https://raw.githubusercontent.com/jioshiyu/declarative-diagram/main/docs/assets/showcase-flow.png)

Status: **alpha**. The engine is usable, tested and deterministic; the public
API and IR may still change in minor releases.

## What it does

- Flowcharts: start/end, process, decision, I/O, predefined process, document,
  preparation, subflows, loops and branches.
- ER diagrams: Chen notation (entities, attributes, relationships, cardinality)
  and Crow's Foot notation.
- Orthogonal connectors only, with ports fixed to shape sides or explicit
  offsets.
- Layout gates: node overlap, spacing, edge/node penetration, port attachment,
  crossings, text overflow and text/line collisions.
- Deterministic output: the same IR and options produce byte-identical SVG.
- Manual overrides live in a separate file: node pins, waypoints and locked
  elements. They never pollute the logical model.
- Multi-page rendering, grouped/swimlane layouts and external subflow files are
  available through the same model; see `docs/` for the full IR.

## When to use it (and when not to)

Use it when the diagram is **generated from a model you already maintain** — an
architecture doc, a pipeline spec, an ER model in code — and you want the SVG to be
regenerated in CI, reviewed in git, and kept free of hand-placed coordinates.

Good fits: flowcharts and ER diagrams that change with the codebase; docs-as-code
pipelines that need a deterministic artifact; models with semantic constraints
(e.g. "every decision has at least two labelled branches") that a gate can check.

Not the best fit: free-form illustrations, mind maps or anything whose value is in
hand-tuned visual composition — those are better served by a drawing GUI
(draw.io, Figma, Excalidraw).

| Option | Strength | Where declarative-diagram differs |
| --- | --- | --- |
| Mermaid | Trivial to embed in Markdown/GitHub | Not deterministic across renderers; no build-time geometric gates or orthogonal-routing guarantees |
| Graphviz / dot | Mature, many layout engines | Model is nodes/edges only (no diagram semantics such as ports or ER cardinality); not orthogonal by default |
| PlantUML | Broad UML coverage | UML-first, usually rendered by a JVM service; no model-level layout gates |
| draw.io / Excalidraw | Free-form editing | Manual coordinates; the artifact is not reproducible from a small model |

## Gallery

| Flowchart | ER (Chen) | OAuth 2.0 |
| --- | --- | --- |
| <img src="https://raw.githubusercontent.com/jioshiyu/declarative-diagram/main/docs/assets/showcase-flow.png" width="260" alt="Flowchart"> | <img src="https://raw.githubusercontent.com/jioshiyu/declarative-diagram/main/docs/assets/showcase-er-chen.png" width="520" alt="Chen ER diagram"> | <img src="https://raw.githubusercontent.com/jioshiyu/declarative-diagram/main/docs/assets/showcase-oauth.png" width="260" alt="OAuth 2.0 authorization code flow"> |

All three are generated from YAML in [`examples/`](examples/) with the default
gates. No coordinates or manual connector geometry are in the input.

## Install

Requirements:

- Python 3.10+
- Node.js 22+ and `elkjs` 0.12.x (ELK does the layered layout; it is not
  bundled in the Python wheel)

From PyPI:

```bash
python -m pip install declarative-diagram
```

The Python package does **not** bundle `elkjs`. Install it once in any
directory and point `DDIAG_ELK_HOME` at that directory:

```bash
mkdir -p ~/.local/share/ddiag-elk
cd ~/.local/share/ddiag-elk
npm init -y
npm install elkjs@0.12.2
export DDIAG_ELK_HOME="$PWD"
```

Windows PowerShell:

```powershell
mkdir "$HOME\ddiag-elk"
cd "$HOME\ddiag-elk"
npm init -y
npm install elkjs@0.12.2
$env:DDIAG_ELK_HOME = "$PWD"
```

Then verify:

```bash
ddiag doctor
```

From a checkout:

```bash
python -m pip install -e .
npm install
ddiag doctor
```

The `examples/` directory belongs to the repository, not to the Python wheel.
If you installed from PyPI and want the examples, clone the repository or use
the self-contained YAML in `trials/first-flow.yaml`.

`ddiag doctor` verifies Node, elkjs, fonts and the temporary directory. If
`elkjs` lives somewhere else:

```bash
export DDIAG_ELKJS=/path/to/node_modules/elkjs
# or: export DDIAG_ELK_HOME=/path/to/project-with-node_modules
```

On Windows PowerShell use `$env:DDIAG_ELKJS = "..."` or
`$env:DDIAG_ELK_HOME = "..."`.

## Quick start

`examples/basic/flow.yaml`:

```yaml
schema: diagram/v1
kind: flowchart
title: Order intake
direction: TB
nodes:
  - {id: start, kind: start, label: Start}
  - {id: validate, kind: process, label: Validate order}
  - {id: decide, kind: decision, label: Valid?}
  - {id: ship, kind: process, label: Ship}
  - {id: reject, kind: end, label: Reject}
  - {id: done, kind: end, label: Done}
edges:
  - {id: e1, from: {node: start}, to: {node: validate}, label: ""}
  - {id: e2, from: {node: validate}, to: {node: decide}}
  - {id: e3, from: {node: decide}, to: {node: ship}, label: "yes"}
  - {id: e4, from: {node: decide}, to: {node: reject}, label: "no"}
  - {id: e5, from: {node: ship}, to: {node: done}}
```

Ports are optional: when omitted, the engine derives anchors from the layout
and records them as `auto`. Add `ports` on a node and bind `from.port` /
`to.port` when you need a stable semantic connection point.

```bash
ddiag check examples/basic/flow.yaml
ddiag render examples/basic/flow.yaml --out flow.svg
ddiag scene examples/basic/flow.yaml --out flow.scene.json
```

`check` exits `0` when the model and geometry pass, `1` when a gate fails, `2`
on usage errors and `3` when the environment is incomplete. Add `--json` to any
command for a stable envelope:

```json
{
  "schema": "ddiag/v1",
  "ok": true,
  "command": "check",
  "data": {"ok": true, "metrics": {"orth_rate": 100.0, "crossings": 0}},
  "errors": [],
  "warnings": []
}
```

## ER diagrams

```bash
ddiag render examples/er/chen.yaml --out er.svg
ddiag render examples/er/crowsfoot.yaml --out er-cf.svg
```

Chen entities carry attributes; `key: true` marks a primary key, and
`cardinality: {from: m, to: n}` labels participation. Crow's Foot uses table
boxes and cardinality symbols. The notation is explicit in the IR:
`notation: chen` or `notation: crowsfoot`.

## Guarantees

The engine refuses to emit a diagram that violates its geometry gates. The
usual failure codes are visible in `data.violations` (or on stderr):

| Code | Meaning |
| --- | --- |
| `MODEL_*` | IR is invalid (kind, endpoints, ports, decision labels, ...) |
| `LAYOUT_*` | overlap, spacing or negative coordinates |
| `ROUTE_*` | non-orthogonal segment, node penetration, port side mismatch, too many crossings |
| `TEXT_*` / `LABEL_*` | text overflow, text-to-text or text-to-line collision |
| `OVERRIDE_*` | a pin/waypoint override is invalid |

A failed `render` never writes a partial SVG.

## Determinism

ELK runs with `randomSeed=1`, model order and fixed port positions. Two
independent processes rendering the same input produce identical bytes. The
test suite asserts this for representative models.

## Environment variables

| Variable | Purpose |
| --- | --- |
| `DDIAG_ELKJS` | path to `node_modules/elkjs` |
| `DDIAG_ELK_HOME` | project root containing `node_modules/elkjs` |
| `DDIAG_NODE` | Node.js executable |
| `DDIAG_FONT` | font file used for text measurement |
| `DDIAG_TMP` | directory for ELK temporary files |

Without a usable font, the engine falls back to heuristic widths and emits
`W_FONT_MISSING`; install a CJK font (Noto Sans CJK, Microsoft YaHei, PingFang
or SimHei) for accurate labels.

## Development

```bash
python -m pip install -e ".[dev]"
npm install
pytest -q
ruff check src tests
```

The tests use only public entry points and fixture files. Layout/routing
regressions are checked through the IR, the scene model and the rendered SVG.

## Documentation

- [IR reference](docs/ir.md): nodes, ports, edges, ER, groups, subflows,
  constraints and overrides.
- [CLI reference](docs/cli.md): commands, options, exit codes and JSON envelope.
- [Python API](docs/api.md): `check_path`, `render_path`, `scene_path`,
  `render_pages_path`.
- [Status and scope](docs/status.md): what is supported and what is not.
- [Error reference](docs/errors.md): `MODEL_*`, `ROUTE_*`, `LABEL_*` and warnings.
- [Architecture](docs/architecture.md): layers, determinism and extension points.
- [FAQ](docs/faq.md): elkjs install, check failures, CJK, import and scope.
- [Release checklist](docs/release.md): tag-driven PyPI release and trusted publishing.
- [Roadmap](ROADMAP.md): 0.1 through 1.0, and explicit non-goals.
- [Examples](examples/): basic flow, Chen/Crow's Foot ER, a business-shaped
  reimbursement process, and process/schema acceptance examples.
- [Contributing](CONTRIBUTING.md): test-first slices and design rules.
- [Code of Conduct](CODE_OF_CONDUCT.md) and [Security](SECURITY.md).
- [User trial kit](trials/README.md): a 30–45 minute usability protocol
  (send [participant-packet.md](trials/participant-packet.md) to participants).


## License

Apache-2.0. `elkjs` is an external runtime dependency under
`EPL-2.0 OR GPL-3.0-or-later`; it is not redistributed in this repository.
Fonts are not bundled; Microsoft YaHei and SimHei are proprietary and must not
be redistributed. See `NOTICE`.
