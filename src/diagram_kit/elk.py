"""布局层：把 diagram/v1 转成 ELK JSON，调用 Node 桥，取回坐标。

模型序（MODEL_ORDER + NODES_AND_EDGES）不是可选优化：默认 GREEDY 会反转
主链中段，S1 的 flow-linear 顺序断言就是为此设的。
"""
from __future__ import annotations

import heapq
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from .errors import KitError
from .measure import Measurer

SIDE_TO_ELK = {
    "top": "NORTH", "right": "EAST", "bottom": "SOUTH", "left": "WEST",
}


def find_node() -> str | None:
    """Locate node; DDIAG_NODE wins, WB_NODE kept for migration."""
    env = os.environ.get("DDIAG_NODE") or os.environ.get("WB_NODE")
    if env and Path(env).exists():
        return env
    return shutil.which("node")


def _repo_root() -> Path:
    # src/diagram_kit/elk.py -> repository root
    return Path(__file__).resolve().parents[2]


def find_elkjs() -> str | None:
    """Locate the elkjs package directory.

    Resolution order:
    1. DDIAG_ELKJS (WB_ELKJS accepted for migration)
    2. DDIAG_ELK_HOME: either the package or its node_modules parent
    3. <repo>/node_modules/elkjs (local `npm install`)
    4. <cwd>/node_modules/elkjs
    5. ~/.cache/declarative-diagram/node_modules/elkjs
    """
    candidates: list[Path] = []
    env = os.environ.get("DDIAG_ELKJS") or os.environ.get("WB_ELKJS")
    if env:
        candidates.append(Path(env).expanduser())
    home = os.environ.get("DDIAG_ELK_HOME")
    if home:
        base = Path(home).expanduser()
        candidates += [base, base / "node_modules" / "elkjs"]
    root = _repo_root()
    candidates += [
        root / "node_modules" / "elkjs",
        Path.cwd() / "node_modules" / "elkjs",
        Path.home() / ".cache" / "declarative-diagram" / "node_modules" / "elkjs",
    ]
    for cand in candidates:
        if (cand / "package.json").is_file():
            return str(cand)
    return None


def _global(node_id: str, port_id: str) -> str:
    return f"{node_id}.{port_id}"


def _port_xy(w: float, h: float, side: str, offset: float) -> tuple[float, float]:
    """端口在节点局部坐标系的锚点；offset=0/1 对应边界的起点/终点。"""
    offset = 0.5 if offset is None else float(offset)
    if side == "top":
        return w * offset, 0.0
    if side == "bottom":
        return w * offset, h
    if side == "left":
        return 0.0, h * offset
    return w, h * offset


def _resolved_offsets(node: dict) -> dict[str, float]:
    """把“同侧未写 offset”的端口按 order 均分；显式 offset 原样保留。

    ELK 的 FIXED_ORDER 只保证顺序，实测会把 5 个端口均分到 [1/6..5/6]，
    用户写的 0/0.25/... 会被忽略；这里先算好，再用 FIXED_POS 钉住像素坐标。
    """
    groups: dict[str, list[tuple[int, dict]]] = {}
    for idx, port in enumerate(node.get("ports") or []):
        groups.setdefault(port["side"], []).append((idx, port))
    out: dict[str, float] = {}
    for _side, items in groups.items():
        items.sort(key=lambda t: (t[1].get("order", t[0]), t[0]))
        n = len(items)
        auto = [(i + 1.0) / (n + 1.0) for i in range(n)]
        used: set[float] = set()
        for (idx, port), cand in zip(items, auto):
            explicit = port.get("offset")
            if explicit is not None:
                out[port["id"]] = float(explicit)
                used.add(round(float(explicit), 6))
        for (idx, port), cand in zip(items, auto):
            if port.get("offset") is not None:
                continue
            value = cand
            if round(value, 6) in used:
                # 显式 offset 撞上自动均分点时，取最近的未占用 1/20 槽，保持确定。
                free = [i / 20.0 for i in range(1, 20) if round(i / 20.0, 6) not in used]
                value = min(free, key=lambda v: (abs(v - cand), v)) if free else cand
            out[port["id"]] = value
            used.add(round(value, 6))
    return out


def _node_obj(node: dict, sizes: dict[str, tuple[float, float]]) -> dict:
    w, h = sizes[node["id"]]
    offsets = _resolved_offsets(node)
    ports = []
    ordered = sorted(enumerate(node["ports"]), key=lambda t: (t[1].get("order", t[0]), t[0]))
    for idx, port in ordered:
        px, py = _port_xy(w, h, port["side"], offsets[port["id"]])
        ports.append({
            "id": _global(node["id"], port["id"]),
            "width": 0,
            "height": 0,
            "x": px,
            "y": py,
            "layoutOptions": {"org.eclipse.elk.port.side": SIDE_TO_ELK.get(port["side"], "SOUTH")},
        })
    return {
        "id": node["id"],
        "width": w,
        "height": h,
        "layoutOptions": {"org.eclipse.elk.portConstraints": "FIXED_POS"},
        "ports": ports,
    }


def _container_groups(d: dict) -> list[dict]:
    return [g for g in d.get("groups") or [] if g.get("layout") == "container"]


def _build_container_children(d: dict, sizes: dict[str, tuple[float, float]]) -> list[dict]:
    """把 container 组变成 ELK 子容器；未入组节点仍是根层节点。

    容器可以嵌套：父容器直接包含自己的成员节点和子容器。子容器按子树里
    第一个节点在 IR 中的位置参与排序，避免父组的直接节点被整体挤到前面。
    容器 padding 预留标题带（top=40），左右/底部 16。
    """
    groups = {g["id"]: g for g in _container_groups(d)}
    member_of = {nid: g["id"] for g in groups.values() for nid in g.get("nodes") or []}
    children_map: dict[str, list[str]] = {}
    for g in groups.values():
        parent = g.get("parent")
        if parent in groups:
            children_map.setdefault(parent, []).append(g["id"])
    objs = {node["id"]: _node_obj(node, sizes) for node in d["nodes"]}
    node_index = {node["id"]: i for i, node in enumerate(d["nodes"])}

    def first_index(gid: str) -> int:
        idx = [node_index[nid] for nid in groups[gid].get("nodes") or [] if nid in node_index]
        for child in children_map.get(gid, []):
            idx.append(first_index(child))
        return min(idx) if idx else 10 ** 9

    def top_group(gid: str) -> str:
        cur = gid
        while groups[cur].get("parent") in groups:
            cur = groups[cur]["parent"]
        return cur

    def build(gid: str) -> dict:
        items: list[tuple[int, dict]] = []
        for nid in groups[gid].get("nodes") or []:
            if nid in objs:
                items.append((node_index[nid], objs[nid]))
        for child in children_map.get(gid, []):
            items.append((first_index(child), build(child)))
        items.sort(key=lambda t: t[0])
        return {
            "id": gid,
            "layoutOptions": {
                "org.eclipse.elk.padding": "[top=40,left=16,bottom=16,right=16]",
            },
            "children": [item[1] for item in items],
        }

    children: list[dict] = []
    emitted: set[str] = set()
    for node in d["nodes"]:
        gid = member_of.get(node["id"])
        if not gid:
            children.append(objs[node["id"]])
            continue
        top = top_group(gid)
        if top in emitted:
            continue
        emitted.add(top)
        children.append(build(top))
    return children


def _flatten_children(children: list[dict], ox: float = 0.0, oy: float = 0.0,
                      groups: set[str] | None = None) -> tuple[list[dict], dict[str, dict]]:
    """把 ELK 嵌套容器坐标展开成绝对坐标；返回节点与容器框。"""
    groups = groups or set()
    nodes: list[dict] = []
    boxes: dict[str, dict] = {}
    for child in children or []:
        x = ox + float(child.get("x", 0))
        y = oy + float(child.get("y", 0))
        if child["id"] in groups and child.get("children") is not None:
            boxes[child["id"]] = {"x": x, "y": y,
                                  "width": child.get("width", 0),
                                  "height": child.get("height", 0)}
            sub_nodes, sub_boxes = _flatten_children(child.get("children") or [], x, y, groups)
            nodes.extend(sub_nodes)
            boxes.update(sub_boxes)
            continue
        nodes.append({"id": child["id"], "x": x, "y": y,
                      "width": child.get("width", 0), "height": child.get("height", 0),
                      "ports": child.get("ports") or []})
    return nodes, boxes


def _build_graph(d: dict, sizes: dict[str, tuple[float, float]],
                 probe: bool = False) -> dict:
    direction = "RIGHT" if str(d.get("direction", "TB")).upper() == "LR" else "DOWN"
    spacing = (d.get("constraints") or {}).get("spacing") or {}
    options = {
        "org.eclipse.elk.algorithm": "layered",
        "org.eclipse.elk.direction": direction,
        "org.eclipse.elk.edgeRouting": "ORTHOGONAL",
        "org.eclipse.elk.randomSeed": 1,
        # FIXED_POS 才认 offset 的像素锚点；FIXED_ORDER 只保顺序，实测会忽略 0.25 这类值。
        "org.eclipse.elk.portConstraints": "FIXED_POS",
        "org.eclipse.elk.layered.cycleBreaking.strategy": "MODEL_ORDER",
        "org.eclipse.elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
        "org.eclipse.elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
        "org.eclipse.elk.layered.spacing.nodeNodeBetweenLayers": spacing.get("layer", 64),
        "org.eclipse.elk.spacing.nodeNode": spacing.get("node", 40),
        "org.eclipse.elk.spacing.edgeNode": 24,
        "org.eclipse.elk.spacing.edgeEdge": 12,
        "org.eclipse.elk.spacing.portPort": 8,
        "org.eclipse.elk.layered.spacing.edgeNodeBetweenLayers": 20,
    }
    if probe:
        # 探针故意不建端口：让 ELK 自己选节点边界锚点，再从 sections 反推端口。
        options.pop("org.eclipse.elk.portConstraints", None)
    if _container_groups(d):
        options["org.eclipse.elk.hierarchyHandling"] = "INCLUDE_CHILDREN"
        children = _build_container_children(d, sizes)
    elif probe:
        children = [{"id": node["id"], "width": sizes[node["id"]][0],
                     "height": sizes[node["id"]][1]} for node in d["nodes"]]
    else:
        children = [_node_obj(node, sizes) for node in d["nodes"]]
    edges = []
    for edge in d["edges"]:
        edges.append({
            "id": edge["id"],
            "sources": ([edge["from"]["node"]] if probe
                        else [_global(edge["from"]["node"], edge["from"]["port"])]),
            "targets": ([edge["to"]["node"]] if probe
                        else [_global(edge["to"]["node"], edge["to"]["port"])]),
        })
    return {"id": "root", "layoutOptions": options, "children": children, "edges": edges}


def _close(a: dict, b: dict, tol: float = 1.2) -> bool:
    return abs(a["x"] - b["x"]) <= tol and abs(a["y"] - b["y"]) <= tol


def _back_edges(d: dict) -> set[str]:
    """DFS 找回边：目标在递归栈上即为 feedback edge。"""
    adj: dict[str, list[tuple[str, str]]] = {n["id"]: [] for n in d["nodes"]}
    for e in d["edges"]:
        a, b = e["from"]["node"], e["to"]["node"]
        if a in adj and b in adj:
            adj[a].append((b, e["id"]))
    starts = [n["id"] for n in d["nodes"] if n.get("kind") == "start"]
    roots = starts or [n["id"] for n in d["nodes"][:1]]
    state: dict[str, int] = {}
    back: set[str] = set()

    def visit(u: str) -> None:
        state[u] = 1
        for v, eid in adj.get(u, []):
            if state.get(v) == 1:
                back.add(eid)
            elif state.get(v, 0) == 0:
                visit(v)
        state[u] = 2

    for r in roots:
        if state.get(r, 0) == 0:
            visit(r)
    return back


def _dedupe(points: list[dict]) -> list[dict]:
    out: list[dict] = []
    for p in points:
        if out and _close(out[-1], p, 0.01):
            continue
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            if (abs(a["x"] - b["x"]) < 0.01 and abs(b["x"] - p["x"]) < 0.01) or \
                    (abs(a["y"] - b["y"]) < 0.01 and abs(b["y"] - p["y"]) < 0.01):
                out[-1] = p
                continue
        out.append(p)
    return out


