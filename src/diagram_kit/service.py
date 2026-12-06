"""服务层：check/render 的组合根，插件只做参数映射与信封。"""
from __future__ import annotations

import time
from pathlib import Path

from . import elk, er, gates, model, overrides, render, scene
from .errors import KitError
from .measure import Measurer


def _base(d: model.Diagram, measurer: Measurer) -> dict:
    warnings = list(d.warnings)
    if measurer.warning:
        warnings.append(measurer.warning)
    for n in d.nodes:
        measurer.note_text(str(n.get("label") or ""))
        for a in n.get("attributes") or []:
            measurer.note_text(str(a.get("name") or ""))
    for e in d.edges:
        measurer.note_text(str(e.get("label") or ""))
        for value in (e.get("cardinality") or {}).values():
            measurer.note_text(str(value))
    if measurer.glyph_warning:
        warnings.append(measurer.glyph_warning)
    return {
        "path": d.path,
        "ok": False,
        "violations": list(d.violations),
        "warnings": warnings,
        "model": model.model_summary(d),
        "layout": None,
        "engine": None,
        "order": [],
        "overrides": None,
        "subgraphs": {},
        "subgraphs_ok": True,
    }


def _add_profile(out: dict, t0: float, t_load: float, t_core: float) -> None:
    now = time.perf_counter()
    out["profile"] = {
        "load_ms": round((t_load - t0) * 1000, 1),
        "layout_gate_ms": round((t_core - t_load) * 1000, 1),
        "post_ms": round((now - t_core) * 1000, 1),
        "total_ms": round((now - t0) * 1000, 1),
    }


def _scene_gate(out: dict, d: model.Diagram, measurer: Measurer,
                max_crossings: int) -> None:
    """S84g：scene 自己再审计一遍；scene 是渲染终稿，不能只信 layout 门禁。"""
    if not out.get("ok") or not out.get("layout"):
        return
    try:
        if d.kind == "er":
            sc = er.build_er_scene(out["layout"], measurer)
        else:
            sc = scene.build_flow_scene(out["layout"], measurer)
    except Exception as exc:                   # scene 构造失败不能静默当绿
        out["violations"].append(f"SCENE_BUILD_FAILED({type(exc).__name__})")
        out["ok"] = False
        return
    audit = scene.audit(sc, max_crossings=max_crossings)
    out["scene_audit"] = audit
    if not audit["ok"]:
        out["violations"] += list(audit["violations"])
        out["ok"] = False


def _warn_constraint_needs_probe(out: dict, d: model.Diagram, lay: dict) -> None:
    """后布局约束在无端口探针不可用时仍会降级，但不能静默。

    探针只在简单 TB/LR 无端口图启用；pin/waypoint、groups/lanes/subflow、
    BT/RL 或混合显式端口都会退回固定端口。此时 sameRank/align 仍会执行，
    但锚点由启发式决定，几何可能变差，必须给出可诊断的 warning。
    """
    keys = [k for k in ("sameRank", "align") if d.constraints.get(k)]
    if not keys:
        return
    auto = sum(1 for e in d.edges for role in ("from", "to")
               if e[role].get("auto"))
    if not auto:
        return
    options = str((lay.get("engine") or {}).get("options") or "")
    if "PROBE" in options:
        return
    out["warnings"].append(
        f"W_CONSTRAINT_NEEDS_PORTS(keys={','.join(keys)},auto_ports={auto})")


