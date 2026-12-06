# Python API

The CLI is optional; the package exposes the same service layer.

```python
from diagram_kit import check_path, render_path, scene_path

result = check_path("flow.yaml")
if not result["ok"]:
    print(result["violations"])
else:
    print(result["metrics"])

rendered = render_path("flow.yaml")
svg = rendered["svg"]                    # None when the check failed
scene = rendered["scene"]                # diagram-scene/v1

single = scene_path("flow.yaml")
```

All path functions accept the same keywords as the CLI options:

```python
check_path(
    "flow.yaml",
    max_crossings=0,
    font=None,
    allow_dense=False,
    overrides_path=None,
    expand=False,
    source_roots=None,
    allow_urls=None,
    optimize_ports=None,
)
```

Pagination:

```python
from diagram_kit import render_pages_path

pages = render_pages_path("flow.yaml", page_height=700)
for page in pages["pages"]:
    open(f"p{page['index']}.svg", "w", encoding="utf-8").write(page["svg"])
```

`render_path` returns `{"check": ..., "svg": ..., "scene": ...}`. `render_pages_path`
returns `{"check": ..., "pages": [...], "scenes": [...], "page_route": ...}`.
The scene is the render source of truth; the SVG is emitted from it.

The lower-level modules (`diagram_kit.model`, `measure`, `elk`, `gates`,
`render`, `er`, `overrides`, `pagination`, `labels`, `pageroute`) are
available but considered internal until 1.0.
