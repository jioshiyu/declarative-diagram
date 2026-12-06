"""边标签的几何：布局/渲染/门禁共用同一套锚点与包围盒。

S43 起支持传入节点盒：默认仍放首段，但首段候选压到节点时，按段序
依次尝试另一侧/后续段，选第一个不压节点的位置。S75 起同一段内还会
从 0.5 退到 0.25/0.75，短段上的密集标签不必直接判红。渲染与门禁必须
传同一组节点，否则会出现“画在左、量在右”的假绿/假红。
"""
from __future__ import annotations

from .measure import Measurer

LABEL_FS = 11.0


def _box_hit(a: tuple[float, float, float, float],
             b: tuple[float, float, float, float], tol: float = 1.0) -> bool:
    return (min(a[2], b[2]) - max(a[0], b[0]) > tol
            and min(a[3], b[3]) - max(a[1], b[1]) > tol)


def _candidate(a: dict, b: dict, text_w: float, horizontal: bool, side: int,
               frac: float = 0.5) -> dict:
    t = max(0.0, min(1.0, frac))
    if horizontal:
        x = a["x"] + (b["x"] - a["x"]) * t
        if side == 0:
            y = a["y"] - 6
            box = (x - text_w / 2, y - 9, x + text_w / 2, y - 3)
        else:
            y = a["y"] + 6
            box = (x - text_w / 2, y + 3, x + text_w / 2, y + 9)
        return {"x": x, "y": y, "anchor": "middle", "box": box}
    y = a["y"] + (b["y"] - a["y"]) * t
    if side == 0:
        x = a["x"] + 7
        box = (x, y - 9, x + text_w, y + 3)
        return {"x": x, "y": y, "anchor": "start", "box": box}
    x = a["x"] - 7
    box = (x - text_w, y - 9, x, y + 3)
    return {"x": x, "y": y, "anchor": "end", "box": box}


def lane_header_bands(lane: dict) -> list[tuple[float, float, float, float]]:
    """泳道标题带/列是一个禁放整块：标签不能压在“客户/服务”这类带名上。"""
    x, y = float(lane["x"]), float(lane["y"])
    w, h = float(lane["width"]), float(lane["height"])
    side = lane.get("header_side") or (
        "left" if lane.get("axis") == "y" else "top")
    offset = float(lane.get("header_offset") or 0.0)
    if side == "left":
        return [(x + offset, y, x + offset + 50.0, y + h)]
    if side == "right":
        return [(x + w - 50.0 - offset, y, x + w - offset, y + h)]
    if side == "bottom":
        return [(x, y + h - 30.0 - offset, x + w, y + h - offset)]
    return [(x, y + offset, x + w, y + offset + 30.0)]


def lane_hits(box: tuple[float, float, float, float],
              lanes: list[dict] | None) -> int:
    if not lanes:
        return 0
    return sum(1 for lane in lanes
               if any(_box_hit(box, b) for b in lane_header_bands(lane)))


def group_bands(g: dict) -> list[tuple[float, float, float, float]]:
    """组框的禁放带：标题带 + 四周 8px 边框（内部仍可放标签）。"""
    x, y = float(g["x"]), float(g["y"])
    w, h = float(g["width"]), float(g["height"])
    return [
        (x, y, x + w, y + 24.0),
        (x, y + 24.0, x + 8.0, y + h),
        (x + w - 8.0, y + 24.0, x + w, y + h),
        (x, y + h - 8.0, x + w, y + h),
    ]


def group_hits(box: tuple[float, float, float, float],
               groups: list[dict] | None) -> int:
    """数文字盒压到几个组框的边框/标题带。

    组内部是允许放标签的，所以不能把整个组矩形当障碍；只把四周 8px
    边框和顶部 24px 标题带当作障碍，避免标签压在框线或组名上。
    """
    if not groups:
        return 0
    return sum(1 for g in groups if any(_box_hit(box, b) for b in group_bands(g)))


