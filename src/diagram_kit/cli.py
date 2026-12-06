"""Command line interface for declarative-diagram.

The CLI is a thin adapter over :mod:`diagram_kit.service`; it owns argument
parsing, human/JSON output and exit codes only.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __version__
from .errors import KitError
from .independent import check_svg
from .service import check_path, render_pages_path, render_path, scene_path

SCHEMA = "ddiag/v1"
EXIT_OK = 0
EXIT_GATE = 1
EXIT_USAGE = 2
EXIT_ENV = 3


class CliError(Exception):
    def __init__(self, message: str, code: str = "E_USAGE", next_action: str = "",
                 exit_code: int = EXIT_USAGE):
        super().__init__(message)
        self.code = code
        self.message = message
        self.next_action = next_action
        self.exit_code = exit_code


def _emit(payload: dict, as_json: bool, human: str) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(human)


def _err_payload(command: str, exc: Exception) -> dict:
    if isinstance(exc, (KitError, CliError)):
        return {
            "schema": SCHEMA, "ok": False, "command": command, "data": None,
            "errors": [{"code": exc.code, "message": exc.message,
                        "next": getattr(exc, "next_action", "")}],
            "warnings": [],
        }
    return {
        "schema": SCHEMA, "ok": False, "command": command, "data": None,
        "errors": [{"code": "E_INTERNAL", "message": str(exc), "next": ""}],
        "warnings": [],
    }


def _exit_for(exc: Exception) -> int:
    if isinstance(exc, CliError):
        return exc.exit_code
    if isinstance(exc, KitError) and exc.code == "E_ENV_MISSING":
        return EXIT_ENV
    return EXIT_USAGE


def _summary(check: dict) -> str:
    if check.get("ok"):
        m = check.get("metrics") or {}
        return (f"OK {check.get('path')}  nodes={m.get('nodes', 0)} "
                f"edges={m.get('edges', 0)} "
                f"crossings={m.get('crossing_count', 0)} "
                f"overlaps={m.get('overlap_count', 0)} "
                f"penetrations={len(m.get('penetrations') or [])}")
    lines = [f"FAIL {check.get('path')}"]
    for v in check.get("violations") or []:
        lines.append(f"  - {v}")
    return "\n".join(lines)


def _optimize_flag(args):
    if getattr(args, "optimize_ports", False):
        return True
    if getattr(args, "no_optimize_ports", False):
        return False
    return None


def _base_kwargs(args) -> dict:
    return {
        "max_crossings": args.max_crossings,
        "font": args.font,
        "allow_dense": args.allow_dense,
        "overrides_path": args.overrides,
        "expand": args.expand,
        "source_roots": args.source_root or None,
        "allow_urls": args.source_url_allow or None,
        "optimize_ports": _optimize_flag(args),
    }


def _independent(check: dict, path: str, args) -> dict:
    res = render_path(path, **_base_kwargs(args))
    if not res.get("svg"):
        return {"agree": False, "main": None, "independent": None,
                "mismatches": ["render_failed"]}
    ind = check_svg(res["svg"])
    main = check.get("metrics") or {}
    mism = []
    if abs(float(ind.get("orth_rate", 0)) - 100.0) > 0.01:
        mism.append("orth_rate")
    if int(ind.get("crossings", 0)) > int(args.max_crossings):
        mism.append("crossings")
    if ind.get("penetrations"):
        mism.append("penetrations")
    return {"agree": not mism, "main": main, "independent": ind, "mismatches": mism}


def cmd_check(args) -> int:
    check = check_path(args.file, **_base_kwargs(args))
    data = check
    if args.independent and check.get("ok"):
        data = dict(check)
        data["independent"] = _independent(check, args.file, args)
    payload = {"schema": SCHEMA, "ok": bool(check.get("ok")), "command": "check",
               "data": data, "errors": [], "warnings": check.get("warnings") or []}
    _emit(payload, args.json, _summary(check))
    return EXIT_OK if check.get("ok") else EXIT_GATE


def _write_out(svg: str, out: str) -> tuple[str, int]:
    if out == "-":
        sys.stdout.write(svg)
        return "-", len(svg.encode("utf-8"))
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(svg, encoding="utf-8", newline="\n")
    return str(p), len(svg.encode("utf-8"))


def _page_dir(args) -> Path:
    if args.out_dir:
        return Path(args.out_dir)
    src = Path(args.file)
    return src.parent / (src.stem + ".pages")


def cmd_render(args) -> int:
    paginate = bool(args.page_height or args.page_width)
    if paginate and args.out:
        raise CliError("--out and --page-height/--page-width are mutually exclusive",
                       "E_USAGE")
    if args.out_dir and not paginate:
        raise CliError("--out-dir requires --page-height/--page-width", "E_USAGE")
    if args.page_route and not paginate:
        raise CliError("--page-route requires --page-height/--page-width", "E_USAGE")
    if not paginate:
        res = render_path(args.file, **{**_base_kwargs(args), "line_jumps": args.line_jumps})
        check = res["check"]
        if not check.get("ok") or not res.get("svg"):
            payload = {"schema": SCHEMA, "ok": False, "command": "render",
                       "data": {"check": check, "out": None}, "errors": [],
                       "warnings": check.get("warnings") or []}
            _emit(payload, args.json, _summary(check))
            return EXIT_GATE
        out = args.out or str(Path(args.file).with_suffix(".svg"))
        written, nbytes = _write_out(res["svg"], out)
        payload = {"schema": SCHEMA, "ok": True, "command": "render",
                   "data": {"check": check, "out": written, "bytes": nbytes,
                            "scene": res.get("scene") if args.json_scene else None},
                   "errors": [], "warnings": check.get("warnings") or []}
        _emit(payload, args.json, f"OK {written}  {nbytes} bytes")
        return EXIT_OK

    if args.page_height and args.page_width:
        raise CliError("--page-height and --page-width are mutually exclusive", "E_USAGE")
    page_break = None if args.page_break in (None, "none") else args.page_break
    res = render_pages_path(
        args.file, page_height=args.page_height or 0.0,
        page_width=args.page_width, page_break=page_break,
        page_route=args.page_route, line_jumps=args.line_jumps,
        **_base_kwargs(args))
    check = res["check"]
    if not check.get("ok"):
        payload = {"schema": SCHEMA, "ok": False, "command": "render",
                   "data": {"check": check, "pages": []}, "errors": [],
                   "warnings": check.get("warnings") or []}
        _emit(payload, args.json, _summary(check))
        return EXIT_GATE
    out_dir = _page_dir(args)
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for i, page in enumerate(res.get("pages") or [], 1):
        svg = page["svg"] if isinstance(page, dict) else page
        target = out_dir / f"p{i}.svg"
        target.write_text(svg, encoding="utf-8", newline="\n")
        pages.append({"page": i, "out": str(target),
                      "bytes": len(svg.encode("utf-8"))})
    payload = {"schema": SCHEMA, "ok": True, "command": "render",
               "data": {"check": check, "pages": pages,
                        "page_route": res.get("page_route")},
               "errors": [], "warnings": _page_warnings(res, args)}
    human = f"OK {out_dir}  {len(pages)} pages"
    if payload["warnings"]:
        human += "\n" + "\n".join(f"  {w}" for w in payload["warnings"])
    _emit(payload, args.json, human)
    return EXIT_OK


def _page_warnings(res: dict, args) -> list[str]:
    warnings = list((res.get("check") or {}).get("warnings") or [])
    route = res.get("page_route") or {}
    if args.page_route and route.get("requested") and not route.get("applied"):
        warnings.append(f"W_PAGE_ROUTE_FALLBACK(reason={route.get('reason') or 'unknown'})")
    if route.get("audit") and not route["audit"].get("ok"):
        warnings.append("W_PAGE_ROUTE_AUDIT")
    return warnings


def cmd_scene(args) -> int:
    res = scene_path(args.file, **_base_kwargs(args))
    check = res["check"]
    if not check.get("ok") or res.get("scene") is None:
        payload = {"schema": SCHEMA, "ok": False, "command": "scene",
                   "data": {"check": check}, "errors": [],
                   "warnings": check.get("warnings") or []}
        _emit(payload, args.json, _summary(check))
        return EXIT_GATE
    payload = {"schema": SCHEMA, "ok": True, "command": "scene",
               "data": {"check": check, "scene": res["scene"]}, "errors": [],
               "warnings": check.get("warnings") or []}
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res["scene"], ensure_ascii=False, indent=2),
                     encoding="utf-8", newline="\n")
        human = f"OK {p}  scene JSON"
    else:
        human = json.dumps(res["scene"], ensure_ascii=False, indent=2)
    _emit(payload, args.json, human)
    return EXIT_OK


def _iter_inputs(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            out += sorted(q for q in p.rglob("*")
                          if q.suffix.lower() in (".yaml", ".yml", ".json")
                          and not q.name.endswith(".overrides.yaml")
                          and not q.name.endswith(".overrides.yml")
                          and not q.name.endswith(".overrides.json"))
        elif p.is_file():
            out.append(p)
        else:
            raise CliError(f"input not found: {p}", "E_INPUT_MISSING")
    return out


def _one_batch(path: Path, args, out_root: Path | None, base: Path) -> dict:
    t0 = time.perf_counter()
    try:
        res = render_path(str(path), **{**_base_kwargs(args), "line_jumps": args.line_jumps})
        check = res["check"]
        rec = {"path": str(path), "ok": bool(check.get("ok")),
               "violations": check.get("violations") or [],
               "warnings": check.get("warnings") or [],
               "metrics": check.get("metrics") or {},
               "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}
        if check.get("ok") and out_root is not None and res.get("svg"):
            rel = path.relative_to(base) if path.is_relative_to(base) else Path(path.name)
            target = out_root / rel.with_suffix(".svg")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(res["svg"], encoding="utf-8", newline="\n")
            rec["out"] = str(target)
            rec["bytes"] = len(res["svg"].encode("utf-8"))
        return rec
    except Exception as exc:                      # per-file failure must not abort batch
        return {"path": str(path), "ok": False,
                "violations": [getattr(exc, "code", "E_INTERNAL")],
                "warnings": [str(exc)],
                "metrics": {}, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}


def cmd_batch(args) -> int:
    paths = _iter_inputs(args.inputs)
    if not paths:
        raise CliError("no input files", "E_INPUT_MISSING")
    bases = [Path(p).resolve() for p in args.inputs if Path(p).is_dir()]
    base = bases[0] if bases else Path.cwd()
    out_root = Path(args.out_dir) if args.render and args.out_dir else None
    if args.render and out_root is None:
        out_root = Path.cwd()
    if args.jobs > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futs = [ex.submit(_one_batch, p, args, out_root, base) for p in paths]
            files = [f.result() for f in futs]
    else:
        files = [_one_batch(p, args, out_root, base) for p in paths]
    passed = sum(1 for f in files if f["ok"])
    summary = {"total": len(files), "passed": passed, "failed": len(files) - passed,
               "outputs": sum(1 for f in files if f.get("out"))}
    payload = {"schema": SCHEMA, "ok": passed == len(files), "command": "batch",
               "data": {"files": files, "summary": summary}, "errors": [], "warnings": []}
    human = (f"batch: {passed}/{len(files)} passed, {summary['outputs']} written"
             + (f" -> {out_root}" if out_root else ""))
    _emit(payload, args.json, human)
    return EXIT_OK if passed == len(files) else EXIT_GATE


def _node_version(node: str) -> str:
    try:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            rc = subprocess.run([node, "--version"], stdout=out, stderr=err,
                                timeout=10).returncode
            if rc != 0:
                return ""
            out.seek(0)
            return out.read().decode("utf-8", "replace").strip()
    except Exception:
        return ""


def _module_ok(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def cmd_doctor(args) -> int:
    from .elk import find_elkjs, find_node
    from .measure import default_font

    node = find_node()
    elkjs = find_elkjs()
    font = default_font()
    elkv = ""
    if elkjs:
        try:
            elkv = json.loads((Path(elkjs) / "package.json").read_text(encoding="utf-8")).get("version", "")
        except Exception:
            elkv = ""
    tmp_ok = True
    try:
        with tempfile.NamedTemporaryFile("w", delete=True) as f:
            f.write("ok")
    except Exception:
        tmp_ok = False
    checks = {
        "python": sys.version.split()[0],
        "node": node or "",
        "node_version": _node_version(node) if node else "",
        "elkjs": elkjs or "",
        "elkjs_version": elkv,
        "font": font or "",
        "temp_writable": tmp_ok,
        "pyyaml": _module_ok("yaml"),
        "pillow": _module_ok("PIL"),
        "fonttools": _module_ok("fontTools"),
    }
    ok = bool(node and elkjs and tmp_ok)
    payload = {"schema": SCHEMA, "ok": ok, "command": "doctor",
               "data": checks, "errors": [], "warnings": []}
    lines = [f"declarative-diagram {__version__}",
             f"  python      {checks['python']}",
             f"  node        {checks['node'] or 'MISSING'} {checks['node_version']}",
             f"  elkjs       {checks['elkjs'] or 'MISSING'} {elkv}",
             f"  font        {checks['font'] or 'MISSING (heuristic widths)'}",
             f"  temp        {'ok' if tmp_ok else 'NOT WRITABLE'}",
             f"  pyyaml      {checks['pyyaml']}",
             f"  pillow      {checks['pillow']}",
             f"  fonttools   {checks['fonttools']}"]
    next_actions: list[str] = []
    if not node:
        next_actions.append("install Node.js 22+ and put it on PATH, or set DDIAG_NODE")
    if not elkjs:
        next_actions.append("install elkjs in any directory: mkdir ddiag-elk && cd ddiag-elk && npm init -y && npm install elkjs@0.12.2")
        next_actions.append("then set DDIAG_ELK_HOME to that directory (or DDIAG_ELKJS to node_modules/elkjs)")
    payload["data"]["next_actions"] = next_actions
    if next_actions:
        lines.append("doctor: environment is incomplete")
        lines += [f"  next: {a}" for a in next_actions]
    _emit(payload, args.json, "\n".join(lines))
    return EXIT_OK if ok else EXIT_ENV


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ddiag",
        description="Declarative diagrams: describe nodes and relations, get routed SVG.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--json", action="store_true", help="machine-readable envelope")
        sp.add_argument("--max-crossings", type=int, default=0)
        sp.add_argument("--font", default=None, help="font file for text measurement")
        sp.add_argument("--overrides", default=None, help="diagram-overrides/v1 file")
        sp.add_argument("--expand", action="store_true", help="inline subflows")
        sp.add_argument("--source-root", action="append", default=None,
                        help="allowed root for external subflow sources (repeatable)")
        sp.add_argument("--source-url-allow", action="append", default=None,
                        help="allowed URL host[:port] for remote sources (repeatable)")
        sp.add_argument("--allow-dense", action="store_true")
        sp.add_argument("--optimize-ports", action="store_true")
        sp.add_argument("--no-optimize-ports", action="store_true")

    c = sub.add_parser("check", help="validate IR, layout and routes")
    c.add_argument("file")
    common(c)
    c.add_argument("--independent", action="store_true",
                   help="recompute geometry from rendered SVG")
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("render", help="render one SVG")
    r.add_argument("file")
    common(r)
    r.add_argument("--out", default=None, help="output path, or - for stdout")
    r.add_argument("--out-dir", default=None, help="page output directory")
    r.add_argument("--page-height", type=float, default=0.0, help="paginate by height")
    r.add_argument("--page-width", type=float, default=None, help="paginate by width")
    r.add_argument("--page-break", default=None, choices=["group", "edges", "none"])
    r.add_argument("--page-route", action="store_true",
                   help="experimental off-page connectors between pages")
    r.add_argument("--line-jumps", action="store_true")
    r.add_argument("--json-scene", action="store_true", help="include scene in JSON output")
    r.set_defaults(func=cmd_render)

    s = sub.add_parser("scene", help="emit diagram-scene/v1 JSON")
    s.add_argument("file")
    common(s)
    s.add_argument("--out", default=None)
    s.set_defaults(func=cmd_scene)

    b = sub.add_parser("batch", help="check/render many IR files")
    b.add_argument("inputs", nargs="+")
    common(b)
    b.add_argument("--render", action="store_true")
    b.add_argument("--out-dir", default=None)
    b.add_argument("--jobs", type=int, default=1)
    b.add_argument("--line-jumps", action="store_true")
    b.set_defaults(func=cmd_batch)

    d = sub.add_parser("doctor", help="check Node/elkjs/font environment")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (KitError, CliError) as exc:
        print(json.dumps(_err_payload(args.cmd, exc), ensure_ascii=False, indent=2)
              if getattr(args, "json", False) else f"{exc.code}: {exc.message}")
        if getattr(exc, "next_action", ""):
            print(f"next: {exc.next_action}", file=sys.stderr)
        return _exit_for(exc)
    except Exception as exc:
        print(json.dumps(_err_payload(args.cmd, exc), ensure_ascii=False, indent=2)
              if getattr(args, "json", False) else f"E_INTERNAL: {exc}")
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
