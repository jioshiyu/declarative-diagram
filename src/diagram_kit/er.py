"""ER（陈氏 / Crow's Foot）布局、门禁与 SVG。

陈氏：ELK 排实体/联系骨架，属性环放在实体四周；属性连接线用正交肘线。
Crow's Foot：实体即表框（表头+属性行），关系线用基数符号。
"""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from . import elk, scene
from .measure import Measurer
from .pagination import paginate_columns as paginate_columns_impl
from .pagination import paginate_layout

MARGIN = 28
ATTR_FS = 12.0
LABEL_FS = 14.0
ATTR_MAX = 10
ATTR_SOFT = 6


def attr_size(attr: dict, m: Measurer) -> tuple[float, float]:
    text = str(attr.get("name") or "")
    return max(72.0, m.width(text, ATTR_FS) + 28), 34.0


def _sizes(d: dict, m: Measurer, notation: str) -> dict[str, tuple[float, float]]:
    sizes = {}
    for n in d["nodes"]:
        if notation == "crowsfoot" and n["kind"] == "entity":
            attrs = n.get("attributes") or []
            aw = max([m.width(str(a.get("name") or ""), ATTR_FS) for a in attrs] + [0])
            w = max(150.0, m.width(n["label"], LABEL_FS) + 32, aw + 48)
            h = 38.0 + 24.0 * len(attrs)
            sizes[n["id"]] = (math.ceil(w), math.ceil(h))
        elif n["kind"] == "relationship":
            sizes[n["id"]] = (math.ceil(max(110.0, m.width(n["label"], LABEL_FS) + 50)), 64.0)
        else:
            sizes[n["id"]] = (math.ceil(max(140.0, m.width(n["label"], LABEL_FS) + 40)), 64.0)
    return sizes


def _as_dict(d) -> dict:
    if isinstance(d, dict):
        return d
    return {"nodes": d.nodes, "edges": d.edges,
            "direction": getattr(d, "direction", "LR"), "notation": getattr(d, "notation", "chen"),
            "constraints": getattr(d, "constraints", {})}


def _attr_count(attrs: list[dict]) -> int:
    return sum(1 + _attr_count(a.get("children") or []) for a in attrs or [])


def choose_notation(d: dict, allow_dense: bool = False) -> tuple[str, list[str], str | None]:
    d = _as_dict(d)
    max_attrs = max([_attr_count(n.get("attributes") or []) for n in d["nodes"]] + [0])
    rel_attrs = any(n.get("kind") == "relationship" and n.get("attributes")
                    for n in d["nodes"])
    special_attrs = any((a.get("kind") or "normal") != "normal"
                        for n in d["nodes"] for a in n.get("attributes") or [])
    weak_shape = any(n.get("weak") or n.get("identifying") for n in d["nodes"])
    if max_attrs > ATTR_MAX:
        return "chen", [], f"MODEL_ER_ATTR_OVERFLOW(max={max_attrs},limit={ATTR_MAX})"
    if d.get("notation") == "crowsfoot":
        return "crowsfoot", [], None
    if (max_attrs > ATTR_SOFT and not allow_dense and not rel_attrs
            and not special_attrs and not weak_shape):
        return "crowsfoot", [f"W_ER_ATTR_DENSE(max={max_attrs},soft={ATTR_SOFT})"], None
    if max_attrs > ATTR_SOFT and (rel_attrs or special_attrs or weak_shape):
        # 联系属性/多值/派生/弱实体只能画在陈氏形状上；自动回退 Crow's Foot
        # 会把它们吞掉。宁可陈氏图更密，也不静默丢语义。
        if rel_attrs:
            reason = "relationship_attr"
        elif special_attrs:
            reason = "attribute_kind"
        else:
            reason = "weak_shape"
        return "chen", [f"W_ER_ATTR_DENSE(max={max_attrs},soft={ATTR_SOFT},"
                        f"forced=chen,reason={reason})"], None
    if max_attrs > ATTR_SOFT:
        return "chen", [f"W_ER_ATTR_DENSE(max={max_attrs},soft={ATTR_SOFT},forced=chen)"], None
    return "chen", [], None


def _edge_segments(points: list[dict]) -> list[tuple[dict, dict]]:
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def _seg_rect(a: dict, b: dict, box: tuple[float, float, float, float]) -> dict | None:
    x0, y0, x1, y1 = box
    for i in range(1, 60):
        t = i / 60
        x = a["x"] + (b["x"] - a["x"]) * t
        y = a["y"] + (b["y"] - a["y"]) * t
        if x0 + 1 < x < x1 - 1 and y0 + 1 < y < y1 - 1:
            return {"x": x, "y": y}
    return None


def _seg_overlap(a, b, c, d) -> float:
    if abs(a["y"] - b["y"]) <= 0.5 and abs(c["y"] - d["y"]) <= 0.5 and abs(a["y"] - c["y"]) <= 0.5:
        lo = max(min(a["x"], b["x"]), min(c["x"], d["x"]))
        hi = min(max(a["x"], b["x"]), max(c["x"], d["x"]))
        return max(0.0, hi - lo)
    if abs(a["x"] - b["x"]) <= 0.5 and abs(c["x"] - d["x"]) <= 0.5 and abs(a["x"] - c["x"]) <= 0.5:
        lo = max(min(a["y"], b["y"]), min(c["y"], d["y"]))
        hi = min(max(a["y"], b["y"]), max(c["y"], d["y"]))
        return max(0.0, hi - lo)
    return 0.0


def _seg_cross(a, b, c, d) -> dict | None:
    def orient(p, q, r):
        return (q["x"] - p["x"]) * (r["y"] - p["y"]) - (q["y"] - p["y"]) * (r["x"] - p["x"])

    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if o1 * o2 < 0 and o3 * o4 < 0:
        den = (a["x"] - b["x"]) * (c["y"] - d["y"]) - (a["y"] - b["y"]) * (c["x"] - d["x"])
        if abs(den) < 1e-9:
            return None
        px = ((a["x"] * b["y"] - a["y"] * b["x"]) * (c["x"] - d["x"]) -
              (a["x"] - b["x"]) * (c["x"] * d["y"] - c["y"] * d["x"])) / den
        py = ((a["x"] * b["y"] - a["y"] * b["x"]) * (c["y"] - d["y"]) -
              (a["y"] - b["y"]) * (c["x"] * d["y"] - c["y"] * d["x"])) / den
        return {"x": px, "y": py}
    return None


def _dedupe(points: list[dict]) -> list[dict]:
    out: list[dict] = []
    for p in points:
        if out and abs(out[-1]["x"] - p["x"]) < 0.01 and abs(out[-1]["y"] - p["y"]) < 0.01:
            continue
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            if (abs(a["x"] - b["x"]) < 0.01 and abs(b["x"] - p["x"]) < 0.01) or \
                    (abs(a["y"] - b["y"]) < 0.01 and abs(b["y"] - p["y"]) < 0.01):
                out[-1] = p
                continue
        out.append(p)
    return out