def _route_back_edge(edge: dict, nodes: dict[str, dict], ports: dict[str, dict],
                     others: list[dict] | None = None) -> list[dict] | None:
    """回边：外侧车道 + 局部短绕行候选，按代价选。

    Visio 的环回边优先走本层 gutter，而不是整图最外圈；这里给 TB 回边
    增加“源侧直接上/下到目标高度”的局部候选，与原来的“先到最下方再
    绕外侧”候选一起比较。局部候选必须不穿节点、交叉/重叠更少才会赢。
    覆盖 TB 的 bottom→top 与 LR 的 right→left 回边；其它形状保留 ELK。
    """
    src = ports.get(_global(edge["from"]["node"], edge["from"]["port"]))
    dst = ports.get(_global(edge["to"]["node"], edge["to"]["port"]))
    if not src or not dst:
        return None
    tgt_node = nodes.get(edge["to"]["node"])
    if not tgt_node:
        return None
    min_x = min(n["x"] for n in nodes.values())
    max_x = max(n["x"] + n["width"] for n in nodes.values())
    min_y = min(n["y"] for n in nodes.values())
    max_y = max(n["y"] + n["height"] for n in nodes.values())
    others = others or []
    candidates: list[list[dict]] = []

    if src["side"] == "bottom" and dst["side"] == "top":
        lane = min_x - 24 if dst["x"] <= tgt_node["x"] + tgt_node["width"] / 2 else max_x + 24
        start_ext = {"x": src["x"], "y": src["y"] + 24}
        end_ext = {"x": dst["x"], "y": dst["y"] - 24}
        # 局部候选：从源侧直接横到车道，再上/下到目标高度。
        candidates.append([
            {"x": src["x"], "y": src["y"]},
            start_ext,
            {"x": lane, "y": start_ext["y"]},
            {"x": lane, "y": end_ext["y"]},
            end_ext,
            {"x": dst["x"], "y": dst["y"]},
        ])
        # 原候选：先到图底，再从外侧回绕。
        below = max_y + 24
        candidates.append([
            {"x": src["x"], "y": src["y"]},
            start_ext,
            {"x": start_ext["x"], "y": below},
            {"x": lane, "y": below},
            {"x": lane, "y": end_ext["y"]},
            end_ext,
            {"x": dst["x"], "y": dst["y"]},
        ])

    elif src["side"] == "right" and dst["side"] == "left":
        lane_y = min_y - 24 if dst["y"] <= tgt_node["y"] + tgt_node["height"] / 2 else max_y + 24
        start_ext = {"x": src["x"] + 24, "y": src["y"]}
        end_ext = {"x": dst["x"] - 24, "y": dst["y"]}
        right = max_x + 24
        candidates.append([
            {"x": src["x"], "y": src["y"]},
            start_ext,
            {"x": right, "y": start_ext["y"]},
            {"x": right, "y": lane_y},
            {"x": end_ext["x"], "y": lane_y},
            end_ext,
            {"x": dst["x"], "y": dst["y"]},
        ])

    if not candidates:
        return None

    def score(points: list[dict]) -> tuple:
        sc = _path_score(points, nodes, others)
        return (sc[0], sc[1], sc[2], sc[3], sc[4])

    return _dedupe(min(candidates, key=lambda p: (score(_dedupe(p)), len(p))))


def _edge_points(elk_edge: dict) -> list[dict]:
    pts: list[dict] = []
    for section in elk_edge.get("sections") or []:
        if not pts:
            pts.append({"x": section["startPoint"]["x"], "y": section["startPoint"]["y"]})
        for bp in section.get("bendPoints") or []:
            pts.append({"x": bp["x"], "y": bp["y"]})
        pts.append({"x": section["endPoint"]["x"], "y": section["endPoint"]["y"]})
    return pts


_STUB = 24.0
_SIDE_VEC = {
    "top": (0.0, -1.0), "bottom": (0.0, 1.0),
    "left": (-1.0, 0.0), "right": (1.0, 0.0),
}


def _apply_same_rank(nodes: list[dict], groups: list[list[str]],
                     direction: str) -> set[str]:
    """同层约束：把一组节点对齐到同一 y（TB/BT）或同一 x（LR/RL）。

    v1 是后布局对齐，不是 ELK 分层约束；先让“同一层”在几何上成立，边由
    pin 路由重接，再由门禁判断是否可读。目标坐标取组内最小值，保持确定性。
    """
    by_id = {n["id"]: n for n in nodes}
    moved: set[str] = set()
    vertical = direction in ("TB", "BT")
    for group in groups or []:
        members = [by_id[nid] for nid in group if nid in by_id]
        if len(members) < 2:
            continue
        target = min((m["y"] for m in members) if vertical else (m["x"] for m in members))
        for m in members:
            key = "y" if vertical else "x"
            if abs(m[key] - target) > 0.01:
                moved.add(m["id"])
            m[key] = target
    return moved


def _apply_order(work: dict, nodes: list[dict]) -> set[str]:
    """同层兄弟重排：按 constraints.order 交换槽位，并让自动端口跟随邻接顺序。

    只交换列出的节点在各自层内已占据的槽位：不跨层、不新增通道。固定 offset
    的端口不重排，显式锚点优先；冲突仍交给门禁。
    """
    order = (work.get("constraints") or {}).get("order") or []
    if len(order) < 2:
        return set()
    rank = {nid: i for i, nid in enumerate(order)}
    horizontal = str(work.get("direction", "TB")).upper() == "LR"
    layer_key = "x" if horizontal else "y"
    axis = "y" if horizontal else "x"
    layers: dict[float, list[dict]] = {}
    for n in nodes:
        layers.setdefault(round(float(n[layer_key]), 1), []).append(n)
    moved: set[str] = set()
    for layer in layers.values():
        picked = sorted([n for n in layer if n["id"] in rank],
                        key=lambda n: (rank[n["id"]], n[axis]))
        if len(picked) < 2:
            continue
        current = sorted(picked, key=lambda n: n[axis])
        centers = [n[axis] + (n["width"] if axis == "x" else n["height"]) / 2
                   for n in current]
        for node, center in zip(picked, centers):
            size = node["width"] if axis == "x" else node["height"]
            new = center - size / 2
            if abs(node[axis] - new) > 0.01:
                moved.add(node["id"])
            node[axis] = new
    _refresh_ports(nodes)
    if not moved:
        return moved

    # 自动端口跟随邻接节点的新左右/上下顺序：只处理“恰好一条边连到被移动
    # 节点”的端口，且全部是自动 offset；显式 offset 不抢用户的像素锚点。
    endpoints: dict[tuple[str, str], list[dict]] = {}
    for e in work.get("edges") or []:
        src = (e["from"]["node"], e["from"]["port"])
        dst = (e["to"]["node"], e["to"]["port"])
        endpoints.setdefault(src, []).append(e)
        endpoints.setdefault(dst, []).append(e)
    by_id = {n["id"]: n for n in nodes}
    for node in nodes:
        offsets = _resolved_offsets(node)
        for side in ("top", "right", "bottom", "left"):
            ports = [p for p in node.get("ports") or [] if p["side"] == side]
            picked: list[tuple[dict, dict, dict]] = []
            skip = False
            for port in ports:
                edges = endpoints.get((node["id"], port["port"])) or []
                if len(edges) != 1:
                    continue
                edge = edges[0]
                other_id = (edge["to"]["node"] if edge["from"]["node"] == node["id"]
                            else edge["from"]["node"])
                other = by_id.get(other_id)
                if other is None or other["id"] not in moved:
                    continue
                if port.get("offset") is not None and not port.get("auto"):
                    skip = True
                    break
                picked.append((port, other, edge))
            if skip or len(picked) < 2:
                continue
            along = "x" if side in ("top", "bottom") else "y"
            picked.sort(key=lambda t: t[0][along])
            by_other = sorted(picked, key=lambda t: (
                t[1][along] + (t[1]["width"] if along == "x" else t[1]["height"]) / 2,
                t[1]["id"]))
            values = sorted(offsets[p["id"]] for p, _o, _e in picked)
            for (port, _other, _edge), value in zip(by_other, values):
                port["offset"] = value
            moved.add(node["id"])
    _refresh_ports(nodes)
    return moved


def _apply_align(nodes: list[dict], align: dict) -> set[str]:
    """后布局轴对齐：x 组对齐左边缘，y 组对齐上边缘；目标取组内最小值。

    align 只移动节点，不改端口侧向；移动过的边由 pin 路由局部重接，再由门禁
    决定是否可读。同一节点可以同时出现在 x/y 组里，得到角点对齐。
    """
    by_id = {n["id"]: n for n in nodes}
    moved: set[str] = set()
    for axis in ("x", "y"):
        for group in (align or {}).get(axis) or []:
            members = [by_id[nid] for nid in group if nid in by_id]
            if len(members) < 2:
                continue
            target = min(m[axis] for m in members)
            for m in members:
                if abs(m[axis] - target) > 0.01:
                    moved.add(m["id"])
                m[axis] = target
    return moved


def _apply_pins(nodes: list[dict], pins: dict) -> set[str]:
    """后布局硬约束：pin 是节点左上角的绝对坐标，不是相对偏移。"""
    by_id = {n["id"]: n for n in nodes}
    moved: set[str] = set()
    for nid, pos in (pins or {}).items():
        node = by_id.get(nid)
        if node is None or not isinstance(pos, dict):
            continue
        x, y = float(pos["x"]), float(pos["y"])
        if abs(node["x"] - x) > 0.01 or abs(node["y"] - y) > 0.01:
            moved.add(nid)
        node["x"] = x
        node["y"] = y
    return moved


def _refresh_ports(nodes: list[dict]) -> None:
    for node in nodes:
        offsets = _resolved_offsets(node)
        for port in node.get("ports") or []:
            px, py = _port_xy(node["width"], node["height"], port["side"], offsets[port["id"]])
            port["x"] = node["x"] + px
            port["y"] = node["y"] + py


def _hits_node(a: dict, b: dict, node: dict) -> bool:
    """端口锚点落在边界上不算穿透；只判线段进入节点内部。"""
    x0, y0 = node["x"], node["y"]
    x1, y1 = x0 + node["width"], y0 + node["height"]
    eps = 0.5
    if abs(a["y"] - b["y"]) <= 0.5:
        y = a["y"]
        if not (y0 + eps < y < y1 - eps):
            return False
        lo, hi = sorted((a["x"], b["x"]))
        return min(hi, x1 - eps) > max(lo, x0 + eps) + eps
    if abs(a["x"] - b["x"]) <= 0.5:
        x = a["x"]
        if not (x0 + eps < x < x1 - eps):
            return False
        lo, hi = sorted((a["y"], b["y"]))
        return min(hi, y1 - eps) > max(lo, y0 + eps) + eps
    for i in range(1, 40):
        t = i / 40.0
        x = a["x"] + (b["x"] - a["x"]) * t
        y = a["y"] + (b["y"] - a["y"]) * t
        if x0 + eps < x < x1 - eps and y0 + eps < y < y1 - eps:
            return True
    return False


def _route_pin_edge(edge: dict, nodes: list[dict], port_abs: dict[str, dict],
                    lane: float = 0.0) -> list[dict] | None:
    """Pinned 节点移动后重接一条边：端口两侧加短桩，再选穿透最少/弯最少的正交路径。

    这不是完整避障路由：它只对 pin 影响的边做局部修补，其余边仍用 ELK 结果；
    任何穿透/交叉仍由 gates 判红，不静默生成畸形图。`lane` 给同一批被移动的
    边分配不同的中间线偏移（px），避免换槽位后的两条分支边共用一条横线。
    """
    src = port_abs.get(_global(edge["from"]["node"], edge["from"]["port"]))
    dst = port_abs.get(_global(edge["to"]["node"], edge["to"]["port"]))
    if not src or not dst:
        return None
    svx, svy = _SIDE_VEC.get(src["side"], (0.0, 1.0))
    dvx, dvy = _SIDE_VEC.get(dst["side"], (0.0, -1.0))
    s = {"x": src["x"], "y": src["y"]}
    t = {"x": dst["x"], "y": dst["y"]}
    s1 = {"x": s["x"] + svx * _STUB, "y": s["y"] + svy * _STUB}
    t1 = {"x": t["x"] + dvx * _STUB, "y": t["y"] + dvy * _STUB}

    middles: list[list[dict]] = []
    lane_mid: list[dict] | None = None
    if abs(s1["x"] - t1["x"]) <= 0.5 and abs(s1["y"] - t1["y"]) <= 0.5:
        middles.append([])
    elif abs(s1["x"] - t1["x"]) <= 0.5 or abs(s1["y"] - t1["y"]) <= 0.5:
        middles.append([])
    else:
        middles.append([{"x": t1["x"], "y": s1["y"]}])
        middles.append([{"x": s1["x"], "y": t1["y"]}])
        if src["side"] in ("top", "bottom") and dst["side"] in ("top", "bottom"):
            mid_y = (s1["y"] + t1["y"]) / 2.0 + lane
            lane_mid = [{"x": s1["x"], "y": mid_y}, {"x": t1["x"], "y": mid_y}]
            middles.append(lane_mid)
        if src["side"] in ("left", "right") and dst["side"] in ("left", "right"):
            mid_x = (s1["x"] + t1["x"]) / 2.0 + lane
            lane_mid = [{"x": mid_x, "y": s1["y"]}, {"x": mid_x, "y": t1["y"]}]
            middles.append(lane_mid)
    # 指定了车道偏移时，不让“少一个弯”的默认肘线把偏移候选挤掉，
    # 否则两条分支边仍会落在同一条横线上。
    if lane and lane_mid:
        middles = [lane_mid]

    best = None
    for mid in middles:
        pts = _dedupe([s, s1, *mid, t1, t])
        segs = list(zip(pts, pts[1:]))
        pen = sum(1 for a, b in segs for n in nodes if _hits_node(a, b, n))
        length = sum(abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) for a, b in segs)
        score = (pen, len(pts), length)
        if best is None or score < best[0]:
            best = (score, pts)
    return best[1] if best else None


def _apply_waypoints(edge_id: str, raw: list, port_abs: dict[str, dict],
                     model_edge: dict) -> tuple[list[dict] | None, list[str]]:
    """waypoints 是人工拐点；先接端口，再逐段检查是否正交，不偷偷插肘。"""
    src = port_abs.get(_global(model_edge["from"]["node"], model_edge["from"]["port"]))
    dst = port_abs.get(_global(model_edge["to"]["node"], model_edge["to"]["port"]))
    if not src or not dst:
        return None, [f"OVERRIDE_WAYPOINT_PORT_MISSING(edge={edge_id})"]
    pts = [{"x": src["x"], "y": src["y"]}]
    pts += [{"x": float(p[0]), "y": float(p[1])} for p in raw]
    pts.append({"x": dst["x"], "y": dst["y"]})
    problems = []
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        if abs(a["x"] - b["x"]) > 0.5 and abs(a["y"] - b["y"]) > 0.5:
            problems.append(f"OVERRIDE_WAYPOINT_NOT_ORTHOGONAL(edge={edge_id},segment={i})")
    return _dedupe(pts), problems


