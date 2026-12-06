# Contributing

Thanks for trying `declarative-diagram`.

## Setup

```bash
python -m pip install -e ".[dev]"
npm install
python -m pytest -q
ruff check src tests
```

Node.js 22+ and `elkjs` are required at runtime. `npm install` in the
repository root puts `elkjs` in `node_modules`, which `ddiag doctor` finds
automatically.

## Design rules

- The IR is **logic only**. Do not add x/y coordinates to `diagram/v1`; use a
  separate `diagram-overrides/v1` file.
- Layout and routing are derived data. The same input and options must produce
  byte-identical SVG across independent processes.
- Connectors are orthogonal. A diagonal segment is a gate failure, not an
  accepted approximation.
- Ports are semantic. If a model declares a port, edges reference it; do not
  silently substitute a different side.
- A failed render writes nothing. Return a violation code instead of a partial
  diagram.
- New behavior starts with a failing fixture/test, then the smallest
  implementation that passes, then documentation and an ADR-style note.
- The scene (`diagram-scene/v1`) is the render source. SVG is emitted from the
  scene; do not reverse-engineer a scene from SVG.

## Tests

- `tests/test_public.py` covers the public CLI contract.
- `tests/test_features.py` covers layout/routing/ER/overrides/subflows.
- `tests/fixtures/` contains positive and negative models. Negative fixtures
  assert a **specific** violation code, not merely a non-zero exit.
- A new capability should add at least one positive fixture and one negative
  fixture.
- Determinism tests must launch two independent processes and compare bytes.

## Pull requests

Keep a change focused. Include:

1. what the change makes possible;
2. the fixture or test that failed before;
3. the gates that now pass (or the documented limitation);
4. any new environment variable or IR field.

By contributing, you agree that your contribution is licensed under
Apache-2.0.