def _connector(ent: dict, attr: dict, side: str) -> list[dict]:
    ax, ay = attr["x"] + attr["width"] / 2, attr["y"] + attr["height"] / 2
    if ent.get("kind") == "relationship":
        # 菱形没有平边可夹：从最近的顶点出线，再直角肘到属性椭圆。
        cx, cy = ent["x"] + ent["width"] / 2, ent["y"] + ent["height"] / 2
        if side == "top":
            return _dedupe([{"x": cx, "y": ent["y"]},
                            {"x": cx, "y": attr["y"] + attr["height"]},
                            {"x": ax, "y": attr["y"] + attr["height"]}])
        if side == "bottom":
            return _dedupe([{"x": cx, "y": ent["y"] + ent["height"]},
                            {"x": cx, "y": attr["y"]},
                            {"x": ax, "y": attr["y"]}])
        if side == "left":
            return _dedupe([{"x": ent["x"], "y": cy},
                            {"x": attr["x"] + attr["width"], "y": cy},
                            {"x": attr["x"] + attr["width"], "y": ay}])
        return _dedupe([{"x": ent["x"] + ent["width"], "y": cy},
                        {"x": attr["x"], "y": cy},
                        {"x": attr["x"], "y": ay}])
    if side == "top":
        sx = min(max(ax, ent["x"] + 8), ent["x"] + ent["width"] - 8)
        return _dedupe([{"x": sx, "y": ent["y"]},
                        {"x": sx, "y": attr["y"] + attr["height"]},
                        {"x": ax, "y": attr["y"] + attr["height"]}])
    if side == "bottom":
        sx = min(max(ax, ent["x"] + 8), ent["x"] + ent["width"] - 8)
        return _dedupe([{"x": sx, "y": ent["y"] + ent["height"]},
                        {"x": sx, "y": attr["y"]},
                        {"x": ax, "y": attr["y"]}])
    if side == "left":
        sy = min(max(ay, ent["y"] + 8), ent["y"] + ent["height"] - 8)
        return _dedupe([{"x": ent["x"], "y": sy},
                        {"x": attr["x"] + attr["width"], "y": sy},
                        {"x": attr["x"] + attr["width"], "y": ay}])
    sy = min(max(ay, ent["y"] + 8), ent["y"] + ent["height"] - 8)
    return _dedupe([{"x": ent["x"] + ent["width"], "y": sy},
                    {"x": attr["x"], "y": sy},
                    {"x": attr["x"], "y": ay}])


def _attr_connector(parent: dict, child: dict, side: str) -> list[dict]:
    """复合属性父椭圆到子椭圆的直角肘线；父椭圆用四向端点。"""
    ax, ay = child["x"] + child["width"] / 2, child["y"] + child["height"] / 2
    cx, cy = parent["x"] + parent["width"] / 2, parent["y"] + parent["height"] / 2
    if side == "top":
        return _dedupe([{"x": cx, "y": parent["y"]},
                        {"x": cx, "y": child["y"] + child["height"]},
                        {"x": ax, "y": child["y"] + child["height"]}])
    if side == "bottom":
        return _dedupe([{"x": cx, "y": parent["y"] + parent["height"]},
                        {"x": cx, "y": child["y"]},
                        {"x": ax, "y": child["y"]}])
    if side == "left":
        return _dedupe([{"x": parent["x"], "y": cy},
                        {"x": child["x"] + child["width"], "y": cy},
                        {"x": child["x"] + child["width"], "y": ay}])
    return _dedupe([{"x": parent["x"] + parent["width"], "y": cy},
                    {"x": child["x"], "y": cy},
                    {"x": child["x"], "y": ay}])


def _radial_slot(slot: int, count: int) -> float:
    # 12 点方向为起点，逆时针不关键；SVG y-down 下 -90° 是上。
    return -90.0 + 360.0 * slot / max(1, count)


def _box_box(a: dict, b: dict, pad: float = 8.0) -> bool:
    return not (a["x"] + a["width"] + pad <= b["x"] or b["x"] + b["width"] + pad <= a["x"] or
                a["y"] + a["height"] + pad <= b["y"] or b["y"] + b["height"] + pad <= a["y"])


def _place_attrs(d: dict, lay: dict, m: Measurer) -> tuple[list[dict], list[str]]:
    nodes = {n["id"]: n for n in lay["nodes"]}
    obstacles = list(lay["nodes"])
    skeleton_segs = [s for e in lay["edges"] for s in _edge_segments(e["points"])]
    placed: list[dict] = []
    problems: list[str] = []
    for ent_model in d["nodes"]:
        if ent_model["kind"] not in ("entity", "relationship"):
            continue
        ent = nodes.get(ent_model["id"])
        if not ent:
            continue
        attrs = list(ent_model.get("attributes") or [])
        if not attrs:
            continue
        # 显式 slot 优先；没有 slot 的按声明顺序补空位，保证 IR 不变时端口槽不变。
        used: set[int] = set()
        assigned = []
        for idx, attr in enumerate(attrs):
            slot = attr.get("slot")
            if slot is None:
                slot = next((s for s in range(len(attrs)) if s not in used), len(used))
            elif slot in used:
                problems.append(f"ER_ATTR_SLOT_DUPLICATE(owner={ent_model['id']},slot={slot})")
            used.add(slot)
            assigned.append((slot, idx, attr))
        slot_count = max(len(attrs), max(used) + 1 if used else 1)
        for slot, _idx, attr in sorted(assigned, key=lambda t: (t[0], t[1])):
            aw, ah = attr_size(attr, m)
            angle = _radial_slot(slot, slot_count)
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            if abs(s) >= abs(c):
                side = "top" if s < 0 else "bottom"
            else:
                side = "left" if c < 0 else "right"
            best = None
            for ring in (46, 70, 96, 124, 156, 190, 230, 270, 320):
                rx = ent["width"] / 2 + ring + aw / 2
                ry = ent["height"] / 2 + ring + ah / 2
                x = ent["x"] + ent["width"] / 2 + rx * c - aw / 2
                y = ent["y"] + ent["height"] / 2 + ry * s - ah / 2
                cand = {"x": x, "y": y, "width": aw, "height": ah}
                if any(_box_box(cand, ob, 8) for ob in obstacles):
                    continue
                if any(_box_box(cand, p, 8) for p in placed):
                    continue
                if any(_seg_rect(a, b, (cand["x"], cand["y"], cand["x"] + aw, cand["y"] + ah))
                       for a, b in skeleton_segs):
                    continue
                pts = _connector(ent, cand, side)
                bad = False
                for a, b in _edge_segments(pts):
                    for ob in obstacles:
                        if ob["id"] == ent["id"]:
                            continue
                        if _seg_rect(a, b, (ob["x"], ob["y"], ob["x"] + ob["width"], ob["y"] + ob["height"])):
                            bad = True
                            break
                    if bad:
                        break
                    for p in placed:
                        if _seg_rect(a, b, (p["x"], p["y"], p["x"] + p["width"], p["y"] + p["height"])):
                            bad = True
                            break
                    if bad:
                        break
                    if any(_seg_cross(a, b, c2, e2) for c2, e2 in skeleton_segs):
                        bad = True
                        break
                    for p in placed:
                        if any(_seg_cross(a, b, c2, e2) for c2, e2 in _edge_segments(p["points"])):
                            bad = True
                            break
                    if bad:
                        break
                if bad:
                    continue
                best = {"id": f"{ent_model['id']}.{attr.get('name', '')}", "owner": ent_model["id"],
                        "parent": None,
                        "label": str(attr.get("name") or ""), "key": bool(attr.get("key")),
                        "kind": str(attr.get("kind") or "normal"),
                        "partial": bool(attr.get("partial")),
                        "children": list(attr.get("children") or []),
                        "slot": slot, "angle": round(angle, 1),
                        "x": x, "y": y, "width": aw, "height": ah, "side": side, "points": pts}
                break
            if best:
                placed.append(best)
            else:
                problems.append(f"ER_ATTR_UNPLACED(owner={ent_model['id']},attr={attr.get('name')})")

    # 复合属性：父椭圆先落位，再把子属性挂在父椭圆四周；只允许一层。
    for parent in list(placed):
        children = parent.get("children") or []
        if not children:
            continue
        used: set[int] = set()
        assigned = []
        for idx, child in enumerate(children):
            slot = child.get("slot")
            if slot is None:
                slot = next((s for s in range(len(children)) if s not in used), len(used))
            elif slot in used:
                problems.append(f"ER_ATTR_SLOT_DUPLICATE(owner={parent['id']},slot={slot})")
            used.add(slot)
            assigned.append((slot, idx, child))
        slot_count = max(len(children), max(used) + 1 if used else 1)
        for slot, _idx, child in sorted(assigned, key=lambda t: (t[0], t[1])):
            if child.get("kind") == "composite" or child.get("children"):
                continue                       # 深度校验已报错，渲染不猜
            aw, ah = attr_size(child, m)
            angle = _radial_slot(slot, slot_count)
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            side = ("top" if s < 0 else "bottom") if abs(s) >= abs(c) else (
                "left" if c < 0 else "right")
            best = None
            for ring in (46, 70, 96, 124, 156, 190, 230, 270, 320):
                rx = parent["width"] / 2 + ring + aw / 2
                ry = parent["height"] / 2 + ring + ah / 2
                x = parent["x"] + parent["width"] / 2 + rx * c - aw / 2
                y = parent["y"] + parent["height"] / 2 + ry * s - ah / 2
                cand = {"x": x, "y": y, "width": aw, "height": ah}
                if any(_box_box(cand, ob, 8) for ob in obstacles):
                    continue
                if any(_box_box(cand, p, 8) for p in placed):
                    continue
                if any(_seg_rect(a, b, (cand["x"], cand["y"], cand["x"] + aw, cand["y"] + ah))
                       for a, b in skeleton_segs):
                    continue
                pts = _attr_connector(parent, cand, side)
                bad = False
                for a, b in _edge_segments(pts):
                    for ob in obstacles:
                        if _seg_rect(a, b, (ob["x"], ob["y"], ob["x"] + ob["width"], ob["y"] + ob["height"])):
                            bad = True
                            break
                    if bad:
                        break
                    for p in placed:
                        if _seg_rect(a, b, (p["x"], p["y"], p["x"] + p["width"], p["y"] + p["height"])):
                            bad = True
                            break
                    if bad:
                        break
                    if any(_seg_cross(a, b, c2, e2) for c2, e2 in skeleton_segs):
                        bad = True
                        break
                    for p in placed:
                        if any(_seg_cross(a, b, c2, e2) for c2, e2 in _edge_segments(p["points"])):
                            bad = True
                            break
                    if bad:
                        break
                if bad:
                    continue
                best = {"id": f"{parent['id']}.{child.get('name', '')}",
                        "owner": parent["owner"], "parent": parent["id"],
                        "label": str(child.get("name") or ""), "key": bool(child.get("key")),
                        "kind": str(child.get("kind") or "normal"),
                        "partial": bool(child.get("partial")), "children": [],
                        "slot": slot, "angle": round(angle, 1),
                        "x": x, "y": y, "width": aw, "height": ah, "side": side, "points": pts}
                break
            if best:
                placed.append(best)
            else:
                problems.append(f"ER_ATTR_UNPLACED(owner={parent['id']},attr={child.get('name')})")
    return placed, problems