def _run_engine(graph: dict) -> tuple[dict, str, str]:
    node = find_node()
    if not node:
        raise KitError("E_ENV_MISSING", "找不到 node 可执行文件",
                       "安装 Node 22+，或设 DDIAG_NODE 指向 node 可执行文件")
    elkjs = find_elkjs()
    if not elkjs:
        raise KitError("E_ENV_MISSING", "找不到 elkjs 包",
                       "在项目根目录 npm install，或设 DDIAG_ELKJS 指向 node_modules/elkjs")
    try:
        version = json.loads((Path(elkjs) / "package.json").read_text(encoding="utf-8")).get("version", "unknown")
    except OSError:
        version = "unknown"
    tmp_base = os.environ.get("DDIAG_TMP") or tempfile.gettempdir()
    Path(tmp_base).mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"ddiag_{uuid.uuid4().hex[:8]}_", dir=tmp_base))
    inp, outp = tmp / "in.json", tmp / "out.json"
    outlog, errlog = tmp / "stdout.txt", tmp / "stderr.txt"
    try:
        # 这是布局内部临时文件，不是 docs；不能走 writer，否则会触发
        # after_write 钩子（collect/site 会把它误记成“文档过期”）。
        inp.write_text(json.dumps(graph, ensure_ascii=False),
                       encoding="utf-8", newline="\n")
        env = os.environ.copy()
        env["DDIAG_ELKJS"] = str(elkjs)
        env["WB_ELKJS"] = str(elkjs)
        runner = Path(__file__).with_name("elk_runner.js")
        with open(outlog, "wb") as out, open(errlog, "wb") as err:
            try:
                proc = subprocess.run(
                    [node, str(runner), str(inp), str(outp)],
                    cwd=str(_repo_root()), env=env, stdout=out, stderr=err, timeout=60,
                )
            except subprocess.TimeoutExpired:
                raise KitError("E_GATE_FAILED", "ELK 布局超时（60s）", "检查是否有巨大图或环")
        if proc.returncode != 0 or not outp.is_file():
            detail = errlog.read_text(encoding="utf-8", errors="replace")[-500:]
            raise KitError("E_GATE_FAILED", f"ELK 布局失败：{detail.strip() or '无 stderr'}",
                           "检查 elkjs 安装与 IR 端口是否合法")
        return json.loads(outp.read_text(encoding="utf-8")), version, node
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


GROUP_PAD = 12.0
GROUP_HEADER = 24.0


def _group_boxes(groups: list[dict], nodes: list[dict], measurer: Measurer) -> list[dict]:
    by_node = {n["id"]: n for n in nodes}
    by_group = {g["id"]: g for g in groups or []}
    children: dict[str, list[str]] = {}
    for g in groups or []:
        parent = g.get("parent")
        if parent in by_group:
            children.setdefault(parent, []).append(g["id"])
    memo: dict[str, dict] = {}

    def build(g: dict) -> dict | None:
        boxes: list[dict] = []
        for nid in g.get("nodes") or []:
            n = by_node.get(nid)
            if n:
                boxes.append(n)
        for child in children.get(g["id"], []):
            box = build(by_group[child])
            if box:
                boxes.append(box)
        if not boxes:
            return None
        x0 = min(b["x"] for b in boxes) - GROUP_PAD
        y0 = min(b["y"] for b in boxes) - GROUP_HEADER
        x1 = max(b["x"] + b["width"] for b in boxes) + GROUP_PAD
        y1 = max(b["y"] + b["height"] for b in boxes) + GROUP_PAD
        label_w = measurer.width(g.get("label", ""), 12.0) + 20
        width = max(x1 - x0, label_w)
        box = {"id": g["id"], "label": g.get("label", g["id"]),
               "x": x0, "y": y0, "width": width, "height": y1 - y0,
               "layout": g.get("layout", "visual"), "parent": g.get("parent"),
               "nodes": list(g.get("nodes") or [])}
        memo[g["id"]] = box
        return box

    out: list[dict] = []

    def emit(gid: str) -> None:
        box = memo.get(gid) or build(by_group[gid])
        if box:
            out.append(box)
        for child in children.get(gid, []):
            emit(child)

    for g in groups or []:
        if not g.get("parent"):
            emit(g["id"])
    return out


def _normalized_direction(d: dict) -> tuple[dict, str]:
    """把 BT/RL 变成镜像空间里的 TB/LR，返回 (图, 原方向)。

    端口 side 同步换边；这样 ELK 始终按“自顶向下/自左向右”布线，回边
    车道规则也不用为四个方向各写一套。坐标在布局后统一镜像。
    """
    raw = str(d.get("direction", "TB")).upper()
    if raw not in ("BT", "RL"):
        return d, raw
    swap = ({"top": "bottom", "bottom": "top"} if raw == "BT"
            else {"left": "right", "right": "left"})
    nodes = [{**n, "ports": [{**p, "side": swap.get(p["side"], p["side"])}
                             for p in n.get("ports") or []]} for n in d["nodes"]]
    return {**d, "direction": "TB" if raw == "BT" else "LR", "nodes": nodes}, raw


def _mirror_dir(direction: str, out_nodes: list[dict], out_edges: list[dict],
                groups: list[dict], lanes: list[dict] | None = None) -> dict:
    """把镜像空间的坐标翻回 BT/RL；同时把端口 side 换回用户声明。

    泳道也翻转：BT 的竖带标题从带顶移到带底，RL 的横带标题从带左移到带右。
    """
    lanes = lanes if lanes is not None else []
    swap = ({"top": "bottom", "bottom": "top"} if direction == "BT"
            else {"left": "right", "right": "left"})
    if direction == "BT":
        max_y = max([n["y"] + n["height"] for n in out_nodes] +
                    [p["y"] for e in out_edges for p in e["points"]] +
                    [g["y"] + g["height"] for g in groups] +
                    [x["y"] + x["height"] for x in lanes] + [0])
        for n in out_nodes:
            n["y"] = max_y - (n["y"] + n["height"])
            for p in n["ports"]:
                p["y"] = max_y - p["y"]
                p["side"] = swap.get(p["side"], p["side"])
        for e in out_edges:
            for p in e["points"]:
                p["y"] = max_y - p["y"]
        for g in groups:
            g["y"] = max_y - (g["y"] + g["height"])
        for lane in lanes:
            lane["y"] = max_y - (lane["y"] + lane["height"])
            lane["header_side"] = "bottom"
    else:
        max_x = max([n["x"] + n["width"] for n in out_nodes] +
                    [p["x"] for e in out_edges for p in e["points"]] +
                    [g["x"] + g["width"] for g in groups] +
                    [x["x"] + x["width"] for x in lanes] + [0])
        for n in out_nodes:
            n["x"] = max_x - (n["x"] + n["width"])
            for p in n["ports"]:
                p["x"] = max_x - p["x"]
                p["side"] = swap.get(p["side"], p["side"])
        for e in out_edges:
            for p in e["points"]:
                p["x"] = max_x - p["x"]
        for g in groups:
            g["x"] = max_x - (g["x"] + g["width"])
        for lane in lanes:
            lane["x"] = max_x - (lane["x"] + lane["width"])
            lane["header_side"] = "right"
    max_x = max([n["x"] + n["width"] for n in out_nodes] +
                [p["x"] for e in out_edges for p in e["points"]] +
                [g["x"] + g["width"] for g in groups] +
                [x["x"] + x["width"] for x in lanes] + [0])
    max_y = max([n["y"] + n["height"] for n in out_nodes] +
                [p["y"] for e in out_edges for p in e["points"]] +
                [g["y"] + g["height"] for g in groups] +
                [x["y"] + x["height"] for x in lanes] + [0])
    return {"maxX": max_x, "maxY": max_y}


def _apply_post_overrides(work: dict, nodes: list[dict], edges: list[dict],
                          groups: list[dict], overrides: dict, measurer: Measurer,
                          problems: list[str]) -> tuple[list[dict], dict]:
    """BT/RL 镜像后应用 pin/waypoint：坐标按用户看到的最终方向解释。

    镜像方向的布局在 TB/LR 空间完成，pin/waypoint 若先应用会被镜像改掉；
    所以在 `_mirror_dir` 之后再做一次硬约束。只重接受 pin 影响的边，未受
    影响且没有 waypoint 的边保留镜像后的 ELK 路由；冲突仍由门禁暴露。
    """
    pins = overrides.get("pins") or {}
    waypoints = overrides.get("waypoints") or {}
    moved = _apply_pins(nodes, pins)
    _refresh_ports(nodes)
    port_abs = {p["id"]: p for n in nodes for p in n["ports"]}
    for edge in edges:
        model_edge = next((x for x in work["edges"] if x["id"] == edge["id"]), None)
        if model_edge is None:
            continue
        pts: list[dict] | None = None
        if edge["id"] in waypoints:
            pts, more = _apply_waypoints(edge["id"], waypoints[edge["id"]],
                                         port_abs, model_edge)
            problems += more
        elif moved & {model_edge["from"]["node"], model_edge["to"]["node"]}:
            pts = _route_pin_edge(model_edge, nodes, port_abs)
        if pts:
            edge["points"] = pts
    groups = _group_boxes(work.get("groups") or [], nodes, measurer)
    max_x = max([n["x"] + n["width"] for n in nodes] +
                [p["x"] for e in edges for p in e["points"]] +
                [g["x"] + g["width"] for g in groups] + [0])
    max_y = max([n["y"] + n["height"] for n in nodes] +
                [p["y"] for e in edges for p in e["points"]] +
                [g["y"] + g["height"] for g in groups] + [0])
    return groups, {"maxX": max_x, "maxY": max_y}


def _seg_cross(a: dict, b: dict, c: dict, d: dict) -> bool:
    """正交线段内部真交叉；端点接触不算。"""
    a_h = abs(a["y"] - b["y"]) <= 0.5
    c_h = abs(c["y"] - d["y"]) <= 0.5
    if a_h == c_h:
        return False
    h0, h1, v0, v1 = (a, b, c, d) if a_h else (c, d, a, b)
    x = v0["x"]
    y = h0["y"]
    if not (min(h0["x"], h1["x"]) < x < max(h0["x"], h1["x"])):
        return False
    return min(v0["y"], v1["y"]) < y < max(v0["y"], v1["y"])


def _seg_overlap(a: dict, b: dict, c: dict, d: dict) -> float:
    """共线重叠长度；端点接触返回 0。"""
    if abs(a["y"] - b["y"]) <= 0.5 and abs(c["y"] - d["y"]) <= 0.5 and abs(a["y"] - c["y"]) <= 0.5:
        lo = max(min(a["x"], b["x"]), min(c["x"], d["x"]))
        hi = min(max(a["x"], b["x"]), max(c["x"], d["x"]))
        return max(0.0, hi - lo)
    if abs(a["x"] - b["x"]) <= 0.5 and abs(c["x"] - d["x"]) <= 0.5 and abs(a["x"] - c["x"]) <= 0.5:
        lo = max(min(a["y"], b["y"]), min(c["y"], d["y"]))
        hi = min(max(a["y"], b["y"]), max(c["y"], d["y"]))
        return max(0.0, hi - lo)
    return 0.0


def _point_on_seg(p: dict, c: dict, d: dict, tol: float = 0.5) -> bool:
    """点落在另一条边的线段内部（不含端点）。A* 折点正压在对向边上也必须算冲突。"""
    if abs(c["y"] - d["y"]) <= tol:
        if abs(p["y"] - c["y"]) > tol:
            return False
        lo, hi = sorted((c["x"], d["x"]))
        return lo + tol < p["x"] < hi - tol
    if abs(c["x"] - d["x"]) <= tol:
        if abs(p["x"] - c["x"]) > tol:
            return False
        lo, hi = sorted((c["y"], d["y"]))
        return lo + tol < p["y"] < hi - tol
    return False


_OUTWARD = {
    "top": (0.0, -1.0), "bottom": (0.0, 1.0),
    "left": (-1.0, 0.0), "right": (1.0, 0.0),
}


def _outward(side: str, stub: float = 24.0) -> tuple[float, float]:
    dx, dy = _OUTWARD.get(side, (0.0, 1.0))
    return dx * stub, dy * stub


def _group_membership(groups: list[dict]) -> dict[str, set[str]]:
    """每个组（含后代组）的直接成员集合；用于判断边是否从组内出发。"""
    by_id = {g["id"]: g for g in groups}
    children: dict[str, list[str]] = {}
    for g in groups:
        parent = g.get("parent")
        if parent in by_id:
            children.setdefault(parent, []).append(g["id"])
    memo: dict[str, set[str]] = {}

    def members(gid: str) -> set[str]:
        if gid in memo:
            return memo[gid]
        out = set(by_id[gid].get("nodes") or [])
        for child in children.get(gid, []):
            out |= members(child)
        memo[gid] = out
        return out

    for gid in by_id:
        members(gid)
    return memo