def check_diagram(d: model.Diagram, measurer: Measurer, max_crossings: int = 0,
                  allow_dense: bool = False, ov: dict | None = None) -> dict:
    """对已加载的 Diagram 做布局/布线/门禁；路径入口和子图递归共用。"""
    out = _base(d, measurer)
    if ov is not None:
        out["overrides"] = ov
        out["violations"] += ov["violations"]
        out["warnings"] += ov["warnings"]
        if ov["violations"]:
            return out
        if d.lanes and (ov.get("pins") or ov.get("waypoints")):
            out["violations"].append("OVERRIDE_LANE_UNSUPPORTED")
            return out
    if d.kind == "er":
        if out["violations"]:
            return out
        lay = er.layout(d, measurer, allow_dense=allow_dense, overrides=ov)
        g = er.check(lay, measurer, max_crossings)
        warnings = list(out["warnings"]) + list(lay.get("warnings") or [])
        out.update({
            "notation": lay.get("notation"),
            "layout": {
                "notation": lay.get("notation"),
                "nodes": lay["nodes"], "edges": lay["edges"],
                "attrs": lay.get("attrs") or [], "labels": lay.get("labels") or [],
                "texts": lay.get("texts") or [], "bounds": lay["bounds"],
            },
            "engine": lay["engine"],
            "order": lay["order"],
            "metrics": g,
            "warnings": warnings,
            "violations": out["violations"] + list(lay.get("override_violations") or []) + g["violations"],
        })
        out["ok"] = not out["violations"]
        _scene_gate(out, d, measurer, max_crossings)
        return out

    if d.kind != "flowchart":
        out["ok"] = not out["violations"]
        return out
    if out["violations"]:
        return out

    lay = elk.layout({
        "direction": d.direction,
        "nodes": d.nodes,
        "edges": d.edges,
        "groups": d.groups,
        "lanes": d.lanes,
        "constraints": d.constraints,
    }, measurer, overrides=ov)
    g = gates.check({"nodes": d.nodes, "edges": d.edges}, lay, measurer, max_crossings)
    out.update({
        "layout": {
            "nodes": lay["nodes"],
            "edges": lay["edges"],
            "groups": lay.get("groups") or [],
            "lanes": lay.get("lanes") or [],
            "fanin_spreads": lay.get("fanin_spreads") or [],
            "bounds": lay["bounds"],
        },
        "engine": lay["engine"],
        "order": lay["order"],
        "metrics": g,
        "warnings": out["warnings"] + list(g.get("warnings") or []),
        "violations": out["violations"] + list(lay.get("override_violations") or []) + g["violations"],
    })
    _warn_constraint_needs_probe(out, d, lay)
    out["ok"] = not out["violations"]
    _scene_gate(out, d, measurer, max_crossings)
    return out


def _subgraph_checks(d: model.Diagram, measurer: Measurer, max_crossings: int,
                     allow_dense: bool) -> dict:
    """递归检查每一层子图；每层独立布局/布线/门禁，指标不合流。"""
    checks: dict[str, dict] = {}
    for name, sub in d.subgraphs.items():
        sc = check_diagram(sub, measurer, max_crossings, allow_dense, None)
        nested = _subgraph_checks(sub, measurer, max_crossings, allow_dense)
        nested_ok = all(v["ok"] and v.get("subgraphs_ok", True) for v in nested.values())
        checks[name] = {
            "scope": sub.scope,
            "ok": sc["ok"],
            "metrics": sc.get("metrics"),
            "violations": list(sc.get("violations") or []),
            "model": sc.get("model"),
            "subgraphs": nested,
            "subgraphs_ok": nested_ok,
        }
    return checks


def _subgraphs_ok(checks: dict) -> bool:
    return all(v["ok"] and v.get("subgraphs_ok", True) for v in checks.values())


def _apply_optimize_override(d: model.Diagram, value: bool | None) -> None:
    if value is None:
        return
    stack = [d]
    while stack:
        cur = stack.pop()
        if value:
            cur.constraints["optimizePorts"] = True
        else:
            cur.constraints.pop("optimizePorts", None)
        stack.extend(cur.subgraphs.values())