def _edge_point_at(points: list[dict], frac: float, from_start: bool) -> tuple[float, float]:
    if not points:
        return 0.0, 0.0
    a, b = (points[0], points[1]) if from_start and len(points) > 1 else (points[-2], points[-1])
    t = frac
    return a["x"] + (b["x"] - a["x"]) * t, a["y"] + (b["y"] - a["y"]) * t


def _label_xy(points: list[dict], frac: float, from_start: bool,
              text: str, m: Measurer) -> tuple[float, float]:
    """基数文本放在边段旁；若自己的转弯竖线会压到文字，向右让开。"""
    x, y = _edge_point_at(points, frac, from_start)
    # 抬高 9px：Crow's Foot 的可选圆圈在端点前 20px、半径 4，
    # 文字盒底边必须留在圆圈上沿之上，否则 0..N 会压住符号。
    x, y = x + 5, y - 9
    w = m.width(text, 11.0)
    for _ in range(2):                         # 让开一次后仍可能撞下一根竖线
        for a, b in _edge_segments(points):
            if abs(a["x"] - b["x"]) <= 0.5:
                xv = a["x"]
                lo, hi = sorted((a["y"], b["y"]))
                if x - 1 <= xv <= x + w + 1 and not (hi < y - 9 or lo > y + 3):
                    x = xv + 4
    return x, y