def _foreign_groups(groups: list[dict], a: str, b: str) -> list[dict]:
    """与边两端都无关的组框；回边不能从这些框内部穿过。"""
    if not groups:
        return []
    mem = _group_membership(groups)
    return [g for g in groups
            if a not in mem.get(g["id"], set()) and b not in mem.get(g["id"], set())]


def _path_score(points: list[dict], nodes: dict[str, dict],
                others: list[dict], boxes: list[dict] | None = None) -> tuple:
    """与回边候选同口径的代价：穿节点/组框 → 交叉 → 重叠 → 长度 → 弯。"""
    segs = list(zip(points, points[1:]))
    pen = sum(1 for a, b in segs for n in nodes.values() if _hits_node(a, b, n))
    if boxes:
        pen += sum(1 for a, b in segs for box in boxes if _hits_node(a, b, box))
    cross = 0
    overlap = 0.0
    for a, b in segs:
        for other in others:
            op = other.get("points") or []
            for c, d in zip(op, op[1:]):
                if _seg_cross(a, b, c, d) or \
                        _point_on_seg(a, c, d) or _point_on_seg(b, c, d):
                    cross += 1
                overlap += _seg_overlap(a, b, c, d)
    length = sum(abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) for a, b in segs)
    bends = max(0, len(points) - 2)
    return (pen, cross, round(overlap, 3), round(length, 3), bends)


def _hits_node_clear(a: dict, b: dict, node: dict, margin: float = 4.0) -> bool:
    """A* 中段要求离节点至少 margin：贴边/穿端口在几何门禁里不算交叉，但视觉上是坏线。"""
    grown = {
        "x": node["x"] - margin, "y": node["y"] - margin,
        "width": node["width"] + margin * 2, "height": node["height"] + margin * 2,
    }
    return _hits_node(a, b, grown)


def _grid_values(nodes: dict[str, dict], extra_x: set[float],
                 extra_y: set[float], boxes: list[dict] | None = None) -> tuple[list[float], list[float]]:
    """稀疏正交网格：节点边缘 ±24 的车道、节点边缘本身、相邻边缘中线。

    中线是让路由能在两节点间的 40px 间隙里穿过；只给边缘坐标时，
    这类间隙没有可用折点，A* 会误判无路。
    """
    xs = set(extra_x)
    ys = set(extra_y)
    bx: set[float] = set()
    by: set[float] = set()
    for n in nodes.values():
        x0, y0 = round(n["x"], 3), round(n["y"], 3)
        x1 = round(n["x"] + n["width"], 3)
        y1 = round(n["y"] + n["height"], 3)
        bx.update((x0, x1))
        by.update((y0, y1))
        xs.update((max(0.0, x0 - 24.0), x1 + 24.0))
        ys.update((max(0.0, y0 - 24.0), y1 + 24.0))
    for n in boxes or []:
        x0, y0 = round(n["x"], 3), round(n["y"], 3)
        x1 = round(n["x"] + n["width"], 3)
        y1 = round(n["y"] + n["height"], 3)
        bx.update((x0, x1))
        by.update((y0, y1))
        xs.update((max(0.0, x0 - 24.0), x1 + 24.0))
        ys.update((max(0.0, y0 - 24.0), y1 + 24.0))
    xs.update(bx)
    ys.update(by)
    for vals, out in ((bx, xs), (by, ys)):
        ordered = sorted(vals)
        for a, b in zip(ordered, ordered[1:]):
            if b - a > 1.0:
                out.add(round((a + b) / 2.0, 3))
    if xs:
        xs.add(max(0.0, min(xs) - 24.0))
        xs.add(max(xs) + 24.0)
    if ys:
        ys.add(max(0.0, min(ys) - 24.0))
        ys.add(max(ys) + 24.0)
    return sorted(xs), sorted(ys)


def _stub_point(port: dict, side: str, boxes: list[dict]) -> dict:
    """出桩/入桩尽量 24px；撞上泳道标题带时缩短，留出可转弯的缝。"""
    dx, dy = _OUTWARD.get(side, (0.0, 1.0))
    last = {"x": port["x"], "y": port["y"]}
    for stub in (24.0, 18.0, 14.0, 12.0, 10.0, 8.0, 6.0, 4.0):
        got = {"x": port["x"] + dx * stub, "y": port["y"] + dy * stub}
        last = got
        if not any(b["x"] - 4.0 <= got["x"] <= b["x"] + b["width"] + 4.0 and
                   b["y"] - 4.0 <= got["y"] <= b["y"] + b["height"] + 4.0
                   for b in boxes):
            return got
    return last


def _route_conflict_edge(edge: dict, src: dict, dst: dict,
                         nodes: dict[str, dict], others: list[dict],
                         boxes: list[dict] | None = None,
                         dst_stub: dict | None = None) -> list[dict] | None:
    """为一条冲突边重找正交折线：出桩/回入固定，中段走稀疏网格 A*。

    dst_stub 允许调用方把“进入目标端口的最后一段”拉长（多个回边汇入
    同一节点同一侧时用来分配不同的接近层），终点仍回到 dst 端口。
    """
    sx, sy = _outward(src["side"])
    tx, ty = _outward(dst["side"])
    s1 = _stub_point(src, src["side"], boxes or [])
    t1 = dst_stub or _stub_point(dst, dst["side"], boxes or [])
    obstacles = list(nodes.values()) + list(boxes or [])
    xs, ys = _grid_values(nodes, {round(s1["x"], 3), round(t1["x"], 3)},
                          {round(s1["y"], 3), round(t1["y"], 3)}, boxes)
    xi = {round(v, 3): i for i, v in enumerate(xs)}
    yi = {round(v, 3): i for i, v in enumerate(ys)}
    try:
        si = (xi[round(s1["x"], 3)], yi[round(s1["y"], 3)])
        ti = (xi[round(t1["x"], 3)], yi[round(t1["y"], 3)])
    except KeyError:
        return None
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    start_dir = 0 if sx > 0 else 1 if sx < 0 else 2 if sy > 0 else 3
    # 目标端禁止从 dst 外侧倒着进入 t1：那会和 t1→dst 的入桩段重叠。
    forbidden = 0 if tx > 0 else 1 if tx < 0 else 2 if ty > 0 else 3
    # 状态 (xi, yi, dir)；起点的方向取端口出向，避免把出桩算成转弯。
    inf = float("inf")
    dist = {(si[0], si[1], start_dir): 0.0}
    prev: dict[tuple, tuple | None] = {(si[0], si[1], start_dir): None}
    heap = [(abs(s1["x"] - t1["x"]) + abs(s1["y"] - t1["y"]),
             0.0, si[0], si[1], start_dir)]
    goal_state = None
    expanded = 0
    limit = 200000
    while heap:
        _, cost, x0, y0, d0 = heapq.heappop(heap)
        key = (x0, y0, d0)
        if cost > dist.get(key, inf) + 1e-9:
            continue
        if (x0, y0) == ti and d0 != forbidden:
            goal_state = key
            break
        expanded += 1
        if expanded > limit:
            return None
        a = {"x": xs[x0], "y": ys[y0]}
        for nd, (dx, dy) in enumerate(dirs):
            nx, ny = x0 + dx, y0 + dy
            if not (0 <= nx < len(xs) and 0 <= ny < len(ys)):
                continue
            b = {"x": xs[nx], "y": ys[ny]}
            if any(_hits_node_clear(a, b, n) for n in obstacles):
                continue
            seg_len = abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])
            cross = 0
            overlap = 0.0
            for other in others:
                op = other.get("points") or []
                for c, d in zip(op, op[1:]):
                    if _seg_cross(a, b, c, d) or \
                            _point_on_seg(a, c, d) or _point_on_seg(b, c, d):
                        cross += 1
                    overlap += _seg_overlap(a, b, c, d)
            # 交叉/共线重叠远贵于绕路；转弯 18px 的等效代价。
            step = seg_len + (0.0 if nd == d0 else 18.0)
            step += cross * 1000.0 + overlap * 1000.0
            nk = (nx, ny, nd)
            nc = cost + step
            if nc + 1e-9 < dist.get(nk, inf):
                dist[nk] = nc
                prev[nk] = key
                h = abs(b["x"] - t1["x"]) + abs(b["y"] - t1["y"])
                heapq.heappush(heap, (nc + h, nc, nx, ny, nd))
    if goal_state is None:
        return None
    pts: list[dict] = []
    key: tuple | None = goal_state
    while key is not None:
        pts.append({"x": xs[key[0]], "y": ys[key[1]]})
        key = prev.get(key)
    pts.reverse()
    pts = [{"x": src["x"], "y": src["y"]}] + pts + [{"x": dst["x"], "y": dst["y"]}]
    return _dedupe(pts)


def _repair_route_conflicts(work: dict, nodes: list[dict],
                            edges: list[dict], groups: list[dict] | None = None) -> None:
    """把仍有交叉/穿透/共线的边逐条绕开（分支/汇合冲突修复）。

    镜像方向、自动端口图共用；只改真正有冲突的边，且新路径必须严格优于旧路径。
    groups 里与边两端无关的组框也当作硬障碍（B3）。
    """
    groups = groups or []
    node_map = {n["id"]: n for n in nodes}
    port_abs = {p["id"]: p for n in nodes for p in n["ports"]}
    for _ in range(3):
        changed = False

        def bad_count(e: dict) -> tuple:
            pts = e.get("points") or []
            if len(pts) < 2:
                return (0, 0.0)
            me = next((x for x in work["edges"] if x["id"] == e["id"]), None)
            boxes = _foreign_groups(groups, me["from"]["node"], me["to"]["node"]) \
                if me else []
            sc = _path_score(pts, node_map, [x for x in edges if x is not e], boxes)
            return (sc[0] + sc[1], sc[2])

        for edge in sorted(edges, key=lambda e: (-bad_count(e)[0], -bad_count(e)[1], e["id"])):
            pts = edge.get("points") or []
            if len(pts) < 2:
                continue
            others = [e for e in edges if e is not edge]
            me = next((x for x in work["edges"] if x["id"] == edge["id"]), None)
            if me is None:
                continue
            boxes = _foreign_groups(groups, me["from"]["node"], me["to"]["node"])
            old = _path_score(pts, node_map, others, boxes)
            if old[0] == 0 and old[1] == 0 and old[2] == 0:
                continue
            src = port_abs.get(_global(me["from"]["node"], me["from"]["port"]))
            dst = port_abs.get(_global(me["to"]["node"], me["to"]["port"]))
            if not src or not dst:
                continue
            route = _route_conflict_edge(me, src, dst, node_map, others, boxes)
            if not route:
                continue
            new = _path_score(route, node_map, others, boxes)
            if new < old:
                edge["points"] = route
                changed = True
        if not changed:
            break


def _approach_stub(port: dict, side: str, distance: float) -> dict:
    dx, dy = _OUTWARD.get(side, (0.0, 1.0))
    return {"x": port["x"] + dx * distance, "y": port["y"] + dy * distance}


def _backedge_fan_score(items: list[dict], edges: list[dict], node_map: dict,
                        groups: list[dict], work: dict) -> tuple:
    """一组回边相对全图的总代价（重复计交叉不碍事，比较的是同一口径）。"""
    model = {e["id"]: e for e in work["edges"]}
    total = [0, 0, 0.0, 0.0, 0]
    for edge in items:
        me = model.get(edge["id"])
        boxes = _foreign_groups(groups, me["from"]["node"], me["to"]["node"]) if me else []
        sc = _path_score(edge["points"], node_map,
                         [x for x in edges if x is not edge], boxes)
        for i, value in enumerate(sc):
            total[i] += value
    return tuple(total)


def _fan_track_distances(targets: list[dict], target_id: str, side: str,
                         node_map: dict[str, dict]) -> list[float]:
    """给同一目标同侧的 n 条回边分配接近层距离（离目标端口多远）。

    固定 24+16*(n-1) 在目标上方有判断框时会撞框：四环共享目标的最内侧
    目标需要 72px 才能错开，但上方 70px 处就是判断框。这里先用“目标
    端口到最近横向障碍”的净空夹住最远层，再在 [24, far] 内均分；
    四环时 far=66，四层落在 996/1010/1024/1038，刚好错开且不撞框。
    """
    n = len(targets)
    near = 24.0
    if n <= 1:
        return [near]
    nominal = 24.0 + 16.0 * (n - 1)
    limit = float("inf")
    if side in ("top", "bottom"):
        xs = [p["x"] for p in targets]
        lo, hi = min(xs), max(xs)
        edge_y = min(p["y"] for p in targets) if side == "top" \
            else max(p["y"] for p in targets)
        for node in node_map.values():
            if node["id"] == target_id:
                continue
            if node["x"] <= hi and node["x"] + node["width"] >= lo:
                if side == "top" and node["y"] + node["height"] <= edge_y:
                    limit = min(limit, edge_y - (node["y"] + node["height"]) - 4.0)
                elif side == "bottom" and node["y"] >= edge_y:
                    limit = min(limit, node["y"] - edge_y - 4.0)
    else:
        ys = [p["y"] for p in targets]
        lo, hi = min(ys), max(ys)
        edge_x = min(p["x"] for p in targets) if side == "left" \
            else max(p["x"] for p in targets)
        for node in node_map.values():
            if node["id"] == target_id:
                continue
            if node["y"] <= hi and node["y"] + node["height"] >= lo:
                if side == "left" and node["x"] + node["width"] <= edge_x:
                    limit = min(limit, edge_x - (node["x"] + node["width"]) - 4.0)
                elif side == "right" and node["x"] >= edge_x:
                    limit = min(limit, node["x"] - edge_x - 4.0)
    far = nominal if limit == float("inf") else min(nominal, limit)
    far = max(near, far)
    return [far - (far - near) * i / (n - 1) for i in range(n)]