def seg_hits_box(a: dict, b: dict,
                 box: tuple[float, float, float, float]) -> bool:
    """线段是否穿过文字盒内部；轴对齐线段用精确区间，不用采样。

    采样在 6px 高的标签盒上会跳过整条竖线（S84g 高分支图实测），
    既会让 labels.place 选到坏位置，也会让门禁假绿。
    """
    x0, y0, x1, y1 = box
    if abs(a["y"] - b["y"]) <= 0.5:
        y = a["y"]
        if not (y0 + 0.5 < y < y1 - 0.5):
            return False
        lo, hi = sorted((a["x"], b["x"]))
        return min(hi, x1 - 0.5) > max(lo, x0 + 0.5) + 0.5
    if abs(a["x"] - b["x"]) <= 0.5:
        x = a["x"]
        if not (x0 + 0.5 < x < x1 - 0.5):
            return False
        lo, hi = sorted((a["y"], b["y"]))
        return min(hi, y1 - 0.5) > max(lo, y0 + 0.5) + 0.5
    for i in range(1, 50):
        t = i / 50
        px, py = a["x"] + (b["x"] - a["x"]) * t, a["y"] + (b["y"] - a["y"]) * t
        if x0 + 0.5 < px < x1 - 0.5 and y0 + 0.5 < py < y1 - 0.5:
            return True
    return False


def _line_hits(box: tuple[float, float, float, float], edges: list[dict] | None) -> int:
    """数“文字盒被边线穿过”的边数（与门禁共用精确口径）。"""
    if not edges:
        return 0
    hits = 0
    for edge in edges:
        pts = edge.get("points") or []
        if any(seg_hits_box(a, b, box) for a, b in zip(pts, pts[1:])):
            hits += 1
    return hits


def place(points: list[dict], label: str, measurer: Measurer,
          nodes: list[dict] | None = None, edges: list[dict] | None = None,
          labels: list[tuple[float, float, float, float]] | None = None,
          groups: list[dict] | None = None,
          lanes: list[dict] | None = None) -> dict:
    """按首段方向放标签；给了节点/边/已放标签/组框时避开，仍优先首段。

    中点两侧优先；都被占用时再试段内 1/4、3/4 两侧，避免短段上的第三
    条分支标签直接判红。组框只避边框和标题带，不避内部空间。返回
    `{x, y, anchor, box}`；`x/y` 是 SVG 文本锚点，`box` 是门禁用的保守
    文字盒（不含基线以下太多，避免把线本身算成压字）。
    """
    if not points:
        return {"x": 0.0, "y": 0.0, "anchor": "middle", "box": (0.0, 0.0, 0.0, 0.0)}
    text_w = measurer.width(str(label), LABEL_FS)
    segs = list(zip(points, points[1:])) or [(points[0], points[0])]
    best = None
    for idx, (a, b) in enumerate(segs):
        horizontal = abs(b["x"] - a["x"]) > abs(b["y"] - a["y"])
        for frac_rank, frac in enumerate((0.5, 0.25, 0.75)):
            for side in (0, 1):
                got = _candidate(a, b, text_w, horizontal, side, frac)
                node_hits = sum(1 for n in nodes or [] if _box_hit(
                    got["box"], (n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"])))
                line_hits = _line_hits(got["box"], edges)
                label_hits = sum(1 for box in labels or [] if _box_hit(got["box"], box))
                ghits = group_hits(got["box"], groups)
                lhits = lane_hits(got["box"], lanes)
                score = (node_hits + line_hits + label_hits + ghits + lhits,
                         idx, frac_rank, side)
                if best is None or score < best[0]:
                    best = (score, got)
                if score[0] == 0 and idx == 0 and frac_rank == 0 and side == 0:
                    return got
    return best[1] if best else _candidate(points[0], points[0], text_w, False, 0)