def _edge_label_xy(points: list[dict], text: str, m: Measurer) -> tuple[float, float]:
    """关系名放在最长边段中点上方/右侧，避开端点基数符号。"""
    if len(points) < 2:
        return 0.0, 0.0
    a, b = max(_edge_segments(points),
               key=lambda s: abs(s[0]["x"] - s[1]["x"]) + abs(s[0]["y"] - s[1]["y"]))
    mx, my = (a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2
    w = m.width(text, 11.0)
    if abs(a["x"] - b["x"]) >= abs(a["y"] - b["y"]):
        return mx - w / 2, my - 13.0
    return mx + 8.0, my + 4.0


def _labels(d: dict, lay: dict, m: Measurer) -> list[dict]:
    labels = []
    for e in lay["edges"]:
        card = e.get("cardinality") or {}
        if card.get("from") and e["points"]:
            text = str(card["from"])
            x, y = _label_xy(e["points"], 0.25, True, text, m)
            w = m.width(text, 11)
            labels.append({"text": text, "x": x, "y": y, "edge": e["id"], "end": "from",
                           "kind": "card", "id": f"card:{e['id']}.from",
                           "box": (x, y - 9, x + w, y + 2)})
        if card.get("to") and e["points"]:
            text = str(card["to"])
            x, y = _label_xy(e["points"], 0.75, False, text, m)
            w = m.width(text, 11)
            labels.append({"text": text, "x": x, "y": y, "edge": e["id"], "end": "to",
                           "kind": "card", "id": f"card:{e['id']}.to",
                           "box": (x, y - 9, x + w, y + 2)})
        text = str(e.get("label") or "").strip()
        if text and e.get("points"):
            x, y = _edge_label_xy(e["points"], text, m)
            w = m.width(text, 11)
            labels.append({"text": text, "x": x, "y": y, "edge": e["id"], "end": "mid",
                           "kind": "edge", "id": f"edge-label:{e['id']}",
                           "box": (x, y - 9, x + w, y + 2)})
    return labels


def _texts(d: dict, lay: dict, attrs: list[dict], m: Measurer) -> list[dict]:
    texts = []
    for n in lay["nodes"]:
        label_y = n["y"] + 19 if lay.get("notation") == "crowsfoot" else n["y"] + n["height"] / 2
        texts.append({"id": n["id"], "text": n["label"], "x": n["x"] + n["width"] / 2,
                      "y": label_y, "w": m.width(n["label"], LABEL_FS), "h": LABEL_FS,
                      "kind": "node"})
    for a in attrs:
        texts.append({"id": a["id"], "text": a["label"], "x": a["x"] + a["width"] / 2,
                      "y": a["y"] + a["height"] / 2, "w": m.width(a["label"], ATTR_FS), "h": ATTR_FS,
                      "kind": "attr"})
    if lay.get("notation") == "crowsfoot":
        for n in lay["nodes"]:
            for i, a in enumerate(n.get("attributes") or []):
                name = str(a.get("name") or "")
                texts.append({"id": f"{n['id']}.{name}", "text": name,
                              "x": n["x"] + 12 + m.width(name, ATTR_FS) / 2,
                              "y": n["y"] + 42 + i * 24, "w": m.width(name, ATTR_FS),
                              "h": ATTR_FS, "kind": "cell"})
    return texts


def _simple_chen(d: dict, m: Measurer) -> dict | None:
    """一个联系连两个实体的常见陈氏图：实体左右、菱形居中。

    ELK 分层会把两个实体都放在菱形左侧（星形），视觉上不像教材；这里只对
    "1 个联系 + 2 个实体 + 2 条参与边" 做简单星形，其余仍走 ELK。
    """
    rels = [n for n in d["nodes"] if n["kind"] == "relationship"]
    if len(rels) != 1 or len(d["edges"]) != 2:
        return None
    rel = rels[0]
    ent_ids = []
    for e in d["edges"]:
        a, b = e["from"]["node"], e["to"]["node"]
        if rel["id"] not in (a, b):
            return None
        other = b if a == rel["id"] else a
        if other not in ent_ids:
            ent_ids.append(other)
    if len(ent_ids) != 2:
        return None
    sizes = _sizes(d, m, "chen")
    by_id = {n["id"]: n for n in d["nodes"]}
    a, b = ent_ids
    aw, ah = sizes[a]
    bw, bh = sizes[b]
    rw, rh = sizes[rel["id"]]
    ax, ay = 40.0, 220.0
    rx = ax + aw + 170.0
    ry = ay + (ah - rh) / 2
    bx = rx + rw + 170.0
    by = ay + (ah - bh) / 2
    nodes = [
        {"id": a, "kind": by_id[a]["kind"], "label": by_id[a]["label"], "x": ax, "y": ay, "width": aw, "height": ah},
        {"id": rel["id"], "kind": rel["kind"], "label": rel["label"], "x": rx, "y": ry, "width": rw, "height": rh},
        {"id": b, "kind": by_id[b]["kind"], "label": by_id[b]["label"], "x": bx, "y": by, "width": bw, "height": bh},
    ]
    pos = {n["id"]: n for n in nodes}
    edges = []
    for e in d["edges"]:
        s, t = pos[e["from"]["node"]], pos[e["to"]["node"]]
        if s["x"] < t["x"]:
            pts = [{"x": s["x"] + s["width"], "y": s["y"] + s["height"] / 2},
                   {"x": t["x"], "y": t["y"] + t["height"] / 2}]
        else:
            pts = [{"x": s["x"], "y": s["y"] + s["height"] / 2},
                   {"x": t["x"] + t["width"], "y": t["y"] + t["height"] / 2}]
        edges.append({**e, "points": pts})
    return {"nodes": nodes, "edges": edges, "order": [a, rel["id"], b],
            "engine": {"layout": "chen-star", "version": "1", "options": "simple-star"}}


def _chen(d: dict, m: Measurer) -> dict:
    sizes = _sizes(d, m, "chen")
    lay = _simple_chen(d, m) or elk.layout_er(d, sizes)
    by_id = {n["id"]: n for n in d["nodes"]}
    for n in lay["nodes"]:
        src = by_id.get(n["id"]) or {}
        n["weak"] = bool(src.get("weak"))
        n["identifying"] = bool(src.get("identifying"))
    attrs, problems = _place_attrs(d, lay, m)
    labels = _labels(d, lay, m)
    texts = _texts(d, lay, attrs, m)
    max_x = max([n["x"] + n["width"] for n in lay["nodes"]] +
                [a["x"] + a["width"] for a in attrs] +
                [p["x"] for e in lay["edges"] for p in e["points"]] + [0])
    max_y = max([n["y"] + n["height"] for n in lay["nodes"]] +
                [a["y"] + a["height"] for a in attrs] +
                [p["y"] for e in lay["edges"] for p in e["points"]] + [0])
    return {**lay, "notation": "chen", "attrs": attrs, "labels": labels, "texts": texts,
            "bounds": {"maxX": max_x, "maxY": max_y}, "problems": problems}


def _crowsfoot(d: dict, m: Measurer) -> dict:
    sizes = _sizes(d, m, "crowsfoot")
    lay = elk.layout_er(d, sizes)
    for n in lay["nodes"]:
        n["attributes"] = next((x.get("attributes") or [] for x in d["nodes"] if x["id"] == n["id"]), [])
    labels = _labels(d, lay, m)
    texts = _texts(d, lay, [], m)
    max_x = max([n["x"] + n["width"] for n in lay["nodes"]] +
                [p["x"] for e in lay["edges"] for p in e["points"]] + [0])
    max_y = max([n["y"] + n["height"] for n in lay["nodes"]] +
                [p["y"] for e in lay["edges"] for p in e["points"]] + [0])
    return {**lay, "notation": "crowsfoot", "attrs": [], "labels": labels, "texts": texts,
            "bounds": {"maxX": max_x, "maxY": max_y}, "problems": []}


def _text(text: str, x: float, y: float, **attrs) -> str:
    opts = " ".join(f'{k.replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items())
    return f'<text x="{x:.1f}" y="{y:.1f}" {opts}>{escape(text)}</text>'


def _many(value) -> bool:
    s = str(value or "").lower()
    return any(ch in s for ch in ("n", "m", "*"))


def _optional(value) -> bool:
    """0..1 / 0..N：Crow's Foot 在端点前加空心圆。"""
    s = str(value or "").lower()
    return "0" in s or "zero" in s


def _crowfoot_segments(points: list[dict], card: dict, edge: str = "") -> list[dict]:
    """Crow's Foot 基数符号的几何段；渲染与门禁共用，避免“画的不等于量的”。"""
    out: list[dict] = []
    if len(points) < 2:
        return out
    ends = [("from", points[0], points[1]), ("to", points[-1], points[-2])]
    for end, pt, prev in ends:
        value = card.get(end)
        if not value:
            continue
        dx, dy = pt["x"] - prev["x"], pt["y"] - prev["y"]
        length = math.hypot(dx, dy) or 1.0
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        if _optional(value):
            # 空心圆放在端点前 20px（短边取一半），与端点上的单杠/鸦爪分开。
            back = min(20.0, length / 2)
            cx, cy = pt["x"] - ux * back, pt["y"] - uy * back
            ring = []
            for i in range(8):
                ang = math.radians(45.0 * i)
                ring.append({"x": cx + 4.0 * math.cos(ang),
                             "y": cy + 4.0 * math.sin(ang)})
            for i in range(8):
                out.append({"edge": edge, "end": end,
                            "a": ring[i], "b": ring[(i + 1) % 8]})
        if _many(value):
            for k in (-5, 0, 5):
                out.append({
                    "edge": edge, "end": end,
                    "a": {"x": pt["x"], "y": pt["y"]},
                    "b": {"x": pt["x"] - ux * 12 + px * k,
                          "y": pt["y"] - uy * 12 + py * k},
                })
        else:
            out.append({
                "edge": edge, "end": end,
                "a": {"x": pt["x"] + px * 7, "y": pt["y"] + py * 7},
                "b": {"x": pt["x"] - px * 7, "y": pt["y"] - py * 7},
            })
    return out


def _crowfoot_symbols(points: list[dict], card: dict, edge: str = "") -> list[str]:
    out = []
    for seg in _crowfoot_segments(points, card, edge):
        a, b = seg["a"], seg["b"]
        out.append(f'<line x1="{a["x"]:.1f}" y1="{a["y"]:.1f}" '
                   f'x2="{b["x"]:.1f}" y2="{b["y"]:.1f}" '
                   f'stroke="#444" stroke-width="1.1" data-decoration="1"/>')
    return out


def build_er_scene(lay: dict, m: Measurer,
                   label_out: list[dict] | None = None) -> dict:
    """单页 ER 的 diagram-scene；body_parts 与旧 _body 逐字节同序。"""
    elements: list[dict] = []
    body: list[str] = []

    def push(raw: str, pid: str, parts: list[dict]) -> None:
        parts.append(scene.part(raw, pid))
        body.append(raw)

    # 连接线先画，图形压在上面。
    for e in lay["edges"]:
        eid = f'edge:{e["id"]}'
        parts: list[dict] = []
        pts = " ".join(f'{p["x"] + MARGIN:.1f},{p["y"] + MARGIN:.1f}'
                       for p in e["points"])
        push(f'<polyline data-edge="{escape(e["id"])}" points="{pts}" '
             f'fill="none" stroke="#666" stroke-width="1.2"/>',
             f"{eid}:p0", parts)
        if lay["notation"] == "crowsfoot":
            for i, raw in enumerate(_crowfoot_symbols(
                    [{"x": p["x"] + MARGIN, "y": p["y"] + MARGIN}
                     for p in e["points"]],
                    e.get("cardinality") or {}, e["id"])):
                push(raw, f"{eid}:p{i + 1}", parts)
        xs = [p["x"] + MARGIN for p in e["points"]]
        ys = [p["y"] + MARGIN for p in e["points"]]
        elements.append({
            "id": eid, "kind": "edge", "edge_id": e["id"],
            "from": e.get("from"), "to": e.get("to"),
            "points": [[round(p["x"] + MARGIN, 1), round(p["y"] + MARGIN, 1)]
                       for p in e["points"]],
            "box": [round(min(xs), 1), round(min(ys), 1),
                    round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)],
            "parts": parts,
        })

    for a in lay.get("attrs") or []:
        if not a.get("points"):
            continue
        aid = f'connector:{a["id"]}'
        pts = " ".join(f'{p["x"] + MARGIN:.1f},{p["y"] + MARGIN:.1f}'
                       for p in a["points"])
        raw = (f'<polyline data-attr-connector="{escape(a["id"])}" points="{pts}" '
               f'fill="none" stroke="#a0783c" stroke-width="1"/>')
        parts = [scene.part(raw, f"{aid}:p0")]
        body.append(raw)
        xs = [p["x"] + MARGIN for p in a["points"]]
        ys = [p["y"] + MARGIN for p in a["points"]]
        elements.append({
            "id": aid, "kind": "connector", "connector_id": a["id"],
            "attr_id": a["id"], "points": [
                [round(p["x"] + MARGIN, 1), round(p["y"] + MARGIN, 1)]
                for p in a["points"]],
            "box": [round(min(xs), 1), round(min(ys), 1),
                    round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)],
            "parts": parts,
        })

    for n in lay["nodes"]:
        nid = f'node:{n["id"]}'
        x, y = n["x"] + MARGIN, n["y"] + MARGIN
        ww, hh = n["width"], n["height"]
        parts: list[dict] = []
        texts: list[dict] = []
        if n["kind"] == "relationship":
            pts = (f"{x + ww / 2:.1f},{y:.1f} {x + ww:.1f},{y + hh / 2:.1f} "
                   f"{x + ww / 2:.1f},{y + hh:.1f} {x:.1f},{y + hh / 2:.1f}")
            ident = ' data-identifying="1"' if n.get("identifying") else ""
            push(f'<polygon data-node="{escape(n["id"])}"{ident} points="{pts}" '
                 f'fill="#fff4e5" stroke="#9a5b13" stroke-width="1.4"/>',
                 f"{nid}:p0", parts)
            if n.get("identifying"):
                cx, cy = x + ww / 2, y + hh / 2
                inner = (f"{cx:.1f},{y + 5:.1f} {x + ww - 5:.1f},{cy:.1f} "
                         f"{cx:.1f},{y + hh - 5:.1f} {x + 5:.1f},{cy:.1f}")
                push(f'<polygon points="{inner}" fill="none" stroke="#9a5b13" '
                     f'stroke-width="1" data-decoration="1" '
                     f'data-identifying-inner="1"/>',
                     f"{nid}:p1", parts)
        else:
            weak = ' data-weak="1"' if n.get("weak") else ""
            push(f'<rect data-node="{escape(n["id"])}"{weak} x="{x:.1f}" y="{y:.1f}" '
                 f'width="{ww:.1f}" height="{hh:.1f}" fill="#eef6ff" '
                 f'stroke="#2f5d8a" stroke-width="1.4"/>',
                 f"{nid}:p0", parts)
            if n.get("weak"):
                iw, ih = max(1.0, ww - 8), max(1.0, hh - 8)
                push(f'<rect x="{x + 4:.1f}" y="{y + 4:.1f}" width="{iw:.1f}" '
                     f'height="{ih:.1f}" fill="none" stroke="#2f5d8a" '
                     f'stroke-width="1" data-decoration="1" data-weak-inner="1"/>',
                     f"{nid}:p1", parts)
        if lay["notation"] == "chen":
            push(_text(n["label"], x + ww / 2, y + hh / 2,
                       text_anchor="middle", font_size="14", fill="#111"),
                 f"{nid}:t0", parts)
            texts.append({"text": n["label"], "x": round(x + ww / 2, 1),
                          "y": round(y + hh / 2, 1)})
        else:
            push(_text(n["label"], x + ww / 2, y + 19,
                       text_anchor="middle", font_size="14", fill="#111"),
                 f"{nid}:t0", parts)
            texts.append({"text": n["label"], "x": round(x + ww / 2, 1),
                          "y": round(y + 19, 1)})
            attrs = n.get("attributes") or []
            push(f'<rect x="{x:.1f}" y="{y + 30:.1f}" width="{ww:.1f}" '
                 f'height="1" fill="#9bb7d0" data-decoration="1"/>',
                 f"{nid}:p{len(parts)}", parts)
            for i, a in enumerate(attrs):
                yy = y + 42 + i * 24
                push(_text(str(a.get("name") or ""), x + 12, yy,
                           font_size="12", fill="#222"),
                     f"{nid}:t{i + 1}", parts)
                texts.append({"text": str(a.get("name") or ""),
                              "x": round(x + 12, 1), "y": round(yy, 1)})
                if a.get("key"):
                    push(f'<line x1="{x + 12:.1f}" y1="{yy + 3:.1f}" '
                         f'x2="{x + 12 + m.width(str(a.get("name") or ""), ATTR_FS):.1f}" '
                         f'y2="{yy + 3:.1f}" stroke="#333" stroke-width="0.8" '
                         f'data-decoration="1"/>',
                         f"{nid}:p{len(parts)}", parts)
        elements.append({
            "id": nid, "kind": "node", "node_id": n["id"],
            "node_kind": n["kind"], "label": n["label"],
            "box": [round(x, 1), round(y, 1), float(ww), float(hh)],
            "text": texts, "parts": parts,
        })

    for a in lay.get("attrs") or []:
        aid = f'attr:{a["id"]}'
        x, y = a["x"] + MARGIN, a["y"] + MARGIN
        kind = a.get("kind") or "normal"
        kind_attr = f' data-attr-kind="{kind}"' if kind != "normal" else ""
        composite = ' data-composite="1"' if kind == "composite" else ""
        dashed = ' stroke-dasharray="5 4"' if kind == "derived" else ""
        parts: list[dict] = []
        push(f'<ellipse data-attr="{escape(a["id"])}"{kind_attr}{composite} '
             f'cx="{x + a["width"] / 2:.1f}" cy="{y + a["height"] / 2:.1f}" '
             f'rx="{a["width"] / 2:.1f}" ry="{a["height"] / 2:.1f}" '
             f'fill="#fffdf5" stroke="#8a6a33" stroke-width="1"{dashed}/>',
             f"{aid}:p0", parts)
        if kind == "multivalued":
            push(f'<ellipse cx="{x + a["width"] / 2:.1f}" '
                 f'cy="{y + a["height"] / 2:.1f}" '
                 f'rx="{max(1.0, a["width"] / 2 - 4):.1f}" '
                 f'ry="{max(1.0, a["height"] / 2 - 3):.1f}" '
                 f'fill="none" stroke="#8a6a33" stroke-width="1" '
                 f'data-decoration="1"/>', f"{aid}:p1", parts)
        push(_text(a["label"], x + a["width"] / 2, y + a["height"] / 2,
                   text_anchor="middle", font_size="12", fill="#111"),
             f"{aid}:t0", parts)
        if a.get("key") or a.get("partial"):
            tw = m.width(a["label"], ATTR_FS)
            dash = ' stroke-dasharray="4 3"' if a.get("partial") else ""
            partial = ' data-partial="1"' if a.get("partial") else ""
            push(f'<line x1="{x + a["width"] / 2 - tw / 2:.1f}" '
                 f'y1="{y + a["height"] / 2 + 10:.1f}" '
                 f'x2="{x + a["width"] / 2 + tw / 2:.1f}" '
                 f'y2="{y + a["height"] / 2 + 10:.1f}" '
                 f'stroke="#333" stroke-width="0.8"{dash}{partial} '
                 f'data-decoration="1"/>', f"{aid}:p{len(parts)}", parts)
        elements.append({
            "id": aid, "kind": "attribute", "attr_id": a["id"],
            "owner": a.get("owner"), "attr_kind": kind,
            "label": a["label"],
            "box": [round(x, 1), round(y, 1), float(a["width"]),
                    float(a["height"])],
            "text": [{"text": a["label"], "x": round(x + a["width"] / 2, 1),
                      "y": round(y + a["height"] / 2, 1)}],
            "parts": parts,
        })

    for lab in lay.get("labels") or []:
        if label_out is not None:
            label_out.append({"id": lab.get("id") or f"card:{lab['edge']}",
                              "box": lab.get("box"),
                              "x": lab["x"] + MARGIN, "y": lab["y"] + MARGIN})
        extra = (f' data-text-id="{escape(str(lab.get("id") or ""))}"'
                 if lab.get("id") else "")
        if lab.get("kind") == "edge":
            raw = (f'<text data-edge-label="{escape(lab["edge"])}"{extra} '
                   f'x="{lab["x"] + MARGIN:.1f}" y="{lab["y"] + MARGIN:.1f}" '
                   f'font-size="11" fill="#555">{escape(lab["text"])}</text>')
            kind = "edge_label"
        else:
            raw = (f'<text data-cardinality="{escape(lab["edge"])}"{extra} '
                   f'x="{lab["x"] + MARGIN:.1f}" y="{lab["y"] + MARGIN:.1f}" '
                   f'font-size="11" fill="#555">{escape(lab["text"])}</text>')
            kind = "cardinality"
        lid = f'label:{lab.get("id") or kind + ":" + lab["edge"]}'
        p = scene.part(raw, f"{lid}:p0")
        body.append(raw)
        elements.append({
            "id": lid, "kind": "label", "label_kind": kind,
            "edge_id": lab["edge"], "text": lab["text"],
            "x": round(lab["x"] + MARGIN, 1), "y": round(lab["y"] + MARGIN, 1),
            "box": ([round(lab["box"][0] + MARGIN, 1), round(lab["box"][1] + MARGIN, 1),
                     round(lab["box"][2] - lab["box"][0], 1),
                     round(lab["box"][3] - lab["box"][1], 1)]
                    if lab.get("box") else []),
            "parts": [p],
        })

    w = int(max(1, lay["bounds"]["maxX"] + MARGIN * 2))
    h = int(max(1, lay["bounds"]["maxY"] + MARGIN * 2))
    chrome = scene.chrome()
    chrome["defs"] = ""
    chrome["open"] = ('<g font-family="Microsoft YaHei, Noto Sans CJK SC, '
                      'sans-serif">')
    return {"schema": scene.SCENE_SCHEMA,
            "page": {"index": 1, "count": 1, "width": w, "height": h,
                     "viewBox": [0, 0, w, h], "margin": MARGIN},
            "elements": elements, "body_parts": body, "chrome": chrome}


