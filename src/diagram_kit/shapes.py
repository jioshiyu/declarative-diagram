"""ISO 流程图形状的边界几何。

端口锚点当前仍按节点外接矩形布局（ELK 只认矩形），但菱形/椭圆等形状的
真实边界在矩形内部；如果边直接从矩形边出发，视觉上会和图形脱开。
本模块只提供「按 kind/side/offset 求真实边界点」的纯函数，供渲染层补
端口桥接线使用；布局、门禁和 scene 坐标不变。
"""
from __future__ import annotations

import math

_EPS = 1e-9


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, float(v)))


def _diamond(w: float, h: float, side: str, off: float) -> tuple[float, float]:
    f = abs(2.0 * off - 1.0)
    if side == "bottom":
        return w * off, h * (1.0 - f / 2.0)
    if side == "top":
        return w * off, h * f / 2.0
    if side == "left":
        # 左侧边界的 x 在两端是 w/2、在左顶点是 0；不能反过来。
        return w * f / 2.0, h * off
    return w * (1.0 - f / 2.0), h * off


def _ellipse(w: float, h: float, side: str, off: float) -> tuple[float, float]:
    cx, cy = w / 2.0, h / 2.0
    rx, ry = w / 2.0, h / 2.0
    if side in ("top", "bottom"):
        x = w * off
        dx = min(1.0, abs(x - cx) / rx) if rx > _EPS else 0.0
        dy = ry * math.sqrt(max(0.0, 1.0 - dx * dx))
        return x, cy - dy if side == "top" else cy + dy
    y = h * off
    dy = min(1.0, abs(y - cy) / ry) if ry > _EPS else 0.0
    dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
    return cx - dx if side == "left" else cx + dx, y


def _io(w: float, h: float, side: str, off: float) -> tuple[float, float]:
    skew = 14.0
    if side == "top":
        return skew + (w - skew) * off, 0.0
    if side == "bottom":
        return (w - skew) * off, h
    if side == "left":
        return skew * (1.0 - off), h * off
    return w - skew + skew * off, h * off


def _preparation(w: float, h: float, side: str, off: float) -> tuple[float, float]:
    cut = 18.0
    f = abs(2.0 * off - 1.0)
    if side in ("top", "bottom"):
        return cut + (w - 2.0 * cut) * off, (0.0 if side == "top" else h)
    if side == "left":
        return cut * f, h * off
    return w - cut * f, h * off


def _document(w: float, h: float, side: str, off: float) -> tuple[float, float]:
    # 与 scene._shape 的波浪底一致：13 个采样点，从右到左。
    wave = [0, 4, 7, 8, 6, 3, 0, -3, -6, -8, -7, -4, 0]
    if side == "top":
        return w * off, 0.0
    if side in ("left", "right"):
        return (0.0 if side == "left" else w), h * off
    x = w * off
    pos = (1.0 - x / w) * (len(wave) - 1) if w > _EPS else 0.0
    i = min(len(wave) - 2, max(0, int(math.floor(pos))))
    t = pos - i
    y = h - 7.0 + wave[i] * (1.0 - t) + wave[i + 1] * t
    return x, y


def anchor(kind: str, w: float, h: float, side: str, offset: float) -> tuple[float, float]:
    """返回节点局部坐标里该端口在真实形状边界上的点。"""
    off = _clamp(offset)
    if kind == "decision":
        return _diamond(w, h, side, off)
    if kind in ("start", "end"):
        return _ellipse(w, h, side, off)
    if kind == "io":
        return _io(w, h, side, off)
    if kind == "preparation":
        return _preparation(w, h, side, off)
    if kind == "document":
        return _document(w, h, side, off)
    if side == "top":
        return w * off, 0.0
    if side == "bottom":
        return w * off, h
    if side == "left":
        return 0.0, h * off
    return w, h * off
