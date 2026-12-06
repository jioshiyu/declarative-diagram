# Roadmap

No dates are promised. The order reflects dependency, not enthusiasm.

## 0.1 alpha (current)

- `diagram/v1` for flowcharts and Chen/Crow's Foot ER.
- Deterministic ELK layout and orthogonal routing.
- Geometry gates, overrides, subflows, groups, lanes and pagination.
- `ddiag` CLI, scene JSON and public tests.
- External `elkjs` dependency; no bundled Node runtime.

## 0.2

- Stabilize the IR field names and publish a migration policy.
- More public conformance tests; reduce the private/public test gap.
- Better diagnostics for dense graphs and unavoidable crossings.
- Documentation for every violation code.
- Packaging: sdist/wheel publication and a reproducible release checklist.

## 0.3

- Semantic pagination and cross-page routing for more boundary shapes.
- More ER layout options (attribute placement, relationship attributes).
- Performance work for large graphs and batch execution.

## 1.0

- Frozen `diagram/v1` (breaking changes require `diagram/v2` + migration).
- Stable Python API and JSON envelope.
- At least one external user or integration using the package.

## Out of scope

A drawing editor, Visio/draw.io/Mermaid import, screenshot-to-diagram
recognition, and physical SQL schema generation are not on this roadmap.
