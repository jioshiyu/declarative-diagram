"""diagram_kit: declarative diagram engine.

Layers: model (IR + semantics) -> measure (text/sizes) -> elk (layout) ->
gates (geometry checks) -> render/scene (SVG). Coordinates live here only;
the IR never stores x/y.
"""
from . import pageroute, scene

__version__ = "0.1.0a0"

from .errors import KitError  # noqa: E402
from .service import check_path, render_pages_path, render_path, scene_path  # noqa: E402

__all__ = ["KitError", "__version__", "check_path", "pageroute",
           "render_pages_path", "render_path", "scene", "scene_path"]
