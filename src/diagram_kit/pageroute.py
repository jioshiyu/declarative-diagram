"""S82（B2）：跨页单边正交桩。

只处理纵向分页、每个页边界恰好一条跨页边、且两条端点页相邻的最简单情形。
它是实验性能力（`--page-route`），默认关闭；多边/标签/组框留给 B3。
"""
from __future__ import annotations

from xml.sax.saxutils import escape

from .errors import KitError
from .labels import place

LANE_GAP = 16.0
PORT_STUB = 24.0


def _seg_hits_rect(p0: dict, p1: dict, box: tuple[float, float, float, float],
                   inset: float = 2.0) -> bool:
    """轴对齐线段是否穿过矩形内部（只碰边界不算）。"""
    x0, y0, x1, y1 = box
    x0, y0, x1, y1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
    if x0 >= x1 or y0 >= y1:
        return False
    ax, ay, bx, by = p0["x"], p0["y"], p1["x"], p1["y"]
    if abs(ay - by) < 1e-9:
        lo, hi = sorted((ax, bx))
        return y0 < ay < y1 and max(lo, x0) < min(hi, x1)
    if abs(ax - bx) < 1e-9:
        lo, hi = sorted((ay, by))
        return x0 < ax < x1 and max(lo, y0) < min(hi, y1)
    return False


def _append(points: list[dict], p: dict) -> None:
    if not points or abs(points[-1]["x"] - p["x"]) > 1e-6 \
            or abs(points[-1]["y"] - p["y"]) > 1e-6:
        points.append(p)


def _outward(x: float, y: float, side: str) -> dict:
    dx, dy = 0.0, 0.0
    if side == "top":
        dy = -PORT_STUB
    elif side == "bottom":
        dy = PORT_STUB
    elif side == "left":
        dx = -PORT_STUB
    elif side == "right":
        dx = PORT_STUB
    return {"x": x + dx, "y": y + dy}


def _port_side(lay: dict, ref: dict) -> str:
    node = next((n for n in lay.get("nodes") or []
                 if n.get("id") == ref.get("node")), None)
    if not node:
        return ""
    port = next((p for p in node.get("ports") or []
                 if p.get("port") == ref.get("port")
                 or p.get("id") == f'{node["id"]}.{ref.get("port")}'), None)
    return (port or {}).get("side") or ""


def _visible_bands(plan: dict) -> list[dict]:
    """与 paginate_layout 相同的可见页带（内容边界，不含 gap）。"""
    pad, content_h = plan["pad"], plan["content_h"]
    out = []
    for i, (y0, y1, members, next_top) in enumerate(plan["bands"]):
        top = y0 - pad
        bottom = (min(top + content_h, next_top - 6.0)
                  if next_top is not None else top + content_h)
        bottom = max(bottom, y1 + 1.0)
        out.append({"top": top, "bottom": bottom, "members": members})
    return out


def _node_boxes(nodes: dict, members: list[dict]) -> list[tuple]:
    boxes = []
    for unit in members:
        for nid in unit.get("ids") or []:
            n = nodes.get(nid)
            if n:
                boxes.append((n["x"], n["y"], n["x"] + n["width"],
                              n["y"] + n["height"]))
    return boxes


def _node_dicts(nodes: dict, members: list[dict]) -> list[dict]:
    out = []
    for unit in members:
        for nid in unit.get("ids") or []:
            n = nodes.get(nid)
            if n:
                out.append(n)
    return out


def _own_group_ids(groups: list[dict], node_ids: set[str]) -> set[str]:
    """边两端所在的组及祖先组：边从自己的组框出去是允许的。"""
    by_id = {g["id"]: g for g in groups}
    own = {g["id"] for g in groups
           if any(nid in node_ids for nid in g.get("nodes") or [])}
    stack = list(own)
    while stack:
        parent = by_id.get(stack.pop(), {}).get("parent")
        if parent and parent not in own:
            own.add(parent)
            stack.append(parent)
    return own


def _obstacle_boxes(nodes: dict, members: list[dict], groups: list[dict],
                    own: set[str]) -> list[tuple]:
    boxes = _node_boxes(nodes, members)
    for g in groups:
        if g["id"] in own:
            continue
        boxes.append((g["x"], g["y"], g["x"] + g["width"],
                      g["y"] + g["height"]))
    return boxes


