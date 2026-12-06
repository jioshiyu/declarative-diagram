# CLI reference

```
ddiag [--version] <command> [options]
```

All commands accept `--json`. In JSON mode the output is a `ddiag/v1`
envelope:

```json
{
  "schema": "ddiag/v1",
  "ok": true,
  "command": "check",
  "data": {},
  "errors": [],
  "warnings": []
}
```

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | success |
| 1 | a semantic, layout or route gate failed |
| 2 | usage error (bad flag, missing file, mutually exclusive options) |
| 3 | environment incomplete (Node, elkjs or temporary directory) |

A failed `check` or `render` returns the violations in
`data.violations` (or prints them on stderr in human mode). `render` never
leaves a partial SVG behind.

## `ddiag doctor`

```bash
ddiag doctor
ddiag doctor --json
```

Checks Python, Node, `elkjs`, font discovery, the temporary directory and the
optional `Pillow` / `fontTools` packages. Exit code 3 if Node or elkjs is
missing.

## `ddiag check FILE`

```bash
ddiag check flow.yaml
ddiag check flow.yaml --max-crossings 2
ddiag check flow.yaml --independent
```

Loads the IR, validates semantics, runs layout and routing, then applies the
geometry gates. `--independent` renders the SVG and recomputes orthogonality,
crossings and node penetration from the SVG alone; the result is returned as
`data.independent` and never changes the exit code.

Options shared by `check`, `render`, `scene` and `batch`:

| Option | Meaning |
| --- | --- |
| `--max-crossings N` | crossing budget, default 0 |
| `--font PATH` | font used for text measurement |
| `--overrides FILE` | node pins / waypoints / locks |
| `--expand` | inline subflows before layout |
| `--source-root DIR` | allowed root for external `source:` files (repeatable) |
| `--source-url-allow HOST` | allowed remote source host (repeatable) |
| `--allow-dense` | allow dense Chen ER instead of falling back to Crow's Foot |
| `--optimize-ports` / `--no-optimize-ports` | override IR `constraints.optimizePorts` |

## `ddiag render FILE`

```bash
ddiag render flow.yaml
ddiag render flow.yaml --out out/flow.svg
ddiag render flow.yaml --line-jumps --max-crossings 1
```

Without `--out` the output is `<input stem>.svg` next to the input. Use
`--out -` to write the SVG to stdout.

Pagination:

```bash
ddiag render flow.yaml --page-height 700 --out-dir pages/
ddiag render flow.yaml --page-width 900 --page-break edges --out-dir pages/
ddiag render flow.yaml --page-height 700 --page-route --out-dir pages/
```

Each page is written as `p1.svg`, `p2.svg`, ... in `--out-dir`. Without
`--out-dir`, the default is `<input stem>.pages/`. `--page-height` and
`--page-width` are mutually exclusive, and neither can be combined with
`--out`.

- `--page-break group` starts each group on a new page.
- `--page-break edges` chooses breakpoints to reduce the number of edges that
  cross a page boundary, then minimizes page count.
- `--page-route` is experimental: it draws orthogonal off-page connector stubs
  on both pages instead of clipping the edge. If no lane is available it
  falls back to clipping and adds `W_PAGE_ROUTE_FALLBACK`.

## `ddiag scene FILE`

```bash
ddiag scene flow.yaml --out flow.scene.json
```

Emits the `diagram-scene/v1` JSON for a single page. This is the same scene
that produces the SVG; it is useful for custom renderers, diffing and
regression tests.

## `ddiag batch INPUT...`

```bash
ddiag batch examples/ --render --out-dir out/ --jobs 4
```

`INPUT` may be files or directories; directories are scanned recursively for
`.yaml`, `.yml` and `.json` files. Output paths keep the input's relative path.
`--jobs` defaults to 1. Each file's result is independent, and a failing file
does not stop the batch.

## Environment

| Variable | Purpose |
| --- | --- |
| `DDIAG_ELKJS` | path to `node_modules/elkjs` |
| `DDIAG_ELK_HOME` | project root containing `node_modules/elkjs` |
| `DDIAG_NODE` | Node.js executable |
| `DDIAG_FONT` | font file for text measurement |
| `DDIAG_TMP` | directory for ELK temporary files |
