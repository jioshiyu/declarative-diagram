# IR reference

The input is a `diagram/v1` document in YAML or JSON. It describes **logic**
only; there are no x/y coordinates.

```yaml
schema: diagram/v1
kind: flowchart          # or er
title: Optional title
direction: TB            # TB | BT | LR | RL (ER: TB or LR only)
```

## Flowchart nodes

```yaml
nodes:
  - id: check
    kind: decision
    label: "Valid?"
    ports:
      - {id: in, side: top}
      - {id: yes, side: bottom}
      - {id: no, side: right}
```

Node kinds: `start`, `end`, `process`, `decision`, `io`, `predefined`,
`document`, `preparation`, `subflow`.

- `label` is measured with a real font. Long labels wrap; CJK punctuation
  follows simple kinsoku rules.
- `ports` are optional. A port has `id`, `side` (`top`/`right`/`bottom`/`left`),
  optional `order` and optional `offset` (0..1 along that side).
- A `decision` must have at least two outgoing edges, and their labels must be
  unique and non-empty.
- A normal flow node has one outgoing edge; `subflow` may have multiple exits.
- `predefined` draws the ISO double vertical bar. `document` and `preparation`
  draw their ISO outlines.

### Ports and anchors

If ports are omitted, the engine derives them from layout (`auto`). This is
the recommended starting point. If you declare a port, reference it from an
edge:

```yaml
edges:
  - id: e1
    from: {node: start, port: out}
    to: {node: check, port: in}
```

A missing explicit port is a hard error. A port can be shared by several edges,
but the layout may add `W_PORT_FANIN_SHARED` / `W_PORT_FANOUT_SHARED`.
`constraints.fanInSpread: true` spreads converging edges into distinct anchors.

## Flowchart edges

```yaml
edges:
  - id: e1
    from: {node: a}
    to: {node: b}
    label: "yes"
```

`label` is optional. Every edge is routed as an orthogonal polyline; diagonal
segments are rejected.

## ER diagrams

```yaml
kind: er
notation: chen          # chen | crowsfoot
nodes:
  - id: student
    kind: entity
    label: Student
    attributes:
      - {name: student_id, key: true, slot: 0}
      - {name: name, slot: 1}
  - id: enroll
    kind: relationship
    label: Enrolls
edges:
  - {id: r1, from: {node: student}, to: {node: enroll},
     kind: participation, cardinality: {from: m, to: n}}
```

Attribute options:

| Field | Meaning |
| --- | --- |
| `key: true` | primary key (underlined in Chen) |
| `partial: true` | partial key of a weak entity (dashed underline) |
| `slot: 0..N` | stable radial position around the owner |
| `kind: normal` | default |
| `kind: multivalued` | double ellipse |
| `kind: derived` | dashed ellipse |
| `kind: composite` | parent with `children: [...]` |
| `children` | child attributes of a composite |

Entity options: `weak: true` (double rectangle).
Relationship options: `identifying: true` (double diamond), `attributes: [...]`.

Chen notation places entities, relationship diamonds and attribute ellipses.
Crow's Foot uses entity tables with attribute rows and cardinality symbols
(`1`, `N`, optional `0..1` / `0..N`). If a Chen entity has more than six
attributes, the engine falls back to Crow's Foot with `W_ER_ATTR_DENSE`;
`--allow-dense` keeps Chen up to ten attributes.

## Groups and lanes

```yaml
groups:
  - id: intake
    label: Intake
    nodes: [start, validate]
    layout: container     # visual (default) | container
    parent: outer         # optional nested group

lanes:
  - id: customer
    label: Customer
    nodes: [start]
  - id: system
    label: System
    nodes: [validate]
```

`groups` draw a labeled frame; `layout: container` makes the group a real ELK
container that affects node placement. `lanes` are swimlanes and are supported
for flowcharts only. A node belongs to exactly one lane.

## Subflows

Inline:

```yaml
subgraphs:
  billing:
    schema: diagram/v1
    kind: flowchart
    interface:
      in: {node: validate, port: in}
      out: {node: commit, port: out}
    nodes: [...]
    edges: [...]

nodes:
  - id: billing_call
    kind: subflow
    ref: billing
    label: Billing
```

External file:

```yaml
subgraphs:
  billing:
    source: sub/billing.yaml
```

`source` paths are resolved relative to the file that declares them and are
restricted to the root IR directory plus explicit `--source-root` values.
Remote `http(s)` sources require `--source-url-allow`.

The top-level subflow call is drawn as a double-border box. `--expand` inlines
one or more levels and re-runs all gates on the flattened graph.

## Constraints

```yaml
constraints:
  spacing: {node: 32, layer: 48}
  sameRank: [[a, b]]
  align: {x: [a, c], y: [b, d]}
  order: [c, a, b]
  pageBreaks: [node_or_group_id]
  optimizePorts: true
  fanInSpread: true
  lineJumps: true
```

- `spacing.node` / `spacing.layer` map to ELK node and layer spacing.
- `sameRank` aligns listed nodes on the same rank after layout.
- `align` aligns left edges (`x`) or top edges (`y`).
- `order` permutes nodes inside their existing rank; it does not move nodes
  across ranks.
- `pageBreaks` forces a page/column break before the listed nodes or groups.
- `optimizePorts` searches small incoming-port permutations for a better route.
- `fanInSpread` separates edges that converge on one logical port.
- `lineJumps` draws hop arcs at orthogonal crossings on a single page.

## Overrides

Overrides live in a separate `diagram-overrides/v1` file; never add coordinates
to the IR.

```yaml
schema: diagram-overrides/v1
pins:
  process: {x: 300, y: 236}
waypoints:
  e2:
    - [72, 200]
    - [360, 200]
locked: [process, e2]
instances:
  billing_call:
    pins:
      validate: {x: 40, y: 120}
```

- `pins` are absolute post-layout positions.
- `waypoints` are absolute orthogonal bend points; each segment must be
  horizontal or vertical.
- `locked` is a hint for interactive editors; the engine does not move locked
  items.
- `instances` applies overrides inside a subflow instance and requires
  `--expand`.

## Validation model

Violations are strings with a stable code prefix:

| Prefix | Layer |
| --- | --- |
| `MODEL_` | IR semantics and schema |
| `LAYOUT_` | placement, overlap, spacing |
| `ROUTE_` | orthogonality, penetration, port side, crossings |
| `TEXT_` / `LABEL_` | text and label geometry |
| `OVERRIDE_` | pins and waypoints |
| `SCENE_` | final scene audit |

`check` returns `ok: false` and exit code 1 when any violation remains.
Warnings (`W_*`) do not fail the build unless a gate explicitly promotes them.