def _fan_route_candidate(src: dict, dst: dict, side: str, track: float,
                         slot: int, bounds: tuple[float, float, float, float],
                         node_map: dict[str, dict],
                         boxes: list[dict]) -> list[dict] | None:
    """扇入快速候选：唯一外侧车道 + 已分配的接近层。

    只拒绝穿节点；与其他边的交叉留给 `_repair_route_conflicts` 收口。
    这样 8 环不必每条边都跑 20 万状态的 A*，阶梯线本身已是可读的
    “出桩→外侧→接近层→端口”形状。
    """
    min_x, max_x, min_y, max_y = bounds
    s1 = _stub_point(src, src["side"], boxes)
    t1 = _approach_stub(dst, side, track)
    lane = 24.0 + 16.0 * slot
    if side in ("top", "bottom"):
        lx = max_x + lane if src["x"] >= dst["x"] else min_x - lane
        if lx < 24.0:
            lx = max_x + lane
        pts = [src, s1, {"x": lx, "y": s1["y"]},
               {"x": lx, "y": t1["y"]}, {"x": dst["x"], "y": t1["y"]}, dst]
    elif side in ("left", "right"):
        ly = max_y + lane if src["y"] >= dst["y"] else min_y - lane
        if ly < 24.0:
            ly = max_y + lane
        pts = [src, s1, {"x": s1["x"], "y": ly},
               {"x": t1["x"], "y": ly}, {"x": t1["x"], "y": dst["y"]}, dst]
    else:
        return None
    pts = _dedupe(pts)
    if _path_score(pts, node_map, [], boxes)[0] != 0:
        return None
    return pts


def _repair_backedge_fan_in(work: dict, nodes: list[dict], edges: list[dict],
                            back_ids: set[str], groups: list[dict] | None = None) -> None:
    """多条回边汇入同一节点的同一侧时，分层进入，避免在目标端口前互穿。

    `_route_mirrored_back_edges` 逐条独立选外侧车道，两条回边可能都从同一
    侧接近同一目标端口，最后一段互相交叉（BT 双环共享目标就是这种）。
    这里只在“同目标/同侧且有残余冲突”时重路由整组：给内侧目标更远的
    接近层，外侧目标更靠近节点；两种内外顺序都试，严格变优才保留。
    """
    groups = groups or []
    node_map = {n["id"]: n for n in nodes}
    port_abs = {p["id"]: p for n in nodes for p in n["ports"]}
    by_target: dict[tuple[str, str], list[dict]] = {}
    for edge in edges:
        if edge["id"] not in back_ids:
            continue
        me = next((x for x in work["edges"] if x["id"] == edge["id"]), None)
        if me is None:
            continue
        dst = port_abs.get(_global(me["to"]["node"], me["to"]["port"]))
        if not dst:
            continue
        by_target.setdefault((me["to"]["node"], dst.get("side") or ""), []).append(edge)

    for (node_id, side), items in by_target.items():
        if len(items) < 2 or side not in _OUTWARD:
            continue
        axis = "x" if side in ("top", "bottom") else "y"
        model = {e["id"]: e for e in work["edges"]}

        def port_of(edge: dict) -> dict:
            me = model[edge["id"]]
            return port_abs[_global(me["to"]["node"], me["to"]["port"])]

        items = sorted(items, key=lambda e: (port_of(e)[axis], e["id"]))
        old_total = _backedge_fan_score(items, edges, node_map, groups, work)
        if old_total[0] == 0 and old_total[1] == 0 and old_total[2] == 0:
            continue
        old_points = {e["id"]: [dict(p) for p in e["points"]] for e in items}
        gids = {e["id"] for e in items}
        base_others = [e for e in edges if e["id"] not in gids]
        tracks = _fan_track_distances([port_of(e) for e in items], node_id,
                                      side, node_map)
        bounds = (min(n["x"] for n in node_map.values()),
                  max(n["x"] + n["width"] for n in node_map.values()),
                  min(n["y"] for n in node_map.values()),
                  max(n["y"] + n["height"] for n in node_map.values()))

        def attempt(order: list[dict]):
            for e in items:
                e["points"] = [dict(p) for p in old_points[e["id"]]]
            others = list(base_others)
            routed: dict[str, list[dict]] = {}
            for idx, edge in enumerate(order):
                me = model[edge["id"]]
                src = port_abs.get(_global(me["from"]["node"], me["from"]["port"]))
                dst = port_abs.get(_global(me["to"]["node"], me["to"]["port"]))
                if not src or not dst:
                    return None
                track = tracks[idx]
                stub = _approach_stub(dst, side, track)
                boxes = _foreign_groups(groups, me["from"]["node"], me["to"]["node"])
                route = _fan_route_candidate(src, dst, side, track, idx, bounds,
                                             node_map, boxes)
                if route is None:
                    route = _route_conflict_edge(me, src, dst, node_map, others, boxes,
                                                 dst_stub=stub)
                if not route:
                    return None
                edge["points"] = route
                routed[edge["id"]] = route
                others.append(edge)
            score = _backedge_fan_score(items, edges, node_map, groups, work)
            return score, routed

        # 先内后外通常是对的；反过来再试一次，覆盖“外侧目标更该先占
        # 近层”的少数形状。接近层已按净空夹取，不再枚举全排列：
        # 四环全排列要跑 96 次 A*（约 40s），对单图不可接受。
        best = None
        for order in (items, list(reversed(items))):
            got = attempt(list(order))
            if got and (best is None or got[0] < best[0]):
                best = got
        for e in items:
            e["points"] = [dict(p) for p in old_points[e["id"]]]
        if best and best[0] < old_total:
            for eid, pts in best[1].items():
                next(e for e in items if e["id"] == eid)["points"] = pts


def _mirrored_back_edge(edge: dict, nodes: dict[str, dict], ports: dict[str, dict],
                        others: list[dict], groups: list[dict] | None = None) -> list[dict] | None:
    """BT/RL 镜像后的回边：五段结构 + 外侧车道候选 + 代价比较。

    这里只做 B1/B3：外侧 left/right 或 top/bottom 车道；无关组框当障碍。
    """
    boxes = _foreign_groups(groups or [], edge["from"]["node"], edge["to"]["node"])
    src = ports.get(_global(edge["from"]["node"], edge["from"]["port"]))
    dst = ports.get(_global(edge["to"]["node"], edge["to"]["port"]))
    if not src or not dst:
        return None
    min_x = min(n["x"] for n in nodes.values())
    max_x = max(n["x"] + n["width"] for n in nodes.values())
    min_y = min(n["y"] for n in nodes.values())
    max_y = max(n["y"] + n["height"] for n in nodes.values())
    stub = 24.0
    candidates: list[list[dict]] = []
    if src["side"] == "bottom" and dst["side"] == "top":
        s1 = {"x": src["x"], "y": src["y"] + stub}
        t1 = {"x": dst["x"], "y": dst["y"] - stub}
        # 两个端口隔着不远时，先试不绕外沿的局部肘线。
        candidates.append([src, s1, {"x": s1["x"], "y": t1["y"]}, t1, dst])
        lanes = []
        if min_x - stub >= 0:
            lanes.append(min_x - stub)
        lanes.append(max_x + stub)
        if src["y"] <= dst["y"]:
            for lane in lanes:
                candidates.append([src, s1, {"x": lane, "y": s1["y"]},
                                   {"x": lane, "y": t1["y"]}, t1, dst])
        else:
            below = max_y + stub
            for lane in lanes:
                candidates.append([src, s1, {"x": s1["x"], "y": below},
                                   {"x": lane, "y": below}, {"x": lane, "y": t1["y"]},
                                   t1, dst])
    elif src["side"] == "right" and dst["side"] == "left":
        s1 = {"x": src["x"] + stub, "y": src["y"]}
        t1 = {"x": dst["x"] - stub, "y": dst["y"]}
        candidates.append([src, s1, {"x": s1["x"], "y": t1["y"]}, t1, dst])
        right = max_x + stub
        lanes = []
        if min_y - stub >= 0:
            lanes.append(min_y - stub)
        lanes.append(max_y + stub)
        for lane in lanes:
            candidates.append([src, s1, {"x": right, "y": s1["y"]},
                               {"x": right, "y": lane}, {"x": t1["x"], "y": lane},
                               t1, dst])
    elif src["side"] == "left" and dst["side"] == "right":
        s1 = {"x": src["x"] - stub, "y": src["y"]}
        t1 = {"x": dst["x"] + stub, "y": dst["y"]}
        candidates.append([src, s1, {"x": s1["x"], "y": t1["y"]}, t1, dst])
        lanes = []
        if min_x - stub >= 0:
            lanes.append(min_x - stub)
        lanes.append(max_x + stub)
        for lane in lanes:
            candidates.append([src, s1, {"x": lane, "y": s1["y"]},
                               {"x": lane, "y": t1["y"]}, t1, dst])
    if not candidates:
        return None

    def score(pts: list[dict]) -> tuple:
        segs = list(zip(pts, pts[1:]))
        pen = sum(1 for a, b in segs for n in nodes.values() if _hits_node(a, b, n))
        pen += sum(1 for a, b in segs for box in boxes if _hits_node(a, b, box))
        cross = 0
        overlap = 0.0
        for a, b in segs:
            for other in others:
                for c, d in zip(other.get("points") or [], (other.get("points") or [])[1:]):
                    if _seg_cross(a, b, c, d) or \
                            _point_on_seg(a, c, d) or _point_on_seg(b, c, d):
                        cross += 1
                    overlap += _seg_overlap(a, b, c, d)
        length = sum(abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) for a, b in segs)
        bends = max(0, len(pts) - 2)
        return (pen, cross, round(overlap, 3), round(length, 3), bends)

    best = min(((score(p), i, p) for i, p in enumerate(candidates)),
               key=lambda t: (t[0], t[1]))
    return _dedupe(best[2])


def _route_mirrored_back_edges(work: dict, nodes: list[dict], edges: list[dict],
                                back_ids: set[str], groups: list[dict] | None = None) -> None:
    if not back_ids:
        return
    node_map = {n["id"]: n for n in nodes}
    port_abs = {p["id"]: p for n in nodes for p in n["ports"]}
    for edge in edges:
        if edge["id"] not in back_ids:
            continue
        model_edge = next((x for x in work["edges"] if x["id"] == edge["id"]), None)
        if model_edge is None:
            continue
        pts = _mirrored_back_edge(model_edge, node_map, port_abs, edges, groups)
        if pts and len(pts) >= 2:
            edge["points"] = pts


def _bounds(nodes: list[dict], edges: list[dict], groups: list[dict],
            lanes: list[dict] | None = None) -> dict:
    lanes = lanes or []
    max_x = max([n["x"] + n["width"] for n in nodes] +
                [p["x"] for e in edges for p in e["points"]] +
                [g["x"] + g["width"] for g in groups] +
                [x["x"] + x["width"] for x in lanes] + [0])
    max_y = max([n["y"] + n["height"] for n in nodes] +
                [p["y"] for e in edges for p in e["points"]] +
                [g["y"] + g["height"] for g in groups] +
                [x["y"] + x["height"] for x in lanes] + [0])
    return {"maxX": max_x, "maxY": max_y}


LANE_HEADER = 30.0
LANE_LEFT = 50.0
LANE_PAD = 12.0
LANE_GAP = 16.0
LANE_NEST_PAD = 8.0


def _lane_tree(work: dict) -> tuple[list[dict], dict[str, list[dict]]]:
    lanes = list(work.get("lanes") or [])
    by_id = {lane["id"]: lane for lane in lanes}
    children: dict[str, list[dict]] = {lane["id"]: [] for lane in lanes}
    roots: list[dict] = []
    for lane in lanes:
        parent = lane.get("parent")
        if parent and parent in by_id:
            children[parent].append(lane)
        else:
            roots.append(lane)
    return roots, children