def check_path(path: str | Path, max_crossings: int = 0, font: str | None = None,
               allow_dense: bool = False, overrides_path: str | Path | None = None,
               expand: bool = False,
               source_roots: list[str] | tuple[str, ...] | None = None,
               allow_urls: list[str] | tuple[str, ...] | None = None,
               url_timeout: float = 10.0,
               profile: bool = False,
               optimize_ports: bool | None = None) -> dict:
    t0 = time.perf_counter()
    d = model.load_diagram(path, source_roots=source_roots,
                           allow_urls=allow_urls, url_timeout=url_timeout)
    _apply_optimize_override(d, optimize_ports)
    t_load = time.perf_counter()
    measurer = Measurer(font)
    ov = None
    if overrides_path and not d.violations:
        ov = overrides.load_overrides(overrides_path, d)
        if ov["violations"]:
            out = _base(d, measurer)
            out["overrides"] = ov
            out["violations"] += ov["violations"]
            out["warnings"] += ov["warnings"]
            if profile:
                _add_profile(out, t0, t_load, time.perf_counter())
            return out
    out = check_diagram(d, measurer, max_crossings, allow_dense, ov)
    t_core = time.perf_counter()
    if expand and d.lanes:
        out["violations"].append("MODEL_LANE_EXPAND_UNSUPPORTED")
        out["ok"] = False
        if profile:
            _add_profile(out, t0, t_load, t_core)
        return out
    if d.subgraphs and not d.violations:
        checks = _subgraph_checks(d, measurer, max_crossings, allow_dense)
        out["subgraphs"] = checks
        out["subgraphs_ok"] = _subgraphs_ok(checks)
        if not out["subgraphs_ok"]:
            for name, item in checks.items():
                if not item["ok"]:
                    out["warnings"].append(
                        f"W_SUBGRAPH_GATE(name={name},violations={len(item['violations'])})")
            out["ok"] = False
    if not expand and ov and ov.get("instances"):
        out["warnings"].append(
            f"W_OVERRIDE_INSTANCE_NOT_APPLIED(instances={','.join(sorted(ov['instances']))})")
    if expand and d.subgraphs:
        if ov and (ov["pins"] or ov["waypoints"] or ov["locked"]):
            out["violations"].append("OVERRIDE_EXPAND_UNSUPPORTED")
            out["ok"] = False
            if profile:
                _add_profile(out, t0, t_load, t_core)
            return out
        mapped = overrides.map_expanded(ov)
        top = {"ok": out["ok"], "metrics": out.get("metrics"), "model": out.get("model")}
        expanded = model.expand_subflows(d)
        eout = check_diagram(expanded, measurer, max_crossings, allow_dense, mapped)
        eout["expanded"] = True
        eout["top"] = top
        eout["subgraphs"] = out.get("subgraphs") or {}
        eout["subgraphs_ok"] = out.get("subgraphs_ok", True)
        if profile:
            _add_profile(eout, t0, t_load, t_core)
        return eout
    if profile:
        _add_profile(out, t0, t_load, t_core)
    return out


