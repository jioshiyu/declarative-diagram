"""渲染层：scene → SVG；单页与分页共用同一 scene builder。"""
from __future__ import annotations

from xml.sax.saxutils import escape

from . import pageroute
from .measure import Measurer
from .pagination import paginate_columns as paginate_columns_impl
from .pagination import paginate_layout, plan_columns, plan_layout
from .scene import MARGIN, build_flow_scene, chrome, emit_flow_svg


def _body(lay: dict, measurer: Measurer,
          label_out: list[dict] | None = None,
          skip_edges: set[str] | None = None) -> list[str]:
    """兼容分页调用：返回 scene 的 body_parts，不在这里另算几何。"""
    return build_flow_scene(lay, measurer, label_out, skip_edges)["body_parts"]


def _defs() -> str:
    return chrome()["defs"]


def render(lay: dict, measurer: Measurer) -> str:
    return emit_flow_svg(build_flow_scene(lay, measurer))

def _pagination_units(lay: dict) -> list[dict]:
    """分组框是分页不可切单元；未入组的节点各成一个单元。

    组框含 24px 标题带，页边界若按成员节点顶部切，组标题会被切到上一页。
    因此组框整体作为单元，成员 id 全部记入该页的 node_ids。
    """
    units: list[dict] = []
    grouped: set[str] = set()
    for g in lay.get("groups") or []:
        ids = list(g.get("nodes") or [])
        grouped.update(ids)
        units.append({"x": g["x"], "y": g["y"], "width": g["width"], "height": g["height"],
                      "ids": ids, "group_ids": [g["id"]]})
    for n in lay["nodes"]:
        if n["id"] in grouped:
            continue
        units.append({"x": n["x"], "y": n["y"], "width": n["width"], "height": n["height"],
                      "ids": [n["id"]]})
    return units


def _lane_header_parts(lanes: list[dict], plan: dict) -> list[str]:
    """纵向泳道分页的重复标题带；按 depth 每层一条，TB 从顶、BT 从底排。"""
    out = []
    side = plan.get("lane_side")
    tiers = int(plan.get("lane_tiers") or 1)
    base = float(plan.get("lane_band_y") or 30.0)
    for lane in lanes:
        x = lane["x"] + MARGIN
        w = lane["width"]
        offset = float(lane.get("header_offset") or 0.0)
        y = (base + (tiers - 1) * 30.0 - offset if side == "bottom"
             else base + offset)
        out.append(f'<rect data-lane-header="{escape(str(lane["id"]))}" x="{x:.1f}" y="{y:.1f}" '
                   f'width="{w:.1f}" height="30" fill="#e9eff8" '
                   f'stroke="#b7c5d8" stroke-width="1"/>')
        out.append(f'<text data-lane-label="{escape(str(lane["id"]))}" x="{x + 10:.1f}" y="{y + 19:.1f}" '
                   f'font-size="12" fill="#33475f">{escape(str(lane["label"]))}</text>')
    return out


