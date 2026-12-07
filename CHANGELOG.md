# Changelog

All notable changes to this project will be documented here.

## [0.1.3] - 2026-12-07

### Fixed

- Decision and preparation left/right port anchors now land on the real shape
  boundary. At `offset=0.5` they previously returned the shape center, so the
  target bridge/arrow could be drawn inside the diamond or hexagon and cross
  its text.

## [0.1.2] - 2026-12-06

### Docs

- README gallery with absolute PNG images, so the PyPI page renders it.
- Architecture and FAQ documents.
- Code of Conduct, Security policy, issue templates, PR template and Dependabot.

## [0.1.1] - 2026-12-06

### Added

- `ddiag doctor` now returns `next_actions` when Node.js or elkjs is missing.
- README documents installing `elkjs` outside a checkout for PyPI users.

### Fixed

- PyPI onboarding no longer silently fails on a missing `elkjs`; setup commands
  are printed by `doctor`.

### CI

- The package job smoke-installs the built wheel in a fresh venv.

## [0.1.0] - 2026-12-06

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
