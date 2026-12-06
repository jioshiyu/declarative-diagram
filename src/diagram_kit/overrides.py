"""覆盖层：人工固定的节点位置与边拐点。

overrides 与 diagram/v1 分开存，逻辑模型里不出现 x/y。flowchart / ER 都把
pin/waypoint 当作**后布局硬约束**：布局照常算，然后平移 pin 节点、重接受影响
的边；未 pin 节点不会围绕 pin 重新排布（见 ADR）。ER 实体 pin 会连同属性环
一起平移，属性槽身份不变。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import yaml

from .model import _resolve_target

SCHEMA = "diagram-overrides/v1"
KNOWN_KEYS = {"schema", "pins", "waypoints", "locked", "instances"}


def _instance_scope(spec: dict, sub, name: str,
                    violations: list[str], warnings: list[str]) -> dict:
    """校验一个 subflow 实例内部的 pin/waypoint；key 用子图内部 id。"""
    pins: dict[str, dict] = {}
    waypoints: dict[str, list[list[float]]] = {}
    locked: list[str] = []
    raw_pins = spec.get("pins")
    if raw_pins is not None:
        if not isinstance(raw_pins, dict):
            violations.append(f"OVERRIDE_INSTANCE_PINS_NOT_OBJECT(instance={name})")
        else:
            for nid, pos in raw_pins.items():
                if str(nid) not in sub.by_id:
                    violations.append(f"OVERRIDE_INSTANCE_UNKNOWN_NODE(instance={name},node={nid})")
                    continue
                if not isinstance(pos, dict):
                    violations.append(f"OVERRIDE_INSTANCE_PIN_NOT_OBJECT(instance={name},node={nid})")
                    continue
                x, y = _num(pos.get("x")), _num(pos.get("y"))
                if x is None or y is None or x < 0 or y < 0:
                    violations.append(f"OVERRIDE_INSTANCE_PIN_INVALID(instance={name},node={nid})")
                    continue
                pins[str(nid)] = {"x": x, "y": y}
    raw_wp = spec.get("waypoints")
    if raw_wp is not None:
        if not isinstance(raw_wp, dict):
            violations.append(f"OVERRIDE_INSTANCE_WAYPOINTS_NOT_OBJECT(instance={name})")
        else:
            edge_ids = {e["id"] for e in sub.edges}
            for eid, pts in raw_wp.items():
                if str(eid) not in edge_ids:
                    violations.append(f"OVERRIDE_INSTANCE_UNKNOWN_EDGE(instance={name},edge={eid})")
                    continue
                if not isinstance(pts, list):
                    violations.append(f"OVERRIDE_INSTANCE_WAYPOINT_NOT_LIST(instance={name},edge={eid})")
                    continue
                clean = []
                for i, pt in enumerate(pts):
                    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                        violations.append(f"OVERRIDE_INSTANCE_WAYPOINT_INVALID(instance={name},edge={eid},index={i})")
                        continue
                    x, y = _num(pt[0]), _num(pt[1])
                    if x is None or y is None or x < 0 or y < 0:
                        violations.append(f"OVERRIDE_INSTANCE_WAYPOINT_INVALID(instance={name},edge={eid},index={i})")
                        continue
                    clean.append([x, y])
                if clean:
                    waypoints[str(eid)] = clean
    raw_locked = spec.get("locked")
    if raw_locked is not None:
        if not isinstance(raw_locked, list):
            violations.append(f"OVERRIDE_INSTANCE_LOCKED_NOT_LIST(instance={name})")
        else:
            all_ids = set(sub.by_id) | {e["id"] for e in sub.edges}
            for item in raw_locked:
                ident = str(item)
                if ident not in all_ids:
                    violations.append(f"OVERRIDE_INSTANCE_LOCK_UNKNOWN(instance={name},id={ident})")
                    continue
                locked.append(ident)
                if ident not in pins and ident not in waypoints:
                    warnings.append(f"W_OVERRIDE_INSTANCE_LOCK_NO_ANCHOR(instance={name},id={ident})")
    return {"pins": pins, "waypoints": waypoints, "locked": locked}


def _resolve_instance_scope(model, iid: str):
    """把 `外层/内层` 实例路径解析到最终子图；顶层实例就是单段。"""
    cur = model
    sub = None
    for part in str(iid).split("/"):
        inst = cur.by_id.get(part)
        if inst is None or inst["kind"] != "subflow":
            return None, "OVERRIDE_INSTANCE_UNKNOWN"
        sub = _resolve_target(cur, str(inst["raw"].get("ref") or ""))
        if sub is None:
            return None, "OVERRIDE_INSTANCE_REF_UNKNOWN"
        cur = sub
    return sub, None


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _summary(path: str | Path, data: dict, violations: list[str], warnings: list[str]) -> dict:
    return {
        "path": str(path),
        "schema": data.get("schema") or "",
        "pins": dict(data.get("pins") or {}),
        "waypoints": dict(data.get("waypoints") or {}),
        "locked": list(data.get("locked") or []),
        "instances": dict(data.get("instances") or {}),
        "violations": violations,
        "warnings": warnings,
        "ok": not violations,
    }


def load_overrides(path: str | Path, model) -> dict:
    """读取并校验覆盖层；返回可直接交给布局层的规范 dict。

    违规不抛异常：由服务层统一并入 data.violations，保持 check 的信封形状。
    """
    p = Path(path)
    violations: list[str] = []
    warnings: list[str] = []
    data: dict = {}
    if not p.exists():
        return _summary(p, data, [f"OVERRIDE_IO(file={p})"], warnings)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        return _summary(p, data, [f"OVERRIDE_IO(file={p},error={type(exc).__name__})"], warnings)
    try:
        raw = yaml.safe_load(text) if p.suffix.lower() in (".yaml", ".yml") else json.loads(text)
    except Exception as exc:
        return _summary(p, data, [f"OVERRIDE_PARSE_ERROR(file={p.name},error={type(exc).__name__})"], warnings)
    if not isinstance(raw, dict):
        return _summary(p, data, ["OVERRIDE_NOT_OBJECT(root)"], warnings)
    data = raw

    schema = str(raw.get("schema") or "")
    if not schema:
        warnings.append("W_OVERRIDE_SCHEMA_MISSING")
    elif schema != SCHEMA:
        violations.append(f"OVERRIDE_SCHEMA_UNKNOWN(schema={schema})")
    for key in raw:
        if key not in KNOWN_KEYS:
            warnings.append(f"W_OVERRIDE_UNKNOWN_KEY(key={key})")

    nodes = {n["id"] for n in model.nodes}
    edges = {e["id"] for e in model.edges}

    pins = raw.get("pins")
    clean_pins: dict[str, dict] = {}
    if pins is not None:
        if not isinstance(pins, dict):
            violations.append("OVERRIDE_PINS_NOT_OBJECT")
        else:
            for nid, pos in pins.items():
                if str(nid) not in nodes:
                    violations.append(f"OVERRIDE_UNKNOWN_NODE(node={nid})")
                    continue
                if not isinstance(pos, dict):
                    violations.append(f"OVERRIDE_PIN_NOT_OBJECT(node={nid})")
                    continue
                x, y = _num(pos.get("x")), _num(pos.get("y"))
                if x is None or y is None:
                    violations.append(f"OVERRIDE_PIN_INVALID(node={nid},x={pos.get('x')},y={pos.get('y')})")
                    continue
                if x < 0 or y < 0:
                    violations.append(f"OVERRIDE_PIN_NEGATIVE(node={nid},x={x},y={y})")
                    continue
                clean_pins[str(nid)] = {"x": x, "y": y}

    waypoints = raw.get("waypoints")
    clean_waypoints: dict[str, list[list[float]]] = {}
    if waypoints is not None:
        if not isinstance(waypoints, dict):
            violations.append("OVERRIDE_WAYPOINTS_NOT_OBJECT")
        else:
            for eid, pts in waypoints.items():
                if str(eid) not in edges:
                    violations.append(f"OVERRIDE_UNKNOWN_EDGE(edge={eid})")
                    continue
                if not isinstance(pts, list):
                    violations.append(f"OVERRIDE_WAYPOINT_NOT_LIST(edge={eid})")
                    continue
                clean: list[list[float]] = []
                for i, pt in enumerate(pts):
                    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                        violations.append(f"OVERRIDE_WAYPOINT_INVALID(edge={eid},index={i})")
                        continue
                    x, y = _num(pt[0]), _num(pt[1])
                    if x is None or y is None:
                        violations.append(f"OVERRIDE_WAYPOINT_INVALID(edge={eid},index={i})")
                        continue
                    if x < 0 or y < 0:
                        violations.append(f"OVERRIDE_WAYPOINT_NEGATIVE(edge={eid},index={i})")
                        continue
                    clean.append([x, y])
                if clean:
                    clean_waypoints[str(eid)] = clean

    locked = raw.get("locked")
    clean_locked: list[str] = []
    if locked is not None:
        if not isinstance(locked, list):
            violations.append("OVERRIDE_LOCKED_NOT_LIST")
        else:
            for item in locked:
                ident = str(item)
                if ident not in nodes and ident not in edges:
                    violations.append(f"OVERRIDE_LOCK_UNKNOWN(id={ident})")
                    continue
                clean_locked.append(ident)
                if ident not in clean_pins and ident not in clean_waypoints:
                    # locked 本身不是锚点；没有 pin/waypoint 时它无法阻止布局移动。
                    warnings.append(f"W_OVERRIDE_LOCK_NO_ANCHOR(id={ident})")

    raw_instances = raw.get("instances")
    clean_instances: dict[str, dict] = {}
    if raw_instances is not None:
        if not isinstance(raw_instances, dict):
            violations.append("OVERRIDE_INSTANCES_NOT_OBJECT")
        else:
            for iid, spec in raw_instances.items():
                sub, err = _resolve_instance_scope(model, str(iid))
                if err == "OVERRIDE_INSTANCE_UNKNOWN":
                    violations.append(f"OVERRIDE_INSTANCE_UNKNOWN(instance={iid})")
                    continue
                if err == "OVERRIDE_INSTANCE_REF_UNKNOWN":
                    violations.append(f"OVERRIDE_INSTANCE_REF_UNKNOWN(instance={iid})")
                    continue
                if not isinstance(spec, dict):
                    violations.append(f"OVERRIDE_INSTANCE_NOT_OBJECT(instance={iid})")
                    continue
                clean_instances[str(iid)] = _instance_scope(spec, sub, str(iid), violations, warnings)

    out = _summary(p, raw, violations, warnings)
    out.update({"pins": clean_pins, "waypoints": clean_waypoints, "locked": clean_locked,
                "instances": clean_instances})
    return out


def map_expanded(ov: dict | None) -> dict | None:
    """把实例内部 override 映射到展开后的 实例/内部id。"""
    if not ov:
        return None
    pins: dict[str, dict] = {}
    waypoints: dict[str, list[list[float]]] = {}
    locked: list[str] = []
    for inst, spec in (ov.get("instances") or {}).items():
        for nid, pos in (spec.get("pins") or {}).items():
            pins[f"{inst}/{nid}"] = pos
        for eid, pts in (spec.get("waypoints") or {}).items():
            waypoints[f"{inst}/{eid}"] = pts
        for ident in spec.get("locked") or []:
            locked.append(f"{inst}/{ident}")
    return {"pins": pins, "waypoints": waypoints, "locked": locked,
            "violations": [], "warnings": [], "ok": True}