def _snap_lanes_nested(work: dict, nodes: list[dict],
                       measurer: Measurer | None = None
                       ) -> tuple[list[dict], list[dict]]:
    """嵌套泳道：父带只包住子带，标题按层向内缩进。

    TB/BT 是竖带：父带标题在带顶第 0 层，子带标题在第 1 层；节点从
    `(depth+1)*30` 之下开始。LR/RL 是横带：父带标题在第 0 列，子带标题
    在第 1 列；节点从 `(depth+1)*50` 之右开始。父带不直接挂节点。
    """
    by_id = {n["id"]: n for n in nodes}
    roots, children = _lane_tree(work)
    horizontal = str(work.get("direction", "TB")).upper() == "LR"
    header = LANE_LEFT if horizontal else LANE_HEADER

    def leaves(group: list[dict]):
        for lane in group:
            if children.get(lane["id"]):
                yield from leaves(children[lane["id"]])
            else:
                yield lane

    leaf_list = list(leaves(roots))
    if horizontal:
        extent = max(((lane["depth"] + 1) * header + LANE_PAD +
                      max(n["x"] + n["width"] for n in
                          [by_id[nid] for nid in lane.get("nodes") or []]) -
                      min(n["x"] for n in
                          [by_id[nid] for nid in lane.get("nodes") or []]) +
                      LANE_PAD)
                     for lane in leaf_list)
    else:
        extent = max(((lane["depth"] + 1) * header + LANE_PAD +
                      max(n["y"] + n["height"] for n in
                          [by_id[nid] for nid in lane.get("nodes") or []]) -
                      min(n["y"] for n in
                          [by_id[nid] for nid in lane.get("nodes") or []]) +
                      LANE_PAD)
                     for lane in leaf_list)

    out: list[dict] = []
    index = {lane["id"]: i for i, lane in enumerate(work.get("lanes") or [])}
    headers: list[dict] = []

    def make(lane: dict, x: float, y: float, w: float, h: float):
        side = "left" if horizontal else "top"
        offset = lane["depth"] * header
        got = {
            "id": lane["id"], "label": lane.get("label") or lane["id"],
            "nodes": list(lane.get("nodes") or []),
            "children": [c["id"] for c in children.get(lane["id"]) or []],
            "parent": lane.get("parent"),
            "transparent": bool(children.get(lane["id"])),
            "depth": lane["depth"], "header_offset": offset,
            "axis": "y" if horizontal else "x", "header_side": side,
            "x": x, "y": y, "width": w, "height": h,
        }
        out.append(got)
        hx = (offset if horizontal else x)
        hy = (y if horizontal else offset)
        hw = (header if horizontal else w)
        hh = (h if horizontal else header)
        headers.append({"x": hx, "y": hy, "width": hw, "height": hh,
                        "lane": lane["id"]})
        return got

    def layout_tb(group: list[dict], depth: int, x0: float) -> float:
        cursor = x0
        for lane in group:
            if children.get(lane["id"]):
                child_w = layout_tb(children[lane["id"]], depth + 1,
                                    cursor + LANE_NEST_PAD)
                w = child_w + LANE_NEST_PAD * 2
                if measurer is not None:
                    label_w = measurer.width(str(lane.get("label") or lane["id"]), 12)
                    w = max(w, label_w + 20.0)
            else:
                members = [by_id[nid] for nid in lane.get("nodes") or []]
                min_x = min(n["x"] for n in members)
                max_x = max(n["x"] + n["width"] for n in members)
                min_y = min(n["y"] for n in members)
                w = max(max_x - min_x + LANE_PAD * 2, 1.0)
                if measurer is not None:
                    label_w = measurer.width(str(lane.get("label") or lane["id"]), 12)
                    w = max(w, label_w + 20.0)
                for n in members:
                    n["x"] = cursor + LANE_PAD + (n["x"] - min_x)
                    n["y"] = ((depth + 1) * header + LANE_PAD +
                              (n["y"] - min_y))
            make(lane, cursor, 0.0, w, extent)
            cursor += w + LANE_GAP
        return cursor - x0 - LANE_GAP

    def layout_lr(group: list[dict], depth: int, y0: float) -> float:
        cursor = y0
        for lane in group:
            if children.get(lane["id"]):
                child_h = layout_lr(children[lane["id"]], depth + 1,
                                    cursor + LANE_NEST_PAD)
                h = child_h + LANE_NEST_PAD * 2
            else:
                members = [by_id[nid] for nid in lane.get("nodes") or []]
                min_y = min(n["y"] for n in members)
                max_y = max(n["y"] + n["height"] for n in members)
                min_x = min(n["x"] for n in members)
                h = max(max_y - min_y + LANE_PAD * 2, 1.0)
                for n in members:
                    n["x"] = ((depth + 1) * header + LANE_PAD +
                              (n["x"] - min_x))
                    n["y"] = cursor + LANE_PAD + (n["y"] - min_y)
            make(lane, 0.0, cursor, extent, h)
            cursor += h + LANE_GAP
        return cursor - y0 - LANE_GAP

    if horizontal:
        layout_lr(roots, 0, 0.0)
    else:
        layout_tb(roots, 0, 0.0)
    # 子带先画、父带后画；父带底色透明，只画外框和标题带，避免盖住子带。
    out.sort(key=lambda lane: (-lane["depth"], index.get(lane["id"], 0)))
    return out, headers


def _snap_lanes(work: dict, nodes: list[dict],
                measurer: Measurer | None = None) -> tuple[list[dict], list[dict]]:
    """把节点压进泳道带：TB 用竖带，LR 用横带。

    带内保留节点在次轴上的相对位置，避免同层兄弟被压到同一坐标而重叠；
    主轴坐标只做整体平移。返回 lane 几何和“标题带”障碍（边不能穿标题）。
    """
    by_id = {n["id"]: n for n in nodes}
    direction = str(work.get("direction", "TB")).upper()
    horizontal = direction == "LR"
    lanes_out: list[dict] = []
    headers: list[dict] = []
    cursor = 0.0

    if horizontal:
        min_x = min(n["x"] for n in nodes)
        dx = LANE_LEFT + LANE_PAD - min_x
        for n in nodes:
            n["x"] += dx
        body_w = max(n["x"] + n["width"] for n in nodes) + LANE_PAD
        for lane in work.get("lanes") or []:
            members = [by_id[nid] for nid in lane.get("nodes") or [] if nid in by_id]
            if not members:
                continue
            min_y = min(n["y"] for n in members)
            span = max(n["y"] + n["height"] for n in members) - min_y
            body_h = span + LANE_PAD * 2
            for n in members:
                n["y"] = cursor + LANE_PAD + (n["y"] - min_y)
            lanes_out.append({
                "id": lane["id"], "label": lane.get("label") or lane["id"],
                "nodes": [n["id"] for n in members], "axis": "y",
                "header_side": "left",
                "x": 0.0, "y": cursor, "width": body_w, "height": body_h,
            })
            headers.append({"x": 0.0, "y": cursor, "width": LANE_LEFT,
                            "height": body_h})
            cursor += body_h + LANE_GAP
    else:
        min_y = min(n["y"] for n in nodes)
        dy = LANE_HEADER + LANE_PAD - min_y
        for n in nodes:
            n["y"] += dy
        body_h = max(n["y"] + n["height"] for n in nodes) + LANE_PAD
        for lane in work.get("lanes") or []:
            members = [by_id[nid] for nid in lane.get("nodes") or [] if nid in by_id]
            if not members:
                continue
            min_x = min(n["x"] for n in members)
            span = max(n["x"] + n["width"] for n in members) - min_x
            body_w = span + LANE_PAD * 2
            if measurer is not None:
                # 标题不能被节点跨度卡住：长泳道名把带撑宽，而不是溢出到邻带。
                label_w = measurer.width(str(lane.get("label") or lane["id"]), 12)
                body_w = max(body_w, label_w + 20.0)
            for n in members:
                n["x"] = cursor + LANE_PAD + (n["x"] - min_x)
            lanes_out.append({
                "id": lane["id"], "label": lane.get("label") or lane["id"],
                "nodes": [n["id"] for n in members], "axis": "x",
                "header_side": "top",
                "x": cursor, "y": 0.0, "width": body_w, "height": body_h,
            })
            headers.append({"x": cursor, "y": 0.0, "width": body_w,
                            "height": LANE_HEADER})
            cursor += body_w + LANE_GAP
    return lanes_out, headers


def _refine_auto_ports(work: dict, elk_result: dict,
                       container_ids: set[str], raw_direction: str) -> dict | None:
    """用第一遍布局的相对位置修正自动端口侧，再跑第二遍。

    只改 `auto` 端口，显式端口永远不动。普通边按目标中心吸附；TB/LR 的
    回边保持“源侧出”，目标侧按左右/上下错开，避免多条回边挤同一条外车道。
    BT/RL 的回边不在这里改，镜像后的回边路由有自己的固定侧规则。
    """
    flat, _ = _flatten_children(elk_result.get("children") or [],
                                groups=container_ids)
    boxes = {c["id"]: c for c in flat}
    back = _back_edges(work)
    nodes = []
    for node in work["nodes"]:
        nodes.append({**node, "ports": [dict(p) for p in node.get("ports") or []]})
    by_id = {n["id"]: n for n in nodes}
    incoming_auto: dict[str, list[dict]] = {}
    for edge in work["edges"]:
        target = by_id.get(edge["to"]["node"])
        if target is None:
            continue
        port = next((p for p in target["ports"]
                     if p["id"] == edge["to"]["port"]), None)
        if port is not None and port.get("auto"):
            incoming_auto.setdefault(target["id"], []).append(edge)
    changed = False
    for edge in work["edges"]:
        a = boxes.get(edge["from"]["node"])
        b = boxes.get(edge["to"]["node"])
        if not a or not b or a["id"] == b["id"]:
            continue
        is_back = edge["id"] in back
        for role, own, other in (("from", a, b), ("to", b, a)):
            node = by_id.get(own["id"])
            if node is None:
                continue
            port = next((p for p in node["ports"]
                         if p["id"] == edge[role]["port"]), None)
            if port is None or not port.get("auto"):
                continue
            dx = (other["x"] + other["width"] / 2) - (own["x"] + own["width"] / 2)
            dy = (other["y"] + other["height"] / 2) - (own["y"] + own["height"] / 2)
            if is_back and raw_direction in ("TB", "LR"):
                if raw_direction == "TB":
                    side = ("top" if abs(dx) <= 24
                            else ("right" if dx > 0 else "left"))
                    if role == "from":
                        side = "bottom"
                else:
                    side = ("left" if abs(dy) <= 24
                            else ("bottom" if dy > 0 else "top"))
                    if role == "from":
                        side = "right"
            elif is_back:
                continue
            elif role == "from":
                # 出口先统一从主轴向出；分支差异交给目标侧，避免源侧左右乱跳。
                side = "bottom" if raw_direction in ("TB", "BT") else "right"
            else:
                up = "top" if raw_direction in ("TB", "BT") else "left"
                incoming = incoming_auto.get(node["id"]) or []
                if len(incoming) >= 2:
                    def _cross(item: dict) -> tuple[float, str]:
                        box = boxes.get(item["from"]["node"])
                        if not box:
                            return (1e9, item["id"])
                        return (abs(box["x"] + box["width"] / 2
                                    - (own["x"] + own["width"] / 2)), item["id"])
                    primary = min(incoming, key=_cross)
                    if edge["id"] == primary["id"]:
                        side = up
                    elif raw_direction in ("TB", "BT"):
                        side = "right" if dx > 0 else "left"
                    else:
                        side = "bottom" if dy > 0 else "top"
                else:
                    side = up
            if side != port["side"]:
                port["side"] = side
                changed = True
    return {**work, "nodes": nodes} if changed else None


def _probe_ok(work: dict, overrides: dict, raw_direction: str) -> bool:
    """只有“简单、无显式端口”的图走探针；其余仍用固定端口路径。"""
    if raw_direction not in ("TB", "LR"):
        return False
    if work.get("groups") or work.get("lanes") or work.get("interface"):
        return False
    # 这几类约束不改变“无端口探针”的可行性：spacing 直接进 ELK 选项，
    # pageBreaks 只影响分页，optimizePorts/fanInSpread 只对显式端口有意义，
    # order 在探针返回后换槽位并重接边；sameRank/align 同样在探针返回后
    # 移动节点、刷新端口并重接被影响的边。
    probe_safe = {"spacing", "pageBreaks", "optimizePorts", "fanInSpread",
                  "order", "sameRank", "align"}
    if any(k not in probe_safe for k in (work.get("constraints") or {})):
        return False
    if overrides:
        return False
    if any(n["kind"] == "subflow" for n in work["nodes"]):
        return False
    for edge in work["edges"]:
        for end in ("from", "to"):
            if edge[end].get("port_given"):
                return False
    return True


def _probe_side(node: dict, pt: dict, other: dict, start: bool) -> str:
    x, y = node["x"], node["y"]
    w, h = node["width"], node["height"]
    tol = 2.0
    cands = []
    if abs(pt["x"] - x) <= tol:
        cands.append("left")
    if abs(pt["x"] - (x + w)) <= tol:
        cands.append("right")
    if abs(pt["y"] - y) <= tol:
        cands.append("top")
    if abs(pt["y"] - (y + h)) <= tol:
        cands.append("bottom")
    if not cands:
        dist = {"left": abs(pt["x"] - x), "right": abs(pt["x"] - (x + w)),
                "top": abs(pt["y"] - y), "bottom": abs(pt["y"] - (y + h))}
        return min(dist, key=lambda k: (dist[k], k))
    if len(cands) == 1:
        return cands[0]
    if abs(other["y"] - pt["y"]) <= tol:
        if start:
            side = "left" if other["x"] > pt["x"] else "right"
        else:
            side = "left" if other["x"] < pt["x"] else "right"
    else:
        if start:
            side = "top" if other["y"] > pt["y"] else "bottom"
        else:
            side = "top" if other["y"] < pt["y"] else "bottom"
    return side if side in cands else cands[0]