def _body(lay: dict, m: Measurer, label_out: list[dict] | None = None) -> list[str]:
    return build_er_scene(lay, m, label_out)["body_parts"]


def render(lay: dict, m: Measurer) -> str:
    return scene.emit_svg(build_er_scene(lay, m))


def paginate(lay: dict, m: Measurer, page_height: float, title: str = "",
             break_before: set[str] | None = None,
             optimize_breaks: bool = False) -> list[dict]:
    """ER 分页：实体与自己的属性环先并成纵向单元，再按单元分带。"""
    units = _pagination_units(lay)
    labels: list[dict] = []
    base = build_er_scene(lay, m, labels)
    return paginate_layout(lay, page_height, base["body_parts"], units, title,
                           labels=labels, break_before=break_before,
                           optimize_breaks=optimize_breaks, base_scene=base)


def paginate_columns(lay: dict, m: Measurer, page_width: float, title: str = "",
                     break_before: set[str] | None = None,
                     optimize_breaks: bool = False) -> list[dict]:
    """ER 横向分栏：实体+属性环仍是不可切单元，按 x 区间分栏。

    ER 没有 RL/BT 方向，页码始终从左到右。属性环横向重叠的单元会被合并；
    纵向长链可能只剩一栏，这是“不切实体/属性”的保守结果，不是漏页。
    """
    units = _pagination_units(lay)
    labels: list[dict] = []
    base = build_er_scene(lay, m, labels)
    return paginate_columns_impl(lay, page_width, base["body_parts"], units, title,
                                 labels=labels, break_before=break_before,
                                 optimize_breaks=optimize_breaks, base_scene=base)


