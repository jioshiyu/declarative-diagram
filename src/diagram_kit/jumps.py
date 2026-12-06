"""跨线弧：把水平线上的真交叉渲染成 Visio 风格的跳线。

只用于显式开启的渲染降级；几何门禁仍按原口径统计交叉，不会因为
画了弧就把交叉当成 0。`path_with_jumps` 只改 SVG path，不改 scene
的 points 或布局。
"""
from __future__ import annotations

EPS = 0.5


def _axis(a: dict, b: dict) -> tuple[bool, bool]:
    return abs(a["y"] - b["y"]) <= EPS, abs(a["x"] - b["x"]) <= EPS


def _cross(a: dict, b: dict, c: dict, d: dict) -> dict | None:
    ah, av = _axis(a, b)
    bh, bv = _axis(c, d)
    if ah and bv:
        h, v = (a, b), (c, d)
    elif av and bh:
        h, v = (c, d), (a, b)
    else:
        return None
    x = v[0]["x"]
    y = h[0]["y"]
    hx0, hx1 = sorted((h[0]["x"], h[1]["x"]))
    vy0, vy1 = sorted((v[0]["y"], v[1]["y"]))
    if hx0 + EPS < x < hx1 - EPS and vy0 + EPS < y < vy1 - EPS:
        return {"x": x, "y": y}
    return None


def find_jumps(edges: list[dict]) -> dict[str, list[tuple[int, float, float]]]:
    """返回 {edge_id: [(segment_index, x, y), ...]}，只在水平段上标跳线。"""
    segs: list[tuple[str, int, dict, dict]] = []
    for edge in edges:
        pts = edge.get("points") or []
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            segs.append((edge["id"], i, a, b))
    raw: dict[str, list[tuple[int, float, float]]] = {}
    for i in range(len(segs)):
        eid_i, si, a, b = segs[i]
        ai_h, _ = _axis(a, b)
        for j in range(i + 1, len(segs)):
            eid_j, sj, c, d = segs[j]
            if eid_i == eid_j:
                continue
            p = _cross(a, b, c, d)
            if not p:
                continue
            cj_h, _ = _axis(c, d)
            if ai_h and not cj_h:
                raw.setdefault(eid_i, []).append((si, p["x"], p["y"]))
            elif cj_h and not ai_h:
                raw.setdefault(eid_j, []).append((sj, p["x"], p["y"]))
    # 同一段同一位置只跳一次；按段序、x 排序，保证确定性。
    out: dict[str, list[tuple[int, float, float]]] = {}
    for eid, items in raw.items():
        seen = set()
        cleaned = []
        for si, x, y in sorted(items, key=lambda t: (t[0], t[1])):
            key = (si, round(x, 2), round(y, 2))
            if key in seen:
                continue
            seen.add(key)
            cleaned.append((si, x, y))
        out[eid] = cleaned
    return out


def path_with_jumps(points: list[dict], jumps: list[tuple[int, float, float]],
                    margin: float = 0.0, radius: float = 6.0) -> str:
    """把折线转成带水平跳弧的 SVG path d。竖直段原样保留。"""
    if not points:
        return ""
    by_seg: dict[int, list[tuple[float, float]]] = {}
    for si, x, y in jumps:
        by_seg.setdefault(si, []).append((x, y))
    out = [f'M {points[0]["x"] + margin:.1f} {points[0]["y"] + margin:.1f}']
    for i, (a, b) in enumerate(zip(points, points[1:])):
        horizontal = abs(a["y"] - b["y"]) <= EPS
        if not horizontal or i not in by_seg:
            out.append(f'L {b["x"] + margin:.1f} {b["y"] + margin:.1f}')
            continue
        lo, hi = sorted((a["x"], b["x"]))
        ax, bx = a["x"], b["x"]
        dirn = 1 if bx >= ax else -1
        sweep = 0 if dirn > 0 else 1
        for x, _y in sorted(by_seg[i], key=lambda t: t[0] * dirn):
            if x - radius <= lo + 1.0 or x + radius >= hi - 1.0:
                continue
            out.append(f'L {x - radius + margin:.1f} {a["y"] + margin:.1f}')
            out.append(f'A {radius:.1f} {radius:.1f} 0 0 {sweep} '
                       f'{x + radius + margin:.1f} {a["y"] + margin:.1f}')
        out.append(f'L {b["x"] + margin:.1f} {b["y"] + margin:.1f}')
    return " ".join(out)