def _layout_probe(work: dict, sizes: dict[str, tuple[float, float]]) -> dict:
    """无端口探针布局：ELK 自己选边界锚点，再把 sections 反推成端口。

    这条路径只用于“没写任何端口”的普通 TB/LR 流程图；端口仍是派生数据，
    但不再由固定侧启发式决定，避免多条汇合边被挤到同一条通道。
    """
    graph = _build_graph(work, sizes, probe=True)
    elk, version, node = _run_engine(graph)
    flat, _ = _flatten_children(elk.get("children") or [], groups=set())
    out_nodes = []
    for child in flat:
        model_node = next((n for n in work["nodes"] if n["id"] == child["id"]), None)
        if model_node is None:
            continue
        out_nodes.append({
            "id": child["id"], "kind": model_node["kind"],
            "label": model_node["label"], "x": child["x"], "y": child["y"],
            "width": child["width"], "height": child["height"], "ports": [],
        })
    by_id = {n["id"]: n for n in out_nodes}

    def make_port(nid: str, pt: dict, other: dict, role: str) -> str:
        node = by_id[nid]
        side = _probe_side(node, pt, other, role == "from")
        if side in ("top", "bottom"):
            offset = (pt["x"] - node["x"]) / node["width"]
        else:
            offset = (pt["y"] - node["y"]) / node["height"]
        offset = min(1.0, max(0.0, offset))
        seq = len(node["ports"]) + 1
        pid = f"auto_{role}_{seq}"
        node["ports"].append({
            "id": _global(nid, pid), "node": nid, "port": pid, "side": side,
            "order": len(node["ports"]), "offset": round(offset, 6),
            "x": pt["x"], "y": pt["y"], "auto": True,
        })
        return pid

    out_edges = []
    for elk_edge in elk.get("edges") or []:
        me = next((e for e in work["edges"] if e["id"] == elk_edge["id"]), None)
        if me is None:
            continue
        pts = _edge_points(elk_edge)
        if len(pts) < 2:
            raise KitError("E_GATE_FAILED", f"ELK 探针没有返回边 {me['id']} 的 sections",
                           "检查边端点节点是否存在")
        src = me["from"]["node"]
        dst = me["to"]["node"]
        p1 = make_port(src, pts[0], pts[1], "from")
        p2 = make_port(dst, pts[-1], pts[-2], "to")
        out_edges.append({
            "id": me["id"], "from": {"node": src, "port": p1,
                                      "anchor": _global(src, p1)},
            "to": {"node": dst, "port": p2, "anchor": _global(dst, p2)},
            "label": me["label"], "points": pts,
        })

    if str(work.get("direction")).upper() == "LR":
        order = [n["id"] for n in sorted(out_nodes, key=lambda n: (n["x"], n["y"]))]
    else:
        order = [n["id"] for n in sorted(out_nodes, key=lambda n: (n["y"], n["x"]))]
    # 探针拿到的是 ELK 原始几何；sameRank/align/order 都是后布局约束，
    # 移动节点后必须刷新端口并重接受影响的边，否则边仍挂在旧锚点。
    moved = _apply_same_rank(out_nodes,
                             (work.get("constraints") or {}).get("sameRank") or [],
                             work.get("direction", "TB"))
    moved |= _apply_align(out_nodes,
                          (work.get("constraints") or {}).get("align") or {})
    moved |= _apply_order(work, out_nodes)
    if moved:
        _refresh_ports(out_nodes)
        port_abs = {p["id"]: p for n in out_nodes for p in n["ports"]}
        moved_edges = []
        for edge in out_edges:
            me = next((e for e in work["edges"] if e["id"] == edge["id"]), None)
            if me is None:
                continue
            if moved & {me["from"]["node"], me["to"]["node"]}:
                moved_edges.append((edge, me))
        count = len(moved_edges)
        for idx, (edge, me) in enumerate(moved_edges):
            # 以 0 为中心分配 -8/+8 这类小偏移；两条分支边不会共用横线，
            # 多条边也不会因为序号累加而把路径推到画布外。
            lane = (idx - (count - 1) / 2.0) * 16.0
            routed = _route_pin_edge(me, out_nodes, port_abs, lane=lane)
            if routed:
                edge["points"] = routed
                edge["from"]["anchor"] = _global(me["from"]["node"], me["from"]["port"])
                edge["to"]["anchor"] = _global(me["to"]["node"], me["to"]["port"])
        if str(work.get("direction")).upper() == "LR":
            order = [n["id"] for n in sorted(out_nodes, key=lambda n: (n["x"], n["y"]))]
        else:
            order = [n["id"] for n in sorted(out_nodes, key=lambda n: (n["y"], n["x"]))]
    return {
        "nodes": out_nodes, "edges": out_edges, "groups": [], "lanes": [],
        "bounds": _bounds(out_nodes, out_edges, []), "order": order,
        "override_violations": [],
        "engine": {"layout": "elkjs", "version": version, "node": node,
                   "options": "ELK_NO_PORT_PROBE", "groups": None,
                   "lanes": None, "mirror": None},
    }


def _move_edge_endpoint(pts: list[dict], anchor: dict, side: str,
                        role: str) -> list[dict]:
    """把边端点从旧端口移到同一侧的新锚点，在靠近端点处补正交小折。

    不能直接把“前一个点”当拐点：两点短边会把横向小折留在源/目标侧，
    导致 ROUTE_PORT_SIDE 判红。这里在旧线段上取靠近端点的一小段（≤12px）
    做横向错位，保留源/目标侧的出/入方向。
    """
    if len(pts) < 2:
        return pts
    end = {"x": anchor["x"], "y": anchor["y"]}
    if role == "to":
        prev, last = pts[-2], pts[-1]
        if abs(prev["x"] - last["x"]) <= 0.5:
            if len(pts) > 2:
                # 已有拐点：整段末边平移到新锚点，不要在旧端口再折一次。
                return _dedupe(pts[:-2] + [{"x": end["x"], "y": prev["y"]}, end])
            span = last["y"] - prev["y"]
            sign = -1 if side == "top" else 1
            jog_y = last["y"] + sign * min(12.0, abs(span) / 2.0)
            return _dedupe(pts[:-1] + [
                {"x": last["x"], "y": jog_y},
                {"x": end["x"], "y": jog_y}, end])
        if len(pts) > 2:
            return _dedupe(pts[:-2] + [{"x": prev["x"], "y": end["y"]}, end])
        span = last["x"] - prev["x"]
        sign = -1 if side == "left" else 1
        jog_x = last["x"] + sign * min(12.0, abs(span) / 2.0)
        return _dedupe(pts[:-1] + [
            {"x": jog_x, "y": last["y"]},
            {"x": jog_x, "y": end["y"]}, end])
    first, nxt = pts[0], pts[1]
    if abs(first["x"] - nxt["x"]) <= 0.5:
        if len(pts) > 2:
            return _dedupe([end, {"x": end["x"], "y": nxt["y"]}] + pts[2:])
        span = nxt["y"] - first["y"]
        sign = -1 if side == "top" else 1
        jog_y = first["y"] + sign * min(12.0, abs(span) / 2.0)
        return _dedupe([end, {"x": end["x"], "y": jog_y},
                        {"x": first["x"], "y": jog_y}] + pts[1:])
    if len(pts) > 2:
        return _dedupe([end, {"x": nxt["x"], "y": end["y"]}] + pts[2:])
    span = nxt["x"] - first["x"]
    sign = -1 if side == "left" else 1
    jog_x = first["x"] + sign * min(12.0, abs(span) / 2.0)
    return _dedupe([end, {"x": jog_x, "y": end["y"]},
                    {"x": jog_x, "y": first["y"]}] + pts[1:])


def _fan_in_offsets(base: float, length: float, count: int) -> list[float]:
    if count <= 1:
        return [base]
    max_span = min(0.4, 64.0 / max(1.0, length))
    step = min(max_span / (count - 1), 24.0 / max(1.0, length))
    half = step * (count - 1) / 2.0
    if 0.05 + half <= 0.95 - half:
        center = min(max(base, 0.05 + half), 0.95 - half)
    else:
        center, step = 0.5, (0.9 / max(1, count - 1))
        half = step * (count - 1) / 2.0
    return [round(center + (i - (count - 1) / 2.0) * step, 6)
            for i in range(count)]


def _apply_fan_in_spread(work: dict, nodes: list[dict],
                         edges: list[dict]) -> list[dict]:
    """同一逻辑端口的多条边，在端口附近分配独立物理锚点。

    逻辑端口 (`port`) 不变，门禁侧向仍按它检查；这里只新增派生 anchor，
    并把末端一小段折到 anchor，避免多条线共用同一个像素点。
    """
    if not (work.get("constraints") or {}).get("fanInSpread"):
        return []
    by_id = {n["id"]: n for n in nodes}
    groups: dict[tuple[str, str], list[tuple[str, dict]]] = {}
    for edge in edges:
        for role in ("from", "to"):
            ep = edge[role]
            if ep.get("node") and ep.get("port"):
                groups.setdefault((ep["node"], ep["port"]), []).append((role, edge))
    spreads = []
    for (nid, pid), items in sorted(groups.items()):
        if len(items) < 2:
            continue
        roles = {role for role, _edge in items}
        if len(roles) != 1:
            continue
        node = by_id.get(nid)
        port = next((p for p in (node or {}).get("ports") or []
                     if p.get("port") == pid), None)
        if node is None or port is None:
            continue
        role = roles.pop()
        side = port["side"]
        length = node["width"] if side in ("top", "bottom") else node["height"]
        base = float(port.get("offset") if port.get("offset") is not None else 0.5)
        offsets = _fan_in_offsets(base, length, len(items))
        made = []
        for i, off in enumerate(offsets):
            px, py = _port_xy(node["width"], node["height"], side, off)
            aid = _global(nid, f"{pid}~{i + 1}")
            anchor = {
                "id": aid, "node": nid, "port": pid, "side": side,
                "order": len(node["ports"]), "offset": off,
                "x": node["x"] + px, "y": node["y"] + py,
                "fanin": True,
            }
            node["ports"].append(anchor)
            made.append(anchor)
        for (edge_role, edge), anchor in zip(items, made):
            edge[edge_role]["anchor"] = anchor["id"]
            edge[edge_role]["fanin"] = True
            edge["points"] = _move_edge_endpoint(
                edge["points"], anchor, side, edge_role)
        spreads.append({"node": nid, "port": pid, "side": side,
                        "count": len(items),
                        "anchors": [a["id"] for a in made]})
    return spreads


def _simple_geometry(work: dict, sizes: dict[str, tuple[float, float]]
                     ) -> tuple[list[dict], list[dict]]:
    """优化端口置换时的轻量布局：只取节点和边折线，不做组/泳道/覆盖层。"""
    graph = _build_graph(work, sizes)
    elk, _version, _node = _run_engine(graph)
    flat, _ = _flatten_children(elk.get("children") or [], groups=set())
    nodes = [{"id": c["id"], "x": c["x"], "y": c["y"],
              "width": c["width"], "height": c["height"]} for c in flat]
    edges = []
    for elk_edge in elk.get("edges") or []:
        me = next((e for e in work["edges"] if e["id"] == elk_edge["id"]), None)
        if me is None:
            continue
        pts = _edge_points(elk_edge)
        if len(pts) < 2:
            continue
        edges.append({"id": me["id"], "points": pts,
                      "from": me["from"], "to": me["to"]})
    return nodes, edges


def _layout_score(nodes: list[dict], edges: list[dict]) -> tuple:
    """汇合端口置换的代价：穿节点/交叉/共线/长度/弯数，字典序比较。"""
    by_id = {n["id"]: n for n in nodes}
    total = [0, 0, 0.0, 0.0, 0]
    for edge in edges:
        others = [e for e in edges if e["id"] != edge["id"]]
        sc = _path_score(edge["points"], by_id, others)
        for i, value in enumerate(sc):
            total[i] += value
    return (total[0], total[1], round(total[2], 3),
            round(total[3], 3), total[4])


def _optimize_convergence_ports(work: dict, sizes: dict[str, tuple[float, float]],
                                raw_direction: str, overrides: dict) -> dict:
    """对多入边节点的入端口做小规模置换，选冲突更少的分配。

    只处理 TB/LR、无组/泳道/覆盖层、显式端口的汇合节点；这是 opt-in
    的局部美化，不改变 IR，也不把端口重排当成通用布局算法。
    """
    if not (work.get("constraints") or {}).get("optimizePorts"):
        return work
    if raw_direction not in ("TB", "LR") or overrides:
        return work
    if work.get("groups") or work.get("lanes") or work.get("interface"):
        return work
    if any(p.get("auto") for n in work["nodes"] for p in n.get("ports") or []):
        return work
    incoming: dict[str, list[dict]] = {}
    outgoing_ports: dict[str, set[str]] = {}
    for edge in work["edges"]:
        incoming.setdefault(edge["to"]["node"], []).append(edge)
        outgoing_ports.setdefault(edge["from"]["node"], set()).add(edge["from"]["port"])
    candidates = []
    for node in work["nodes"]:
        inc = sorted(incoming.get(node["id"]) or [], key=lambda e: e["id"])
        if len(inc) < 2 or len(inc) > 4:
            continue
        blocked = outgoing_ports.get(node["id"]) or set()
        ports = sorted([p for p in node.get("ports") or []
                        if p.get("kind", "axis") == "axis" and p["id"] not in blocked],
                       key=lambda p: (p["side"], p.get("order", 0), p["id"]))
        if len(ports) < len(inc):
            continue
        candidates.append((node, inc, ports))
    if not candidates:
        return work

    def copy_edges() -> list[dict]:
        return [{**e, "from": dict(e["from"]), "to": dict(e["to"])}
                for e in work["edges"]]

    best_edges = copy_edges()
    best_score = _layout_score(*_simple_geometry(work, sizes))
    for node, inc, ports in candidates:
        chosen = None
        for perm in itertools.islice(itertools.permutations(ports, len(inc)), 24):
            variant_edges = copy_edges()
            by_edge = {e["id"]: e for e in variant_edges}
            for edge, port in zip(inc, perm):
                by_edge[edge["id"]]["to"]["port"] = port["id"]
            variant = {**work, "edges": variant_edges}
            score = _layout_score(*_simple_geometry(variant, sizes))
            if chosen is None or score < chosen[0]:
                chosen = (score, variant_edges)
        if chosen is not None and chosen[0] < best_score:
            best_score, best_edges = chosen
    return {**work, "edges": best_edges}


