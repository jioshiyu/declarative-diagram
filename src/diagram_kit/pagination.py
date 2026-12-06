"""分页：把已布局图按纵向单元分带，不切单元；跨页边打续接标记。

流程与 ER 的分页共用本模块：调用方提供“单元”（节点，或实体+属性环的
纵向簇）和已画好的 body 片段，分页只做裁剪、平移和页眉页脚。
"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

from . import scene as scene_mod

MARGIN = 28.0


def _offpage_points(cx: float, cy: float, arrow: str,
                    width: float = 20.0, height: float = 14.0) -> str:
    """off-page connector 的五边形：尖端沿流向，底面留在页内。"""
    hw, hh = width / 2, height / 2
    if arrow == "down":
        pts = [(cx - hw, cy - hh), (cx + hw, cy - hh),
               (cx + hw, cy + hh - 4), (cx, cy + hh), (cx - hw, cy + hh - 4)]
    elif arrow == "up":
        pts = [(cx - hw, cy + hh), (cx + hw, cy + hh),
               (cx + hw, cy - hh + 4), (cx, cy - hh), (cx - hw, cy - hh + 4)]
    elif arrow == "right":
        pts = [(cx - hw, cy - hh), (cx + hw - 4, cy - hh),
               (cx + hw, cy), (cx + hw - 4, cy + hh), (cx - hw, cy + hh)]
    else:
        pts = [(cx + hw, cy - hh), (cx - hw + 4, cy - hh),
               (cx - hw, cy), (cx - hw + 4, cy + hh), (cx + hw, cy + hh)]
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def _offpage_svg(cx: float, cy: float, arrow: str) -> str:
    return (f'<polygon data-marker="offpage" points="{_offpage_points(cx, cy, arrow)}" '
            f'fill="#fff" stroke="#9a5b13" stroke-width="1.2"/>')


def _marker_box(x: float, y: float, anchor: str, width: float = 30.0) -> tuple:
    x0 = x if anchor == "start" else x - width
    return (x0, y - 8.0, x0 + width, y + 2.0)


def _overlaps(a: tuple, b: tuple, pad: float = 1.0) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or
                a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _marker_x_candidates(px: float, boxes: list[tuple], width: float) -> list[float]:
    """续接标记压在节点上时，沿页边界尝试的 x：页边与每个节点左右两侧。"""
    cands = {12.0, width - 12.0}
    for b in boxes:
        cands.add(b[0] - 12.0)
        cands.add(b[2] + 12.0)
    clamped = {min(max(x, 12.0), width - 12.0) for x in cands}
    return sorted(clamped, key=lambda x: (abs(x - px), x))


def _clamp_edge_labels(fragments: list[str], labels: list[dict],
                       translate: float, clip_top: float,
                       clip_bottom: float) -> list[str]:
    """边标签卡在页边界时整体夹进本页，避免只露出半个字。

    只处理离本页内容带不远的标签；整块在页外的标签交给 clipPath 隐藏。
    """
    if not labels:
        return fragments
    out = list(fragments)
    for lab in labels:
        box = lab.get("box")
        if not box:
            continue
        y0 = translate + box[1] + MARGIN
        y1 = translate + box[3] + MARGIN
        if y1 < clip_top - 12.0 or y0 > clip_bottom + 12.0:
            continue
        if y0 >= clip_top - 0.5 and y1 <= clip_bottom + 0.5:
            continue
        if y1 - y0 > clip_bottom - clip_top:
            continue
        shift = 0.0
        if y0 < clip_top:
            shift = clip_top - y0 + 1.0
        elif y1 > clip_bottom:
            shift = clip_bottom - y1 - 1.0
        if abs(shift) < 0.5:
            continue
        new_y = lab["y"] + shift
        pat = re.compile(r'((?:data-edge-label|data-text-id)="' + re.escape(str(lab["id"])) +
                         r'"[^>]*\by=")(-?[0-9.]+)(")')
        for i, frag in enumerate(out):
            if f'data-edge-label="{lab["id"]}"' in frag or \
                    f'data-text-id="{lab["id"]}"' in frag:
                out[i] = pat.sub(lambda m: m.group(1) + f"{new_y:.1f}" + m.group(3), frag)
                break
    return out


def _clamp_edge_labels_x(fragments: list[str], labels: list[dict],
                         translate: float, clip_left: float,
                         clip_right: float) -> list[str]:
    """横向分页的边标签/基数卡在栏边界时整体夹进本栏。"""
    if not labels:
        return fragments
    out = list(fragments)
    for lab in labels:
        box = lab.get("box")
        if not box:
            continue
        x0 = translate + box[0] + MARGIN
        x1 = translate + box[2] + MARGIN
        if x1 < clip_left - 12.0 or x0 > clip_right + 12.0:
            continue
        if x0 >= clip_left - 0.5 and x1 <= clip_right + 0.5:
            continue
        if x1 - x0 > clip_right - clip_left:
            continue
        shift = 0.0
        if x0 < clip_left:
            shift = clip_left - x0 + 1.0
        elif x1 > clip_right:
            shift = clip_right - x1 - 1.0
        if abs(shift) < 0.5:
            continue
        new_x = lab["x"] + shift
        pat = re.compile(r'((?:data-edge-label|data-text-id)="' + re.escape(str(lab["id"])) +
                         r'"[^>]*\bx=")(-?[0-9.]+)(")')
        for i, frag in enumerate(out):
            if f'data-edge-label="{lab["id"]}"' in frag or \
                    f'data-text-id="{lab["id"]}"' in frag:
                out[i] = pat.sub(lambda m: m.group(1) + f"{new_x:.1f}" + m.group(3), frag)
                break
    return out


def _place_marker_text(px: float, py: float, anchor: str, page_w: float,
                       page_h: float, header: float, footer: float,
                       node_boxes: list[tuple], placed: list[tuple]) -> tuple | None:
    """续接文字不压节点/标题/页脚/其他续接文字；边界在页外时夹回内容边。

    纵向分页的续接点常落在页面内容边界（BT 的顶边尤其容易算出 y=0），
    直接按点偏移会把“续 pN”画到页眉线上；这里按候选位逐个试。
    所有候选都压节点时宁可不写文字（只留圆点），也不把字压进节点里。
    """
    label_w, y_min, y_max = 30.0, header + 12.0, page_h - footer - 4.0
    cands = [(6, 12), (6, -6), (-6, 12), (-6, -6),
             (6, 22), (-6, 22), (6, -18), (-6, -18)]
    for dx, dy in cands:
        y = min(max(py + dy, y_min), y_max)
        x = px + dx
        anc = anchor
        if x + label_w > page_w - 2:
            anc, x = "end", px - 6
        if x - label_w < 2:
            anc, x = "start", px + 6
        box = _marker_box(x, y, anc, label_w)
        if any(_overlaps(box, nb, 2.0) for nb in node_boxes):
            continue
        if any(_overlaps(box, other, 2.0) for other in placed):
            continue
        return x, y, anc, box
    return None



def merge_vertical_units(units: list[dict]) -> list[dict]:
    """合并纵向区间相交的单元，保证任何页边界都不会穿过一个单元。

    这比“按节点顶部切”更强：左右并排但 y 区间相交的两个节点，如果
    各自装不下，旧算法会让一个节点从另一页的顶部露出来；合并后宁可
    抬高页高，也不把一个节点/分组框切成两半。
    """
    units = sorted(units, key=lambda u: (u["y"], u["x"]))
    merged: list[dict] = []
    for u in units:
        if merged and u["y"] <= merged[-1]["y"] + merged[-1]["height"]:
            cur = merged[-1]
            x0, y0 = min(cur["x"], u["x"]), min(cur["y"], u["y"])
            x1 = max(cur["x"] + cur["width"], u["x"] + u["width"])
            y1 = max(cur["y"] + cur["height"], u["y"] + u["height"])
            cur.update({"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
                        "ids": cur.get("ids", []) + u.get("ids", []),
                        "group_ids": cur.get("group_ids", []) + u.get("group_ids", [])})
        else:
            merged.append(dict(u))
    return merged


def merge_horizontal_units(units: list[dict]) -> list[dict]:
    """合并横向区间相交的单元，保证页边界不会从单元中间穿过。"""
    units = sorted(units, key=lambda u: (u["x"], u["y"]))
    merged: list[dict] = []
    for u in units:
        if merged and u["x"] <= merged[-1]["x"] + merged[-1]["width"]:
            cur = merged[-1]
            x0, y0 = min(cur["x"], u["x"]), min(cur["y"], u["y"])
            x1 = max(cur["x"] + cur["width"], u["x"] + u["width"])
            y1 = max(cur["y"] + cur["height"], u["y"] + u["height"])
            cur.update({"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
                        "ids": cur.get("ids", []) + u.get("ids", []),
                        "group_ids": cur.get("group_ids", []) + u.get("group_ids", [])})
        else:
            merged.append(dict(u))
    return merged


def _break_here(unit: dict, break_before: set[str] | None,
                break_before_group: bool) -> bool:
    """单元是否必须从新页开始：显式 pageBreaks 优先，其次“每组断页”。"""
    if break_before:
        if any(nid in break_before for nid in unit.get("ids") or []):
            return True
        if any(gid in break_before for gid in unit.get("group_ids") or []):
            return True
    return bool(break_before_group and unit.get("group_ids"))


def _split_at_breaks(units: list[dict], break_before: set[str] | None) -> list[list[dict]]:
    """按显式断点把单元切成互不跨越的段；段内再交给优化器。"""
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for u in units:
        if cur and _break_here(u, break_before, False):
            chunks.append(cur)
            cur = []
        cur.append(u)
    if cur:
        chunks.append(cur)
    return chunks or [units]


def _page_group_context(members: list[dict], lay: dict,
                        limit: int = 40) -> tuple[list[str], list[str], str]:
    """本页覆盖的分组 id/标签 + 页眉用短文本；嵌套组按出现顺序去重。"""
    by_id = {g["id"]: g for g in lay.get("groups") or []}
    ids: list[str] = []
    for u in members:
        for gid in u.get("group_ids") or []:
            if gid in by_id and gid not in ids:
                ids.append(gid)
    labels = [str(by_id[gid].get("label") or gid) for gid in ids]
    if not labels:
        return ids, labels, ""
    shown = " / ".join(labels[:2])
    if len(labels) > 2:
        shown += f" 等{len(labels)}组"
    text = f"分组：{shown}"
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return ids, labels, text


def _crossings_at(lay: dict, boundary: float, axis: str = "y") -> int:
    """数有多少条边跨过一条水平/垂直页边界；每条边最多算一次。"""
    count = 0
    for e in lay.get("edges") or []:
        pts = e.get("points") or []
        for p0, p1 in zip(pts, pts[1:]):
            a, b = p0[axis], p1[axis]
            if min(a, b) < boundary < max(a, b):
                count += 1
                break
    return count


def _optimize_bands(units: list[dict], content_h: float, lay: dict,
                    axis: str = "y") -> list[tuple[float, float, list[dict], float | None]]:
    """按“页数优先、跨页边数其次”选择断点。

    只在页数不增加的前提下减少跨页边；显式 pageBreaks/group 断页不走这里。
    """
    n = len(units)
    size = "height" if axis == "y" else "width"
    pos = axis
    cut = [0] * n
    for j in range(1, n):
        boundary = units[j][pos] - 6.0
        cut[j] = _crossings_at(lay, boundary, axis)
    INF = (10 ** 9, 10 ** 9)
    dp = [INF] * (n + 1)
    choice = [n] * (n + 1)
    dp[n] = (0, 0)
    for i in range(n - 1, -1, -1):
        best = None
        for j in range(i + 1, n + 1):
            span = units[j - 1][pos] + units[j - 1][size] - units[i][pos]
            if span > content_h:
                break
            pages, cuts = dp[j]
            cost = (pages + 1, cuts + (cut[j] if j < n else 0))
            if best is None or cost < best[0] or (cost == best[0] and j > best[1]):
                best = (cost, j)
        if best is None:                       # 单个单元高于页高：至少一页
            pages, cuts = dp[i + 1]
            best = ((pages + 1, cuts + (cut[i + 1] if i + 1 < n else 0)), i + 1)
        dp[i], choice[i] = best
    bands = []
    i = 0
    while i < n:
        j = choice[i]
        members = units[i:j]
        bands.append((units[i][pos], max(u[pos] + u[size] for u in members),
                      members, units[j][pos] if j < n else None))
        i = j
    return bands


def _optimize_segments(units: list[dict], content_h: float, lay: dict,
                       axis: str, break_before: set[str] | None
                       ) -> list[tuple[float, float, list[dict], float | None]]:
    """显式断点把单元分段，段内各自优化；段尾补下一段首单元的边界。"""
    bands: list[tuple[float, float, list[dict], float | None]] = []
    for chunk in _split_at_breaks(units, break_before):
        bands += _optimize_bands(chunk, content_h, lay, axis)
    pos = axis
    for i in range(len(bands) - 1):
        if bands[i][3] is None:
            nxt = bands[i + 1][2][0][pos]
            bands[i] = (bands[i][0], bands[i][1], bands[i][2], nxt)
    return bands


def _lane_side(value: bool | str | None) -> str | None:
    """泳道标题带/列在分页页眉中的位置；True 兼容为 top。"""
    if value is True:
        return "top"
    if value in ("top", "bottom", "left", "right"):
        return str(value)
    return None


def plan_layout(lay: dict, page_height: float, units: list[dict],
                break_before_group: bool = False,
                break_before: set[str] | None = None,
                optimize_breaks: bool = False,
                lane_header: bool | str = False,
                lane_tiers: int = 1) -> dict:
    """只算纵向页带，不生成 body/SVG；B1 让页级路由可以先拿页边界。

    lane_header=True/`top` 时页眉多留 30px 给重复的泳道标题带；`bottom`
    时改在页脚上方留 30px（BT 竖带标题在带底）。正文始终从页眉下方开始，
    泳道矩形仍在源坐标里，只被页裁切。
    """
    side = _lane_side(lane_header)
    tiers = max(1, int(lane_tiers))
    band = 30.0 * tiers if side else 0.0
    header = 30.0 + (band if side == "top" else 0.0)
    footer = 16.0 + (band if side == "bottom" else 0.0)
    pad = 8.0
    units = merge_vertical_units(units)
    max_unit_h = max([u["height"] for u in units] + [0.0])
    page_h = max(float(page_height), max_unit_h + header + footer + pad * 2)
    content_h = page_h - header - footer
    width = int(max(1, lay["bounds"]["maxX"] + MARGIN * 2))
    units = sorted(units, key=lambda u: (u["y"], u["x"]))
    bands: list[tuple[float, float, list[dict], float | None]] = []
    if optimize_breaks and not break_before_group:
        bands = _optimize_segments(units, content_h, lay, "y", break_before)
    else:
        cur: list[dict] = []
        start = 0.0
        for u in units:
            top, bottom = u["y"], u["y"] + u["height"]
            if not cur:
                cur, start = [u], top
            elif _break_here(u, break_before, break_before_group):
                bands.append((start, max(x["y"] + x["height"] for x in cur), cur, top))
                cur, start = [u], top
            elif bottom - start <= content_h:
                cur.append(u)
            else:
                bands.append((start, max(x["y"] + x["height"] for x in cur), cur, top))
                cur, start = [u], top
        if cur:
            bands.append((start, max(x["y"] + x["height"] for x in cur), cur, None))
    band_y = (30.0 if side == "top"
              else page_h - 16.0 - band if side == "bottom" else 0.0)
    return {"page_h": page_h, "content_h": content_h, "width": width,
            "header": header, "footer": footer, "pad": pad,
            "lane_side": side, "lane_tiers": tiers,
            "lane_band": band, "lane_band_y": band_y,
            "units": units, "bands": bands}


def paginate_layout(lay: dict, page_height: float, body: list[str],
                    units: list[dict], title: str = "", defs: str = "",
                    reverse: bool = False, break_before_group: bool = False,
                    labels: list[dict] | None = None,
                    break_before: set[str] | None = None,
                    optimize_breaks: bool = False,
                    plan: dict | None = None,
                    page_routes: list[list[str]] | None = None,
                    route_marks: dict[tuple[int, str, str], dict] | None = None,
                    base_scene: dict | None = None,
                    route_labels: dict[tuple[int, str], dict] | None = None,
                    extra_header_parts: list[str] | None = None) -> list[dict]:
    """分页；reverse=True 时页码从下往上（BT 阅读顺序）。

    空间分带始终按 y 从小到大；reverse 只改页码和续接方向，不改变每页
    覆盖的 y 区间，因此裁剪/平移逻辑与 TB 完全一致。page_routes 是 B2 的
    页级正交桩，按空间页带对齐；route_marks 覆盖被重路由边的续接标记。
    """
    plan = plan or plan_layout(lay, page_height, units, break_before_group,
                               break_before, optimize_breaks)
    page_h, content_h = plan["page_h"], plan["content_h"]
    width, header, footer, pad = plan["width"], plan["header"], plan["footer"], plan["pad"]
    bands = plan["bands"]

    pages: list[dict] = []
    for spatial, (y0, _y1, members, next_top) in enumerate(bands):
        page_no = len(bands) - spatial if reverse else spatial + 1
        top = y0 - pad
        member_bottom = max(x["y"] + x["height"] for x in members)
        visible_bottom = min(top + content_h, next_top - 6) if next_top is not None else top + content_h
        visible_bottom = max(visible_bottom, member_bottom + 1)
        gids, glabels, gtext = _page_group_context(
            members, lay, max(12, min(60, int((width - 2 * MARGIN) / 13))))
        head = f'{title or "diagram"}  ·  第 {page_no}/{len(bands)} 页'
        if gtext:
            head += f"  ·  {gtext}"
        translate = header + pad - (top + MARGIN)
        clip = f"page-clip-{page_no}"
        route_frags = (page_routes[spatial]
                       if page_routes and spatial < len(page_routes) else [])
        content = _clamp_edge_labels(body, labels or [], translate, header,
                                     header + max(1.0, pad + (visible_bottom - top)))
        background = (f'<rect x="0" y="0" width="{width}" height="{int(page_h)}" '
                      f'fill="#ffffff"/>')
        header_svg = (f'<text x="{MARGIN}" y="20" font-size="13" fill="#333">'
                      f'{escape(head)}</text>')
        if extra_header_parts:
            header_svg += "".join(extra_header_parts)
        clip_h = max(1.0, header + pad + (visible_bottom - top) - header)
        if plan.get("lane_side") == "bottom":
            clip_h = min(clip_h, page_h - footer - header)
        clip_svg = (f'<clipPath id="{clip}"><rect x="0" y="{header}" width="{width}" '
                    f'height="{clip_h:.1f}"/></clipPath>')
        footer_svg = (f'<text x="{MARGIN}" y="{page_h - 4:.1f}" font-size="11" '
                      f'fill="#777">第 {page_no}/{len(bands)} 页</text>')
        page_sc = scene_mod.build_page_scene(
            base_scene, page={"index": page_no, "count": len(bands),
                              "width": width, "height": int(page_h),
                              "viewBox": [0, 0, width, int(page_h)],
                              "margin": MARGIN},
            defs=defs, background=background, header=header_svg,
            clip=clip_svg, clip_id=clip, transform=(0.0, translate),
            content_parts=content, footer=footer_svg, route_parts=route_frags,
            viewport={"x0": 0.0, "x1": float(width),
                      "y0": top, "y1": visible_bottom})
        pages.append({
            "index": page_no, "count": len(bands), "page_height": page_h,
            "svg": scene_mod.emit_page_svg(page_sc),
            "scene": page_sc,
            "y0": top, "y1": visible_bottom,
            "node_ids": [nid for u in members for nid in u.get("ids") or []],
            "group_ids": [gid for u in members for gid in u.get("group_ids") or []],
            "group_labels": glabels,
            "group_context": gtext,
            "route_edges": sorted({m["edge"] for (idx, _eid, _dir), m
                                   in (route_marks or {}).items() if idx == page_no}),
            "_translate": translate,
        })

    # 跨页边续接标记：在页边界处画一个点 + "续 pN"，两侧页各一份。
    # TB 页序与 y 同向：上页为源、下页为目标；BT 反过来，页序从下往上。
    placed: dict[int, list[tuple]] = {}
    continuation_ids: list[str] = []

    def node_boxes(page: dict) -> list[tuple]:
        tr = page["_translate"]
        return [(n["x"] + MARGIN, tr + n["y"] + MARGIN,
                 n["x"] + n["width"] + MARGIN, tr + n["y"] + n["height"] + MARGIN)
                for n in lay.get("nodes") or []]

    for i in range(len(pages) - 1):
        upper, lower = pages[i], pages[i + 1]
        boundary = upper["y1"]
        if reverse:
            out_page, out_target, out_dy = lower, upper["index"], 12
            in_page, in_target, in_dy = upper, lower["index"], -6
        else:
            out_page, out_target, out_dy = upper, lower["index"], -6
            in_page, in_target, in_dy = lower, upper["index"], 12
        for e in lay["edges"]:
            pts = e.get("points") or []
            for p0, p1 in zip(pts, pts[1:]):
                y0, y1 = p0["y"], p1["y"]
                if not (min(y0, y1) < boundary < max(y0, y1)):
                    continue
                t = (boundary - y0) / (y1 - y0) if abs(y1 - y0) > 1e-9 else 0.0
                x = p0["x"] + (p1["x"] - p0["x"]) * t
                mark_out = (route_marks or {}).get((out_page["index"], e["id"], "out"))
                mark_in = (route_marks or {}).get((in_page["index"], e["id"], "in"))
                connector = ((mark_out or mark_in or {}).get("connector")
                             or f"C{len(continuation_ids) + 1}")
                if not (mark_out or mark_in):
                    continuation_ids.append(connector)
                for page, target_page, _dy, direction in (
                        (out_page, out_target, out_dy, "out"),
                        (in_page, in_target, in_dy, "in")):
                    mark = (route_marks or {}).get((page["index"], e["id"], direction))
                    if mark:
                        # B2：标记必须落在页级路由桩的端点上，不能沿页边滑走。
                        px = min(max(mark["x"] + MARGIN, 12), width - 12)
                        py = page["_translate"] + mark["y"] + MARGIN
                        py = min(max(py, 2), page_h - 10)
                        raw_x, raw_y = mark["x"], mark["y"]
                    else:
                        raw_y = page["_translate"] + boundary + MARGIN
                        py = min(max(raw_y, header + 2), page_h - footer - 2)
                        px = min(max(x + MARGIN, 12), width - 12)
                        raw_x, raw_y = x, boundary
                    label = f"续 p{target_page}"
                    boxes = node_boxes(page)
                    ls = placed.setdefault(page["index"], [])
                    mbox = (px - 10, py - 7, px + 10, py + 7)
                    if not mark and (any(_overlaps(mbox, b, 1.0) for b in boxes)
                                     or any(_overlaps(mbox, b, 1.0) for b in ls)):
                        # 标记压节点/压前一个标记：沿页边界滑到最近空位，
                        # 不改变它所在的页边与指向。
                        for cx in _marker_x_candidates(px, boxes, width):
                            cand = (cx - 10, py - 7, cx + 10, py + 7)
                            if any(_overlaps(cand, b, 1.0) for b in boxes):
                                continue
                            if any(_overlaps(cand, b, 1.0) for b in ls):
                                continue
                            px, mbox = cx, cand
                            break
                        else:
                            # 页边没有任何空位：宁可不画，也不把标记压进节点。
                            page.setdefault("continuations", []).append({
                                "edge": e["id"], "direction": direction,
                                "page": target_page, "connector": connector,
                                "x": round(raw_x, 1), "y": round(raw_y, 1),
                            })
                            continue
                    anchor = "end" if px > width - 70 else "start"
                    ls.append(mbox)
                    page.setdefault("continuations", []).append({
                        "edge": e["id"], "direction": direction,
                        "page": target_page, "connector": connector,
                        "x": round(raw_x, 1), "y": round(raw_y, 1),
                        "marker_x": round(px, 1), "marker_y": round(py, 1),
                    })
                    arrow = ("up" if reverse else "down") if direction == "out" else (
                        "down" if reverse else "up")
                    placement = _place_marker_text(
                        px, py, anchor, width, page_h, header, footer,
                        boxes, ls)
                    text = ""
                    if placement:
                        tx, ty, tanchor, box = placement
                        ls.append(box)
                        page["continuations"][-1].update({
                            "text_x": round(tx, 1), "text_y": round(ty, 1),
                            "text_anchor": tanchor,
                        })
                        text = (f'<text x="{tx:.1f}" y="{ty:.1f}" font-size="10" '
                                f'fill="#9a5b13" text-anchor="{tanchor}">{label}</text>')
                    page.setdefault("_markers", []).append(
                        f'<g data-continuation="{escape(e["id"])}" data-page-to="{target_page}" '
                        f'data-direction="{direction}" data-connector="{connector}" '
                        f'data-marker="offpage">'
                        f'{_offpage_svg(px, py, arrow)}{text}</g>')

    for page in pages:
        markers = page.pop("_markers", [])
        page.pop("_translate", None)
        page.setdefault("continuations", [])
        if markers:
            page["scene"]["layout"]["suffix_parts"] = markers
        page["scene"]["page"].update({
            "node_ids": page.get("node_ids") or [],
            "group_ids": page.get("group_ids") or [],
            "route_edges": page.get("route_edges") or [],
            "continuations": page.get("continuations") or [],
        })
        route_label_list = [v for (idx, _eid), v in (route_labels or {}).items()
                            if idx == page["index"]]
        if route_label_list:
            page["scene"]["page"]["route_labels"] = route_label_list
        page["svg"] = scene_mod.emit_page_svg(page["scene"])
    pages.sort(key=lambda p: p["index"])
    return pages


def plan_columns(lay: dict, page_width: float, units: list[dict],
                 break_before: set[str] | None = None,
                 break_before_group: bool = False,
                 optimize_breaks: bool = False,
                 lane_header: bool | str = False,
                 lane_tiers: int = 1) -> dict:
    """只算横向页带，不生成 body/SVG；列分页的 B1 对应物。

    lane_header=True/`left` 时每页左侧预留 30px 重复泳道标题列，正文右移；
    `right` 时改在右侧预留（RL 横带标题在带右）。
    """
    header, footer, pad = 30.0, 16.0, 8.0
    side = _lane_side(lane_header)
    tiers = max(1, int(lane_tiers))
    # 扁平标题列沿用 30px 预留；嵌套按每层 50px 给正文让位。
    lane_w = (tiers * 50.0 if tiers > 1 else 30.0) if side else 0.0
    units = merge_horizontal_units(units)
    if not units:
        return {"page_w": 0.0, "page_h": 0, "content_w": 0.0,
                "header": header, "footer": footer, "pad": pad,
                "ty": header + pad - MARGIN, "units": [], "bands": [],
                "lane_side": side, "lane_tiers": tiers,
                "lane_w": lane_w, "lane_x": 0.0}
    max_unit_w = max(u["width"] for u in units)
    page_w = max(float(page_width), max_unit_w + MARGIN * 2 + pad * 2 + lane_w)
    content_w = page_w - MARGIN * 2 - lane_w
    page_h = int(lay["bounds"]["maxY"] + header + footer + MARGIN * 2)
    ty = header + pad - MARGIN
    units = sorted(units, key=lambda u: (u["x"], u["y"]))
    bands: list[tuple[float, float, list[dict], float | None]] = []
    if optimize_breaks and not break_before_group:
        bands = _optimize_segments(units, content_w, lay, "x", break_before)
    else:
        cur: list[dict] = []
        start = 0.0
        for u in units:
            left, right = u["x"], u["x"] + u["width"]
            if not cur:
                cur, start = [u], left
            elif _break_here(u, break_before, break_before_group):
                bands.append((start, max(x["x"] + x["width"] for x in cur), cur, left))
                cur, start = [u], left
            elif right - start <= content_w:
                cur.append(u)
            else:
                bands.append((start, max(x["x"] + x["width"] for x in cur), cur, left))
                cur, start = [u], left
        if cur:
            bands.append((start, max(x["x"] + x["width"] for x in cur), cur, None))
    lane_x = (0.0 if side == "left"
              else page_w - (50.0 if tiers == 1 else lane_w) if side == "right"
              else 0.0)
    return {"page_w": page_w, "page_h": page_h, "content_w": content_w,
            "header": header, "footer": footer, "pad": pad,
            "ty": ty, "units": units, "bands": bands,
            "lane_side": side, "lane_tiers": tiers,
            "lane_w": lane_w, "lane_x": lane_x}


def paginate_columns(lay: dict, page_width: float, body: list[str],
                     units: list[dict], title: str = "", defs: str = "",
                     reverse: bool = False,
                     labels: list[dict] | None = None,
                     break_before: set[str] | None = None,
                     break_before_group: bool = False,
                     optimize_breaks: bool = False,
                     base_scene: dict | None = None,
                     plan: dict | None = None,
                     page_routes: list[list[str]] | None = None,
                     route_marks: dict[tuple[int, str, str], dict] | None = None,
                     route_labels: dict[tuple[int, str], dict] | None = None,
                     lane_header: bool = False,
                     extra_header_parts: list[str] | None = None
                     ) -> list[dict]:
    """横向分页：按单元的 x 区间分栏，不切单元；LR 从左到右，RL 页码反向。

    页宽是物理宽度，页高由整图高度决定（不分页高度方向）。单元仍是节点或
    分组框，跨栏边在页边界打续接标记；不重路由、不插箭头。
    page_routes/route_marks 非空时改用页级正交桩（S89），被路由边不再从
    body 里画，而是由每页片段 + 页边标记接续。
    """
    plan = plan or plan_columns(lay, page_width, units, break_before,
                                break_before_group, optimize_breaks,
                                lane_header=lane_header)
    if not plan["units"]:
        return []
    page_w, page_h, content_w = plan["page_w"], plan["page_h"], plan["content_w"]
    header, footer, pad, ty = plan["header"], plan["footer"], plan["pad"], plan["ty"]
    lane_side = plan.get("lane_side")
    lane_w = plan.get("lane_w") or 0.0
    lane_x = plan.get("lane_x") or 0.0
    content_right = lane_x if lane_side == "right" else page_w
    bands = plan["bands"]

    pages: list[dict] = []
    for spatial, (x0, _x1, members, next_left) in enumerate(bands):
        page_no = len(bands) - spatial if reverse else spatial + 1
        left = x0 - pad
        member_right = max(x["x"] + x["width"] for x in members)
        visible_right = min(left + content_w, next_left - 6) if next_left is not None else left + content_w
        visible_right = max(visible_right, member_right + 1)
        if next_left is not None:
            # 不能按整页宽裁：下一页的第一个节点落在同一页坐标里时，会从左边缘
            # 露出一个竖条。裁到本栏可见边界（再加一点圆点半径）为止。
            visible_right = min(visible_right, next_left - 0.5)
        # body 自己已经加了 MARGIN；这里只做“把栏左边界移到页左边距”的平移，
        # 不能再加一次 MARGIN，否则节点会整体右移并压到续接标记。
        tx = -left + (lane_w if lane_side == "left" else 0.0)
        clip = f"page-clip-{page_no}"
        clip_x = lane_w if lane_side == "left" else 0.0
        clip_w = content_right - clip_x
        if next_left is not None:
            clip_w = min(clip_w,
                         max(1.0, visible_right - left + MARGIN + 3.0))
        gids, glabels, gtext = _page_group_context(
            members, lay, max(12, min(60, int((page_w - 2 * MARGIN) / 13))))
        head = f'{title or "diagram"}  ·  第 {page_no}/{len(bands)} 页'
        if gtext:
            head += f"  ·  {gtext}"
        content = _clamp_edge_labels_x(body, labels or [], tx, 0,
                                        content_right)
        route_frags = (page_routes[spatial]
                       if page_routes and spatial < len(page_routes) else [])
        background = (f'<rect x="0" y="0" width="{int(page_w)}" height="{page_h}" '
                      f'fill="#ffffff"/>')
        header_svg = (f'<text x="{MARGIN}" y="20" font-size="13" fill="#333">'
                      f'{escape(head)}</text>')
        if extra_header_parts:
            header_svg += "".join(extra_header_parts)
        clip_svg = (f'<clipPath id="{clip}"><rect x="{clip_x:.1f}" y="{header}" width="{clip_w:.1f}" '
                    f'height="{page_h - header - footer}"/></clipPath>')
        footer_svg = (f'<text x="{MARGIN}" y="{page_h - 4}" font-size="11" fill="#777">'
                      f'第 {page_no}/{len(bands)} 页</text>')
        page_sc = scene_mod.build_page_scene(
            base_scene, page={"index": page_no, "count": len(bands),
                              "width": int(page_w), "height": page_h,
                              "viewBox": [0, 0, int(page_w), page_h],
                              "margin": MARGIN},
            defs=defs, background=background, header=header_svg,
            clip=clip_svg, clip_id=clip, transform=(tx, ty),
            content_parts=content, footer=footer_svg,
            route_parts=route_frags,
            viewport={"x0": left, "x1": visible_right,
                      "y0": 0.0, "y1": float(lay["bounds"]["maxY"])})
        if route_frags:
            page_sc["layout"]["route_transform"] = (tx, ty)
        pages.append({
            "index": page_no, "count": len(bands), "page_width": page_w,
            "page_height": page_h, "svg": scene_mod.emit_page_svg(page_sc),
            "scene": page_sc,
            "x0": left, "x1": visible_right, "y0": 0, "y1": lay["bounds"]["maxY"],
            "node_ids": [nid for u in members for nid in u.get("ids") or []],
            "group_ids": [gid for u in members for gid in u.get("group_ids") or []],
            "group_labels": glabels,
            "group_context": gtext,
            "_translate": tx,
        })

    continuation_ids: list[str] = []
    for i in range(len(pages) - 1):
        upper, lower = pages[i], pages[i + 1]
        boundary = upper["x1"]
        if reverse:
            out_page, out_target = lower, upper["index"]
            in_page, in_target = upper, lower["index"]
        else:
            out_page, out_target = upper, lower["index"]
            in_page, in_target = lower, upper["index"]
        for e in lay["edges"]:
            pts = e.get("points") or []
            for p0, p1 in zip(pts, pts[1:]):
                x0, x1 = p0["x"], p1["x"]
                if not (min(x0, x1) < boundary < max(x0, x1)):
                    continue
                t = (boundary - x0) / (x1 - x0) if abs(x1 - x0) > 1e-9 else 0.0
                y = p0["y"] + (p1["y"] - p0["y"]) * t
                mark_out = (route_marks or {}).get((out_page["index"], e["id"], "out"))
                mark_in = (route_marks or {}).get((in_page["index"], e["id"], "in"))
                if mark_out or mark_in:
                    connector = (mark_out or mark_in or {}).get("connector") or (
                        f"P{len(continuation_ids) + 1}")
                    if not (mark_out or mark_in):
                        continuation_ids.append(connector)
                    for page, target_page, direction in (
                            (out_page, out_target, "out"),
                            (in_page, in_target, "in")):
                        mark = (route_marks or {}).get(
                            (page["index"], e["id"], direction))
                        if not mark:
                            continue
                        px = page["_translate"] + mark["x"] + MARGIN
                        py = ty + mark["y"] + MARGIN
                        px = min(max(px, 12), content_right - 12)
                        py = min(max(py, header + 2), page["page_height"] - footer - 2)
                        page.setdefault("continuations", []).append({
                            "edge": e["id"], "direction": direction,
                            "page": target_page, "connector": connector,
                            "x": round(mark["x"], 1), "y": round(mark["y"], 1),
                            "marker_x": round(px, 1), "marker_y": round(py, 1),
                        })
                        if out_page["index"] < in_page["index"]:
                            arrow = "right" if direction == "out" else "left"
                        else:
                            arrow = "left" if direction == "out" else "right"
                        page.setdefault("_markers", []).append(
                            f'<g data-continuation="{escape(e["id"])}" '
                            f'data-page-to="{target_page}" '
                            f'data-direction="{direction}" data-connector="{connector}" '
                            f'data-marker="offpage">{_offpage_svg(px, py, arrow)}</g>')
                        page.setdefault("_legend", set()).add(target_page)
                    continue
                connector = f"C{len(continuation_ids) + 1}"
                continuation_ids.append(connector)
                for page, target_page, direction in (
                        (out_page, out_target, "out"),
                        (in_page, in_target, "in")):
                    px = page["_translate"] + boundary + MARGIN
                    px = min(max(px, 12), content_right - 12)
                    py = ty + y + MARGIN
                    page.setdefault("continuations", []).append({
                        "edge": e["id"], "direction": direction,
                        "page": target_page, "connector": connector,
                        "x": round(boundary, 1), "y": round(y, 1),
                    })
                    tr = page["_translate"]
                    page_ids = set(page.get("node_ids") or [])
                    boxes = [(n["x"] + tr + MARGIN, n["y"] + ty + MARGIN,
                              n["x"] + n["width"] + tr + MARGIN,
                              n["y"] + n["height"] + ty + MARGIN)
                             for n in lay.get("nodes") or [] if n["id"] in page_ids]
                    mbox = (px - 10, py - 7, px + 10, py + 7)
                    if any(_overlaps(mbox, b, 1.0) for b in boxes):
                        # 五边形比圆点大：贴到本页外边，仍压节点就只留元数据。
                        px = 12 if px < page["page_width"] / 2 else page["page_width"] - 12
                        mbox = (px - 10, py - 7, px + 10, py + 7)
                        if any(_overlaps(mbox, b, 1.0) for b in boxes):
                            continue
                    arrow = ("left" if reverse else "right") if direction == "out" else (
                        "right" if reverse else "left")
                    page["continuations"][-1].update({
                        "marker_x": round(px, 1), "marker_y": round(py, 1),
                    })
                    page.setdefault("_markers", []).append(
                        f'<g data-continuation="{escape(e["id"])}" data-page-to="{target_page}" '
                        f'data-direction="{direction}" data-connector="{connector}" '
                        f'data-marker="offpage">{_offpage_svg(px, py, arrow)}</g>')
                    page.setdefault("_legend", set()).add(target_page)

    for page in pages:
        markers = page.pop("_markers", [])
        page.pop("_translate", None)
        page.setdefault("continuations", [])
        legend = page.pop("_legend", set())
        route_edges = sorted({
            m["edge"] for (idx, _eid, _dir), m
            in (route_marks or {}).items() if idx == page["index"]
        })
        page["route_edges"] = route_edges
        suffix = list(markers)
        if legend:
            text = " / ".join(f"续 p{t}" for t in sorted(legend))
            suffix.append(f'<text x="{content_right - MARGIN:.1f}" '
                          f'y="{page["page_height"] - 4}" font-size="10" fill="#9a5b13" '
                          f'text-anchor="end">{text}</text>')
        if suffix:
            page["scene"]["layout"]["suffix_parts"] = suffix
        page["scene"]["page"].update({
            "node_ids": page.get("node_ids") or [],
            "group_ids": page.get("group_ids") or [],
            "route_edges": sorted({
                m["edge"] for (idx, _eid, _dir), m
                in (route_marks or {}).items() if idx == page["index"]
            }),
            "continuations": page.get("continuations") or [],
        })
        route_label_list = [v for (idx, _eid), v
                            in (route_labels or {}).items()
                            if idx == page["index"]]
        if route_label_list:
            page["scene"]["page"]["route_labels"] = route_label_list
        page["svg"] = scene_mod.emit_page_svg(page["scene"])
    pages.sort(key=lambda p: p["index"])
    return pages