def _lane_column_parts(lanes: list[dict], ty: float,
                       measurer: Measurer, page_w: float,
                       plan: dict) -> list[str]:
    """横向泳道分栏的重复标题列；按 depth 每层一列，LR 从左、RL 从右排。"""
    out = []
    side = plan.get("lane_side")
    for lane in lanes:
        offset = float(lane.get("header_offset") or 0.0)
        lane_x = (offset if side == "left" else page_w - 50.0 - offset)
        y = lane["y"] + ty + MARGIN
        h = lane["height"]
        out.append(f'<rect data-lane-header="{escape(str(lane["id"]))}" x="{lane_x:.1f}" '
                   f'y="{y:.1f}" width="50" height="{h:.1f}" fill="#e9eff8" '
                   f'stroke="#b7c5d8" stroke-width="1"/>')
        label = str(lane["label"])
        max_lines = max(1, min(4, int((h - 8.0) // 12)))
        lines = measurer.wrap_capped(label, 42, 11, max_lines)
        top = y + h / 2 - (len(lines) - 1) * 6 + 4
        spans = "".join(
            f'<tspan x="{lane_x + 4:.1f}" dy="{0 if i == 0 else 12}">{escape(line)}</tspan>'
            for i, line in enumerate(lines))
        out.append(f'<text data-lane-label="{escape(str(lane["id"]))}" x="{lane_x + 4:.1f}" '
                   f'y="{top:.1f}" font-size="11" fill="#33475f">{spans}</text>')
    return out


def paginate(lay: dict, measurer: Measurer, page_height: float,
             title: str = "", reverse: bool = False,
             break_before_group: bool = False,
             break_before: set[str] | None = None,
             optimize_breaks: bool = False,
             page_route: bool = False,
             status_out: dict | None = None) -> list[dict]:
    """按节点/分组框纵向分带，不切节点或组框；跨页边由每页 clipPath 裁剪续接。

    page_route=True 时启用 B2 页级正交桩：只处理每个边界仅一条跨页边的
    简单情形；不适用时保持旧裁剪。默认关闭，避免改变既有图。
    泳道图（TB）在每页页眉重复一条泳道标题带，正文从标题带下方开始。
    """
    lanes = lay.get("lanes") or []
    lane_side = lanes[0].get("header_side") if lanes else None
    lane_tiers = max([int(x.get("depth") or 0) for x in lanes] + [0]) + 1 if lanes else 1
    units = _pagination_units(lay)
    plan = plan_layout(lay, page_height, units, break_before_group,
                       break_before, optimize_breaks, lane_header=lane_side,
                       lane_tiers=lane_tiers)
    route = None
    status = {"requested": bool(page_route), "applied": False, "reason": None}
    if page_route:
        route = pageroute.plan_page_routes(lay, plan, reverse=reverse,
                                           margin=MARGIN, measurer=measurer,
                                           explain=True)
        if route and not route.get("ok", True):
            status["reason"] = route.get("reason")
            route = None
        elif route:
            status["applied"] = True
            # 多边路由可能把车道推到原图右侧之外；页宽必须容纳最右车道，
            # 否则续接标记会被 clamp 回页内，和桩端点对不上。
            right = max((r["lane"] for r in route["routes"].values()), default=0.0)
            plan["width"] = int(max(plan["width"], right + MARGIN + 12.0))
            status["audit"] = pageroute.audit(route, lay, plan, reverse=reverse,
                                              margin=MARGIN)
    if status_out is not None:
        status_out.update(status)
    labels: list[dict] = []
    base = build_flow_scene(lay, measurer, labels,
                            skip_edges=set(route["edges"]) if route else None,
                            include_lane_headers=not lanes)
    body = base["body_parts"]
    return paginate_layout(lay, page_height, body, units, title, _defs(),
                           reverse=reverse,
                           break_before_group=break_before_group, labels=labels,
                           break_before=break_before,
                           optimize_breaks=optimize_breaks, plan=plan,
                           page_routes=route["fragments"] if route else None,
                           route_marks=route["marks"] if route else None,
                           route_labels=route.get("labels") if route else None,
                           extra_header_parts=(_lane_header_parts(
                               lanes, plan) if lanes else None),
                           base_scene=base)


def paginate_columns(lay: dict, measurer: Measurer, page_width: float,
                     title: str = "", reverse: bool = False,
                     break_before: set[str] | None = None,
                     break_before_group: bool = False,
                     optimize_breaks: bool = False,
                     page_route: bool = False,
                     status_out: dict | None = None) -> list[dict]:
    """按节点/分组框横向分栏，不切单元；页高由整图高度决定。

    page_route=True 时启用 S89 页级正交桩：跨栏边在源页/目标页各出 24px
    端口桩，沿页外侧车道过边界；不适用时保持旧裁剪，并给出回落原因。
    LR 泳道在每页左侧重复一条 30px 的泳道标题列。
    """
    lanes = lay.get("lanes") or []
    lane_side = lanes[0].get("header_side") if lanes else None
    lane_tiers = max([int(x.get("depth") or 0) for x in lanes] + [0]) + 1 if lanes else 1
    units = _pagination_units(lay)
    plan = plan_columns(lay, page_width, units, break_before,
                        break_before_group, optimize_breaks,
                        lane_header=lane_side, lane_tiers=lane_tiers)
    route = None
    status = {"requested": bool(page_route), "applied": False, "reason": None}
    if page_route:
        route = pageroute.plan_column_routes(lay, plan, reverse=reverse,
                                             margin=MARGIN, measurer=measurer,
                                             explain=True)
        if route and not route.get("ok", True):
            status["reason"] = route.get("reason")
            route = None
        elif route:
            status["applied"] = True
            status["audit"] = route.get("audit")
            plan["page_h"] = int(plan["page_h"])
    if status_out is not None:
        status_out.update(status)
    labels: list[dict] = []
    base = build_flow_scene(lay, measurer, labels,
                            skip_edges=set(route["edges"]) if route else None,
                            include_lane_headers=not lanes)
    body = base["body_parts"]
    return paginate_columns_impl(lay, page_width, body, units, title, _defs(),
                                 reverse=reverse, labels=labels,
                                 break_before=break_before,
                                 break_before_group=break_before_group,
                                 optimize_breaks=optimize_breaks,
                                 base_scene=base, plan=plan,
                                 page_routes=route["fragments"] if route else None,
                                 route_marks=route["marks"] if route else None,
                                 route_labels=route.get("labels") if route else None,
                                 lane_header=lane_side,
                                 extra_header_parts=(_lane_column_parts(
                                     lanes, plan["ty"], measurer,
                                     page_width, plan) if lanes else None))
