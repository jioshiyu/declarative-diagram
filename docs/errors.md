# Error and warning reference

`check` and `render` report failures as strings:

```
CODE(field=value, ...)
MODEL_EDGE_PORT_MISSING(edge=e1,end=from,node=start)
```

`code` is the stable part; the parenthesized fields are diagnostic context.
The CLI JSON envelope puts them in `data.violations`:

```json
{"ok": false, "data": {"violations": ["MODEL_EDGE_PORT_MISSING(...)"]}}
```

`warnings` use the `W_` prefix and do not fail the run unless a gate promotes
them.

## Model (`MODEL_*`)

The IR is invalid. No layout is attempted.

| Code family | Typical cause |
| --- | --- |
| `MODEL_SCHEMA_UNKNOWN`, `MODEL_KIND_UNKNOWN`, `MODEL_DIRECTION_UNKNOWN` | top-level schema/kind/direction typo |
| `MODEL_PARSE_ERROR`, `MODEL_IO`, `MODEL_NOT_OBJECT` | YAML/JSON syntax, missing file, wrong shape |
| `MODEL_NODES_MISSING`, `MODEL_EDGES_MISSING`, `MODEL_NODE_DUPLICATE`, `MODEL_EDGE_DUPLICATE` | empty or duplicate graph |
| `MODEL_NODE_NOT_OBJECT`, `MODEL_EDGE_NOT_OBJECT`, `MODEL_ENDPOINT_*` | malformed node/edge/endpoint |
| `MODEL_UNKNOWN_KIND`, `MODEL_EDGE_ID_MISSING` | unknown node kind / edge without id |
| `MODEL_ENDPOINT_MISSING`, `MODEL_EDGE_PORT_MISSING`, `MODEL_PORT_MISSING` | edge endpoint or declared port missing |
| `MODEL_DECISION_DEGREE`, `MODEL_DECISION_NO_INPUT`, `MODEL_DECISION_LABEL_DUPLICATE`, `MODEL_EDGE_LABEL_MISSING` | decision shape/labels |
| `MODEL_START_COUNT`, `MODEL_START_DEGREE`, `MODEL_END_MISSING`, `MODEL_END_DEGREE`, `MODEL_NODE_OUT_DEGREE` | flow entry/exit rules |
| `MODEL_UNREACHABLE` | node cannot be reached from start |
| `MODEL_PORT_SIDE_UNKNOWN`, `MODEL_PORT_KIND_UNKNOWN`, `MODEL_PORT_OFFSET_INVALID` | port definition |
| `MODEL_GROUP_*`, `MODEL_LANE_*` | group/lane membership, nesting, parent, unsupported combinations |
| `MODEL_SUBFLOW_*`, `MODEL_SUBGRAPH_*`, `MODEL_INTERFACE_*` | subflow references, interfaces, cycles, external sources |
| `MODEL_CONSTRAINT_*`, `MODEL_SAME_RANK_*`, `MODEL_ALIGN_*`, `MODEL_ORDER_*`, `MODEL_PAGE_BREAK_*` | layout constraints |
| `MODEL_ER_*` | ER notation, attributes, keys, weak/identifying/composite rules |
| `MODEL_NOTATION_UNKNOWN`, `MODEL_ER_EDGE_KIND` | Chen/Crow's Foot edge semantics |

## Layout (`LAYOUT_*`)

| Code | Meaning |
| --- | --- |
| `LAYOUT_NODE_OVERLAP` | two node boxes intersect |
| `LAYOUT_SPACING` | nodes are closer than the configured minimum |
| `LAYOUT_NEGATIVE_COORD` | a node/pin/waypoint produced a negative coordinate |

## Routing (`ROUTE_*`)

