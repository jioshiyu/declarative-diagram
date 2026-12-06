"""布局/布线门禁：只看派生几何，不看 IR。"""
from __future__ import annotations

import math

from .labels import group_bands, lane_header_bands, lane_hits, place, seg_hits_box
from .measure import Measurer

EPS = 0.5


def _box(n: dict) -> tuple[float, float, float, float]:
    return (n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"])


def _overlap(a: dict, b: dict) -> tuple[float, float] | None:
    ax0, ay0, ax1, ay1 = _box(a)
    bx0, by0, bx1, by1 = _box(b)
    ox = min(ax1, bx1) - max(ax0, bx0)
    oy = min(ay1, by1) - max(ay0, by0)
    return (ox, oy) if ox > EPS and oy > EPS else None


def _gap(a: dict, b: dict) -> float:
    ax0, ay0, ax1, ay1 = _box(a)
    bx0, by0, bx1, by1 = _box(b)
    dx = max(0.0, max(ax0, bx0) - min(ax1, bx1))
    dy = max(0.0, max(ay0, by0) - min(ay1, by1))
    return math.hypot(dx, dy)


def _segments(points: list[dict]) -> list[tuple[dict, dict]]:
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def _axis(a: dict, b: dict) -> tuple[bool, bool]:
    return abs(a["y"] - b["y"]) <= EPS, abs(a["x"] - b["x"]) <= EPS


def _penetration(seg: tuple[dict, dict], node: dict) -> dict | None:
    a, b = seg
    x0, y0, x1, y1 = _box(node)
    if abs(a["y"] - b["y"]) <= EPS:
        y = a["y"]
        if not (y0 + EPS < y < y1 - EPS):
            return None
        lo, hi = sorted((a["x"], b["x"]))
        lo, hi = max(lo, x0 + EPS), min(hi, x1 - EPS)
        if hi > lo + EPS:
            return {"x": (lo + hi) / 2, "y": y}
        return None
    if abs(a["x"] - b["x"]) <= EPS:
        x = a["x"]
        if not (x0 + EPS < x < x1 - EPS):
            return None
        lo, hi = sorted((a["y"], b["y"]))
        lo, hi = max(lo, y0 + EPS), min(hi, y1 - EPS)
        if hi > lo + EPS:
            return {"x": x, "y": (lo + hi) / 2}
        return None
    # 非正交兜底：采样
    for i in range(1, 50):
        t = i / 50
        x = a["x"] + (b["x"] - a["x"]) * t
        y = a["y"] + (b["y"] - a["y"]) * t
        if x0 + EPS < x < x1 - EPS and y0 + EPS < y < y1 - EPS:
            return {"x": x, "y": y}
    return None


def _cross(a: tuple[dict, dict], b: tuple[dict, dict]) -> dict | None:
    a0, a1 = a
    b0, b1 = b
    ah, av = _axis(a0, a1)
    bh, bv = _axis(b0, b1)
    if ah and bv:
        h, v = (a0, a1), (b0, b1)
    elif av and bh:
        h, v = (b0, b1), (a0, a1)
    else:
        return None
    x = v[0]["x"]
    y = h[0]["y"]
    hx0, hx1 = sorted((h[0]["x"], h[1]["x"]))
    vy0, vy1 = sorted((v[0]["y"], v[1]["y"]))
    if hx0 + EPS < x < hx1 - EPS and vy0 + EPS < y < vy1 - EPS:
        return {"x": x, "y": y}
    return None


def _overlap_segment(a: dict, b: dict, c: dict, d: dict) -> float:
    """两条轴对齐线段的共线重叠长度；端点接触不算。"""
    if abs(a["y"] - b["y"]) <= EPS and abs(c["y"] - d["y"]) <= EPS and abs(a["y"] - c["y"]) <= EPS:
        lo = max(min(a["x"], b["x"]), min(c["x"], d["x"]))
        hi = min(max(a["x"], b["x"]), max(c["x"], d["x"]))
        return max(0.0, hi - lo)
    if abs(a["x"] - b["x"]) <= EPS and abs(c["x"] - d["x"]) <= EPS and abs(a["x"] - c["x"]) <= EPS:
        lo = max(min(a["y"], b["y"]), min(c["y"], d["y"]))
        hi = min(max(a["y"], b["y"]), max(c["y"], d["y"]))
        return max(0.0, hi - lo)
    return 0.0


def _port_key(node: str, port: str) -> str:
    return f"{node}.{port}"


def _box_hit(a: tuple[float, float, float, float],
             b: tuple[float, float, float, float], tol: float = 1.0) -> bool:
    return (min(a[2], b[2]) - max(a[0], b[0]) > tol
            and min(a[3], b[3]) - max(a[1], b[1]) > tol)


def check_labels(edges: list[dict], nodes: list[dict], measurer: Measurer,
                 groups: list[dict] | None = None,
                 lanes: list[dict] | None = None) -> dict:
    """边标签的独立门禁：标签之间、标签与节点/节点文字/任何边线/组框边框。

    单独成函数是为了能用合成布局做负例，不依赖 ELK 先跑出一张“坏图”。
    组框只检查边框与标题带，组内部允许放标签。
    """
    labels = []
    placed_boxes: list[tuple[float, float, float, float]] = []
    for e in edges:
        if not e.get("label") or len(e.get("points") or []) < 2:
            continue
        got = place(e["points"], str(e["label"]), measurer, nodes, edges,
                    placed_boxes, groups, lanes)
        placed_boxes.append(got["box"])
        labels.append((e["id"], str(e["label"]), got["box"]))
    violations: list[str] = []
    overlaps: list[dict] = []
    node_overlaps: list[dict] = []
    text_overlaps: list[dict] = []
    line_crossed: list[dict] = []
    group_overlaps: list[dict] = []
    lane_overlaps: list[dict] = []

    for i in range(len(labels)):
        eid, text, box = labels[i]
        for n in nodes:
            if _box_hit(box, (n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"])):
                node_overlaps.append({"edge": eid, "node": n["id"]})
                violations.append(f"LABEL_NODE_OVERLAP(edge={eid},node={n['id']})")
            for tbox in measurer.node_line_boxes(n):
                if _box_hit(box, tbox):
                    text_overlaps.append({"edge": eid, "node": n["id"]})
                    violations.append(f"LABEL_TEXT_OVERLAP(edge={eid},node={n['id']})")
                    break
        for g in groups or []:
            if any(_box_hit(box, b) for b in group_bands(g)):
                group_overlaps.append({"edge": eid, "group": g["id"]})
                violations.append(f"LABEL_GROUP_OVERLAP(edge={eid},group={g['id']})")
        hit_lanes = lane_hits(box, lanes)
        if hit_lanes:
            for lane in lanes or []:
                if any(_box_hit(box, b) for b in lane_header_bands(lane)):
                    lane_overlaps.append({"edge": eid, "lane": lane["id"]})
                    violations.append(f"LABEL_LANE_OVERLAP(edge={eid},lane={lane['id']})")
                    break
        for j in range(i + 1, len(labels)):
            eid2, _text2, box2 = labels[j]
            if _box_hit(box, box2):
                overlaps.append({"a": eid, "b": eid2})
                violations.append(f"LABEL_OVERLAP(a={eid},b={eid2})")
        for other in edges:
            hit = False
            for a, b in zip(other.get("points") or [], (other.get("points") or [])[1:]):
                if _hits_text(a, b, box):
                    line_crossed.append({"edge": eid, "line": other["id"]})
                    violations.append(f"LABEL_LINE_CROSSED(edge={eid},line={other['id']})")
                    hit = True
                    break
            if hit:
                break
    return {
        "violations": violations,
        "label_count": len(labels),
        "label_overlaps": overlaps[:10],
        "label_node_overlaps": node_overlaps[:10],
        "label_text_overlaps": text_overlaps[:10],
        "label_line_crossed": line_crossed[:10],
        "label_group_overlaps": group_overlaps[:10],
        "label_lane_overlaps": lane_overlaps[:10],
    }


def _side_out(side: str, dx: float, dy: float) -> bool:
    return {"top": dy < -EPS, "bottom": dy > EPS, "left": dx < -EPS, "right": dx > EPS}.get(side, False)


def _side_in(side: str, dx: float, dy: float) -> bool:
    return {"top": dy > EPS, "bottom": dy < -EPS, "left": dx > EPS, "right": dx < -EPS}.get(side, False)


def check(d: dict, lay: dict, measurer: Measurer, max_crossings: int = 0) -> dict:
    nodes = lay["nodes"]
    edges = lay["edges"]
    groups = lay.get("groups") or []
    lanes = lay.get("lanes") or []
    violations: list[str] = []
    warnings: list[str] = []
    for n in nodes:
        if n["x"] < -0.5 or n["y"] < -0.5:
            violations.append(f"LAYOUT_NEGATIVE_COORD(id={n['id']},x={n['x']:.1f},y={n['y']:.1f})")
    for e in edges:
        for p in e.get("points") or []:
            if p["x"] < -0.5 or p["y"] < -0.5:
                violations.append(f"LAYOUT_NEGATIVE_COORD(edge={e['id']},x={p['x']:.1f},y={p['y']:.1f})")
                break
    ports = {}
    for n in nodes:
        for p in n["ports"]:
            key = p.get("id") or _port_key(n["id"], p["port"])
            ports[key] = p

    def _endpoint_port(ep: dict) -> dict | None:
        anchor = ep.get("anchor")
        if anchor and anchor in ports:
            return ports[anchor]
        return ports.get(_port_key(ep.get("node", ""), ep.get("port", "")))

    node_overlaps = []
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            ov = _overlap(nodes[i], nodes[j])
            if ov:
                node_overlaps.append({"a": nodes[i]["id"], "b": nodes[j]["id"],
                                      "ox": round(ov[0], 2), "oy": round(ov[1], 2)})
                violations.append(f"LAYOUT_NODE_OVERLAP(a={nodes[i]['id']},b={nodes[j]['id']})")

    gaps = []
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            gap = _gap(nodes[i], nodes[j])
            gaps.append(gap)
            if gap < 8.0:
                violations.append(f"LAYOUT_SPACING(a={nodes[i]['id']},b={nodes[j]['id']},gap={gap:.1f})")

    lane_overlaps = []
    lane_foreign = []
    lane_parent = {x["id"]: x.get("parent") for x in lanes}

    def _lane_ancestor(a: str, b: str) -> bool:
        cur = lane_parent.get(b)
        while cur:
            if cur == a:
                return True
            cur = lane_parent.get(cur)
        return False

    for i, lane in enumerate(lanes):
        box = (lane["x"], lane["y"], lane["x"] + lane["width"],
               lane["y"] + lane["height"])
        members = set(lane.get("nodes") or [])
        for n in nodes:
            if n["id"] in members:
                if not (box[0] - 1 <= n["x"] and n["x"] + n["width"] <= box[2] + 1
                        and box[1] - 1 <= n["y"] and n["y"] + n["height"] <= box[3] + 1):
                    lane_foreign.append({"lane": lane["id"], "node": n["id"]})
                    violations.append(
                        f"LANE_NODE_OUTSIDE(lane={lane['id']},node={n['id']})")
        side = lane.get("header_side") or (
            "left" if lane.get("axis") == "y" else "top")
        offset = float(lane.get("header_offset") or 0.0)
        if side in ("left", "right"):
            hx = (lane["x"] + offset if side == "left"
                  else lane["x"] + lane["width"] - 50.0 - offset)
            header = (hx, lane["y"], hx + 50.0,
                      lane["y"] + lane["height"])
        else:
            hy = (lane["y"] + offset if side == "top"
                  else lane["y"] + lane["height"] - 30.0 - offset)
            header = (lane["x"], hy, lane["x"] + lane["width"],
                      hy + 30.0)
        if side in ("top", "bottom"):
            title_w = measurer.width(str(lane.get("label") or lane["id"]), 12)
            if title_w > lane["width"] - 20.0:
                violations.append(
                    f"LANE_TITLE_OVERFLOW(lane={lane['id']},width={title_w:.1f}>box={lane['width'] - 20.0:.1f})")
        for e in edges:
            for a, b in _segments(e["points"]):
                if _hits_text(a, b, header):
                    violations.append(
                        f"ROUTE_LANE_HEADER(edge={e['id']},lane={lane['id']})")
                    break
        for other in lanes[i + 1:]:
            if _lane_ancestor(lane["id"], other["id"]) or _lane_ancestor(
                    other["id"], lane["id"]):
                continue
            b2 = (other["x"], other["y"], other["x"] + other["width"],
                  other["y"] + other["height"])
            if _box_hit(box, b2, 1.0):
                lane_overlaps.append({"a": lane["id"], "b": other["id"]})
                violations.append(
                    f"LANE_OVERLAP(a={lane['id']},b={other['id']})")

    group_overlaps = []
    parent_of = {g["id"]: g.get("parent") for g in groups}

    def ancestor(a: str, b: str) -> bool:
        """a 是否为 b 的祖先（含自身）。"""
        cur = b
        while cur:
            if cur == a:
                return True
            cur = parent_of.get(cur)
        return False

    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            ga, gb = groups[i], groups[j]
            if ancestor(ga["id"], gb["id"]) or ancestor(gb["id"], ga["id"]):
                continue
            a = (ga["x"], ga["y"], ga["x"] + ga["width"], ga["y"] + ga["height"])
            b = (gb["x"], gb["y"], gb["x"] + gb["width"], gb["y"] + gb["height"])
            if _box_hit(a, b, 1.0):
                group_overlaps.append({"a": ga["id"], "b": gb["id"]})
                violations.append(f"GROUP_OVERLAP(a={ga['id']},b={gb['id']})")
    group_foreign = []
    child_map: dict[str, list[str]] = {}
    for g in groups:
        if g.get("parent"):
            child_map.setdefault(g["parent"], []).append(g["id"])

    def member_nodes(gid: str) -> set[str]:
        out = set(next((g.get("nodes") or [] for g in groups if g["id"] == gid), []))
        for child in child_map.get(gid, []):
            out |= member_nodes(child)
        return out

    for g in groups:
        member = member_nodes(g["id"])
        box = (g["x"], g["y"], g["x"] + g["width"], g["y"] + g["height"])
        for n in nodes:
            if n["id"] in member:
                continue
            if _box_hit(box, (n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"]), 1.0):
                group_foreign.append({"group": g["id"], "node": n["id"]})
                warnings.append(f"W_GROUP_FOREIGN_NODE(group={g['id']},node={n['id']})")

    group_crossings = []
    for g in groups:
        member = member_nodes(g["id"])
        box = (g["x"], g["y"], g["x"] + g["width"], g["y"] + g["height"])
        for e in edges:
            if e["from"]["node"] in member or e["to"]["node"] in member:
                # 组内节点进出自己的组框是必然的，不算“穿过无关组框”。
                continue
            for a, b in _segments(e["points"]):
                if _hits_text(a, b, box):
                    group_crossings.append({"edge": e["id"], "group": g["id"]})
                    violations.append(f"ROUTE_GROUP_CROSS(edge={e['id']},group={g['id']})")
                    break

    all_segs = []
    bends = 0
    orth = 0
    total = 0
    penetrations = []
    attach_fail = []
    side_fail = []
    for e in edges:
        pts = e["points"]
        bends += max(0, len(pts) - 2)
        segs = _segments(pts)
        all_segs.append((e, segs))
        for a, b in segs:
            total += 1
            if abs(a["x"] - b["x"]) <= EPS or abs(a["y"] - b["y"]) <= EPS:
                orth += 1
            else:
                violations.append(f"ROUTE_NOT_ORTHOGONAL(edge={e['id']})")
        src = _endpoint_port(e["from"])
        dst = _endpoint_port(e["to"])
        if not src or not dst or len(pts) < 2:
            attach_fail.append(e["id"])
            violations.append(f"ROUTE_PORT_ATTACH(edge={e['id']})")
            continue
        if math.hypot(pts[0]["x"] - src["x"], pts[0]["y"] - src["y"]) > 1.5 or \
                math.hypot(pts[-1]["x"] - dst["x"], pts[-1]["y"] - dst["y"]) > 1.5:
            attach_fail.append(e["id"])
            violations.append(f"ROUTE_PORT_ATTACH(edge={e['id']})")
        if segs:
            first, last = segs[0], segs[-1]
            dx, dy = first[1]["x"] - first[0]["x"], first[1]["y"] - first[0]["y"]
            if not _side_out(src["side"], dx, dy):
                side_fail.append(e["id"])
                violations.append(f"ROUTE_PORT_SIDE(edge={e['id']},end=from,side={src['side']})")
            dx, dy = last[1]["x"] - last[0]["x"], last[1]["y"] - last[0]["y"]
            if not _side_in(dst["side"], dx, dy):
                side_fail.append(e["id"])
                violations.append(f"ROUTE_PORT_SIDE(edge={e['id']},end=to,side={dst['side']})")
        for seg in segs:
            for n in nodes:
                pt = _penetration(seg, n)
                if pt:
                    penetrations.append({"edge": e["id"], "node": n["id"], "x": round(pt["x"], 2), "y": round(pt["y"], 2)})
                    violations.append(f"ROUTE_PENETRATION(edge={e['id']},node={n['id']})")

    crossings = []
    for i in range(len(all_segs)):
        for j in range(i + 1, len(all_segs)):
            for si in all_segs[i][1]:
                for sj in all_segs[j][1]:
                    pt = _cross(si, sj)
                    if pt:
                        crossings.append({"a": all_segs[i][0]["id"], "b": all_segs[j][0]["id"],
                                          "x": round(pt["x"], 2), "y": round(pt["y"], 2)})
    if len(crossings) > max_crossings:
        violations.append(f"ROUTE_CROSSING_COUNT(count={len(crossings)},max={max_crossings})")

    overlaps = []
    for i in range(len(all_segs)):
        for j in range(i + 1, len(all_segs)):
            for si in all_segs[i][1]:
                for sj in all_segs[j][1]:
                    ov = _overlap_segment(si[0], si[1], sj[0], sj[1])
                    if ov > 1.0:
                        overlaps.append({"a": all_segs[i][0]["id"], "b": all_segs[j][0]["id"],
                                         "length": round(ov, 1)})
    if overlaps:
        for item in overlaps[:8]:
            violations.append(f"ROUTE_EDGE_OVERLAP(a={item['a']},b={item['b']},length={item['length']})")
        if len(overlaps) > 8:
            violations.append(f"ROUTE_OVERLAP_COUNT(count={len(overlaps)})")

    text_boxes = []
    for n in nodes:
        boxes = measurer.node_line_boxes(n)
        widest = max([b[2] - b[0] for b in boxes] + [0.0])
        if widest > n["width"] - 8:
            violations.append(f"TEXT_OVERFLOW(node={n['id']},width={widest:.1f}>box={n['width'] - 8:.1f})")
        for i, box in enumerate(boxes):
            text_boxes.append((n["id"] if i == 0 else f"{n['id']}#{i}", box))
    text_pairs = []
    for i in range(len(text_boxes)):
        for j in range(i + 1, len(text_boxes)):
            a, b = text_boxes[i][1], text_boxes[j][1]
            if min(a[2], b[2]) - max(a[0], b[0]) > 2 and min(a[3], b[3]) - max(a[1], b[1]) > 2:
                text_pairs.append((text_boxes[i][0], text_boxes[j][0]))
                violations.append(f"TEXT_OVERLAP(a={text_boxes[i][0]},b={text_boxes[j][0]})")
    text_lines = []
    for name, box in text_boxes:
        for _, segs in all_segs:
            for a, b in segs:
                if _hits_text(a, b, box):
                    text_lines.append(name)
                    violations.append(f"TEXT_LINE_CROSSED(text={name})")
                    break
            if name in text_lines:
                break

    label_checks = check_labels(edges, nodes, measurer, groups, lanes)
    violations += label_checks["violations"]

    return {
        "ok": not violations,
        "violations": violations,
        "warnings": warnings,
        "groups": len(groups),
        "lanes": len(lanes),
        "lane_overlaps": lane_overlaps[:10],
        "lane_foreign": lane_foreign[:10],
        "group_overlaps": group_overlaps[:10],
        "group_foreign": group_foreign[:10],
        "group_crossings": group_crossings[:10],
        "label_count": label_checks["label_count"],
        "label_overlaps": label_checks["label_overlaps"],
        "label_node_overlaps": label_checks["label_node_overlaps"],
        "label_text_overlaps": label_checks["label_text_overlaps"],
        "label_line_crossed": label_checks["label_line_crossed"],
        "label_group_overlaps": label_checks["label_group_overlaps"],
        "label_lane_overlaps": label_checks["label_lane_overlaps"],
        "nodes": len(nodes),
        "edges": len(edges),
        "order": lay.get("order", []),
        "node_overlaps": node_overlaps[:10],
        "penetrations": penetrations[:10],
        "crossings": crossings[:10],
        "crossing_count": len(crossings),
        "overlaps": overlaps[:10],
        "overlap_count": len(overlaps),
        "overlap_length": round(sum(x["length"] for x in overlaps), 1),
        "port_attach_failures": attach_fail,
        "port_side_failures": side_fail,
        "text_overlaps": text_pairs[:10],
        "text_lines_crossed": sorted(set(text_lines)),
        "min_node_gap": round(min(gaps), 2) if gaps else None,
        "orth_rate": round(orth / total * 100, 1) if total else None,
        "bends": bends,
    }


def _hits_text(a: dict, b: dict, box: tuple[float, float, float, float]) -> bool:
    return seg_hits_box(a, b, box)
