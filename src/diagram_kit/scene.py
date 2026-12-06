"""diagram-scene/v1：流程图/ER 的显示列表（渲染唯一源）。

单页 scene 由 build_flow_scene/build_er_scene 构造；分页时每页用
build_page_scene 把页壳（clip/transform/页眉页脚/页级片段）与正文装成
page scene，再由 emit_page_svg 投影。emitter 只拼接 part，不计算几何。
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from . import jumps as jumps_mod
from . import shapes
from .labels import place
from .measure import Measurer

SCENE_SCHEMA = "diagram-scene/v1"
MARGIN = 28
PAGE_FONT = "Microsoft YaHei, Noto Sans CJK SC, sans-serif"

_TAG = re.compile(r"<[^>]+/>")


def _shape(n: dict, m: float) -> str:
    """与 S9/S65 的 SVG 输出逐字节一致；scene 只负责拆成 parts。"""
    x, y = n["x"] + m, n["y"] + m
    w, h = n["width"], n["height"]
    cx, cy = x + w / 2, y + h / 2
    kind = n["kind"]
    common = f'data-node="{escape(n["id"])}"'
    if kind in ("start", "end"):
        return f'<ellipse {common} cx="{cx:.1f}" cy="{cy:.1f}" rx="{w / 2:.1f}" ry="{h / 2:.1f}" fill="#eef6ff" stroke="#2f5d8a" stroke-width="1.4"/>'
    if kind == "decision":
        pts = f"{cx:.1f},{y:.1f} {x + w:.1f},{cy:.1f} {cx:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
        return f'<polygon {common} points="{pts}" fill="#fff4e5" stroke="#9a5b13" stroke-width="1.4"/>'
    if kind == "io":
        pts = f"{x + 14:.1f},{y:.1f} {x + w:.1f},{y:.1f} {x + w - 14:.1f},{y + h:.1f} {x:.1f},{y + h:.1f}"
        return f'<polygon {common} points="{pts}" fill="#f1fff3" stroke="#2f7a43" stroke-width="1.4"/>'
    if kind == "predefined":
        return (f'<rect {common} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'fill="#ffffff" stroke="#333" stroke-width="1.4"/>'
                f'<line data-decoration="1" x1="{x + 12:.1f}" y1="{y:.1f}" '
                f'x2="{x + 12:.1f}" y2="{y + h:.1f}" stroke="#333" stroke-width="1.1"/>'
                f'<line data-decoration="1" x1="{x + w - 12:.1f}" y1="{y:.1f}" '
                f'x2="{x + w - 12:.1f}" y2="{y + h:.1f}" stroke="#333" stroke-width="1.1"/>')
    if kind == "preparation":
        pts = (f"{x + 18:.1f},{y:.1f} {x + w - 18:.1f},{y:.1f} {x + w:.1f},{cy:.1f} "
               f"{x + w - 18:.1f},{y + h:.1f} {x + 18:.1f},{y + h:.1f} {x:.1f},{cy:.1f}")
        return f'<polygon {common} points="{pts}" fill="#f5f0ff" stroke="#5b3d8a" stroke-width="1.4"/>'
    if kind == "document":
        base = y + h - 7
        wave = [0, 4, 7, 8, 6, 3, 0, -3, -6, -8, -7, -4, 0]
        pts = [(x, y), (x + w, y), (x + w, base)]
        for i, off in enumerate(wave[1:], 1):
            pts.append((x + w - w * i / 13, base + off))
        text = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        return f'<polygon {common} points="{text}" fill="#fffdf5" stroke="#6b4f1d" stroke-width="1.4"/>'
    if kind == "subflow":
        return (f'<rect {common} data-subflow="1" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'fill="#f7f7ff" stroke="#444" stroke-width="1.4"/>'
                f'<rect x="{x + 4:.1f}" y="{y + 4:.1f}" width="{w - 8:.1f}" height="{h - 8:.1f}" '
                f'fill="none" stroke="#888" stroke-width="0.8" stroke-dasharray="3 2"/>')
    return f'<rect {common} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="#ffffff" stroke="#333" stroke-width="1.4"/>'


def _attrs(el: ET.Element) -> dict:
    return {k.split("}")[-1]: v for k, v in el.attrib.items()}


def _part(raw: str, pid: str) -> dict:
    el = ET.fromstring(raw)
    return {"id": pid, "tag": el.tag.split("}")[-1],
            "attrs": _attrs(el), "svg": raw}


def _shape_parts(n: dict, m: float, eid: str) -> list[dict]:
    raw = _shape(n, m)
    chunks = _TAG.findall(raw)
    if not chunks or "".join(chunks) != raw:
        chunks = [raw]
    return [_part(chunk, f"{eid}:p{i}") for i, chunk in enumerate(chunks)]


def part(raw: str, pid: str) -> dict:
    """公开的 drawable part 构造器；ER scene 也用它。"""
    return _part(raw, pid)


def _label_pos(points: list[dict], label: str, measurer: Measurer,
               nodes: list[dict] | None = None,
               edges: list[dict] | None = None,
               labels: list[tuple[float, float, float, float]] | None = None,
               groups: list[dict] | None = None,
               lanes: list[dict] | None = None) -> tuple[float, float, str, tuple]:
    got = place(points, label, measurer, nodes, edges, labels, groups, lanes)
    return got["x"], got["y"], got["anchor"], got["box"]


def chrome() -> dict:
    return {
        "defs": ('<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
                 'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                 '<path d="M 0 0 L 10 5 L 0 10 z" fill="#444"/></marker></defs>'),
        "open": ('<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" '
                 'font-size="14">'),
        "close": "</g>",
    }


def _port_bridges(lay: dict, skip: set[str]) -> dict[str, list[dict]]:
    """每条边端口的“真实形状边界 → 外接矩形锚点”桥接线。

    ELK 与门禁仍按外接矩形工作；菱形/椭圆等形状的真实边界在矩形内部，
    不补桥接时边会从矩形边出发，视觉上和图形脱开。桥接只是渲染层装饰，
    不参与布局、路由、门禁和独立几何检查（标 data-decoration）。
    """
    nodes = {n["id"]: n for n in lay.get("nodes") or []}
    out: dict[str, list[dict]] = {}
    for e in lay.get("edges") or []:
        for role in ("from", "to"):
            ref = e.get(role) or {}
            node = nodes.get(ref.get("node"))
            if node is None:
                continue
            port = next((p for p in node.get("ports") or []
                         if p.get("port") == ref.get("port")
                         or p.get("id") == ref.get("anchor")), None)
            if port is None:
                continue
            w, h = float(node["width"]), float(node["height"])
            side = port.get("side") or ""
            if side in ("top", "bottom"):
                offset = (float(port["x"]) - float(node["x"])) / w if w else 0.5
            else:
                offset = (float(port["y"]) - float(node["y"])) / h if h else 0.5
            ax, ay = shapes.anchor(node["kind"], w, h, side, offset)
            ax += float(node["x"])
            ay += float(node["y"])
            px, py = float(port["x"]), float(port["y"])
            if abs(ax - px) < 0.5 and abs(ay - py) < 0.5:
                continue
            arrow = False
            if role == "to":
                # 目标端：矩形锚点 → 真实边界，箭头落在形状上；被页级路由
                # 跳过的边不在这里重复箭头（页级片段末端已有 marker）。
                # 桥接方向必须和入边方向一致（top/bottom 走竖桥、left/right
                # 走横桥），否则 io 顶边这种横桥会把箭头画成横向。
                dx, dy = abs(ax - px), abs(ay - py)
                vertical = dy >= dx
                arrow = (side in ("top", "bottom") and vertical) or                         (side in ("left", "right") and not vertical)
                x1, y1, x2, y2 = px, py, ax, ay
                mark = (' marker-end="url(#arrow)"'
                        if arrow and e["id"] not in skip else "")
            else:
                x1, y1, x2, y2 = ax, ay, px, py
                mark = ""
            raw = (f'<line data-port-bridge="{escape(e["id"])}" '
                   f'data-port-end="{role}" data-decoration="1" '
                   f'x1="{x1 + MARGIN:.1f}" y1="{y1 + MARGIN:.1f}" '
                   f'x2="{x2 + MARGIN:.1f}" y2="{y2 + MARGIN:.1f}" '
                   f'stroke="#333" stroke-width="1.2"{mark}/>')
            out.setdefault(node["id"], []).append({
                "edge": e["id"], "end": role, "from": [x1, y1],
                "to": [x2, y2], "arrow": arrow, "raw": raw,
            })
    return out


def build_flow_scene(lay: dict, measurer: Measurer,
                     label_out: list[dict] | None = None,
                     skip_edges: set[str] | None = None,
                     include_lane_headers: bool = True,
                     line_jumps: bool = False) -> dict:
    """构造单页 flowchart scene；body_parts 与旧 _body 逐字节同序。

    line_jumps 是显式渲染降级：只把水平段上的交叉画成 arc，不改 points，
    也不改门禁的交叉计数。默认关闭，关闭时 SVG 字节不变。
    """
    elements: list[dict] = []
    body: list[str] = []
    skip = skip_edges or set()
    jump_map = jumps_mod.find_jumps(lay["edges"]) if line_jumps else {}

    for lane in lay.get("lanes") or []:
        lid = f'lane:{lane["id"]}'
        x, y = lane["x"] + MARGIN, lane["y"] + MARGIN
        w, h = lane["width"], lane["height"]
        side = lane.get("header_side") or (
            "left" if lane.get("axis") == "y" else "top")
        header = side in ("left", "right")
        hw, hh = ((50.0, h) if header else (w, 30.0))
        offset = float(lane.get("header_offset") or 0.0)
        bx, by = x, y
        if side == "bottom":
            by = y + h - hh - offset
        elif side == "right":
            bx = x + w - hw - offset
        elif side == "left":
            bx = x + offset
        else:
            by = y + offset
        fill = "none" if lane.get("transparent") else "#fbfcfe"
        border = (f'<rect data-lane="{escape(lane["id"])}" x="{x:.1f}" y="{y:.1f}" '
                  f'width="{w:.1f}" height="{h:.1f}" fill="{fill}" '
                  f'stroke="#b7c5d8" stroke-width="1"/>')
        band = (f'<rect data-lane-header="{escape(lane["id"])}" x="{bx:.1f}" y="{by:.1f}" '
                f'width="{hw:.1f}" height="{hh:.1f}" fill="#e9eff8" '
                f'stroke="#b7c5d8" stroke-width="1"/>')
        label = str(lane.get("label") or lane["id"])
        if header:
            max_lines = max(1, min(4, int((h - 8.0) // 12)))
            lines = measurer.wrap_capped(label, max(20.0, hw - 8.0), 11,
                                         max_lines)
            top = by + h / 2 - (len(lines) - 1) * 6 + 4
            spans = "".join(
                f'<tspan x="{bx + 4:.1f}" dy="{0 if i == 0 else 12}">'
                f'{escape(line)}</tspan>' for i, line in enumerate(lines))
            text = (f'<text data-lane-label="{escape(lane["id"])}" x="{bx + 4:.1f}" '
                    f'y="{top:.1f}" font-size="11" fill="#33475f">{spans}</text>')
        else:
            text = (f'<text data-lane-label="{escape(lane["id"])}" x="{bx + 10:.1f}" '
                    f'y="{by + 19:.1f}" font-size="12" fill="#33475f">'
                    f'{escape(label)}</text>')
        parts = [_part(border, f"{lid}:p0")]
        if include_lane_headers:
            parts += [_part(band, f"{lid}:p1"), _part(text, f"{lid}:t0")]
        body += [p["svg"] for p in parts]
        elements.append({
            "id": lid, "kind": "lane", "lane_id": lane["id"],
            "box": [x, y, float(w), float(h)], "label": lane.get("label") or lane["id"],
            "parts": parts,
        })

    for g in lay.get("groups") or []:
        gid = f'group:{g["id"]}'
        x, y = g["x"] + MARGIN, g["y"] + MARGIN
        frame = (f'<rect data-group="{escape(g["id"])}" x="{x:.1f}" y="{y:.1f}" '
                 f'width="{g["width"]:.1f}" height="{g["height"]:.1f}" rx="10" '
                 f'fill="#f2f7ff" fill-opacity="0.55" stroke="#8aa4c8" stroke-width="1" '
                 f'stroke-dasharray="5 3"/>')
        label = (f'<text data-group-label="{escape(g["id"])}" x="{x + 8:.1f}" '
                 f'y="{y + 16:.1f}" font-size="12" fill="#3c5a7a">'
                 f'{escape(str(g.get("label") or g["id"]))}</text>')
        parts = [_part(frame, f"{gid}:p0"), _part(label, f"{gid}:p1")]
        body += [p["svg"] for p in parts]
        elements.append({
            "id": gid, "kind": "group", "group_id": g["id"],
            "box": [x, y, float(g["width"]), float(g["height"])],
            "parts": parts,
        })

    bridges = _port_bridges(lay, skip)
    target_arrow_edges = {
        b["edge"]
        for items in bridges.values() for b in items
        if b["end"] == "to" and b["arrow"] and b["edge"] not in skip
    }
    label_boxes: list[tuple[float, float, float, float]] = []
    for e in lay["edges"]:
        if e["id"] in skip:
            continue
        eid = f'edge:{e["id"]}'
        edge_jumps = jump_map.get(e["id"]) or []
        if edge_jumps:
            d = jumps_mod.path_with_jumps(e["points"], edge_jumps, MARGIN)
            mark = ('' if e["id"] in target_arrow_edges
                    else ' marker-end="url(#arrow)"')
            line = (f'<path data-edge="{escape(e["id"])}" d="{d}" '
                    f'fill="none" stroke="#333" stroke-width="1.2"{mark}/>')
        else:
            pts = " ".join(f'{p["x"] + MARGIN:.1f},{p["y"] + MARGIN:.1f}'
                           for p in e["points"])
            mark = ('' if e["id"] in target_arrow_edges
                    else ' marker-end="url(#arrow)"')
            line = (f'<polyline data-edge="{escape(e["id"])}" points="{pts}" '
                    f'fill="none" stroke="#333" stroke-width="1.2"{mark}/>')
        parts = [_part(line, f"{eid}:p0")]
        label = None
        if e.get("label") and e.get("points"):
            lx, ly, anchor, box = _label_pos(
                e["points"], e["label"], measurer, lay["nodes"], lay["edges"],
                label_boxes, lay.get("groups"), lay.get("lanes"))
            label_boxes.append(box)
            if label_out is not None:
                label_out.append({"id": e["id"], "box": box,
                                  "x": lx + MARGIN, "y": ly + MARGIN})
            text = (f'<text data-edge-label="{escape(e["id"])}" '
                    f'x="{lx + MARGIN:.1f}" y="{ly + MARGIN:.1f}" '
                    f'text-anchor="{anchor}" font-size="11" fill="#555">'
                    f'{escape(e["label"])}</text>')
            parts.append(_part(text, f"{eid}:p1"))
            label = {"text": e["label"], "x": round(lx + MARGIN, 1),
                     "y": round(ly + MARGIN, 1), "anchor": anchor,
                     "box": [round(box[0] + MARGIN, 1), round(box[1] + MARGIN, 1),
                             round(box[2] - box[0], 1), round(box[3] - box[1], 1)]}
        body += [p["svg"] for p in parts]
        xs = [p["x"] + MARGIN for p in e["points"]]
        ys = [p["y"] + MARGIN for p in e["points"]]
        elements.append({
            "id": eid, "kind": "edge", "edge_id": e["id"],
            "from": e.get("from"), "to": e.get("to"),
            "points": [[round(p["x"] + MARGIN, 1), round(p["y"] + MARGIN, 1)]
                       for p in e["points"]],
            "box": [round(min(xs), 1), round(min(ys), 1),
                    round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)],
            "label": label, "parts": parts,
        })
        if edge_jumps:
            elements[-1]["jumps"] = [[round(x + MARGIN, 1), round(y + MARGIN, 1)]
                                     for _si, x, y in edge_jumps]

    for n in lay["nodes"]:
        nid = f'node:{n["id"]}'
        shape_raw = _shape(n, MARGIN)
        parts = _shape_parts(n, MARGIN, nid)
        bridge_items = bridges.get(n["id"]) or []
        bridge_parts = []
        for i, item in enumerate(bridge_items):
            part = _part(item["raw"], f"{nid}:b{i}")
            bridge_parts.append(part)
            parts.append(part)
        lines = measurer.node_line_layout(n)
        text_runs = []
        for i, line in enumerate(lines):
            extra = f' data-line="{i}"' if len(lines) > 1 else ""
            raw = (f'<text data-label="{escape(n["id"])}"{extra} '
                   f'x="{line["x"] + MARGIN:.1f}" y="{line["y"] + MARGIN:.1f}" '
                   f'text-anchor="middle" dominant-baseline="middle" '
                   f'fill="#111">{escape(line["text"])}</text>')
            parts.append(_part(raw, f"{nid}:t{i}"))
            text_runs.append({"text": line["text"],
                              "x": round(line["x"] + MARGIN, 1),
                              "y": round(line["y"] + MARGIN, 1)})
        # 形状可能由多个 SVG 图元组成（predefined/subflow）；旧 body 把它们
        # 作为**一个**字符串追加，不能逐 part 换行，否则字节会变。
        body.append(shape_raw)
        body += [p["svg"] for p in bridge_parts]
        body += [p["svg"] for p in parts if p["id"].startswith(f"{nid}:t")]
        elements.append({
            "id": nid, "kind": "node", "node_id": n["id"],
            "node_kind": n["kind"], "label": n["label"],
            "box": [round(n["x"] + MARGIN, 1), round(n["y"] + MARGIN, 1),
                    float(n["width"]), float(n["height"])],
            "text": text_runs, "bridges": [
                {"edge": b["edge"], "end": b["end"],
                 "from": [round(b["from"][0] + MARGIN, 1),
                          round(b["from"][1] + MARGIN, 1)],
                 "to": [round(b["to"][0] + MARGIN, 1),
                        round(b["to"][1] + MARGIN, 1)]}
                for b in bridge_items],
            "parts": parts,
        })

    w = int(max(1, lay["bounds"]["maxX"] + MARGIN * 2))
    h = int(max(1, lay["bounds"]["maxY"] + MARGIN * 2))
    return {
        "schema": SCENE_SCHEMA,
        "page": {"index": 1, "count": 1, "width": w, "height": h,
                 "viewBox": [0, 0, w, h], "margin": MARGIN},
        "elements": elements, "body_parts": body, "chrome": chrome(),
    }


def _visible_ids(elements: list[dict], viewport: dict | None) -> list[str]:
    if not viewport:
        return []
    x0, x1 = float(viewport.get("x0", 0)), float(viewport.get("x1", 0))
    y0, y1 = float(viewport.get("y0", 0)), float(viewport.get("y1", 0))
    out: list[str] = []
    for el in elements:
        box = el.get("box")
        if not box or len(box) < 4:
            continue
        ex0, ey0, ex1, ey1 = box[0], box[1], box[0] + box[2], box[1] + box[3]
        if ex1 < x0 or ex0 > x1 or ey1 < y0 or ey0 > y1:
            continue
        out.append(el["id"])
    return out


def build_page_scene(base: dict | None, *, page: dict, defs: str,
                     background: str | None, header: str | None,
                     clip: str | None, clip_id: str | None,
                     transform: tuple[float, float],
                     content_parts: list[str], footer: str | None,
                     route_parts: list[str] | None = None,
                     suffix_parts: list[str] | None = None,
                     viewport: dict | None = None) -> dict:
    """把一页的页壳与正文装成 scene。

    body/content 仍是完整整图的一部分，几何由 page.viewport + transform
    说明；元素表保持源坐标，避免每页复制一份语义对象。
    """
    base = base or {}
    elements = base.get("elements") or []
    page = dict(page)
    page.setdefault("margin", MARGIN)
    page["viewport"] = viewport or {}
    chrome_obj = dict(base.get("chrome") or chrome())
    if defs is not None:
        chrome_obj["defs"] = defs
    return {
        "schema": SCENE_SCHEMA,
        "page": page,
        "elements": elements,
        "body_parts": content_parts,
        "chrome": chrome_obj,
        "layout": {
            "background": background,
            "header": header,
            "footer": footer,
            "clip": {"id": clip_id, "svg": clip},
            "transform": [float(transform[0]), float(transform[1])],
            "font_family": PAGE_FONT,
            "font_size": 14,
            "route_parts": list(route_parts or []),
            "suffix_parts": list(suffix_parts or []),
        },
        "visible": _visible_ids(elements, viewport),
    }


def page_draw_parts(sc: dict) -> list[str]:
    """页 scene 中真正参与绘制的片段，按发射顺序返回。

    只含 drawable/组片段，不含 svg 外壳、defs 与 clipPath；供
    conformance_page 与测试读 scene，而不是从 SVG 反推。
    """
    lay = sc.get("layout") or {}
    out = [p for p in (lay.get("background"), lay.get("header")) if p]
    out += lay.get("route_parts") or []
    out += sc.get("body_parts") or []
    if lay.get("footer"):
        out.append(lay["footer"])
    out += lay.get("suffix_parts") or []
    return out


def emit_page_svg(sc: dict) -> str:
    """分页 emitter：页壳字段与正文 part 按旧顺序拼接，不计算几何。"""
    p = sc["page"]
    lay = sc["layout"]
    tx, ty = lay["transform"]
    font = (f'font-family="{lay["font_family"]}" font-size="{lay["font_size"]}"')
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{p["width"]}" '
           f'height="{p["height"]}" viewBox="0 0 {p["viewBox"][2]} {p["viewBox"][3]}" '
           f'data-page="{p["index"]}" data-pages="{p["count"]}">']
    if sc["chrome"].get("defs"):
        out.append(sc["chrome"]["defs"])
    if lay.get("background"):
        out.append(lay["background"])
    if lay.get("header"):
        out.append(lay["header"])
    if lay.get("route_parts"):
        rx, ry = lay.get("route_transform") or (0.0, ty)
        if abs(rx) < 1e-9:
            route_tf = f'translate(0,{ry:.1f})'
        else:
            route_tf = f'translate({rx:.1f},{ry:.1f})'
        out.append(f'<g transform="{route_tf}" {font}>')
        out += lay["route_parts"]
        out += ["</g>"]
    if lay.get("clip", {}).get("svg"):
        out.append(lay["clip"]["svg"])
    out.append(f'<g clip-path="url(#{lay["clip"]["id"]})">')
    out.append(f'<g transform="translate({tx:.1f},{ty:.1f})" {font}>')
    out += sc["body_parts"]
    out += ["</g>", "</g>"]
    if lay.get("footer"):
        out.append(lay["footer"])
    out += lay.get("suffix_parts") or []
    out += ["</svg>"]
    return "\n".join(out) + "\n"


def emit_svg(sc: dict) -> str:
    """只拼接 scene；不得在这里做任何几何/标签决定。"""
    p = sc["page"]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{p["width"]}" '
           f'height="{p["height"]}" viewBox="0 0 {p["width"]} {p["height"]}">']
    if sc["chrome"].get("defs"):
        out.append(sc["chrome"]["defs"])
    out.append(sc["chrome"]["open"])
    out += sc["body_parts"]
    out += [sc["chrome"]["close"], "</svg>"]
    return "\n".join(out) + "\n"


def emit_flow_svg(sc: dict) -> str:
    return emit_svg(sc)


def _drawables(svg: str) -> list[tuple]:
    root = ET.fromstring(svg)
    out: list[tuple] = []
    defs = root.find("{http://www.w3.org/2000/svg}defs")
    def walk(el, in_skip=False):
        tag = el.tag.split("}")[-1]
        in_skip = in_skip or el is defs or tag in ("defs", "clipPath")
        if not in_skip and tag in (
                "rect", "ellipse", "polygon", "polyline", "line", "text", "path"):
            out.append((tag, tuple(sorted(_attrs(el).items())), el.text or ""))
        for ch in el:
            walk(ch, in_skip)
    walk(root)
    return out


def coverage(sc: dict, lay: dict) -> dict:
    """layout → scene 覆盖：节点/边/组/属性/属性连接线必须正好一个语义元素。"""
    want = ({f'node:{n["id"]}' for n in lay.get("nodes") or []}
            | {f'edge:{e["id"]}' for e in lay.get("edges") or []}
            | {f'group:{g["id"]}' for g in lay.get("groups") or []}
            | {f'lane:{x["id"]}' for x in lay.get("lanes") or []}
            | {f'attr:{a["id"]}' for a in lay.get("attrs") or []}
            | {f'connector:{a["id"]}' for a in lay.get("attrs") or []
               if a.get("points")})
    got = [e["id"] for e in sc.get("elements") or []]
    primary = {"node", "edge", "group", "lane", "attr", "connector"}
    missing = sorted(want - set(got))
    extra = sorted({i for i in got if i.split(":", 1)[0] in primary} - want)
    dup = sorted({i for i in got if got.count(i) > 1})
    return {"ok": not missing and not extra and not dup,
            "missing": missing, "extra": extra, "duplicate": dup}


def projection(sc: dict) -> dict:
    """scene 的紧凑语义投影：去掉 parts/chrome/body，保留可读几何与文字。

    用于 golden 快照；比整份 scene 小，也比 SVG 文本 diff 稳定。
    """
    p = sc.get("page") or {}
    out = {"schema": sc.get("schema"),
           "page": {k: p.get(k) for k in
                    ("index", "count", "width", "height", "viewBox",
                     "margin", "viewport", "node_ids", "group_ids",
                     "route_edges", "continuations", "route_labels") if k in p},
           "elements": []}
    for e in sc.get("elements") or []:
        item = {k: e.get(k) for k in
                ("id", "kind", "node_id", "edge_id", "attr_id", "owner",
                 "group_id", "lane_id", "label", "box", "points", "text", "visible")
                if k in e}
        out["elements"].append(item)
    if "visible" in sc:
        out["visible"] = sc["visible"]
    return out


def stats(sc: dict) -> dict:
    """从 scene 直接算基础版面指标（不经 SVG）。

    只覆盖不依赖字体栅格的量：节点/边/组计数、正交率、弯数、节点重叠与
    最小间距、标签/文字 part 数。交叉/压字仍由 gates 或独立检查器负责。
    """
    els = sc.get("elements") or []
    nodes = [e for e in els if e.get("kind") == "node"]
    edges = [e for e in els if e.get("kind") == "edge"]
    groups = [e for e in els if e.get("kind") == "group"]
    lanes = [e for e in els if e.get("kind") == "lane"]
    attrs = [e for e in els if e.get("kind") == "attribute"]
    connectors = [e for e in els if e.get("kind") == "connector"]
    labels = [e for e in els if e.get("kind") == "label"]
    labels += [e for e in edges if e.get("label")]
    orth = total = bends = 0
    for e in edges:
        pts = e.get("points") or []
        bends += max(0, len(pts) - 2)
        for p0, p1 in zip(pts, pts[1:]):
            total += 1
            if abs(p0[0] - p1[0]) <= 0.5 or abs(p0[1] - p1[1]) <= 0.5:
                orth += 1
    boxes = [(e["id"], e["box"]) for e in nodes if e.get("box")]
    overlaps = []
    gaps = []
    for i in range(len(boxes)):
        ax0, ay0, aw, ah = boxes[i][1]
        ax1, ay1 = ax0 + aw, ay0 + ah
        for j in range(i + 1, len(boxes)):
            bx0, by0, bw, bh = boxes[j][1]
            bx1, by1 = bx0 + bw, by0 + bh
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox > 0.5 and oy > 0.5:
                overlaps.append({"a": boxes[i][0], "b": boxes[j][0]})
            dx = max(0.0, max(ax0, bx0) - min(ax1, bx1))
            dy = max(0.0, max(ay0, by0) - min(ay1, by1))
            gaps.append(math.hypot(dx, dy))
    return {
        "nodes": len(nodes), "edges": len(edges), "groups": len(groups),
        "lanes": len(lanes),
        "attributes": len(attrs), "connectors": len(connectors),
        "labels": len(labels), "text_parts": sum(
            1 for e in els for p in e.get("parts") or [] if p.get("tag") == "text"),
        "visible": len(sc.get("visible") or []),
        "page": sc.get("page", {}).get("index"),
        "pages": sc.get("page", {}).get("count"),
        "orth_rate": round(orth / total * 100, 1) if total else None,
        "bends": bends,
        "node_overlaps": overlaps[:10],
        "min_node_gap": round(min(gaps), 2) if gaps else None,
    }


def _seg_cross(a: tuple, b: tuple, c: tuple, d: tuple) -> tuple | None:
    """两条线段的严格内部交点；共享端点/贴边不算交叉。"""
    ah, av = abs(a[1] - b[1]) <= 0.5, abs(a[0] - b[0]) <= 0.5
    ch, cv = abs(c[1] - d[1]) <= 0.5, abs(c[0] - d[0]) <= 0.5
    if ah and cv:
        x, y = c[0], a[1]
        if not (min(a[0], b[0]) + 0.6 < x < max(a[0], b[0]) - 0.6):
            return None
        if not (min(c[1], d[1]) + 0.6 < y < max(c[1], d[1]) - 0.6):
            return None
    elif av and ch:
        x, y = a[0], c[1]
        if not (min(a[1], b[1]) + 0.6 < y < max(a[1], b[1]) - 0.6):
            return None
        if not (min(c[0], d[0]) + 0.6 < x < max(c[0], d[0]) - 0.6):
            return None
    else:
        return None
    return (x, y)


def _seg_hits_box(a: tuple, b: tuple, box: list[float]) -> bool:
    x0, y0, w, h = box
    x1, y1 = x0 + w, y0 + h
    if abs(a[1] - b[1]) <= 0.5:
        y = a[1]
        if not (y0 + 0.5 < y < y1 - 0.5):
            return False
        lo, hi = sorted((a[0], b[0]))
        return min(hi, x1 - 0.5) > max(lo, x0 + 0.5) + 0.5
    if abs(a[0] - b[0]) <= 0.5:
        x = a[0]
        if not (x0 + 0.5 < x < x1 - 0.5):
            return False
        lo, hi = sorted((a[1], b[1]))
        return min(hi, y1 - 0.5) > max(lo, y0 + 0.5) + 0.5
    for i in range(1, 20):
        t = i / 20
        px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        if x0 + 0.5 < px < x1 - 0.5 and y0 + 0.5 < py < y1 - 0.5:
            return True
    return False


def audit(sc: dict, max_crossings: int = 0, labels: bool = True) -> dict:
    """只读 scene 的几何审计：正交/穿框/交叉/重叠/标签压线。

    与 gates 独立：后者读 layout，本函数读 scene 的 boxes/points/parts。
    """
    els = sc.get("elements") or []
    nodes = [e for e in els if e.get("kind") == "node" and e.get("box")]
    edges = [e for e in els if e.get("kind") == "edge" and e.get("points")]
    violations: list[str] = []
    boxes = [(e["id"], e["box"]) for e in nodes]
    overlaps = []
    gaps = []
    for i in range(len(boxes)):
        ax0, ay0, aw, ah = boxes[i][1]
        ax1, ay1 = ax0 + aw, ay0 + ah
        for j in range(i + 1, len(boxes)):
            bx0, by0, bw, bh = boxes[j][1]
            bx1, by1 = bx0 + bw, by0 + bh
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox > 0.5 and oy > 0.5:
                overlaps.append({"a": boxes[i][0], "b": boxes[j][0]})
                violations.append(f"SCENE_NODE_OVERLAP(a={boxes[i][0]},b={boxes[j][0]})")
            dx = max(0.0, max(ax0, bx0) - min(ax1, bx1))
            dy = max(0.0, max(ay0, by0) - min(ay1, by1))
            gaps.append(math.hypot(dx, dy))
            if gaps[-1] < 8.0:
                violations.append(
                    f"SCENE_SPACING(a={boxes[i][0]},b={boxes[j][0]},gap={gaps[-1]:.1f})")
    segs = []
    orth = total = bends = 0
    penetrations = []
    for e in edges:
        pts = e["points"]
        bends += max(0, len(pts) - 2)
        for p0, p1 in zip(pts, pts[1:]):
            total += 1
            if abs(p0[0] - p1[0]) <= 0.5 or abs(p0[1] - p1[1]) <= 0.5:
                orth += 1
            else:
                violations.append(f"SCENE_NOT_ORTHOGONAL(edge={e['edge_id']})")
            segs.append((e["edge_id"], (p0[0], p0[1]), (p1[0], p1[1])))
            for nid, box in boxes:
                if _seg_hits_box((p0[0], p0[1]), (p1[0], p1[1]), box):
                    penetrations.append({"edge": e["edge_id"], "node": nid})
                    violations.append(
                        f"SCENE_PENETRATION(edge={e['edge_id']},node={nid})")
    crossings = []
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            pt = _seg_cross(segs[i][1], segs[i][2], segs[j][1], segs[j][2])
            if pt:
                crossings.append({"a": segs[i][0], "b": segs[j][0],
                                  "x": round(pt[0], 2), "y": round(pt[1], 2)})
    if len(crossings) > max_crossings:
        violations.append(
            f"SCENE_CROSSING_COUNT(count={len(crossings)},max={max_crossings})")
    label_boxes = []
    if labels:
        for e in els:
            if e.get("kind") == "label" and e.get("box"):
                label_boxes.append((e["id"], e["box"]))
            elif e.get("kind") == "edge" and e.get("label"):
                label_boxes.append((f"label:{e['edge_id']}", e["label"]["box"]))
        for i in range(len(label_boxes)):
            lx0, ly0, lw, lh = label_boxes[i][1]
            lx1, ly1 = lx0 + lw, ly0 + lh
            for nid, box in boxes:
                nx0, ny0, nw, nh = box
                if min(lx1, nx0 + nw) - max(lx0, nx0) > 1 and \
                        min(ly1, ny0 + nh) - max(ly0, ny0) > 1:
                    violations.append(f"SCENE_LABEL_NODE_OVERLAP(label={label_boxes[i][0]},node={nid})")
            for j in range(i + 1, len(label_boxes)):
                ox0, oy0, ow, oh = label_boxes[j][1]
                if min(lx1, ox0 + ow) - max(lx0, ox0) > 1 and \
                        min(ly1, oy0 + oh) - max(ly0, oy0) > 1:
                    violations.append(
                        f"SCENE_LABEL_OVERLAP(a={label_boxes[i][0]},b={label_boxes[j][0]})")
            for eid, a, b in segs:
                if _seg_hits_box(a, b, label_boxes[i][1]):
                    violations.append(f"SCENE_LABEL_LINE_CROSSED(label={label_boxes[i][0]},edge={eid})")
                    break
    return {
        "ok": not violations, "violations": violations,
        "node_overlaps": overlaps[:10], "penetrations": penetrations[:10],
        "crossing_count": len(crossings), "crossings": crossings[:10],
        "label_count": len(label_boxes), "min_node_gap": round(min(gaps), 2) if gaps else None,
        "orth_rate": round(orth / total * 100, 1) if total else None,
        "bends": bends,
    }


def conformance(sc: dict, svg: str) -> dict:
    """scene.parts 与 SVG drawable 的逐项一致性（单页）。"""
    parts = []
    for el in sc.get("elements") or []:
        for p in el.get("parts") or []:
            e = ET.fromstring(p["svg"])
            parts.append((e.tag.split("}")[-1], tuple(sorted(_attrs(e).items())),
                          e.text or ""))
    draw = _drawables(svg)
    same = parts == draw
    return {"ok": same, "parts": len(parts), "drawables": len(draw),
            "missing": parts[: max(0, len(parts) - len(draw))] if not same else [],
            "extra": draw[: max(0, len(draw) - len(parts))] if not same else []}


def conformance_page(sc: dict, svg: str) -> dict:
    """页 scene 的绘制片段与 SVG drawable 逐项一致（分页）。"""
    parts = _drawables("<svg>" + "".join(page_draw_parts(sc)) + "</svg>")
    draw = _drawables(svg)
    same = parts == draw
    return {"ok": same, "parts": len(parts), "drawables": len(draw),
            "missing": parts[: max(0, len(parts) - len(draw))] if not same else [],
            "extra": draw[: max(0, len(draw) - len(parts))] if not same else []}
