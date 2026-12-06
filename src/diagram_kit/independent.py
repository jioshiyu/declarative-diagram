"""独立几何检查器：只用标准库解析 SVG，重算正交/交叉/穿框。

不 import diagram_kit.gates / svgmetrics；这是第二条实现路径，不是第三方 oracle。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET


def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _points(raw: str) -> list[tuple[float, float]]:
    vals = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", raw or "")]
    return list(zip(vals[0::2], vals[1::2]))


def _node_box(el) -> tuple[float, float, float, float] | None:
    tag = _tag(el)
    if tag == "rect":
        return (float(el.attrib["x"]), float(el.attrib["y"]),
                float(el.attrib["x"]) + float(el.attrib["width"]),
                float(el.attrib["y"]) + float(el.attrib["height"]))
    if tag == "ellipse":
        cx, cy = float(el.attrib["cx"]), float(el.attrib["cy"])
        rx, ry = float(el.attrib["rx"]), float(el.attrib["ry"])
        return (cx - rx, cy - ry, cx + rx, cy + ry)
    if tag == "polygon":
        pts = _points(el.attrib.get("points", ""))
        if not pts:
            return None
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))
    return None


def _segments(svg: str) -> tuple[list[dict], list[tuple], list[tuple]]:
    root = ET.fromstring(svg)
    connectors: list[dict] = []
    nodes: list[tuple] = []
    decorations = 0
    for el in root.iter():
        if el.attrib.get("data-decoration") == "1":
            decorations += 1
            continue
        if el.attrib.get("data-node") and not el.attrib.get("data-group"):
            box = _node_box(el)
            if box:
                nodes.append(box)
            continue
        if _tag(el) == "polyline" and (el.attrib.get("data-edge") or
                                       el.attrib.get("data-attr-connector")):
            cid = el.attrib.get("data-edge") or el.attrib.get("data-attr-connector")
            pts = _points(el.attrib.get("points", ""))
            for a, b in zip(pts, pts[1:]):
                connectors.append({"id": cid, "a": a, "b": b})
    return connectors, nodes, decorations


def _cross(a, b, c, d) -> bool:
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def _through(a, b, box, inset: float = 1.0) -> bool:
    """轴对齐线段是否穿过矩形内部；边界接触不算。"""
    x0, y0, x1, y1 = box
    x0, y0, x1, y1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
    if x0 >= x1 or y0 >= y1:
        return False
    if abs(a[0] - b[0]) <= 0.5:                  # vertical
        lo, hi = sorted((a[1], b[1]))
        return x0 < a[0] < x1 and max(lo, y0) < min(hi, y1)
    if abs(a[1] - b[1]) <= 0.5:                  # horizontal
        lo, hi = sorted((a[0], b[0]))
        return y0 < a[1] < y1 and max(lo, x0) < min(hi, x1)
    # 斜线不在这条检查器的承诺范围；采样只用于指出“非正交”。
    return False


def check_svg(svg: str) -> dict:
    segs, nodes, decorations = _segments(svg)
    orth = sum(1 for s in segs
               if abs(s["a"][0] - s["b"][0]) <= 0.5 or abs(s["a"][1] - s["b"][1]) <= 0.5)
    crossings = 0
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            if segs[i]["id"] == segs[j]["id"]:
                continue
            if _cross(segs[i]["a"], segs[i]["b"], segs[j]["a"], segs[j]["b"]):
                crossings += 1
    penetrations = []
    for s in segs:
        for k, box in enumerate(nodes):
            if _through(s["a"], s["b"], box):
                penetrations.append({"edge": s["id"], "box": k})
    return {
        "segments": len(segs),
        "orth_rate": round(orth / len(segs) * 100, 1) if segs else 100.0,
        "crossings": crossings,
        "penetrations": penetrations,
        "decorations": decorations,
    }
