## What changed

<!-- One or two sentences. -->

## Why

<!-- The pattern or bug this makes possible/fixes. -->

## Verification

- [ ] `python -m pytest -q`
- [ ] `python -m ruff check src tests`
- [ ] `python -m diagram_kit doctor`
- [ ] New/updated fixture has an explicit expected status in
      `tests/fixtures/diagram/MANIFEST.yaml`
- [ ] A failed `check` still writes no SVG

## Notes

<!-- Known limitations, follow-ups, or a deliberate non-goal. -->