def _lane_candidates(nodes: dict, slots: int = 1) -> list[float]:
    if not nodes:
        return []
    left = min(n["x"] for n in nodes.values())
    right = max(n["x"] + n["width"] for n in nodes.values())
    if slots <= 1:
        return [left - LANE_GAP, right + LANE_GAP]
    # B3c：同一页边界多条边各占一条外侧车道；左右交替扩展，避免挤成一束。
    out = []
    for k in range(slots + 1):
        d = LANE_GAP * (k + 1)
        out += [left - d, right + d]
    return out


def _route_points(start: dict, start_side: str, lane: float,
                  escape_y: float, boundary_y: float) -> list[dict]:
    """源页：端口 → 出口方向 → 该边的逃逸高度 → 外侧车道 → 页边界。

    逃逸高度按同源带边序错开，避免多条边在页底共享一条水平线；到边界的
    竖段仍落在各自车道上，续接标记的位置不变。
    """
    out = _outward(start["x"], start["y"], start_side)
    # 端口桩不能越过本页出口再折回来（页边界外会被裁掉）。
    if start_side == "bottom" and out["y"] > escape_y:
        out["y"] = escape_y
    elif start_side == "top" and out["y"] < escape_y:
        out["y"] = escape_y
    pts: list[dict] = [{"x": start["x"], "y": start["y"]}]
    _append(pts, out)
    _append(pts, {"x": start["x"], "y": escape_y})
    _append(pts, {"x": lane, "y": escape_y})
    _append(pts, {"x": lane, "y": boundary_y})
    return pts


def _target_points(boundary_y: float, entry_y: float, end: dict,
                   end_side: str, lane: float) -> list[dict]:
    """目标页：页边界 → 该边的进入高度 → 外侧车道 → 目标端口。"""
    out = _outward(end["x"], end["y"], end_side)
    if end_side == "bottom" and out["y"] > entry_y:
        out["y"] = entry_y
    elif end_side == "top" and out["y"] < entry_y:
        out["y"] = entry_y
    pts: list[dict] = [{"x": lane, "y": boundary_y}]
    _append(pts, {"x": lane, "y": entry_y})
    _append(pts, {"x": out["x"], "y": entry_y})
    _append(pts, {"x": out["x"], "y": out["y"]})
    _append(pts, {"x": end["x"], "y": end["y"]})
    return pts


def _collisions(points: list[dict], boxes: list[tuple]) -> int:
    hits = 0
    for p0, p1 in zip(points, points[1:]):
        if any(_seg_hits_rect(p0, p1, b) for b in boxes):
            hits += 1
    return hits


def _length(points: list[dict]) -> float:
    return sum(abs(p0["x"] - p1["x"]) + abs(p0["y"] - p1["y"])
               for p0, p1 in zip(points, points[1:]))


def _segments_by_band(route: dict) -> dict[int, list[tuple[str, dict, dict]]]:
    out: dict[int, list[tuple[str, dict, dict]]] = {}
    for eid, info in (route.get("routes") or {}).items():
        for seg in info.get("segments") or []:
            points = seg.get("points") or []
            band = seg.get("band")
            for p0, p1 in zip(points, points[1:]):
                out.setdefault(band, []).append((eid, p0, p1))
    return out


def _axis_seg(p0: dict, p1: dict) -> tuple[str, float, float, float] | None:
    if abs(p0["y"] - p1["y"]) < 0.5:
        return ("h", p0["y"], min(p0["x"], p1["x"]), max(p0["x"], p1["x"]))
    if abs(p0["x"] - p1["x"]) < 0.5:
        return ("v", p0["x"], min(p0["y"], p1["y"]), max(p0["y"], p1["y"]))
    return None


def _route_conflicts(route: dict) -> dict:
    """页级路由之间的共线重叠与真正交叉（不同边、同一页带）。"""
    overlaps: list[dict] = []
    crossings: list[dict] = []
    for band, segs in _segments_by_band(route).items():
        for i, (e1, a1, b1) in enumerate(segs):
            s1 = _axis_seg(a1, b1)
            if s1 is None:
                continue
            for e2, a2, b2 in segs[i + 1:]:
                if e1 == e2:
                    continue
                s2 = _axis_seg(a2, b2)
                if s2 is None:
                    continue
                o1, c1, lo1, hi1 = s1
                o2, c2, lo2, hi2 = s2
                if o1 == o2 and abs(c1 - c2) < 0.5:
                    length = min(hi1, hi2) - max(lo1, lo2)
                    if length > 1.0:
                        overlaps.append({"band": band, "edges": sorted((e1, e2)),
                                         "length": round(length, 1),
                                         "at": round(c1, 1)})
                elif o1 != o2:
                    if o1 == "h":
                        x, y = c2, c1
                        xlo, xhi, ylo, yhi = lo1, hi1, lo2, hi2
                    else:
                        x, y = c1, c2
                        xlo, xhi, ylo, yhi = lo2, hi2, lo1, hi1
                    if xlo + 1.0 < x < xhi - 1.0 and ylo + 1.0 < y < yhi - 1.0:
                        crossings.append({"band": band, "edges": sorted((e1, e2)),
                                          "x": round(x, 1), "y": round(y, 1)})
    return {"overlaps": overlaps, "crossings": crossings}


