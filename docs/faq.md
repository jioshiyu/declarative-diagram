# FAQ

## Why is `elkjs` not bundled?

`elkjs` is an npm package under `EPL-2.0 OR GPL-3.0-or-later`. Bundling it in a
Python wheel creates licensing and versioning coupling. The package discovers a
local `node_modules/elkjs` or an explicit `DDIAG_ELK_HOME` / `DDIAG_ELKJS`.

## `pip install declarative-diagram` then `ddiag doctor` says elkjs MISSING

Install it once outside the Python package:

```bash
mkdir -p ~/.local/share/ddiag-elk
cd ~/.local/share/ddiag-elk
npm init -y
npm install elkjs@0.12.2
export DDIAG_ELK_HOME="$PWD"
```

Windows PowerShell:

```powershell
mkdir "$HOME\ddiag-elk"
cd "$HOME\ddiag-elk"
npm init -y
npm install elkjs@0.12.2
$env:DDIAG_ELK_HOME = "$PWD"
```

Then `ddiag doctor`.

## Why does `check` fail on my diagram?

Read `data.violations` (or stderr). The prefix tells you the layer:
`MODEL_*`, `LAYOUT_*`, `ROUTE_*`, `TEXT_*`, `LABEL_*`, `OVERRIDE_*`, `SCENE_*`.
See [errors.md](errors.md). A failed check is intentional: the engine refuses
to emit an unreadable diagram.

## Can I pin nodes or bend a connector?

Yes, in a separate `diagram-overrides/v1` file:

```yaml
schema: diagram-overrides/v1
pins:
  process: {x: 300, y: 236}
waypoints:
  e2: [[72, 200], [360, 200]]
```

Pass it with `--overrides`. Coordinates never go into `diagram/v1`.

## Can I import Visio / draw.io / Mermaid?

Not in 0.1. It is a non-goal for v1. You can rewrite the logical model by hand;
the engine does not parse arbitrary diagram files.

## Does it support Chinese / CJK labels?

Yes. It measures a real system font, wraps CJK, applies basic kinsoku rules and
warns with `W_GLYPH_MISSING` if the font lacks a glyph. The wheel does not bundle
fonts.

## Why is the output only SVG?

SVG is the canonical output. `ddiag scene` also emits `diagram-scene/v1` JSON,
which is the render source for custom exporters.

## Why does the same input differ on another machine?

Text widths depend on the font and FreeType. Keep `DDIAG_FONT` fixed for
byte-identical output. ELK version changes can also change coordinates.

## Is there a web editor?

No. The project is deliberately model-first; a drag editor is a separate
product.
