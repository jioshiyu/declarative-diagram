# Changelog

All notable changes to this project will be documented here.

## [0.1.0a0] - unreleased

First standalone public packaging of the declarative diagram engine.

### Added

- `diagram/v1` IR for flowcharts and ER diagrams (YAML or JSON).
- ELK-based layered layout, orthogonal routing and SVG rendering.
- Geometry gates for node overlap, spacing, penetration, port attachment,
  crossings, text overflow and label collisions.
- Deterministic output (`randomSeed=1`, model order, fixed port positions).
- `diagram-scene/v1` scene model as the rendering source of truth.
- Manual overrides (`diagram-overrides/v1`): node pins, waypoints and locks.
- Subflows (inline and external `source:` files), groups, lanes and containers.
- Chen and Crow's Foot ER notations.
- Vertical/horizontal pagination and optional off-page connectors.
- `ddiag` CLI: `doctor`, `check`, `render`, `scene`, `batch`.
- Public test suite with examples, 119-fixture manifest and byte-level SVG goldens.
- Linux/Windows CI on Python 3.11 and 3.12; tag-driven PyPI release workflow.