def audit(route: dict, lay: dict, plan: dict, reverse: bool = False,
          margin: float = 28.0) -> dict:
    """审计已生成的页级路由：正交、不穿页内节点、标签在页内、connector 成对。"""
    violations: list[str] = []
    nodes = {n["id"]: n for n in lay.get("nodes") or []}
    vis = _visible_bands(plan)
    segments = 0
    for eid, info in (route.get("routes") or {}).items():
        for seg in info.get("segments") or []:
            pts = seg.get("points") or []
            band = seg.get("band")
            boxes = _node_boxes(nodes, vis[band]["members"])
            for p0, p1 in zip(pts, pts[1:]):
                segments += 1
                if abs(p0["x"] - p1["x"]) > 0.5 and abs(p0["y"] - p1["y"]) > 0.5:
                    violations.append(f"ROUTE_PAGE_NOT_ORTHOGONAL(edge={eid})")
                if any(_seg_hits_rect(p0, p1, b) for b in boxes):
                    violations.append(f"ROUTE_PAGE_PENETRATION(edge={eid},band={band})")
        lab = info.get("label")
        if lab:
            x, y, w, h = lab["box"]
            band = lab.get("band")
            ty = 0.0
            if isinstance(band, int) and band < len(plan.get("bands") or []):
                top = plan["bands"][band][0] - plan["pad"]
                ty = plan["header"] + plan["pad"] - (top + margin)
            if x < 0 or x + w > plan["width"] or y + ty < 0 or y + h + ty > plan["page_h"]:
                violations.append(f"ROUTE_PAGE_LABEL_OUTSIDE(edge={eid})")
            if band in vis:
                for b in _node_boxes(nodes, vis[band]["members"]):
                    if (min(x + w, b[2] + margin) - max(x, b[0] + margin) > 1
                            and min(y + h, b[3] + margin) - max(y, b[1] + margin) > 1):
                        violations.append(f"ROUTE_PAGE_LABEL_NODE(edge={eid})")
    conflicts = _route_conflicts(route)
    # S120：页级片段 vs 外来组框、页级标签 vs 其他片段/标签。
    group_list = list(lay.get("groups") or [])
    edge_by_id = {e["id"]: e for e in (lay.get("edges") or [])}
    group_crossings: list[dict] = []
    seen_group: set[tuple[str, str]] = set()
    for eid, info in (route.get("routes") or {}).items():
        me = edge_by_id.get(eid) or {}
        own = _own_group_ids(group_list, {
            (me.get("from") or {}).get("node"),
            (me.get("to") or {}).get("node"),
        })
        for seg in info.get("segments") or []:
            for p0, p1 in zip(seg.get("points") or [],
                              (seg.get("points") or [])[1:]):
                for g in group_list:
                    if g["id"] in own:
                        continue
                    box = (g["x"], g["y"], g["x"] + g["width"],
                           g["y"] + g["height"])
                    if _seg_hits_rect(p0, p1, box):
                        key = (eid, g["id"])
                        if key not in seen_group:
                            seen_group.add(key)
                            group_crossings.append(
                                {"edge": eid, "group": g["id"]})
    for item in group_crossings:
        violations.append(
            f"ROUTE_PAGE_GROUP_CROSS(edge={item['edge']},group={item['group']})")

    label_collisions: list[dict] = []
    label_overlaps: list[dict] = []
    labels = [info["label"] for info in (route.get("routes") or {}).values()
              if info.get("label")]
    for lab in labels:
        band = lab.get("band")
        x, y, w, h = lab["box"]
        box = (x, y, x + w, y + h)
        for eid, info in (route.get("routes") or {}).items():
            if eid == lab.get("edge"):
                continue
            for seg in info.get("segments") or []:
                if seg.get("band") != band:
                    continue
                pts = [{"x": p["x"] + margin, "y": p["y"] + margin}
                       for p in seg.get("points") or []]
                if any(_seg_hits_rect(p0, p1, box) for p0, p1 in zip(pts, pts[1:])):
                    label_collisions.append({"edge": lab.get("edge"),
                                             "other": eid})
    for item in label_collisions:
        violations.append(
            f"ROUTE_PAGE_LABEL_ROUTE(edge={item['edge']},other={item['other']})")
    for i, a in enumerate(labels):
        ax, ay, aw, ah = a["box"]
        for b in labels[i + 1:]:
            bx, by, bw, bh = b["box"]
            if (min(ax + aw, bx + bw) - max(ax, bx) > 1
                    and min(ay + ah, by + bh) - max(ay, by) > 1):
                label_overlaps.append({"edge": a.get("edge"),
                                       "other": b.get("edge")})
    for item in label_overlaps:
        violations.append(
            f"ROUTE_PAGE_LABEL_OVERLAP(edge={item['edge']},other={item['other']})")

    for item in conflicts["overlaps"]:
        a, b = item["edges"]
        violations.append(
            f"ROUTE_PAGE_OVERLAP(edges={a},{b},band={item['band']},"
            f"length={item['length']})")
    for item in conflicts["crossings"]:
        a, b = item["edges"]
        violations.append(
            f"ROUTE_PAGE_CROSS(edges={a},{b},band={item['band']},"
            f"x={item['x']},y={item['y']})")
    by_conn: dict[str, set[tuple[int, str]]] = {}
    for (page, _eid, direction), mark in (route.get("marks") or {}).items():
        by_conn.setdefault(mark["connector"], set()).add((page, direction))
    for conn, items in by_conn.items():
        pages = {page for page, direction in items if direction == "out"}
        pages_in = {page for page, direction in items if direction == "in"}
        if not pages or not pages_in:
            violations.append(f"ROUTE_PAGE_CONNECTOR_UNPAIRED(connector={conn})")
        elif len(pages) != len(pages_in):
            violations.append(f"ROUTE_PAGE_CONNECTOR_COUNT(connector={conn})")
    return {"ok": not violations, "violations": violations,
            "edges": len(route.get("routes") or {}),
            "segments": segments,
            "route_overlaps": len(conflicts["overlaps"]),
            "route_crossings": len(conflicts["crossings"]),
            "route_group_crossings": len(group_crossings),
            "route_label_collisions": len(label_collisions),
            "route_label_overlaps": len(label_overlaps),
            "overlaps": conflicts["overlaps"][:10],
            "crossings": conflicts["crossings"][:10],
            "group_crossings": group_crossings[:10],
            "label_collisions": label_collisions[:10],
            "label_overlaps": label_overlaps[:10],
            "labels": sum(1 for r in (route.get("routes") or {}).values()
                          if r.get("label")),
            "connectors": len(by_conn)}


