# Status and scope

`declarative-diagram` 0.1.0a0 is an alpha, published on PyPI:
https://pypi.org/project/declarative-diagram/0.1.0a0/ The goal is narrow: produce a
**correct, deterministic, editable-afterward** diagram from a logical model.
It is not a drawing canvas.

## Supported

- Flowcharts with ISO-style shapes, decisions, loops, branches, subflows,
  groups, containers, lanes and pagination.
- ER diagrams in Chen or Crow's Foot notation, including weak entities,
  identifying relationships, partial keys, multivalued/derived/composite
  attributes and relationship attributes.
- Automatic port derivation, explicit ports with offsets, orthogonal routing,
  crossing budget, overlap and penetration gates.
- Deterministic layout (`randomSeed=1`, model order, fixed ports).
- Manual `pins` / `waypoints` / `locked` overrides in a separate file.
- Inline and external subflow files with cycle detection and a source sandbox.
- `check`, `render`, `scene`, `batch`, `doctor`; JSON envelopes.

## Not supported

- A drag-and-drop web editor or interactive constraint solver.
- Importing Visio, draw.io, Mermaid or PlantUML files.
- Automatic graph **drawing recognition** from images or screenshots.
- Physical database design (indexes, foreign-key DDL, SQL schema export).
- Authentication, proxies, ETags or content-hash caches for remote sources.
- Arbitrary 3D or free-form diagrams.
- Zero-crossing guarantees for every graph. The engine reports the crossing
  count and can fail the gate; it cannot always make the count zero.
- Full semantic pagination: cross-page routing is an opt-in, and some complex
  page boundaries deliberately fall back to clipping with a warning.

## Verification

- Public suite: 57 tests / 155 subtests.
- CI: Linux and Windows, Python 3.11 and 3.12, plus a package build/twine check; all five jobs green.
- Byte-level SVG goldens run on the Windows FreeType reference; Linux skips the
  strict comparison because of a sub-pixel ER ellipse difference.
- 119 YAML fixtures are declared in `tests/fixtures/diagram/MANIFEST.yaml`.

## Compatibility

- Python 3.10+.
- Node.js 22+ (`elkjs` 0.12.x is the reference runtime).
- The CLI and JSON envelope are versioned; breaking changes to `diagram/v1`
  will ship with a new schema version and a migration path.

## Reporting a bad diagram

A minimal reproduction is the IR file plus the exact command. Include the
`ddiag check --json` envelope, especially `violations` and `metrics`. A
geometric bug without a failing gate is a gate bug and should be reported as
such.