def layout(d: dict, measurer: Measurer | None = None, overrides: dict | None = None) -> dict:
    overrides = overrides or {}
    measurer = measurer or Measurer()
    raw_direction = str(d.get("direction", "TB")).upper()
    work, raw_direction = _normalized_direction(d)
    sizes = {n["id"]: measurer.node_size(n, work.get("direction", "TB")) for n in work["nodes"]}
    if _probe_ok(work, overrides, raw_direction):
        return _layout_probe(work, sizes)
    work = _optimize_convergence_ports(work, sizes, raw_direction, overrides)
    container_ids = {g["id"] for g in _container_groups(work)}
    graph = _build_graph(work, sizes)
    elk, version, node = _run_engine(graph)
    if any(p.get("auto") for n in work["nodes"] for p in n.get("ports") or []):
        refined = _refine_auto_ports(work, elk, container_ids, raw_direction)
        if refined is not None:
            work = refined
            graph = _build_graph(work, sizes)
            elk, version, node = _run_engine(graph)

    flat_nodes, container_boxes = _flatten_children(elk.get("children") or [],
                                                    groups=container_ids)
    out_nodes = []
    for child in flat_nodes:
        model_node = next((n for n in work["nodes"] if n["id"] == child["id"]), None)
        if model_node is None:
            continue
        ports = []
        for p in child.get("ports") or []:
            local = p["id"].split(".", 1)[1] if "." in p["id"] else p["id"]
            mp = next((x for x in model_node["ports"] if x["id"] == local), None)
            side = mp["side"] if mp else "bottom"
            ports.append({
                "id": p["id"], "node": child["id"], "port": local, "side": side,
                "order": mp.get("order", 0) if mp else 0,
                "offset": mp.get("offset") if mp else None,
                "auto": bool(mp.get("auto")) if mp else False,
                "x": child["x"] + p.get("x", 0),
                "y": child["y"] + p.get("y", 0),
            })
        out_nodes.append({
            "id": child["id"], "kind": model_node["kind"], "label": model_node["label"],
            "x": child["x"], "y": child["y"], "width": child["width"], "height": child["height"],
            "ports": ports,
        })

    mirrored = raw_direction in ("BT", "RL")
    override_violations: list[str] = []
    pins = {} if mirrored else overrides.get("pins") or {}
    moved = _apply_same_rank(out_nodes,
                             (work.get("constraints") or {}).get("sameRank") or [],
                             work.get("direction", "TB"))
    moved |= _apply_align(out_nodes, (work.get("constraints") or {}).get("align") or {})
    moved |= _apply_order(work, out_nodes)
    moved |= _apply_pins(out_nodes, pins)
    # pin 后端口必须跟着节点走；ELK 返回的绝对端口坐标已经失效。
    _refresh_ports(out_nodes)
    lane_info: list[dict] = []
    lane_headers: list[dict] = []
    if work.get("lanes"):
        nested = any(lane.get("parent") for lane in work["lanes"])
        if nested:
            lane_info, lane_headers = _snap_lanes_nested(work, out_nodes, measurer)
        else:
            lane_info, lane_headers = _snap_lanes(work, out_nodes, measurer)
        _refresh_ports(out_nodes)
    port_abs = {p["id"]: p for n in out_nodes for p in n["ports"]}

    out_edges = []
    back_ids = _back_edges(work)
    node_map = {n["id"]: n for n in out_nodes}
    waypoints = {} if (mirrored or lane_info) else overrides.get("waypoints") or {}
    for e in elk.get("edges") or []:
        model_edge = next((x for x in work["edges"] if x["id"] == e["id"]), None)
        if model_edge is None:
            continue
        pts: list[dict] | None = None
        if lane_info:
            src = port_abs.get(_global(model_edge["from"]["node"], model_edge["from"]["port"]))
            dst = port_abs.get(_global(model_edge["to"]["node"], model_edge["to"]["port"]))
            routed = None
            if src and dst:
                routed = _route_conflict_edge(model_edge, src, dst, node_map,
                                              out_edges, boxes=lane_headers)
                if routed is None:
                    routed = _route_pin_edge(model_edge, out_nodes, port_abs)
            if routed is None:
                raise KitError(
                    "ROUTE_LANE_NO_PATH",
                    f"泳道图中边 {e['id']} 找不到不穿节点的正交路径",
                    "减少同带节点、加大间距，或把边改到相邻泳道")
            pts = routed
        if pts is None and e["id"] in waypoints:
            pts, problems = _apply_waypoints(e["id"], waypoints[e["id"]], port_abs, model_edge)
            override_violations += problems
        if pts is None:
            pts = _edge_points(e)
            # 组内边的 section 坐标相对所属容器，先搬回根坐标。
            origin = container_boxes.get(e.get("container"))
            if origin:
                pts = [{"x": p["x"] + origin["x"], "y": p["y"] + origin["y"]} for p in pts]
            if len(pts) < 2:
                raise KitError("E_GATE_FAILED", f"ELK 没有返回边 {e['id']} 的 sections",
                               "检查边端点端口是否都存在")
            src = port_abs.get(_global(model_edge["from"]["node"], model_edge["from"]["port"]))
            dst = port_abs.get(_global(model_edge["to"]["node"], model_edge["to"]["port"]))
            if src and dst and _close(pts[0], dst) and _close(pts[-1], src):
                pts.reverse()
            affected = bool(moved & {model_edge["from"]["node"], model_edge["to"]["node"]})
            if e["id"] in back_ids:
                routed = _route_back_edge(model_edge, node_map, port_abs, out_edges)
                if routed is None and affected:
                    routed = _route_pin_edge(model_edge, out_nodes, port_abs)
                if routed:
                    pts = routed
            elif affected:
                routed = _route_pin_edge(model_edge, out_nodes, port_abs)
                if routed:
                    pts = routed
        out_edges.append({
            "id": model_edge["id"],
            "from": {**model_edge["from"],
                     "anchor": _global(model_edge["from"]["node"],
                                       model_edge["from"]["port"])},
            "to": {**model_edge["to"],
                   "anchor": _global(model_edge["to"]["node"],
                                     model_edge["to"]["port"])},
            "label": model_edge["label"], "points": pts,
        })

    groups = _group_boxes(work.get("groups") or [], out_nodes, measurer)
    auto_mode = any(p.get("auto") for n in out_nodes for p in n.get("ports") or [])
    if mirrored:
        bounds = _mirror_dir(raw_direction, out_nodes, out_edges, groups, lane_info)
        if lane_info:
            # 泳道图的边在镜像前已按标题带作障碍重路由；镜像后不能再按普通
            # 回边重排，否则会穿过移到带底/带右的标题。
            bounds = _bounds(out_nodes, out_edges, groups, lane_info)
        else:
            _route_mirrored_back_edges(work, out_nodes, out_edges, back_ids, groups)
            if overrides.get("pins") or overrides.get("waypoints"):
                groups, bounds = _apply_post_overrides(
                    work, out_nodes, out_edges, groups, overrides, measurer,
                    override_violations)
            else:
                _repair_backedge_fan_in(work, out_nodes, out_edges, back_ids, groups)
                _repair_route_conflicts(work, out_nodes, out_edges, groups)
                node_map = {n["id"]: n for n in out_nodes}
                edge_models = {e["id"]: e for e in work["edges"]}
                for edge in out_edges:
                    if edge["id"] not in back_ids:
                        continue
                    me = edge_models.get(edge["id"])
                    boxes = _foreign_groups(groups, me["from"]["node"], me["to"]["node"]) \
                        if me else []
                    sc = _path_score(edge["points"], node_map,
                                     [e for e in out_edges if e is not edge], boxes)
                    if sc[0] or sc[1] or sc[2]:
                        override_violations.append(
                            f"ROUTE_BACKEDGE_NO_LANE(direction={raw_direction},edge={edge['id']})")
                bounds = _bounds(out_nodes, out_edges, groups)
    else:
        if auto_mode:
            # 自动端口的第一/第二遍布局仍可能把汇合边挤到同一条通道；
            # 只对仍有冲突的边做局部 A*，显式端口图完全不走这里。
            _repair_route_conflicts(work, out_nodes, out_edges, groups)
        max_x = max([n["x"] + n["width"] for n in out_nodes] +
                    [p["x"] for e in out_edges for p in e["points"]] +
                    [g["x"] + g["width"] for g in groups] +
                    [x["x"] + x["width"] for x in lane_info] + [0])
        max_y = max([n["y"] + n["height"] for n in out_nodes] +
                    [p["y"] for e in out_edges for p in e["points"]] +
                    [g["y"] + g["height"] for g in groups] +
                    [x["y"] + x["height"] for x in lane_info] + [0])
        bounds = {"maxX": max_x, "maxY": max_y}
    fanin_spreads: list[dict] = []
    if (raw_direction in ("TB", "LR") and not lane_info
            and not (overrides.get("pins") or overrides.get("waypoints"))):
        fanin_spreads = _apply_fan_in_spread(work, out_nodes, out_edges)
        if fanin_spreads:
            bounds = _bounds(out_nodes, out_edges, groups)
    if raw_direction == "BT":
        order = [n["id"] for n in sorted(out_nodes, key=lambda n: (-(n["y"] + n["height"]), n["x"]))]
    elif raw_direction == "RL":
        order = [n["id"] for n in sorted(out_nodes, key=lambda n: (-(n["x"] + n["width"]), n["y"]))]
    elif raw_direction == "LR":
        order = [n["id"] for n in sorted(out_nodes, key=lambda n: (n["x"], n["y"]))]
    else:
        order = [n["id"] for n in sorted(out_nodes, key=lambda n: (n["y"], n["x"]))]
    return {
        "nodes": out_nodes,
        "edges": out_edges,
        "groups": groups,
        "lanes": lane_info,
        "bounds": bounds,
        "order": order,
        "fanin_spreads": fanin_spreads,
        "override_violations": override_violations,
        "engine": {"layout": "elkjs", "version": version, "node": node,
                   "options": "MODEL_ORDER+NODES_AND_EDGES+FIXED_POS",
                   "groups": "container" if _container_groups(work) else "visual",
                   "lanes": "true" if lane_info else None,
                   "mirror": raw_direction if raw_direction in ("BT", "RL") else None},
    }


def layout_er(d: dict, sizes: dict[str, tuple[float, float]]) -> dict:
    """ER 骨架布局：实体/联系（陈氏）或实体（Crow's Foot），无端口。"""
    direction = "RIGHT" if str(d.get("direction", "LR")).upper() == "LR" else "DOWN"
    spacing = (d.get("constraints") or {}).get("spacing") or {}
    options = {
        "org.eclipse.elk.algorithm": "layered",
        "org.eclipse.elk.direction": direction,
        "org.eclipse.elk.edgeRouting": "ORTHOGONAL",
        "org.eclipse.elk.randomSeed": 1,
        "org.eclipse.elk.layered.cycleBreaking.strategy": "MODEL_ORDER",
        "org.eclipse.elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
        "org.eclipse.elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
        "org.eclipse.elk.layered.spacing.nodeNodeBetweenLayers": spacing.get("layer", 140),
        "org.eclipse.elk.spacing.nodeNode": spacing.get("node", 120),
        "org.eclipse.elk.spacing.edgeNode": 32,
        "org.eclipse.elk.spacing.edgeEdge": 16,
    }
    children = []
    for node in d["nodes"]:
        w, h = sizes[node["id"]]
        children.append({"id": node["id"], "width": w, "height": h})
    edges = [{"id": e["id"], "sources": [e["from"]["node"]], "targets": [e["to"]["node"]]}
             for e in d["edges"]]
    graph = {"id": "root", "layoutOptions": options, "children": children, "edges": edges}
    elk, version, node = _run_engine(graph)

    out_nodes = []
    for child in elk.get("children") or []:
        m = next((n for n in d["nodes"] if n["id"] == child["id"]), None)
        if m is None:
            continue
        out_nodes.append({
            "id": m["id"], "kind": m["kind"], "label": m["label"],
            "x": child["x"], "y": child["y"], "width": child["width"], "height": child["height"],
        })
    out_edges = []
    for e in elk.get("edges") or []:
        m = next((x for x in d["edges"] if x["id"] == e["id"]), None)
        if m is None:
            continue
        pts = _edge_points(e)
        if len(pts) < 2:
            raise KitError("E_GATE_FAILED", f"ELK 没有返回 ER 边 {e['id']} 的 sections",
                           "检查 ER 节点/联系端点")
        out_edges.append({
            "id": m["id"], "from": m["from"], "to": m["to"],
            "label": m["label"], "kind": m["kind"], "cardinality": m["cardinality"],
            "points": pts,
        })
    max_x = max([n["x"] + n["width"] for n in out_nodes] +
                [p["x"] for e in out_edges for p in e["points"]] + [0])
    max_y = max([n["y"] + n["height"] for n in out_nodes] +
                [p["y"] for e in out_edges for p in e["points"]] + [0])
    direction_s = str(d.get("direction", "LR")).upper()
    order = [n["id"] for n in sorted(out_nodes, key=(lambda n: (n["x"], n["y"])) if direction_s == "LR" else (lambda n: (n["y"], n["x"])))]
    return {
        "nodes": out_nodes, "edges": out_edges,
        "bounds": {"maxX": max_x, "maxY": max_y}, "order": order,
        "engine": {"layout": "elkjs", "version": version, "node": node, "options": "ER_SKELETON"},
    }