def plan_page_routes(lay: dict, plan: dict, reverse: bool = False,
                     margin: float = 28.0,
                     measurer=None, explain: bool = False,
                     lane_min: float | None = None) -> dict | None:
    """返回 {edges, fragments, marks, routes}；不适用时返回 None。

    B3c 起同一页边界可有多条边，每条边分配独立外侧车道；带标签的边在
    源页（放不下则目标页）画页级标签。仍不处理：横向分页、一条边跨多个
    边界。分组框按“边两端自己的组及祖先组可出，其他组框是硬障碍”参与
    车道选路；遇到不适用情况保持旧裁剪，不静默改图。

    explain=True 时不适用返回 {"ok": False, "reason": ...}，供 CLI 说明
    为什么回落；默认仍返回 None，保持旧调用方语义。没有不穿节点的
    外侧车道在 explain 模式下同样是回落（reason=no_lane），而不是硬错：
    页高/泳道标题列会压缩可用车道，硬错会把一张本来能分页的图变成失败。
    """
    def _none(reason: str):
        return {"ok": False, "reason": reason} if explain else None

    bands = plan.get("bands") or []
    if len(bands) < 2 or not lay.get("edges"):
        return _none("single_page_or_no_edges")
    nodes = {n["id"]: n for n in lay.get("nodes") or []}
    groups = list(lay.get("groups") or [])
    vis = _visible_bands(plan)
    lanes = _lane_candidates(nodes)
    if lane_min is not None:
        lanes = [v for v in lanes if v >= lane_min]
    if not lanes:
        return _none("no_nodes")

    # B3c：同一页边界可有多条边；B3d：单调边可跨多个连续边界。
    edge_specs: list[tuple[dict, list[int]]] = []
    for e in lay["edges"]:
        pts = e.get("points") or []
        if len(pts) < 2:
            continue
        crossed: list[int] = []
        for i in range(len(bands) - 1):
            boundary = vis[i]["bottom"]
            if any(min(p0["y"], p1["y"]) < boundary < max(p0["y"], p1["y"])
                   for p0, p1 in zip(pts, pts[1:])):
                crossed.append(i)
        if not crossed:
            continue
        if len(crossed) > 1:
            ys = [p["y"] for p in pts]
            mono = (all(a <= b for a, b in zip(ys, ys[1:]))
                    or all(a >= b for a, b in zip(ys, ys[1:])))
            if not mono:
                return _none("edge_not_monotonic")
            if crossed != list(range(crossed[0], crossed[-1] + 1)):
                return _none("edge_not_consecutive")
        edge_specs.append((e, crossed))
    if not edge_specs:
        return _none("no_cross_page_edge")
    edge_specs.sort(key=lambda s: (s[1][0], s[0]["id"]))
    lanes = _lane_candidates(nodes, len(edge_specs))
    lanes = [lane for lane in lanes if lane + margin >= 12.0]
    if lane_min is not None:
        lanes = [lane for lane in lanes if lane >= lane_min]
    if not lanes:
        return _none("no_lane")

    # 预计算每条边的源/目标带与带内序号：源带/目标带内按端点 x 排序，
    # 用来错开水平逃逸/进入高度，避免同一页底的多条边叠成一条线。
    edge_info: list[dict] = []
    for e, crossed in edge_specs:
        pts = e["points"]
        start, end = pts[0], pts[-1]
        down = start["y"] <= end["y"]
        first, last = crossed[0], crossed[-1]
        src_band = first if down else last + 1
        tgt_band = last + 1 if down else first
        if src_band not in (first, last + 1) or tgt_band not in (first, last + 1):
            return _none("edge_not_adjacent")
        edge_info.append({"id": e["id"], "e": e, "crossed": crossed,
                          "start": start, "end": end, "down": down,
                          "src_band": src_band, "tgt_band": tgt_band})
    src_rank: dict[str, int] = {}
    tgt_rank: dict[str, int] = {}
    for band in sorted({x["src_band"] for x in edge_info}):
        group = sorted((x for x in edge_info if x["src_band"] == band),
                       key=lambda x: (x["start"]["x"], x["id"]))
        for i, item in enumerate(group):
            src_rank[item["id"]] = i
    for band in sorted({x["tgt_band"] for x in edge_info}):
        group = sorted((x for x in edge_info if x["tgt_band"] == band),
                       key=lambda x: (x["end"]["x"], x["id"]))
        for i, item in enumerate(group):
            tgt_rank[item["id"]] = i

    fragments: list[list[str]] = [[] for _ in bands]
    marks: dict[tuple[int, str], dict] = {}
    routes: dict[str, dict] = {}
    labels: dict[tuple[int, str], dict] = {}
    label_boxes: dict[int, list[tuple]] = {i: [] for i in range(len(bands))}
    used_lanes: set[float] = set()

    for conn_no, info in enumerate(edge_info, 1):
        e = info["e"]
        crossed = info["crossed"]
        pts = e["points"]
        start, end = info["start"], info["end"]
        start_side = _port_side(lay, e.get("from") or {})
        end_side = _port_side(lay, e.get("to") or {})
        down = info["down"]
        src_band, tgt_band = info["src_band"], info["tgt_band"]
        src_exit = vis[src_band]["bottom"] if down else vis[src_band]["top"]
        tgt_entry = vis[tgt_band]["top"] if down else vis[tgt_band]["bottom"]
        # 与页边界至少留 8px 给端口/箭头；空间不足时退化为不偏移。
        src_gap = abs(src_exit - start["y"])
        tgt_gap = abs(end["y"] - tgt_entry)
        src_off = min(src_rank[e["id"]] * 8.0, max(0.0, src_gap - 8.0))
        tgt_off = min(tgt_rank[e["id"]] * 8.0, max(0.0, tgt_gap))
        escape_y = src_exit - src_off if down else src_exit + src_off
        entry_y = tgt_entry + tgt_off if down else tgt_entry - tgt_off
        own = _own_group_ids(groups, {
            (e.get("from") or {}).get("node"),
            (e.get("to") or {}).get("node"),
        })
        lo_band, hi_band = min(src_band, tgt_band), max(src_band, tgt_band)
        boxes_by_band = {
            b: _obstacle_boxes(nodes, vis[b]["members"], groups, own)
            for b in range(lo_band, hi_band + 1)
        }

        best = None
        for lane in lanes:
            key = round(lane, 4)
            if key in used_lanes:
                continue
            src_pts = _route_points(start, start_side, lane, escape_y, src_exit)
            tgt_pts = _target_points(tgt_entry, entry_y, end, end_side, lane)
            mids = []
            for b in range(lo_band + 1, hi_band):
                mids.append((b, [{"x": lane, "y": vis[b]["top"]},
                                 {"x": lane, "y": vis[b]["bottom"]}]))
            hits = _collisions(src_pts, boxes_by_band[src_band])
            hits += _collisions(tgt_pts, boxes_by_band[tgt_band])
            length = _length(src_pts) + _length(tgt_pts)
            bends = len(src_pts) + len(tgt_pts)
            for b, mid in mids:
                hits += _collisions(mid, boxes_by_band[b])
                length += _length(mid)
                bends += len(mid)
            score = (hits, 0.0 if lane >= 0 else 500.0, length, bends, lane)
            if best is None or score < best[0]:
                best = (score, lane, src_pts, tgt_pts, mids)
        if best is None or best[0][0] > 0:
            # 没有不穿节点的外侧车道不是“图坏了”，而是页级重路由不适用：
            # 回落旧裁剪仍能出可打印的页，不能把整张图变成硬错。
            if explain:
                return {"ok": False, "reason": "no_lane", "edge": e["id"]}
            boundary = vis[first]["bottom"]
            raise KitError(
                "ROUTE_PAGE_NO_LANE",
                f"边 {e['id']} 在页边界 y={boundary:.1f} 找不到不穿节点的正交车道",
                "把页高调大、拆开节点，或关闭 --page-route 保持旧裁剪")
        _, lane, src_pts, tgt_pts, mids = best
        used_lanes.add(round(lane, 4))
        connector = f"P{conn_no}"
        routes[e["id"]] = {
            "lane": lane, "source_band": src_band, "target_band": tgt_band,
            "source_exit": src_exit, "target_entry": tgt_entry,
            "connector": connector, "boundaries": crossed,
            "segments": ([{"direction": "out", "band": src_band, "points": src_pts}]
                         + [{"direction": "through", "band": b, "points": mid}
                            for b, mid in mids]
                         + [{"direction": "in", "band": tgt_band, "points": tgt_pts}]),
        }

        def _pno(band: int) -> int:
            return len(bands) - band if reverse else band + 1

        for i in crossed:
            if down:
                out_band, out_y = i, vis[i]["bottom"]
                in_band, in_y = i + 1, vis[i + 1]["top"]
            else:
                out_band, out_y = i + 1, vis[i + 1]["top"]
                in_band, in_y = i, vis[i]["bottom"]
            out_page, in_page = _pno(out_band), _pno(in_band)
            marks[(out_page, e["id"], "out")] = {
                "edge": e["id"], "direction": "out", "page": in_page,
                "connector": connector, "x": lane, "y": out_y,
            }
            marks[(in_page, e["id"], "in")] = {
                "edge": e["id"], "direction": "in", "page": out_page,
                "connector": connector, "x": lane, "y": in_y,
            }

        def _svg(points: list[dict], direction: str, arrow: bool) -> str:
            text = " ".join(f'{p["x"] + margin:.1f},{p["y"] + margin:.1f}'
                            for p in points)
            attrs = (f'data-edge="{e["id"]}" data-page-route="{direction}" '
                     f'data-connector="{connector}"')
            mark = ' marker-end="url(#arrow)"' if arrow else ""
            return (f'<polyline {attrs} points="{text}" fill="none" '
                    f'stroke="#333" stroke-width="1.2"{mark}/>')

        fragments[src_band].append(_svg(src_pts, "out", False))
        for b, mid in mids:
            fragments[b].append(_svg(mid, "through", False))
        fragments[tgt_band].append(_svg(tgt_pts, "in", True))

        if e.get("label") and measurer is not None:
            label_band = src_band
            src_nodes = _node_dicts(nodes, vis[src_band]["members"])
            got = place(src_pts, str(e["label"]), measurer, src_nodes, [],
                        label_boxes[src_band], groups)
            x0, y0, x1, y1 = got["box"]
            top, bottom = vis[src_band]["top"], vis[src_band]["bottom"]
            if y0 < top or y1 > bottom:
                # 源页放不下时退到目标页；两边都放不下仍保留源页，后续门禁可查。
                tgt_nodes = _node_dicts(nodes, vis[tgt_band]["members"])
                alt = place(tgt_pts, str(e["label"]), measurer, tgt_nodes, [],
                            label_boxes[tgt_band], groups)
                ax0, ay0, ax1, ay1 = alt["box"]
                if ay0 >= vis[tgt_band]["top"] and ay1 <= vis[tgt_band]["bottom"]:
                    got = alt
                    x0, y0, x1, y1 = ax0, ay0, ax1, ay1
                    label_band = tgt_band
            # 边界附近两条水平段都可能把标签放到页带外；退到目标页也可能
            # 仍差几像素。页级标签是后放的，允许在带内上下夹取，不能画到
            # 页眉/页脚之外（S123：容器组 + 页级路由的 e2 曾落到 y=254）。
            top, bottom = vis[label_band]["top"], vis[label_band]["bottom"]
            dy = 0.0
            if y0 < top + 4.0:
                dy = top + 4.0 - y0
            elif y1 > bottom - 4.0:
                dy = bottom - 4.0 - y1
            if dy:
                got = {**got, "y": got["y"] + dy}
                y0, y1 = y0 + dy, y1 + dy
            label_boxes[label_band].append((x0, y0, x1, y1))
            label = (f'<text data-edge-label="{escape(e["id"])}" '
                     f'data-page-route-label="1" '
                     f'x="{got["x"] + margin:.1f}" y="{got["y"] + margin:.1f}" '
                     f'text-anchor="{got["anchor"]}" font-size="11" fill="#555">'
                     f'{escape(str(e["label"]))}</text>')
            fragments[label_band].append(label)
            label_page = len(bands) - label_band if reverse else label_band + 1
            labels[(label_page, e["id"])] = {
                "edge": e["id"],
                "text": str(e["label"]),
                "x": round(got["x"] + margin, 1),
                "y": round(got["y"] + margin, 1),
                "anchor": got["anchor"],
                "box": [round(x0 + margin, 1), round(y0 + margin, 1),
                        round(x1 - x0, 1), round(y1 - y0, 1)],
                "band": label_band,
            }
            routes[e["id"]]["label"] = labels[(label_page, e["id"])]

    return {"edges": sorted(routes), "fragments": fragments,
            "marks": marks, "routes": routes, "labels": labels}