def render_path(path: str | Path, max_crossings: int = 0, font: str | None = None,
                allow_dense: bool = False, overrides_path: str | Path | None = None,
                expand: bool = False,
                source_roots: list[str] | tuple[str, ...] | None = None,
                allow_urls: list[str] | tuple[str, ...] | None = None,
                url_timeout: float = 10.0,
                profile: bool = False,
                optimize_ports: bool | None = None,
                line_jumps: bool | None = None) -> dict:
    t0 = time.perf_counter()
    d = model.load_diagram(path, source_roots=source_roots,
                           allow_urls=allow_urls, url_timeout=url_timeout)
    if line_jumps is None:
        line_jumps = bool(d.constraints.get("lineJumps"))
    if line_jumps and d.kind != "flowchart":
        raise KitError("E_USAGE", "跨线弧只支持流程图",
                       "ER 不加 --line-jumps；先保持正交裁剪")
    result = check_path(path, max_crossings=max_crossings, font=font, allow_dense=allow_dense,
                        overrides_path=overrides_path, expand=expand,
                        source_roots=source_roots, allow_urls=allow_urls,
                        url_timeout=url_timeout, profile=profile,
                        optimize_ports=optimize_ports)
    if not result["ok"]:
        return {"check": result, "svg": None}
    measurer = Measurer(font)
    if d.kind == "er":
        sc = er.build_er_scene(result["layout"], measurer)
        svg = scene.emit_svg(sc)
    elif d.kind == "flowchart":
        sc = scene.build_flow_scene(result["layout"], measurer,
                                    line_jumps=line_jumps)
        svg = scene.emit_flow_svg(sc)
        jumps_n = sum(len(e.get("jumps") or []) for e in sc.get("elements") or []
                      if e.get("kind") == "edge")
        if line_jumps and jumps_n:
            result.setdefault("warnings", []).append(
                f"W_LINE_JUMPS(count={jumps_n})")
    else:
        raise KitError("E_USAGE", "只渲染 flowchart / er", "检查 IR 的 kind")
    sc["source"] = {
        "path": str(path), "kind": d.kind, "direction": d.direction,
        "nodes": len(result["layout"]["nodes"]),
        "edges": len(result["layout"]["edges"]),
    }
    if profile:
        prof = result.get("profile") or {}
        prof["render_ms"] = round((time.perf_counter() - t0) * 1000 - prof.get("total_ms", 0.0), 1)
        prof["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        result["profile"] = prof
    return {"check": result, "svg": svg, "scene": sc}


def scene_path(path: str | Path, max_crossings: int = 0, font: str | None = None,
               allow_dense: bool = False,
               overrides_path: str | Path | None = None,
               expand: bool = False,
               source_roots: list[str] | tuple[str, ...] | None = None,
               allow_urls: list[str] | tuple[str, ...] | None = None,
               url_timeout: float = 10.0,
               optimize_ports: bool | None = None) -> dict:
    """S84b：单页 flowchart/ER 的 diagram-scene；分页 scene 留给后续切片。"""
    d = model.load_diagram(path, source_roots=source_roots,
                           allow_urls=allow_urls, url_timeout=url_timeout)
    if d.kind not in ("flowchart", "er"):
        raise KitError("E_USAGE", "scene 只支持 flowchart / er",
                       "检查 IR 的 kind")
    result = check_path(path, max_crossings=max_crossings, font=font,
                        allow_dense=allow_dense,
                        overrides_path=overrides_path, expand=expand,
                        source_roots=source_roots, allow_urls=allow_urls,
                        url_timeout=url_timeout, optimize_ports=optimize_ports)
    if not result["ok"]:
        return {"check": result, "scene": None}
    measurer = Measurer(font)
    if d.kind == "er":
        sc = er.build_er_scene(result["layout"], measurer)
    else:
        sc = scene.build_flow_scene(result["layout"], measurer)
    sc["source"] = {
        "path": str(path), "kind": d.kind, "direction": d.direction,
        "nodes": len(result["layout"]["nodes"]),
        "edges": len(result["layout"]["edges"]),
    }
    return {"check": result, "scene": sc}


def render_pages_path(path: str | Path, page_height: float = 0.0, max_crossings: int = 0,
                      font: str | None = None, allow_dense: bool = False,
                      overrides_path: str | Path | None = None, expand: bool = False,
                      source_roots: list[str] | tuple[str, ...] | None = None,
                      allow_urls: list[str] | tuple[str, ...] | None = None,
                      url_timeout: float = 10.0,
                      profile: bool = False, page_width: float | None = None,
                      page_break: str | None = None,
                      page_route: bool = False,
                      optimize_ports: bool | None = None,
                      line_jumps: bool | None = None) -> dict:
    """分页渲染：纵向按页高分带，或横向按页宽分栏；每页返回独立 SVG。

    页高分页：流程按节点分带；ER 按“实体 + 自己的属性环”合并后的纵向单元
    分带，避免页边界穿过实体或半个属性椭圆。页宽分页流程图为 LR 从左到右、
    RL 反向页码，ER 为从左到右；两种分页默认都不重路由、不插箭头。
    page_route 是实验能力：流程纵向/横向分页时生成页级正交桩，不适用时保持
    裁剪并返回回落原因；ER 仍保持裁剪续接。
    page_break 支持纵向 group（每个分组框从新页开始）和 edges（按跨页边数
    优化断点），ER 无 groups；edges 可与 constraints.pageBreaks 叠加，显式
    断点作硬边界。IR 的 constraints.pageBreaks 另可在任意节点/分组处显式
    断页或断栏。
    """
    d = model.load_diagram(path, source_roots=source_roots,
                           allow_urls=allow_urls, url_timeout=url_timeout)
    if line_jumps is None:
        line_jumps = bool(d.constraints.get("lineJumps"))
    if line_jumps:
        raise KitError("E_USAGE", "--line-jumps 暂不支持分页",
                       "先单页 render；分页保持正交裁剪")
    if d.kind not in ("flowchart", "er"):
        raise KitError("E_USAGE", "分页只支持 flowchart / er",
                       "检查 IR 的 kind")
    if d.lanes:
        if page_route and any(lane.get("parent") for lane in d.lanes):
            raise KitError("E_USAGE", "嵌套泳道暂不支持页级路由",
                           "先不带 --page-route；嵌套标题层与页级车道尚未互避")
        if d.direction in ("TB", "BT") and page_width is not None:
            raise KitError("E_USAGE", f"{d.direction} 泳道只支持纵向分页",
                           "用 --page-height；横向分栏会把竖带切断")
        if d.direction in ("LR", "RL") and page_height:
            raise KitError("E_USAGE", f"{d.direction} 泳道只支持横向分栏",
                           "用 --page-width；纵向分页会把横带切断")
    if page_width is not None and page_height:
        raise KitError("E_USAGE", "page_height 与 page_width 互斥",
                       "二选一：纵向分页用 --page-height，横向分栏用 --page-width")
    if page_width is None and d.direction == "RL":
        raise KitError("E_USAGE", "RL 方向暂不支持纵向分页",
                       "RL 用 --page-width 横向分栏，或单页 render")
    if page_break not in (None, "group", "edges"):
        raise KitError("E_USAGE", f"未知 page_break：{page_break}",
                       "只支持 group / edges")
    if page_break == "group" and d.kind == "er":
        raise KitError("E_USAGE", "ER 没有 groups，不能按组断页",
                       "ER 用 --page-height 普通分页，或 --page-break edges")
    if page_route and d.kind == "er":
        raise KitError("E_USAGE", "页级路由只支持 flowchart",
                       "ER 分页保持裁剪续接，不加 --page-route")
    result = check_path(path, max_crossings=max_crossings, font=font, allow_dense=allow_dense,
                        overrides_path=overrides_path, expand=expand,
                        source_roots=source_roots, allow_urls=allow_urls,
                        url_timeout=url_timeout, profile=profile,
                        optimize_ports=optimize_ports)
    if not result["ok"]:
        return {"check": result, "pages": []}
    measurer = Measurer(font)
    breaks = set((result["model"].get("constraints") or {}).get("pageBreaks") or [])
    optimize = page_break == "edges"
    route_status: dict = {}
    if page_width is not None:
        if d.kind == "er":
            pages = er.paginate_columns(result["layout"], measurer, page_width, d.title,
                                        break_before=breaks,
                                        optimize_breaks=optimize)
        else:
            pages = render.paginate_columns(result["layout"], measurer, page_width, d.title,
                                            reverse=(d.direction == "RL"),
                                            break_before=breaks,
                                            break_before_group=(page_break == "group"),
                                            optimize_breaks=optimize,
                                            page_route=page_route,
                                            status_out=route_status)
    elif d.kind == "er":
        pages = er.paginate(result["layout"], measurer, page_height, d.title,
                            break_before=breaks, optimize_breaks=optimize)
    else:
        pages = render.paginate(result["layout"], measurer, page_height, d.title,
                                reverse=(d.direction == "BT"),
                                break_before_group=(page_break == "group"),
                                break_before=breaks,
                                optimize_breaks=optimize,
                                page_route=page_route,
                                status_out=route_status)
    out = {"check": result, "pages": pages,
           "scenes": [p.get("scene") for p in pages]}
    if page_route and (page_height or page_width is not None):
        out["page_route"] = route_status
    return out
