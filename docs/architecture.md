# Architecture

The engine has four layers. Coordinates exist only in the middle two.

```
diagram/v1 (logic)
   -> measure (text -> sizes)
   -> layout (ELK -> boxes and ports)
   -> routing (orthogonal polylines)
   -> scene (render source of truth)
   -> SVG
```

## Modules

| Module | Role |
| --- | --- |
| `model.py` | parse YAML/JSON, validate semantics, resolve subflow sources |
| `measure.py` | font discovery, text measurement, wrapping, CJK kinsoku |
| `elk.py` | ELK bridge, direction mirroring, back-edge routing, constraints |
| `gates.py` | geometry and label gates |
| `render.py` | pagination and SVG entry points |
| `er.py` | Chen/Crow's Foot layout and scene |
| `scene.py` | `diagram-scene/v1` builder and SVG emitters |
| `overrides.py` | pins, waypoints, locks |
| `pageroute.py` | opt-in off-page connectors |
| `service.py` | composition root: check/render/scene/pages |

## Why the IR has no coordinates

The logical model says what connects to what. A node pin is an explicit escape
hatch, not part of the model. This keeps the same input portable across ELK
versions and makes diffs semantic rather than geometric.

## Determinism

- ELK runs with `randomSeed=1`, model order and fixed port positions.
- The scene is built from layout, not reverse-engineered from SVG.
- Tests compare byte-identical SVG for two independent processes.

Determinism is promised for a fixed Node/elkjs version. Upgrading ELK can change
coordinates even when the model is unchanged.

## Gates

`check` fails on semantic errors, node overlap/spacing, diagonal segments,
penetration, port side/attachment, crossings over budget, text/label collisions
and final scene collisions. Warnings (`W_*`) are diagnostic; violations are
fatal.

The independent checker (`diagram_kit.independent`) re-parses SVG with the
standard library as a second path. It is not an external oracle.

## Extension points

- Add a flowchart shape: `model.FLOW_KINDS`, `measure` sizing, `render`/`scene`
  drawing, `shapes.anchor` for non-rectangular ports.
- Add a notation: keep the logical IR, add a layout/scene module, add gates.
- Add an exporter: consume `diagram-scene/v1`; do not parse SVG.