# ---- S89：横向分栏（--page-width）的页级路由 ----
#
# 纵向路由把“页推进轴”当 y、把“车道轴”当 x。横向分栏只需把两个轴对调：
# 先把布局/页带转置成纵向形态，复用同一套选道/避障/标签逻辑，再把结果转
# 回真实坐标。这样多边独立车道、标签夹取、组框障碍和回落原因都与纵向一致。

_SIDE_SWAP = {"top": "left", "left": "top", "bottom": "right", "right": "bottom"}


def _transpose_lay(lay: dict) -> dict:
    """把 x/y 对调，得到可供纵向路由使用的临时布局（不修改原对象）。"""
    nodes = []
    for n in lay.get("nodes") or []:
        nn = dict(n)
        nn["x"], nn["y"] = n["y"], n["x"]
        nn["width"], nn["height"] = n["height"], n["width"]
        nn["ports"] = [
            {**p, "x": p.get("y", 0.0), "y": p.get("x", 0.0),
             "side": _SIDE_SWAP.get(p.get("side"), p.get("side"))}
            for p in n.get("ports") or []
        ]
        nodes.append(nn)
    edges = []
    for e in lay.get("edges") or []:
        ee = dict(e)
        ee["points"] = [{"x": p["y"], "y": p["x"]}
                        for p in e.get("points") or []]
        edges.append(ee)
    groups = []
    for g in lay.get("groups") or []:
        gg = dict(g)
        gg["x"], gg["y"] = g["y"], g["x"]
        gg["width"], gg["height"] = g["height"], g["width"]
        groups.append(gg)
    return {**lay, "nodes": nodes, "edges": edges, "groups": groups}