| Code | Meaning |
| --- | --- |
| `ROUTE_NOT_ORTHOGONAL` | a connector segment is diagonal |
| `ROUTE_PENETRATION` | a connector crosses a node interior |
| `ROUTE_PORT_ATTACH` | an endpoint is not on its node boundary |
| `ROUTE_PORT_SIDE` | an endpoint is on the wrong side for its logical port |
| `ROUTE_CROSSING_COUNT` | crossings exceed `--max-crossings` |
| `ROUTE_EDGE_OVERLAP`, `ROUTE_OVERLAP_COUNT` | distinct edges share a collinear run |
| `ROUTE_GROUP_CROSS` | an edge crosses a foreign group frame |
| `ROUTE_LANE_HEADER`, `ROUTE_LANE_NO_PATH` | swimlane title/route failure |
| `ROUTE_BACKEDGE_NO_LANE` | no candidate lane for a loop/back edge |
| `ROUTE_PAGE_*` | page-level routes: penetration, overlap, crossing, group, label, connector, no-lane |

## Text and labels (`TEXT_*`, `LABEL_*`)

| Code | Meaning |
| --- | --- |
| `TEXT_OVERFLOW` | text exceeds its node/shape |
| `TEXT_OVERLAP`, `TEXT_LINE_CROSSED` | text collides with text or a connector |
| `LABEL_OVERLAP`, `LABEL_NODE_OVERLAP`, `LABEL_TEXT_OVERLAP` | edge label collisions |
| `LABEL_LINE_CROSSED` | an edge label is crossed by a connector |
| `LABEL_GROUP_OVERLAP`, `LABEL_LANE_OVERLAP` | label intrudes into a group/lane title band |

## Overrides (`OVERRIDE_*`)

| Code | Meaning |
| --- | --- |
| `OVERRIDE_SCHEMA_UNKNOWN`, `OVERRIDE_PARSE_ERROR` | override file is not `diagram-overrides/v1` |
| `OVERRIDE_PIN_INVALID`, `OVERRIDE_PIN_NEGATIVE` | pin coordinates |
| `OVERRIDE_UNKNOWN_NODE`, `OVERRIDE_UNKNOWN_EDGE` | pin/waypoint target missing |
| `OVERRIDE_WAYPOINT_NOT_ORTHOGONAL` | a waypoint segment has both x and y change |
| `OVERRIDE_WAYPOINT_NEGATIVE` | waypoint outside the positive canvas |
| `OVERRIDE_LANE_UNSUPPORTED` | overrides combined with swimlanes |
| `OVERRIDE_EXPAND_UNSUPPORTED` | top-level overrides combined with `--expand` |
| `OVERRIDE_INSTANCE_*` | instance-scoped overrides |

## Scene (`SCENE_*`)

The final scene audit runs after layout/routing. It catches render-source
collisions such as `SCENE_NODE_OVERLAP`, `SCENE_PENETRATION`,
`SCENE_NOT_ORTHOGONAL`, `SCENE_LABEL_*` and `SCENE_BUILD_FAILED`.

## Warnings (`W_*`)

Warnings are diagnostic and non-fatal:

- `W_FONT_MISSING`, `W_PILLOW_MISSING`, `W_FONT_LOAD_FAILED`,
  `W_GLYPH_MISSING` — text measurement degraded.
- `W_ER_ATTR_DENSE`, `W_ER_ATTR_SLOT_AUTO` — ER fallback/auto slot.
- `W_PORT_FANIN_SHARED`, `W_PORT_FANOUT_SHARED` — several edges share a port.
- `W_CONSTRAINT_NEEDS_PORTS`, `W_CONSTRAINT_UNSUPPORTED` — constraint could not
  be fully honored.
- `W_DECISION_SHARED_TARGET`, `W_LOOP_NO_EXIT` — semantic smell.
- `W_PAGE_ROUTE_FALLBACK`, `W_PAGE_ROUTE_AUDIT`, `W_LINE_JUMPS` — rendering
  degraded or an explicit fallback happened.
- `W_OVERRIDE_*` — an override could not be applied.

## Reporting a diagram bug

Include the IR, the exact command, and `--json` output. If the SVG looks wrong
but `check` is green, that is a **gate defect**; report the fixture and the
expected geometric rule, not just a screenshot.