def _pagination_units(lay: dict) -> list[dict]:
    """实体 + 自己的属性椭圆 = 一个单元；纵向区间相交的单元由分页器合并。

    不能只按节点切页：属性环会跨到实体上下方，切开会留下半个椭圆。
    """
    nodes = {n["id"]: n for n in lay["nodes"]}
    units: list[dict] = []
    for n in lay["nodes"]:
        x0, y0 = n["x"], n["y"]
        x1, y1 = n["x"] + n["width"], n["y"] + n["height"]
        ids = [n["id"]]
        for a in lay.get("attrs") or []:
            if a.get("owner") != n["id"]:
                continue
            x0, y0 = min(x0, a["x"]), min(y0, a["y"])
            x1, y1 = max(x1, a["x"] + a["width"]), max(y1, a["y"] + a["height"])
        units.append({"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0, "ids": ids})
    for a in lay.get("attrs") or []:
        if a.get("owner") in nodes:
            continue
        units.append({"x": a["x"], "y": a["y"], "width": a["width"],
                      "height": a["height"], "ids": [a["id"]]})
    return units


def _refresh_bounds(lay: dict) -> dict:
    xs, ys = [], []
    for n in lay["nodes"]:
        xs += [n["x"], n["x"] + n["width"]]
        ys += [n["y"], n["y"] + n["height"]]
    for a in lay.get("attrs") or []:
        xs += [a["x"], a["x"] + a["width"]]
        ys += [a["y"], a["y"] + a["height"]]
    for e in lay["edges"]:
        xs += [p["x"] for p in e["points"]]
        ys += [p["y"] for p in e["points"]]
    for t in lay.get("labels") or []:
        xs.append(t["x"])
        ys.append(t["y"])
    for t in lay.get("texts") or []:
        xs.append(t["x"])
        ys.append(t["y"])
    lay["bounds"] = {"maxX": max(xs + [0]), "maxY": max(ys + [0])}
    return lay


def _normalize(lay: dict) -> dict:
    xs, ys = [], []
    for n in lay["nodes"]:
        xs += [n["x"], n["x"] + n["width"]]
        ys += [n["y"], n["y"] + n["height"]]
    for a in lay.get("attrs") or []:
        xs += [a["x"], a["x"] + a["width"]]
        ys += [a["y"], a["y"] + a["height"]]
    for e in lay["edges"]:
        xs += [p["x"] for p in e["points"]]
        ys += [p["y"] for p in e["points"]]
    for t in lay.get("labels") or []:
        xs.append(t["x"])
        ys.append(t["y"])
    for t in lay.get("texts") or []:
        xs.append(t["x"])
        ys.append(t["y"])
    dx = -min(xs) if xs and min(xs) < 0 else 0
    dy = -min(ys) if ys and min(ys) < 0 else 0
    if dx or dy:
        for n in lay["nodes"]:
            n["x"] += dx
            n["y"] += dy
        for a in lay.get("attrs") or []:
            a["x"] += dx
            a["y"] += dy
            for p in a.get("points") or []:
                p["x"] += dx
                p["y"] += dy
        for e in lay["edges"]:
            for p in e["points"]:
                p["x"] += dx
                p["y"] += dy
        for t in lay.get("labels") or []:
            t["x"] += dx
            t["y"] += dy
            if t.get("box"):
                t["box"] = (t["box"][0] + dx, t["box"][1] + dy,
                            t["box"][2] + dx, t["box"][3] + dy)
        for t in lay.get("texts") or []:
            t["x"] += dx
            t["y"] += dy
    return _refresh_bounds(lay)


def _center(node: dict) -> dict:
    return {"x": node["x"] + node["width"] / 2, "y": node["y"] + node["height"] / 2}


def _boundary_point(node: dict, target: dict) -> dict:
    """从节点中心射向 target，取与轴对齐矩形边界的交点。

    ER 骨架没有端口，边端点必须落在节点边界；pin 后用它重新挂接，
    不能把线头留在旧边界上。
    """
    c = _center(node)
    dx, dy = target["x"] - c["x"], target["y"] - c["y"]
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return {"x": c["x"] + node["width"] / 2, "y": c["y"]}
    sx = (node["width"] / 2) / abs(dx) if abs(dx) > 1e-9 else float("inf")
    sy = (node["height"] / 2) / abs(dy) if abs(dy) > 1e-9 else float("inf")
    s = min(sx, sy)
    return {"x": c["x"] + dx * s, "y": c["y"] + dy * s}


def _on_boundary(pt: dict, node: dict, eps: float = 1.0) -> bool:
    x0, y0 = node["x"], node["y"]
    x1, y1 = x0 + node["width"], y0 + node["height"]
    inside = x0 - eps <= pt["x"] <= x1 + eps and y0 - eps <= pt["y"] <= y1 + eps
    edge = (abs(pt["x"] - x0) <= eps or abs(pt["x"] - x1) <= eps or
            abs(pt["y"] - y0) <= eps or abs(pt["y"] - y1) <= eps)
    return inside and edge


def _route_er(start: dict, end: dict, nodes: list[dict]) -> list[dict]:
    """pin 后 ER 边的局部正交修补；候选按穿透少/弯少/短排序。"""
    if abs(start["x"] - end["x"]) <= 0.5 or abs(start["y"] - end["y"]) <= 0.5:
        return _dedupe([start, end])
    middles = [
        [{"x": end["x"], "y": start["y"]}],
        [{"x": start["x"], "y": end["y"]}],
    ]
    mid_x, mid_y = (start["x"] + end["x"]) / 2, (start["y"] + end["y"]) / 2
    middles.append([{"x": mid_x, "y": start["y"]}, {"x": mid_x, "y": end["y"]}])
    middles.append([{"x": start["x"], "y": mid_y}, {"x": end["x"], "y": mid_y}])
    best = None
    for mid in middles:
        pts = _dedupe([start, *mid, end])
        segs = _edge_segments(pts)
        pen = 0
        for a, b in segs:
            for n in nodes:
                if _seg_rect(a, b, (n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"])):
                    pen += 1
        length = sum(abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) for a, b in segs)
        score = (pen, len(pts), length)
        if best is None or score < best[0]:
            best = (score, pts)
    return best[1]


def _apply_er_overrides(lay: dict, d: dict, m: Measurer, ov: dict) -> dict:
    nodes = {n["id"]: n for n in lay["nodes"]}
    attrs = lay.get("attrs") or []
    moved: set[str] = set()
    for nid, pos in (ov.get("pins") or {}).items():
        node = nodes.get(nid)
        if node is None:
            continue
        nx, ny = float(pos["x"]), float(pos["y"])
        dx, dy = nx - node["x"], ny - node["y"]
        if abs(dx) > 0.01 or abs(dy) > 0.01:
            moved.add(nid)
        node["x"], node["y"] = nx, ny
        if nid in moved:
            for a in attrs:
                if a.get("owner") == nid:
                    a["x"] += dx
                    a["y"] += dy
                    for p in a.get("points") or []:
                        p["x"] += dx
                        p["y"] += dy

    waypoints = ov.get("waypoints") or {}
    violations: list[str] = []
    for e in lay["edges"]:
        eid = e["id"]
        src = nodes.get(e["from"]["node"])
        dst = nodes.get(e["to"]["node"])
        if not src or not dst:
            continue
        src_moved = e["from"]["node"] in moved
        dst_moved = e["to"]["node"] in moved
        if not (src_moved or dst_moved or eid in waypoints):
            continue
        start = _boundary_point(src, _center(dst)) if src_moved else dict(e["points"][0])
        end = _boundary_point(dst, _center(src)) if dst_moved else dict(e["points"][-1])
        if eid in waypoints:
            pts = [start] + [{"x": float(p[0]), "y": float(p[1])} for p in waypoints[eid]] + [end]
            pts = _dedupe(pts)
            for i, (a, b) in enumerate(_edge_segments(pts)):
                if abs(a["x"] - b["x"]) > 0.5 and abs(a["y"] - b["y"]) > 0.5:
                    violations.append(f"OVERRIDE_WAYPOINT_NOT_ORTHOGONAL(edge={eid},segment={i})")
        else:
            pts = _route_er(start, end, list(nodes.values()))
        e["points"] = pts

    if moved or waypoints:
        lay["labels"] = _labels(d, lay, m)
        lay["texts"] = _texts(d, lay, attrs, m)
        _refresh_bounds(lay)
        direction = str(d.get("direction", "LR")).upper()
        lay["order"] = [n["id"] for n in sorted(
            lay["nodes"], key=(lambda n: (n["x"], n["y"])) if direction == "LR"
            else (lambda n: (n["y"], n["x"])))]
    lay["override_violations"] = violations
    return lay


def layout(d: dict, m: Measurer, allow_dense: bool = False,
           overrides: dict | None = None) -> dict:
    d = _as_dict(d)
    notation, warnings, fatal = choose_notation(d, allow_dense)
    if notation == "chen":
        auto = [n["id"] for n in d["nodes"]
                if n["kind"] in ("entity", "relationship")
                and any(a.get("slot") is None for a in n.get("attributes") or [])]
        if auto:
            warnings.append(f"W_ER_ATTR_SLOT_AUTO(owners={','.join(auto)})")
    lay = _chen(d, m) if notation == "chen" else _crowsfoot(d, m)
    if fatal:
        lay.setdefault("problems", []).append(fatal)
    lay = _normalize(lay)
    if overrides:
        lay = _apply_er_overrides(lay, d, m, overrides)
    lay["warnings"] = warnings
    return lay


def check(lay: dict, m: Measurer, max_crossings: int = 0) -> dict:
    nodes = lay["nodes"]
    attrs = lay.get("attrs") or []
    boxes = nodes + attrs
    violations: list[str] = []
    for box in boxes:
        if box["x"] < -0.5 or box["y"] < -0.5:
            violations.append(f"LAYOUT_NEGATIVE_COORD(id={box['id']},x={box['x']:.1f},y={box['y']:.1f})")
    for e in lay["edges"]:
        for p in e.get("points") or []:
            if p["x"] < -0.5 or p["y"] < -0.5:
                violations.append(f"LAYOUT_NEGATIVE_COORD(edge={e['id']},x={p['x']:.1f},y={p['y']:.1f})")
                break
    node_map = {n["id"]: n for n in nodes}
    for e in lay["edges"]:
        pts = e.get("points") or []
        if len(pts) < 2:
            violations.append(f"ROUTE_ENDPOINT_ATTACH(edge={e['id']},end=missing)")
            continue
        for end, node_id, pt in (("from", e["from"]["node"], pts[0]),
                                 ("to", e["to"]["node"], pts[-1])):
            node = node_map.get(node_id)
            if not node or not _on_boundary(pt, node):
                violations.append(f"ROUTE_ENDPOINT_ATTACH(edge={e['id']},end={end})")
    overlaps = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if _box_box(boxes[i], boxes[j], 0):
                overlaps.append({"a": boxes[i]["id"], "b": boxes[j]["id"]})
                violations.append(f"LAYOUT_NODE_OVERLAP(a={boxes[i]['id']},b={boxes[j]['id']})")

    connectors = [(e["id"], e["points"]) for e in lay["edges"]]
    connectors += [(a["id"], a["points"]) for a in attrs]
    orth = total = 0
    penetrations = []
    for cid, pts in connectors:
        for a, b in _edge_segments(pts):
            total += 1
            if abs(a["x"] - b["x"]) <= 0.5 or abs(a["y"] - b["y"]) <= 0.5:
                orth += 1
            else:
                violations.append(f"ROUTE_NOT_ORTHOGONAL(edge={cid})")
            for box in boxes:
                hit = _seg_rect(a, b, (box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"]))
                if hit:
                    penetrations.append({"connector": cid, "box": box["id"]})
                    violations.append(f"ROUTE_PENETRATION(edge={cid},node={box['id']})")
    crossings = []
    for i in range(len(connectors)):
        for j in range(i + 1, len(connectors)):
            for a, b in _edge_segments(connectors[i][1]):
                for c, d in _edge_segments(connectors[j][1]):
                    pt = _seg_cross(a, b, c, d)
                    if pt:
                        crossings.append({"a": connectors[i][0], "b": connectors[j][0],
                                          "x": round(pt["x"], 2), "y": round(pt["y"], 2)})
    if len(crossings) > max_crossings:
        violations.append(f"ROUTE_CROSSING_COUNT(count={len(crossings)},max={max_crossings})")

    overlaps = []
    for i in range(len(connectors)):
        for j in range(i + 1, len(connectors)):
            for a, b in _edge_segments(connectors[i][1]):
                for c, d in _edge_segments(connectors[j][1]):
                    ov = _seg_overlap(a, b, c, d)
                    if ov > 1.0:
                        overlaps.append({"a": connectors[i][0], "b": connectors[j][0],
                                         "length": round(ov, 1)})
    if overlaps:
        for item in overlaps[:8]:
            violations.append(f"ROUTE_EDGE_OVERLAP(a={item['a']},b={item['b']},length={item['length']})")
        if len(overlaps) > 8:
            violations.append(f"ROUTE_OVERLAP_COUNT(count={len(overlaps)})")

    text_boxes = []
    for t in lay.get("texts") or []:
        w = t["w"]
        text_boxes.append((t["id"], (t["x"] - w / 2, t["y"] - t["h"] * 0.82,
                                    t["x"] + w / 2, t["y"] + t["h"] * 0.28)))
    # 基数文本（1/N/m:n）此前只画不量；它们和节点文字一样会互叠/被线穿。
    for lab in lay.get("labels") or []:
        w = m.width(str(lab["text"]), 11.0)
        tid = lab.get("id") or f"card:{lab['edge']}.{lab['end']}"
        text_boxes.append((tid, (lab["x"], lab["y"] - 9,
                                 lab["x"] + w, lab["y"] + 3)))
    symbols: list[dict] = []
    if lay.get("notation") == "crowsfoot":
        for e in lay["edges"]:
            symbols += _crowfoot_segments(e["points"], e.get("cardinality") or {}, e["id"])
    symbol_text: list[dict] = []
    symbol_overlaps: list[dict] = []
    for sym in symbols:
        for tid, box in text_boxes:
            hit = _seg_rect(sym["a"], sym["b"], box)
            if hit:
                symbol_text.append({"symbol": f"{sym['edge']}.{sym['end']}", "text": tid})
                violations.append(
                    f"ER_SYMBOL_TEXT_COLLISION(symbol={sym['edge']}.{sym['end']},text={tid})")
    for i in range(len(symbols)):
        for j in range(i + 1, len(symbols)):
            a, b = symbols[i], symbols[j]
            if a["edge"] == b["edge"] and a["end"] == b["end"]:
                continue
            if _seg_cross(a["a"], a["b"], b["a"], b["b"]):
                symbol_overlaps.append({
                    "a": f"{a['edge']}.{a['end']}", "b": f"{b['edge']}.{b['end']}"})
                violations.append(
                    f"ER_SYMBOL_OVERLAP(a={a['edge']}.{a['end']},b={b['edge']}.{b['end']})")

    for i in range(len(text_boxes)):
        for j in range(i + 1, len(text_boxes)):
            a, b = text_boxes[i][1], text_boxes[j][1]
            if min(a[2], b[2]) - max(a[0], b[0]) > 2 and min(a[3], b[3]) - max(a[1], b[1]) > 2:
                violations.append(f"TEXT_OVERLAP(a={text_boxes[i][0]},b={text_boxes[j][0]})")
    for cid, pts in connectors:
        for a, b in _edge_segments(pts):
            for tid, box in text_boxes:
                if _seg_rect(a, b, box):
                    violations.append(f"TEXT_LINE_CROSSED(text={tid})")
    for p in lay.get("problems") or []:
        violations.append(p)
    fan = {}
    for a in attrs:
        fan.setdefault((a["owner"], a.get("parent")), []).append(float(a.get("angle", 0.0)))
    gaps = []
    for _owner, angles in fan.items():
        if len(angles) < 2:
            continue
        angles = sorted(x % 360 for x in angles)
        for i in range(len(angles)):
            gaps.append((angles[(i + 1) % len(angles)] - angles[i]) % 360)
    min_gap = min(gaps) if gaps else None
    if min_gap is not None and min_gap < 20.0:
        violations.append(f"ER_ATTR_ANGLE_TIGHT(min={min_gap:.1f},limit=20)")
    return {
        "ok": not violations, "violations": violations,
        "notation": lay.get("notation"), "nodes": len(nodes), "edges": len(lay["edges"]),
        "attrs": len(attrs), "overlaps": overlaps[:10], "penetrations": penetrations[:10],
        "crossings": crossings[:10], "crossing_count": len(crossings),
        "overlap_count": len(overlaps),
        "overlap_length": round(sum(x["length"] for x in overlaps), 1),
        "orth_rate": round(orth / total * 100, 1) if total else None,
        "min_node_gap": None,
        "min_angle_gap": round(min_gap, 1) if min_gap is not None else None,
        "texts": len(text_boxes),
        "cardinalities": sum(1 for lab in lay.get("labels") or []
                             if lab.get("kind") != "edge"),
        "edge_labels": sum(1 for lab in lay.get("labels") or []
                           if lab.get("kind") == "edge"),
        "symbols": len(symbols),
        "symbol_text_collisions": symbol_text[:10],
        "symbol_overlaps": symbol_overlaps[:10],
    }