def _transpose_plan(plan: dict) -> dict:
    """列分页计划 → 纵向计划；页宽/页高在检查里也对调。"""
    return {
        "bands": list(plan.get("bands") or []),
        "pad": plan["pad"],
        "content_h": plan["content_w"],
        "width": plan.get("page_h", 0),
        "page_h": plan.get("page_w", 0),
        "header": plan["header"],
    }


def _swap_points(points: list[dict]) -> list[dict]:
    return [{"x": p["y"], "y": p["x"]} for p in points]


def _swap_box(box: list[float]) -> list[float]:
    """文本盒换轴：位置对调，宽高保持文字本身的尺寸。"""
    return [box[1], box[0], box[2], box[3]]


def _fragment_svg(edge_id: str, points: list[dict], direction: str,
                  connector: str, margin: float, arrow: bool) -> str:
    text = " ".join(f'{p["x"] + margin:.1f},{p["y"] + margin:.1f}'
                    for p in points)
    attrs = (f'data-edge="{escape(edge_id)}" data-page-route="{direction}" '
             f'data-connector="{escape(connector)}"')
    mark = ' marker-end="url(#arrow)"' if arrow else ""
    return (f'<polyline {attrs} points="{text}" fill="none" '
            f'stroke="#333" stroke-width="1.2"{mark}/>')


def _map_route_back(route: dict, plan: dict, margin: float,
                    reverse: bool = False, ty: float = 0.0) -> dict:
    """把转置空间的路由结果转回真实坐标，并重建每页片段。

    页级标签先按所在栏夹进页内（横向分栏没有额外的页宽可扩），再写回
    route_labels；片段文本仍用布局坐标，由页的 route_transform 平移。
    """
    bands = len(plan["bands"])
    page_w, page_h = plan["page_w"], plan["page_h"]
    header, footer, pad = plan["header"], plan["footer"], plan["pad"]
    fragments: list[list[str]] = [[] for _ in range(bands)]
    routes: dict[str, dict] = {}
    labels: dict[tuple[int, str], dict] = {}

    for eid, info in (route.get("routes") or {}).items():
        segs = []
        for seg in info.get("segments") or []:
            points = _swap_points(seg.get("points") or [])
            segs.append({**seg, "points": points})
            fragments[seg["band"]].append(
                _fragment_svg(eid, points, seg["direction"],
                              info["connector"], margin,
                              seg["direction"] == "in"))
        item = {**info, "segments": segs}
        lab = info.get("label")
        if lab:
            band = lab["band"]
            box = _swap_box(list(lab["box"]))
            tx = -(plan["bands"][band][0] - pad)
            # 页内坐标：布局坐标 + MARGIN + 页平移。
            px0 = box[0] + margin + tx
            py0 = box[1] + ty + margin
            w, h = box[2], box[3]
            dx = 0.0
            if px0 < 4.0:
                dx = 4.0 - px0
            elif px0 + w > page_w - 4.0:
                dx = page_w - 4.0 - (px0 + w)
            dy = 0.0
            if py0 < header + 2.0:
                dy = header + 2.0 - py0
            elif py0 + h > page_h - footer - 2.0:
                dy = page_h - footer - 2.0 - (py0 + h)
            label = {
                **lab,
                "x": lab["y"] + dx,
                "y": lab["x"] + dy,
                "box": [px0 + dx, py0 + dy, w, h],
            }
            item["label"] = label
            page = (bands - band) if reverse else (band + 1)
            labels[(page, eid)] = label
            label_text = str(label.get("text") or "")
            fragments[band].append(
                f'<text data-edge-label="{escape(eid)}" '
                f'data-page-route-label="1" x="{label["x"] + margin:.1f}" '
                f'y="{label["y"] + margin:.1f}" text-anchor="{label["anchor"]}" '
                f'font-size="11" fill="#555">{escape(label_text)}</text>')
        routes[eid] = item

    marks = {}
    for (page, eid, direction), mark in (route.get("marks") or {}).items():
        marks[(page, eid, direction)] = {
            **mark, "x": mark["y"], "y": mark["x"],
        }
    return {"edges": route.get("edges") or [], "fragments": fragments,
            "marks": marks, "routes": routes, "labels": labels}


def plan_column_routes(lay: dict, plan: dict, reverse: bool = False,
                       margin: float = 28.0, measurer=None,
                       explain: bool = False) -> dict | None:
    """横向分栏的页级路由：转置后复用纵向选道，再转回真实坐标。

    只允许车道落在页内（转置后 x>=0）；最下方车道超出页高时抬高页高，页
    顶不额外平移，避免改变节点坐标。
    """
    t_lay = _transpose_lay(lay)
    t_plan = _transpose_plan(plan)
    got = plan_page_routes(t_lay, t_plan, reverse=reverse, margin=margin,
                           measurer=measurer, explain=True,
                           lane_min=0.0)
    if not got or not got.get("ok", True):
        if explain:
            return got or {"ok": False, "reason": "no_lane"}
        return None
    max_lane = max((r.get("lane", 0.0) for r in got["routes"].values()),
                   default=0.0)
    # 向下车道要留出页脚和标记圆点；页高只增不减，节点坐标不变。
    needed_h = max_lane + margin + 40.0
    if needed_h > plan["page_h"]:
        plan["page_h"] = int(needed_h)
        t_plan["width"] = plan["page_h"]
    audit_result = audit(got, t_lay, t_plan, reverse=reverse, margin=margin)
    mapped = _map_route_back(got, plan, margin, reverse=reverse,
                             ty=plan.get("ty", 0.0))
    mapped["audit"] = audit_result
    return mapped
