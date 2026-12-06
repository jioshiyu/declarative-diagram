"""逻辑层：加载 diagram/v1、规范化端口/边、模型级门禁。

IR 只存语义（节点/边/端口/约束），这里不产出任何坐标。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# 外部 source 的 raw 缓存：key 含 mtime_ns/size，文件一改就自然失效；
# 缓存的是 YAML/JSON 解析结果，不是 Diagram（不同实例有不同 scope）。
_RAW_CACHE: dict[tuple[str, int, int], dict] = {}
_RAW_LOCK = threading.Lock()
_URL_CACHE: dict[str, tuple[float, dict]] = {}
_URL_TTL = 60.0
_URL_MAX_BYTES = 2_000_000
_URL_SCHEMES = ("http://", "https://")

FLOW_KINDS = {"start", "end", "process", "decision", "io", "predefined", "subflow",
              "document", "preparation"}
ER_KINDS = {"entity", "relationship"}
MAX_SUBGRAPH_DEPTH = 8

_SIDE_ALIASES = {
    "top": "top", "north": "top", "n": "top",
    "right": "right", "east": "right", "e": "right",
    "bottom": "bottom", "south": "bottom", "s": "bottom",
    "left": "left", "west": "left", "w": "left",
}


@dataclass
class Diagram:
    path: str
    schema: str = ""
    kind: str = ""
    direction: str = "TB"
    notation: str = "chen"
    title: str = ""
    nodes: list[dict] = field(default_factory=list)
    edges: list[dict] = field(default_factory=list)
    groups: list[dict] = field(default_factory=list)
    lanes: list[dict] = field(default_factory=list)
    constraints: dict = field(default_factory=dict)
    subgraphs: dict[str, "Diagram"] = field(default_factory=dict)
    interface: dict[str, dict] = field(default_factory=dict)
    # scope 是子图在根文档里的路径（根为空）；registry 让嵌套引用能按全局路径解析。
    scope: str = ""
    registry: dict[str, "Diagram"] = field(default_factory=dict, repr=False, compare=False)
    root: "Diagram | None" = field(default=None, repr=False, compare=False)
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def by_id(self) -> dict[str, dict]:
        return {n["id"]: n for n in self.nodes}

    @property
    def is_flow(self) -> bool:
        return self.kind == "flowchart"

    @property
    def is_er(self) -> bool:
        return self.kind == "er"


def _add(target: list[str], item: str) -> None:
    if item not in target:
        target.append(item)


def _side(raw: Any) -> str | None:
    if raw is None:
        return None
    return _SIDE_ALIASES.get(str(raw).strip().lower())


def _safe_id(raw: Any, fallback: str) -> str:
    text = str(raw).strip() if raw is not None else ""
    return text or fallback


def _attributes(d: "Diagram", nid: str, raw: Any) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        _add(d.violations, f"MODEL_ATTRIBUTES_NOT_LIST(node={nid})")
        return []
    out = []
    for i, a in enumerate(raw):
        if isinstance(a, str):
            out.append({"name": a, "key": False, "slot": None, "kind": "normal",
                        "partial": False, "children": []})
            continue
        if not isinstance(a, dict):
            _add(d.violations, f"MODEL_ATTRIBUTE_NOT_OBJECT(node={nid},index={i})")
            continue
        slot = a.get("slot")
        if slot is not None:
            try:
                slot = int(slot)
            except (TypeError, ValueError):
                _add(d.violations, f"MODEL_ER_ATTR_SLOT_INVALID(node={nid},slot={slot})")
                slot = None
            if slot is not None and slot < 0:
                _add(d.violations, f"MODEL_ER_ATTR_SLOT_INVALID(node={nid},slot={slot})")
                slot = None
        children_raw = a.get("children")
        children = _attributes(d, nid, children_raw) if children_raw is not None else []
        out.append({"name": str(a.get("name") or ""), "key": bool(a.get("key")),
                    "slot": slot, "kind": str(a.get("kind") or "normal").lower(),
                    "partial": bool(a.get("partial")), "children": children})
    return out


def _iter_attrs(attrs: list[dict]):
    """深度优先遍历属性；复合属性只允许一层，但校验先看见全部再报。"""
    for a in attrs or []:
        yield a
        yield from _iter_attrs(a.get("children") or [])


def _is_url(value: str | Path) -> bool:
    return str(value).lower().startswith(_URL_SCHEMES)


def _url_host(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc.lower()


def _url_allowed(url: str, allow: list[str] | tuple[str, ...] | None) -> bool:
    host = _url_host(url)
    return any(str(item).strip().lower() == host for item in allow or ())


def _url_label(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    return path.rsplit("/", 1)[-1] or url


def _fetch_url(url: str, timeout: float,
               allow_urls: tuple[str, ...] = ()) -> dict:
    """抓取远程 IR；只接受显式白名单 host，限制体积与超时。

    重定向后 host 也必须仍在白名单里，避免 302 绕过白名单。
    """
    now = time.monotonic()
    with _RAW_LOCK:
        hit = _URL_CACHE.get(url)
    if hit and now - hit[0] <= _URL_TTL:
        return hit[1]
    req = urllib.request.Request(url, headers={"User-Agent": "declarative-diagram/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final = resp.geturl()
            if not _url_allowed(final, allow_urls):
                raise RuntimeError("redirect_denied")
            data = resp.read(_URL_MAX_BYTES + 1)
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
        raise RuntimeError(f"{type(exc).__name__}") from exc
    if len(data) > _URL_MAX_BYTES:
        raise RuntimeError("too_large")
    text = data.decode("utf-8-sig")
    suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower()
    try:
        raw = yaml.safe_load(text) if suffix in (".yaml", ".yml") or suffix == "" \
            else json.loads(text)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"parse:{type(exc).__name__}") from exc
    if not isinstance(raw, dict):
        raise RuntimeError("not_object")
    with _RAW_LOCK:
        if len(_URL_CACHE) > 128:
            _URL_CACHE.clear()
        _URL_CACHE[url] = (now, raw)
    return raw


def _disk_path(path: Path) -> Path:
    """去掉 `#子图` 逻辑后缀，拿真实磁盘路径；source 相对它所在文件解析。"""
    return Path(str(path).split("#", 1)[0])


def _source_roots(path: Path, extra: list[str] | tuple[str, ...] | None) -> tuple[Path, ...]:
    """source 允许的根目录：根 IR 所在目录 + 显式 `--source-root`。

    白名单按真实路径比较；空列表表示不限制（只给内部展开等无 source 的调用）。
    """
    roots: list[Path] = []

    def add(p: Path) -> None:
        try:
            real = p.resolve()
        except OSError:
            real = p.absolute()
        if real not in roots:
            roots.append(real)

    add(Path(path).parent)
    for raw in extra or ():
        add(Path(raw))
    return tuple(roots)


def _inside(path: Path, roots: tuple[Path, ...]) -> bool:
    if not roots:
        return True
    for root in roots:
        try:
            if path == root or path.is_relative_to(root):
                return True
        except (OSError, ValueError):
            continue
    return False


def _load_file(path: Path, stack: tuple[str, ...] = (), scope: str = "",
               depth: int = 0, roots: tuple[Path, ...] = (),
               allow_urls: tuple[str, ...] = (), url_timeout: float = 10.0) -> Diagram:
    p = Path(path)
    resolved = p.resolve()
    key = str(resolved)
    if key in stack:
        d = Diagram(path=str(p), scope=scope)
        _add(d.violations, f"MODEL_SUBGRAPH_SOURCE_CYCLE(path={p.as_posix()})")
        return d
    if not p.exists():
        d = Diagram(path=str(p), scope=scope)
        _add(d.violations, f"MODEL_IO(file={p})")
        return d
    try:
        stat = p.stat()
    except OSError as exc:
        d = Diagram(path=str(p), scope=scope)
        _add(d.violations, f"MODEL_IO(file={p},error={type(exc).__name__})")
        return d
    cache_key = (key, stat.st_mtime_ns, stat.st_size)
    with _RAW_LOCK:
        raw = _RAW_CACHE.get(cache_key)
    if raw is None:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as exc:
            d = Diagram(path=str(p), scope=scope)
            _add(d.violations, f"MODEL_IO(file={p},error={type(exc).__name__})")
            return d
        try:
            if p.suffix.lower() in (".yaml", ".yml"):
                raw = yaml.safe_load(text)
            else:
                raw = json.loads(text)
        except Exception as exc:
            d = Diagram(path=str(p), scope=scope)
            _add(d.violations, f"MODEL_PARSE_ERROR(file={p.name},error={type(exc).__name__})")
            return d
        if isinstance(raw, dict):
            with _RAW_LOCK:
                if len(_RAW_CACHE) > 256:
                    _RAW_CACHE.clear()
                _RAW_CACHE[cache_key] = raw
    if not isinstance(raw, dict):
        d = Diagram(path=str(p), scope=scope)
        _add(d.violations, "MODEL_NOT_OBJECT(root)")
        return d
    return _parse(raw, p, scope=scope, depth=depth, stack=(*stack, key), roots=roots,
                  allow_urls=allow_urls, url_timeout=url_timeout)


def _load_url(url: str, stack: tuple[str, ...] = (), scope: str = "",
              depth: int = 0, roots: tuple[Path, ...] = (),
              allow_urls: tuple[str, ...] = (), url_timeout: float = 10.0) -> Diagram:
    if not _url_allowed(url, allow_urls):
        d = Diagram(path=url, scope=scope)
        _add(d.violations, f"MODEL_SUBGRAPH_SOURCE_URL_DENIED(url={url})")
        return d
    if url in stack:
        d = Diagram(path=url, scope=scope)
        _add(d.violations, f"MODEL_SUBGRAPH_SOURCE_CYCLE(path={url})")
        return d
    try:
        raw = _fetch_url(url, url_timeout, allow_urls)
    except RuntimeError as exc:
        d = Diagram(path=url, scope=scope)
        _add(d.violations, f"MODEL_IO(url={url},error={exc})")
        return d
    return _parse(raw, url, scope=scope, depth=depth, stack=(*stack, url), roots=roots,
                  allow_urls=allow_urls, url_timeout=url_timeout)


def load_diagram(path: str | Path,
                 source_roots: list[str] | tuple[str, ...] | None = None,
                 allow_urls: list[str] | tuple[str, ...] | None = None,
                 url_timeout: float = 10.0) -> Diagram:
    allow = tuple(str(x) for x in allow_urls or ())
    root_path = Path(path)
    if _is_url(path):
        root = _load_url(str(path), allow_urls=allow, url_timeout=url_timeout)
    else:
        root = _load_file(root_path, roots=_source_roots(root_path, source_roots),
                          allow_urls=allow, url_timeout=url_timeout)
    _finalize(root)
    return root


def _load_source(raw: dict, path: Path | str, scope: str, depth: int,
                 stack: tuple[str, ...], roots: tuple[Path, ...] = (),
                 allow_urls: tuple[str, ...] = (),
                 url_timeout: float = 10.0) -> tuple[Diagram | None, str | None]:
    """加载 `source:`；本地相对路径或白名单内的 http(s) URL。"""
    extra = sorted(set(raw) - {"source"})
    if extra:
        return None, f"MODEL_SUBGRAPH_SOURCE_CONFLICT(scope={scope},fields={','.join(extra)})"
    source = str(raw.get("source") or "").strip()
    if not source:
        return None, f"MODEL_SUBGRAPH_SOURCE_MISSING(scope={scope})"
    if _is_url(source) or (isinstance(path, str) and _is_url(path)):
        target_url = source if _is_url(source) else urllib.parse.urljoin(str(path), source)
        if not _url_allowed(target_url, allow_urls):
            return None, (f"MODEL_SUBGRAPH_SOURCE_URL_DENIED(scope={scope},"
                          f"source={source})")
        if target_url in stack:
            chain = "->".join(_url_label(str(p)) for p in (*stack, target_url))
            return None, f"MODEL_SUBGRAPH_SOURCE_CYCLE(scope={scope},path={chain})"
        sub = _load_url(target_url, stack, scope=scope, depth=depth, roots=roots,
                        allow_urls=allow_urls, url_timeout=url_timeout)
        if any(v.startswith(("MODEL_IO", "MODEL_PARSE_ERROR", "MODEL_NOT_OBJECT"))
               for v in sub.violations):
            detail = sub.violations[0] if sub.violations else "unknown"
            return None, (f"MODEL_SUBGRAPH_SOURCE_BAD(scope={scope},"
                          f"source={source},detail={detail})")
        return sub, None
    src = Path(source)
    disk = _disk_path(Path(path))
    target = src if src.is_absolute() else disk.parent / src
    resolved = target.resolve()
    key = str(resolved)
    if not _inside(resolved, roots):
        return None, (f"MODEL_SUBGRAPH_SOURCE_OUTSIDE(scope={scope},"
                      f"source={source})")
    if key in stack:
        chain = "->".join(Path(p).name if not _is_url(p) else _url_label(p)
                          for p in (*stack, key))
        return None, f"MODEL_SUBGRAPH_SOURCE_CYCLE(scope={scope},path={chain})"
    sub = _load_file(target, stack, scope=scope, depth=depth, roots=roots,
                     allow_urls=allow_urls, url_timeout=url_timeout)
    if any(v.startswith(("MODEL_IO", "MODEL_PARSE_ERROR", "MODEL_NOT_OBJECT"))
           for v in sub.violations):
        detail = sub.violations[0] if sub.violations else "unknown"
        return None, (f"MODEL_SUBGRAPH_SOURCE_BAD(scope={scope},"
                      f"source={source},detail={detail})")
    return sub, None


def _parse(raw: dict, path: Path | str, scope: str = "", depth: int = 0,
           stack: tuple[str, ...] = (), roots: tuple[Path, ...] = (),
           allow_urls: tuple[str, ...] = (),
           url_timeout: float = 10.0) -> Diagram:
    """从已解析的 dict 规范化；子图复用同一路径，不读文件。

    嵌套深度是硬上限而不是“能解析多少算多少”：超出后直接报
    MODEL_SUBGRAPH_DEPTH，避免病态输入把递归变成栈溢出。
    """
    d = Diagram(path=str(path), scope=scope)
    d.schema = _safe_id(raw.get("schema"), "")
    d.kind = _safe_id(raw.get("kind"), "")
    d.direction = _safe_id(raw.get("direction"), "TB").upper()
    d.notation = _safe_id(raw.get("notation"), "chen").lower()
    d.title = str(raw.get("title") or "")

    if d.schema != "diagram/v1":
        _add(d.violations, f"MODEL_SCHEMA_UNKNOWN(schema={d.schema or 'missing'})")
    if d.kind not in ("flowchart", "er"):
        _add(d.violations, f"MODEL_KIND_UNKNOWN(kind={d.kind or 'missing'})")
    if d.direction not in ("TB", "BT", "LR", "RL"):
        _add(d.violations, f"MODEL_DIRECTION_UNKNOWN(direction={d.direction or 'missing'})")
    elif d.kind == "er" and d.direction in ("BT", "RL"):
        _add(d.violations,
             f"MODEL_DIRECTION_UNSUPPORTED(kind=er,direction={d.direction})")

    raw_subgraphs = raw.get("subgraphs")
    if raw_subgraphs is not None:
        if not isinstance(raw_subgraphs, dict):
            _add(d.violations, "MODEL_SUBGRAPHS_NOT_OBJECT")
        elif depth >= MAX_SUBGRAPH_DEPTH:
            _add(d.violations, f"MODEL_SUBGRAPH_DEPTH(scope={scope or 'root'},depth={depth})")
        else:
            for name, subraw in raw_subgraphs.items():
                if not isinstance(subraw, dict):
                    _add(d.violations, f"MODEL_SUBGRAPH_NOT_OBJECT(name={name})")
                    continue
                child_scope = f"{scope}/{name}".strip("/")
                if "source" in subraw:
                    sub, problem = _load_source(subraw, path, child_scope, depth + 1, stack, roots,
                                                allow_urls=allow_urls, url_timeout=url_timeout)
                    if problem:
                        _add(d.violations, problem)
                    elif sub is not None:
                        d.subgraphs[str(name)] = sub
                    continue
                child_path = (f"{path}#{name}" if isinstance(path, str)
                              else Path(f"{path}#{name}"))
                d.subgraphs[str(name)] = _parse(
                    subraw, child_path, scope=child_scope,
                    depth=depth + 1, stack=stack, roots=roots,
                    allow_urls=allow_urls, url_timeout=url_timeout)

    raw_nodes = raw.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        _add(d.violations, "MODEL_NODES_MISSING")
        raw_nodes = []
    seen_nodes: set[str] = set()
    for i, item in enumerate(raw_nodes):
        if not isinstance(item, dict):
            _add(d.violations, f"MODEL_NODE_NOT_OBJECT(index={i})")
            continue
        nid = _safe_id(item.get("id"), f"node{i + 1}")
        kind = _safe_id(item.get("kind"), "")
        label = str(item.get("label") or nid)
        if nid in seen_nodes:
            _add(d.violations, f"MODEL_NODE_DUPLICATE(id={nid})")
            continue
        seen_nodes.add(nid)
        ports = []
        raw_ports = item.get("ports")
        if raw_ports is not None and not isinstance(raw_ports, list):
            _add(d.violations, f"MODEL_PORTS_NOT_LIST(node={nid})")
            raw_ports = []
        seen_ports: set[str] = set()
        for j, p in enumerate(raw_ports or []):
            if not isinstance(p, dict):
                _add(d.violations, f"MODEL_PORT_NOT_OBJECT(node={nid},index={j})")
                continue
            pid = _safe_id(p.get("id"), f"p{j + 1}")
            if pid in seen_ports:
                _add(d.violations, f"MODEL_PORT_DUPLICATE(node={nid},port={pid})")
                continue
            seen_ports.add(pid)
            side = _side(p.get("side"))
            if side is None:
                _add(d.violations, f"MODEL_PORT_SIDE_UNKNOWN(node={nid},port={pid},side={p.get('side')})")
                side = "bottom"
            pkind = str(p.get("kind") or "axis").lower()
            if pkind not in ("axis", "radial"):
                _add(d.violations, f"MODEL_PORT_KIND_UNKNOWN(node={nid},port={pid},kind={pkind})")
                pkind = "axis"
            offset = p.get("offset")
            if offset is not None:
                try:
                    offset = float(offset)
                except (TypeError, ValueError):
                    _add(d.violations, f"MODEL_PORT_OFFSET_INVALID(node={nid},port={pid},offset={offset})")
                    offset = None
                else:
                    if not (0.0 <= offset <= 1.0):
                        _add(d.violations, f"MODEL_PORT_OFFSET_INVALID(node={nid},port={pid},offset={offset})")
                        offset = None
            ports.append({
                "id": pid,
                "side": side,
                "kind": pkind,
                "order": p.get("order", j),
                # None 表示“按同侧顺序自动均分”；显式 offset 会走 FIXED_POS 像素锚点。
                "offset": offset,
            })
        d.nodes.append({
            "id": nid,
            "kind": kind,
            "label": label,
            "ports": ports,
            "attributes": _attributes(d, nid, item.get("attributes")),
            "sizeHint": item.get("sizeHint") or {},
            "weak": bool(item.get("weak")),
            "identifying": bool(item.get("identifying")),
            "raw": item,
        })

    raw_groups = raw.get("groups")
    if raw_groups is not None:
        if not isinstance(raw_groups, list):
            _add(d.violations, "MODEL_GROUPS_NOT_LIST")
        else:
            seen_groups: set[str] = set()
            member_owner: dict[str, str] = {}
            for i, item in enumerate(raw_groups):
                if not isinstance(item, dict):
                    _add(d.violations, f"MODEL_GROUP_NOT_OBJECT(index={i})")
                    continue
                gid = _safe_id(item.get("id"), f"group{i + 1}")
                if gid in seen_groups:
                    _add(d.violations, f"MODEL_GROUP_DUPLICATE(id={gid})")
                    continue
                if gid in seen_nodes:
                    _add(d.violations, f"MODEL_GROUP_ID_COLLIDES_NODE(id={gid})")
                    continue
                seen_groups.add(gid)
                members = item.get("nodes")
                clean: list[str] = []
                if members is None:
                    members = []
                elif not isinstance(members, list):
                    _add(d.violations, f"MODEL_GROUP_EMPTY(id={gid})")
                    members = []
                for raw_member in members:
                    nid = str(raw_member)
                    if nid not in seen_nodes:
                        _add(d.violations, f"MODEL_GROUP_UNKNOWN_NODE(group={gid},node={nid})")
                        continue
                    if nid in member_owner:
                        _add(d.violations,
                             f"MODEL_GROUP_MEMBER_DUPLICATE(node={nid},groups={member_owner[nid]},{gid})")
                        continue
                    member_owner[nid] = gid
                    clean.append(nid)
                parent = item.get("parent")
                d.groups.append({"id": gid, "label": str(item.get("label") or gid),
                                 "nodes": clean,
                                 "parent": str(parent) if parent is not None else None,
                                 "layout": _group_layout(d, gid, item.get("layout"))})
            _finish_group_parents(d)

    raw_lanes = raw.get("lanes")
    if raw_lanes is not None:
        if not isinstance(raw_lanes, list):
            _add(d.violations, "MODEL_LANES_NOT_LIST")
        else:
            if scope:
                _add(d.violations, f"MODEL_LANE_SUBGRAPH_UNSUPPORTED(scope={scope})")
            if d.kind == "er":
                _add(d.violations, "MODEL_LANE_UNSUPPORTED(kind=er)")
            seen_lanes: set[str] = set()
            lane_owner: dict[str, str] = {}
            group_ids = {g["id"] for g in d.groups}
            for i, item in enumerate(raw_lanes):
                if not isinstance(item, dict):
                    _add(d.violations, f"MODEL_LANE_NOT_OBJECT(index={i})")
                    continue
                lid = _safe_id(item.get("id"), f"lane{i + 1}")
                if lid in seen_lanes:
                    _add(d.violations, f"MODEL_LANE_DUPLICATE(id={lid})")
                    continue
                if lid in seen_nodes:
                    _add(d.violations, f"MODEL_LANE_ID_COLLIDES_NODE(id={lid})")
                    continue
                if lid in group_ids:
                    _add(d.violations, f"MODEL_LANE_ID_COLLIDES_GROUP(id={lid})")
                    continue
                seen_lanes.add(lid)
                members = item.get("nodes")
                clean: list[str] = []
                if members is None:
                    members = []
                elif not isinstance(members, list):
                    _add(d.violations, f"MODEL_LANE_EMPTY(id={lid})")
                    members = []
                for raw_member in members:
                    nid = str(raw_member)
                    if nid not in seen_nodes:
                        _add(d.violations, f"MODEL_LANE_UNKNOWN_NODE(lane={lid},node={nid})")
                        continue
                    if nid in lane_owner:
                        _add(d.violations,
                             f"MODEL_LANE_MEMBER_MULTI(node={nid},lanes={lane_owner[nid]},{lid})")
                        continue
                    lane_owner[nid] = lid
                    clean.append(nid)
                parent = item.get("parent")
                d.lanes.append({"id": lid, "label": str(item.get("label") or lid),
                                "nodes": clean,
                                "parent": str(parent) if parent else None})
            _finish_lane_parents(d)
            for nid in seen_nodes:
                if nid not in lane_owner:
                    _add(d.violations, f"MODEL_LANE_UNASSIGNED(node={nid})")

    _parse_constraints(d, raw.get("constraints"))

    raw_edges = raw.get("edges")
    if not isinstance(raw_edges, list) or not raw_edges:
        _add(d.violations, "MODEL_EDGES_MISSING")
        raw_edges = []
    seen_edges: set[str] = set()
    for i, item in enumerate(raw_edges):
        if not isinstance(item, dict):
            _add(d.violations, f"MODEL_EDGE_NOT_OBJECT(index={i})")
            continue
        eid = _safe_id(item.get("id"), "")
        if not eid:
            eid = f"e{i + 1}"
            _add(d.violations, f"MODEL_EDGE_ID_MISSING(edge={eid})")
        if eid in seen_edges:
            _add(d.violations, f"MODEL_EDGE_DUPLICATE(id={eid})")
            continue
        seen_edges.add(eid)

        def endpoint(key: str) -> dict:
            ep = item.get(key) or {}
            if not isinstance(ep, dict):
                _add(d.violations, f"MODEL_ENDPOINT_NOT_OBJECT(edge={eid},end={key})")
                ep = {}
            raw_port = ep.get("port")
            return {"node": _safe_id(ep.get("node"), ""),
                    "port": _safe_id(raw_port, ""),
                    # 省略 = 自动推断；显式空串/null 仍是作者错误，不能静默补端口。
                    "port_given": "port" in ep}

        d.edges.append({
            "id": eid,
            "from": endpoint("from"),
            "to": endpoint("to"),
            "label": str(item.get("label") or ""),
            "kind": str(item.get("kind") or ""),
            "cardinality": item.get("cardinality") or {},
            "raw": item,
        })

    raw_iface = raw.get("interface")
    if raw_iface is not None:
        if not isinstance(raw_iface, dict):
            _add(d.violations, "MODEL_INTERFACE_NOT_OBJECT")
        else:
            for key, target in raw_iface.items():
                if not isinstance(target, dict):
                    _add(d.violations, f"MODEL_INTERFACE_TARGET_NOT_OBJECT(port={key})")
                    continue
                d.interface[str(key)] = {
                    "node": _safe_id(target.get("node"), ""),
                    "port": _safe_id(target.get("port"), ""),
                }

    _infer_auto_ports(d)
    _validate(d)
    return d


def _auto_port_side(direction: str, role: str, back: bool) -> str:
    """无端口边的默认锚点侧。

    端口是派生几何，不应逼作者写。这里只做保守的轴向推断：
    TB/LR 的正向和回边都沿用“下游侧出、上游侧入”，因为回边路由
    会在外侧绕行；BT/RL 的回边要反过来，镜像后才会落到正确的上下/左右侧。
    """
    if direction == "BT":
        if back:
            return "bottom" if role == "from" else "top"
        return "top" if role == "from" else "bottom"
    if direction == "RL":
        if back:
            return "right" if role == "from" else "left"
        return "left" if role == "from" else "right"
    if direction == "LR":
        return "right" if role == "from" else "left"
    return "bottom" if role == "from" else "top"


def _auto_back_edges(d: "Diagram") -> set[str]:
    """DFS 找回边；只用于 BT/RL 的默认端口侧选择，迭代实现避免深链爆栈。"""
    adj: dict[str, list[tuple[str, str]]] = {n["id"]: [] for n in d.nodes}
    for e in d.edges:
        a, b = e["from"]["node"], e["to"]["node"]
        if a in adj and b in adj:
            adj[a].append((b, e["id"]))
    roots = [n["id"] for n in d.nodes if n["kind"] == "start"] or \
            ([d.nodes[0]["id"]] if d.nodes else [])
    state: dict[str, int] = {}
    back: set[str] = set()
    for root in roots + [n["id"] for n in d.nodes]:
        if state.get(root, 0):
            continue
        state[root] = 1
        stack: list[tuple[str, int]] = [(root, 0)]
        while stack:
            u, i = stack[-1]
            neighbours = adj.get(u, [])
            if i >= len(neighbours):
                state[u] = 2
                stack.pop()
                continue
            v, eid = neighbours[i]
            stack[-1] = (u, i + 1)
            if state.get(v) == 1:
                back.add(eid)
            elif state.get(v, 0) == 0:
                state[v] = 1
                stack.append((v, 0))
    return back


def _auto_port_for(node: dict, side: str, role: str) -> str:
    """给节点补一个自动端口；同一侧按声明顺序参与均分。"""
    used = {p["id"] for p in node.get("ports") or []}
    seq = len(node.get("ports") or []) + 1
    pid = f"auto_{role}_{seq}"
    while pid in used:
        seq += 1
        pid = f"auto_{role}_{seq}"
    order = sum(1 for p in node.get("ports") or [] if p["side"] == side)
    node.setdefault("ports", []).append({
        "id": pid, "side": side, "kind": "axis", "order": order,
        "offset": None, "auto": True,
    })
    return pid


def _infer_auto_ports(d: "Diagram") -> None:
    """流程图边可省略 port：按方向/回边推断锚点侧，显式端口永远优先。

    每个缺失端点拿独立端口，避免多条边挤在同一个像素锚点上；子流程
    优先复用 interface 暴露的 in/out 端口，保证调用盒与内部接口一致。
    """
    if not d.is_flow:
        return
    # interface 是子图调用契约，in/out 端口必须显式写；否则展开时无法可靠重接。
    if d.interface:
        return
    nodes = d.by_id
    back = _auto_back_edges(d)
    for e in d.edges:
        for role in ("from", "to"):
            ep = e[role]
            if ep.get("port") or ep.get("port_given"):
                continue
            node = nodes.get(ep["node"])
            if node is None:
                continue
            if node["kind"] == "subflow":
                preferred = "out" if role == "from" else "in"
                if any(p["id"] == preferred and p.get("kind") == "axis"
                       for p in node.get("ports") or []):
                    ep["port"] = preferred
                    ep["auto"] = True
                    continue
            side = _auto_port_side(d.direction, role, e["id"] in back)
            ep["port"] = _auto_port_for(node, side, role)
            ep["auto"] = True


def _group_layout(d: Diagram, gid: str, raw: Any) -> str:
    """组框布局模式：visual（默认，仅画框）或 container（进入 ELK 分层）。"""
    if raw is None:
        return "visual"
    value = str(raw)
    if value not in ("visual", "container"):
        _add(d.violations, f"MODEL_GROUP_LAYOUT_UNKNOWN(group={gid},layout={value})")
        return "visual"
    return value


def _finish_lane_parents(d: Diagram) -> None:
    """泳道可嵌套：父带只能有子带、不能直接挂节点；深度上限 3 层。"""
    by_id = {lane["id"]: lane for lane in d.lanes}
    for lane in d.lanes:
        lane["children"] = []
        parent = lane.get("parent")
        if parent and parent not in by_id:
            _add(d.violations, f"MODEL_LANE_PARENT_UNKNOWN(lane={lane['id']},parent={parent})")
            lane["parent"] = None
        elif parent == lane["id"]:
            _add(d.violations, f"MODEL_LANE_PARENT_CYCLE(path={lane['id']}->{lane['id']})")
            lane["parent"] = None
    for lane in d.lanes:
        parent = lane.get("parent")
        if parent:
            by_id[parent]["children"].append(lane["id"])
    for lane in d.lanes:
        if lane["children"] and lane["nodes"]:
            _add(d.violations, f"MODEL_LANE_PARENT_HAS_NODES(lane={lane['id']})")
        if not lane["children"] and not lane["nodes"]:
            _add(d.violations, f"MODEL_LANE_EMPTY(id={lane['id']})")
    # 环：沿 parent 链走，遇到已访问节点即报；路径带出参与环的 id。
    for lane in d.lanes:
        seen: list[str] = []
        cur = lane
        while cur is not None:
            if cur["id"] in seen:
                path = "->".join(seen[seen.index(cur["id"]):] + [cur["id"]])
                _add(d.violations, f"MODEL_LANE_PARENT_CYCLE(path={path})")
                break
            seen.append(cur["id"])
            cur = by_id.get(cur.get("parent") or "")
    for lane in d.lanes:
        depth = 0
        cur = lane
        while cur.get("parent") and cur.get("parent") in by_id:
            depth += 1
            cur = by_id[cur["parent"]]
            if depth > 3:
                break
        lane["depth"] = depth
        if depth > 2:
            _add(d.violations, f"MODEL_LANE_DEPTH(lane={lane['id']},depth={depth})")


def _finish_group_parents(d: Diagram) -> None:
    """补父组校验：未知父组/自环/环、空组（无直接节点且无子组）、嵌套容器。"""
    if not d.groups:
        return
    by_id = {g["id"]: g for g in d.groups}
    children: dict[str, list[str]] = {}
    for g in d.groups:
        parent = g.get("parent")
        if not parent:
            continue
        if parent not in by_id:
            _add(d.violations, f"MODEL_GROUP_PARENT_UNKNOWN(group={g['id']},parent={parent})")
            g["parent"] = None
            continue
        children.setdefault(parent, []).append(g["id"])
    state: dict[str, int] = {}
    seen: set[str] = set()

    def visit(gid: str, stack: list[str]) -> None:
        state[gid] = 1
        stack.append(gid)
        for child in children.get(gid, []):
            if state.get(child) == 1:
                path = "->".join(stack[stack.index(child):] + [child])
                if path not in seen:
                    seen.add(path)
                    _add(d.violations, f"MODEL_GROUP_CYCLE(path={path})")
            elif state.get(child, 0) == 0:
                visit(child, stack)
        stack.pop()
        state[gid] = 2

    for g in d.groups:
        if state.get(g["id"], 0) == 0:
            visit(g["id"], [])
    for g in d.groups:
        if not g.get("nodes") and g["id"] not in children:
            _add(d.violations, f"MODEL_GROUP_EMPTY(id={g['id']})")
    # 容器/视觉不能在同一棵子树里混用：视觉组没有 ELK 容器，后代坐标会被
    # 提到根层，组框和实际布局会脱节。
    for g in d.groups:
        parent = g.get("parent")
        if parent and by_id[parent].get("layout") == "container" and g.get("layout") != "container":
            _add(d.violations, f"MODEL_GROUP_CONTAINER_MIXED(group={g['id']},parent={parent})")
        if g.get("layout") == "container" and parent and by_id[parent].get("layout") != "container":
            _add(d.violations, f"MODEL_GROUP_CONTAINER_MIXED(group={g['id']},parent={parent})")
        if g.get("layout") == "container":
            for child in children.get(g["id"], []):
                if by_id[child].get("layout") != "container":
                    _add(d.violations,
                         f"MODEL_GROUP_CONTAINER_MIXED(group={child},parent={g['id']})")


def _parse_constraints(d: Diagram, raw: Any) -> None:
    """解析 constraints：spacing/sameRank/align/order/pageBreaks/fanInSpread。"""
    if raw is None:
        return
    if not isinstance(raw, dict):
        _add(d.violations, "MODEL_CONSTRAINTS_NOT_OBJECT")
        return
    known = {"spacing", "pin", "sameRank", "order", "align", "group", "pageBreaks",
             "fanInSpread", "optimizePorts", "lineJumps"}
    supported = {"spacing", "sameRank", "align", "order", "pageBreaks", "fanInSpread",
                 "optimizePorts", "lineJumps"}
    unknown = sorted(set(raw) - known)
    if unknown:
        _add(d.violations, f"MODEL_CONSTRAINT_UNKNOWN(keys={','.join(unknown)})")
    unsupported = sorted(set(raw) - supported)
    if unsupported:
        _add(d.warnings, f"W_CONSTRAINT_UNSUPPORTED(keys={','.join(unsupported)})")
    spacing = raw.get("spacing")
    if spacing is not None:
        _parse_spacing(d, spacing)
    same_rank = raw.get("sameRank")
    if same_rank is not None:
        _parse_same_rank(d, same_rank)
    align = raw.get("align")
    if align is not None:
        _parse_align(d, align)
    order = raw.get("order")
    if order is not None:
        _parse_order(d, order)
    page_breaks = raw.get("pageBreaks")
    if page_breaks is not None:
        _parse_page_breaks(d, page_breaks)
    spread = raw.get("fanInSpread")
    if spread is not None:
        if not isinstance(spread, bool):
            _add(d.violations, "MODEL_FANIN_SPREAD_INVALID")
        elif spread:
            d.constraints["fanInSpread"] = True
    optimize = raw.get("optimizePorts")
    if optimize is not None:
        if not isinstance(optimize, bool):
            _add(d.violations, "MODEL_OPTIMIZE_PORTS_INVALID")
        elif optimize:
            d.constraints["optimizePorts"] = True
    jumps = raw.get("lineJumps")
    if jumps is not None:
        if not isinstance(jumps, bool):
            _add(d.violations, "MODEL_LINE_JUMPS_INVALID")
        elif jumps:
            d.constraints["lineJumps"] = True


def _parse_order(d: Diagram, raw: Any) -> None:
    """order: [id...] —— 同层兄弟从左到右（TB/BT）/从上到下（LR/RL）的顺序。"""
    if not isinstance(raw, list):
        _add(d.violations, "MODEL_ORDER_INVALID")
        return
    if len(raw) < 2:
        _add(d.violations, f"MODEL_ORDER_TOO_SMALL(count={len(raw)})")
        return
    clean: list[str] = []
    seen: set[str] = set()
    for raw_id in raw:
        nid = str(raw_id)
        if nid not in d.by_id:
            _add(d.violations, f"MODEL_ORDER_UNKNOWN(node={nid})")
            continue
        if nid in seen:
            _add(d.violations, f"MODEL_ORDER_DUPLICATE(node={nid})")
            continue
        seen.add(nid)
        clean.append(nid)
    if len(clean) >= 2:
        d.constraints["order"] = clean


def _parse_page_breaks(d: Diagram, raw: Any) -> None:
    """pageBreaks: [node/group id...] —— 每个 id 所在的单元从新页/新栏开始。

    这是排版层的显式断点，不改变布局坐标；pagination 只按 unit 的 ids /
    group_ids 判断，因此节点和分组框可以混写。未知 id 直接硬错，避免
    打错一个字就静默少一页。
    """
    if not isinstance(raw, list):
        _add(d.violations, "MODEL_PAGE_BREAK_INVALID")
        return
    group_ids = {g["id"] for g in d.groups}
    clean: list[str] = []
    seen: set[str] = set()
    for raw_id in raw:
        pid = str(raw_id).strip() if raw_id is not None else ""
        if not pid:
            _add(d.violations,
                 f"MODEL_PAGE_BREAK_INVALID(index={len(clean)})")
            continue
        if pid in seen:
            _add(d.violations, f"MODEL_PAGE_BREAK_DUPLICATE(id={pid})")
            continue
        seen.add(pid)
        if pid not in d.by_id and pid not in group_ids:
            _add(d.violations, f"MODEL_PAGE_BREAK_UNKNOWN(id={pid})")
            continue
        clean.append(pid)
    if clean:
        d.constraints["pageBreaks"] = clean


def _parse_spacing(d: Diagram, spacing: Any) -> None:
    if not isinstance(spacing, dict):
        _add(d.violations, "MODEL_CONSTRAINT_SPACING_INVALID(spacing)")
        return
    clean: dict[str, float] = {}
    unknown_spacing = sorted(set(spacing) - {"node", "layer"})
    if unknown_spacing:
        _add(d.violations,
             f"MODEL_CONSTRAINT_SPACING_UNKNOWN(keys={','.join(unknown_spacing)})")
    for key in ("node", "layer"):
        if key not in spacing:
            continue
        value = spacing[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _add(d.violations, f"MODEL_CONSTRAINT_SPACING_INVALID(key={key},value={value})")
            continue
        if not 0 <= float(value) <= 2000:
            _add(d.violations,
                 f"MODEL_CONSTRAINT_SPACING_RANGE(key={key},value={value})")
            continue
        clean[key] = float(value)
    if clean:
        d.constraints["spacing"] = clean


def _parse_same_rank(d: Diagram, raw: Any) -> None:
    if not isinstance(raw, list):
        _add(d.violations, "MODEL_SAME_RANK_INVALID")
        return
    groups: list[list[str]] = []
    seen: set[str] = set()
    for i, group in enumerate(raw):
        if not isinstance(group, list) or len(group) < 2:
            _add(d.violations, f"MODEL_SAME_RANK_TOO_SMALL(index={i})")
            continue
        clean: list[str] = []
        for raw_id in group:
            nid = str(raw_id)
            if nid not in d.by_id:
                _add(d.violations, f"MODEL_SAME_RANK_UNKNOWN(index={i},node={nid})")
                continue
            if nid in seen:
                _add(d.violations, f"MODEL_SAME_RANK_DUPLICATE(node={nid})")
                continue
            seen.add(nid)
            clean.append(nid)
        if len(clean) >= 2:
            groups.append(clean)
    if groups:
        d.constraints["sameRank"] = groups


def _parse_align(d: Diagram, raw: Any) -> None:
    """align: {x: [id...] | [[id...]], y: ...}；轴内对齐到最小边。"""
    if not isinstance(raw, dict):
        _add(d.violations, "MODEL_ALIGN_INVALID(axis=)")
        return
    unknown = sorted(set(raw) - {"x", "y"})
    if unknown:
        _add(d.violations, f"MODEL_ALIGN_AXIS_UNKNOWN(keys={','.join(unknown)})")
    clean: dict[str, list[list[str]]] = {}
    for axis in ("x", "y"):
        if axis not in raw:
            continue
        value = raw[axis]
        groups_raw = [value] if isinstance(value, list) and value and all(
            isinstance(v, str) for v in value) else value
        if not isinstance(groups_raw, list):
            _add(d.violations, f"MODEL_ALIGN_INVALID(axis={axis})")
            continue
        groups: list[list[str]] = []
        seen: set[str] = set()
        for i, group in enumerate(groups_raw):
            if not isinstance(group, list) or len(group) < 2:
                _add(d.violations, f"MODEL_ALIGN_TOO_SMALL(axis={axis},index={i})")
                continue
            ids: list[str] = []
            for raw_id in group:
                nid = str(raw_id)
                if nid not in d.by_id:
                    _add(d.violations, f"MODEL_ALIGN_UNKNOWN(axis={axis},index={i},node={nid})")
                    continue
                if nid in seen:
                    _add(d.violations, f"MODEL_ALIGN_DUPLICATE(axis={axis},node={nid})")
                    continue
                seen.add(nid)
                ids.append(nid)
            if len(ids) >= 2:
                groups.append(ids)
        if groups:
            clean[axis] = groups
    if clean:
        d.constraints["align"] = clean


def _validate(d: Diagram) -> None:
    nodes = d.by_id
    if not nodes:
        return
    # FIXED_POS 下同一侧两个显式 offset 相同 = 两个端口锚点重合，箭头会叠在一起。
    for n in d.nodes:
        seen: dict[tuple[str, float], str] = {}
        for p in n["ports"]:
            if p.get("offset") is None:
                continue
            key = (p["side"], round(float(p["offset"]), 6))
            if key in seen:
                _add(d.violations, f"MODEL_PORT_OFFSET_DUPLICATE(node={n['id']},side={p['side']},offset={p['offset']})")
            seen[key] = p["id"]
    if d.is_flow:
        for n in d.nodes:
            if n["kind"] not in FLOW_KINDS:
                _add(d.violations, f"MODEL_UNKNOWN_KIND(node={n['id']},kind={n['kind'] or 'missing'})")
            for p in n["ports"]:
                if p.get("kind") == "radial":
                    _add(d.violations, f"MODEL_PORT_KIND_INVALID(node={n['id']},port={p['id']},kind=radial)")
        if d.lanes:
            if any(g.get("layout") == "container" for g in d.groups):
                _add(d.violations, "MODEL_LANE_CONTAINER_UNSUPPORTED")
            active = [k for k in ("sameRank", "align", "order", "fanInSpread",
                                  "optimizePorts")
                      if d.constraints.get(k)]
            if active:
                _add(d.violations,
                     f"MODEL_LANE_CONSTRAINT_UNSUPPORTED(keys={','.join(active)})")
    elif d.is_er:
        if d.groups:
            _add(d.violations, "MODEL_GROUP_UNSUPPORTED(kind=er)")
        if d.constraints.get("sameRank"):
            _add(d.warnings, "W_CONSTRAINT_UNSUPPORTED(kind=er,keys=sameRank)")
        if d.constraints.get("align"):
            _add(d.warnings, "W_CONSTRAINT_UNSUPPORTED(kind=er,keys=align)")
        if d.constraints.get("order"):
            _add(d.warnings, "W_CONSTRAINT_UNSUPPORTED(kind=er,keys=order)")
        if d.constraints.get("fanInSpread"):
            _add(d.warnings, "W_CONSTRAINT_UNSUPPORTED(kind=er,keys=fanInSpread)")
        if d.constraints.get("optimizePorts"):
            _add(d.warnings, "W_CONSTRAINT_UNSUPPORTED(kind=er,keys=optimizePorts)")
        if d.notation not in ("chen", "crowsfoot"):
            _add(d.violations, f"MODEL_NOTATION_UNKNOWN(notation={d.notation or 'missing'})")
        if d.notation == "crowsfoot":
            # Crow's Foot 把联系压成一条边，没有可挂属性的菱形；静默丢掉
            # “下单时间”这类语义比报错更糟。
            for n in d.nodes:
                if n["kind"] == "relationship" and n["attributes"]:
                    _add(d.violations,
                         f"MODEL_ER_REL_ATTR_CROWSFOOT(node={n['id']},"
                         f"count={len(n['attributes'])})")
        for n in d.nodes:
            if n["kind"] not in ER_KINDS:
                _add(d.violations, f"MODEL_UNKNOWN_KIND(node={n['id']},kind={n['kind'] or 'missing'})")
            if n.get("weak") and n["kind"] != "entity":
                _add(d.violations, f"MODEL_ER_WEAK_KIND(node={n['id']},kind={n['kind']})")
            if n.get("identifying") and n["kind"] != "relationship":
                _add(d.violations,
                     f"MODEL_ER_IDENTIFYING_KIND(node={n['id']},kind={n['kind']})")
            if d.notation == "crowsfoot" and n.get("weak"):
                _add(d.violations, f"MODEL_ER_WEAK_CROWSFOOT(node={n['id']})")
            if d.notation == "crowsfoot" and n.get("identifying"):
                _add(d.violations, f"MODEL_ER_IDENTIFYING_CROWSFOOT(node={n['id']})")
            seen_attrs: set[str] = set()
            for a in _iter_attrs(n["attributes"]):
                name = str(a.get("name") or "").strip()
                kind = a.get("kind") or "normal"
                if kind not in ("normal", "multivalued", "derived", "composite"):
                    _add(d.violations,
                         f"MODEL_ER_ATTR_KIND_UNKNOWN(node={n['id']},"
                         f"attr={name or '?'},kind={kind})")
                elif d.notation == "crowsfoot" and kind != "normal":
                    _add(d.violations,
                         f"MODEL_ER_ATTR_KIND_CROWSFOOT(node={n['id']},"
                         f"attr={name or '?'},kind={kind})")
                if kind == "composite" and not a.get("children"):
                    _add(d.violations,
                         f"MODEL_ER_COMPOSITE_CHILDREN(node={n['id']},"
                         f"attr={name or '?'})")
                if a.get("children") and kind != "composite":
                    _add(d.violations,
                         f"MODEL_ER_COMPOSITE_KIND(node={n['id']},"
                         f"attr={name or '?'},kind={kind})")
                for child in a.get("children") or []:
                    if child.get("kind") == "composite" or child.get("children"):
                        _add(d.violations,
                             f"MODEL_ER_COMPOSITE_DEPTH(node={n['id']},"
                             f"attr={name or '?'})")
                        break
                if a.get("partial") and not (n["kind"] == "entity" and n.get("weak")):
                    _add(d.violations,
                         f"MODEL_ER_PARTIAL_NOT_WEAK(node={n['id']},attr={name or '?'})")
                if d.notation == "crowsfoot" and a.get("partial"):
                    _add(d.violations,
                         f"MODEL_ER_PARTIAL_CROWSFOOT(node={n['id']},attr={name or '?'})")
                if not name:
                    _add(d.violations, f"MODEL_ER_ATTR_NAME_EMPTY(node={n['id']})")
                elif name in seen_attrs:
                    _add(d.violations, f"MODEL_ER_ATTR_DUPLICATE(node={n['id']},name={name})")
                else:
                    seen_attrs.add(name)
    else:
        return

    for e in d.edges:
        for end in ("from", "to"):
            ep = e[end]
            if ep["node"] not in nodes:
                _add(d.violations, f"MODEL_ENDPOINT_MISSING(edge={e['id']},end={end},node={ep['node'] or 'missing'})")
                continue
            if d.is_flow:
                if not ep["port"]:
                    _add(d.violations, f"MODEL_EDGE_PORT_MISSING(edge={e['id']},end={end},node={ep['node']})")
                elif not any(p["id"] == ep["port"] for p in nodes[ep["node"]]["ports"]):
                    _add(d.violations, f"MODEL_PORT_MISSING(edge={e['id']},node={ep['node']},port={ep['port']})")

    for key, target in d.interface.items():
        target_node = nodes.get(target["node"])
        if target_node is None:
            _add(d.violations, f"MODEL_INTERFACE_TARGET_MISSING(port={key},node={target['node'] or 'missing'})")
        elif not any(p["id"] == target["port"] for p in target_node["ports"]):
            _add(d.violations, f"MODEL_INTERFACE_TARGET_PORT(port={key},node={target['node']},target={target['port'] or 'missing'})")

    if d.is_er:
        # 陈氏：边必须一端是联系、一端是实体（三元联系也只是多条 rel-entity 边）。
        # Crow's Foot：没有联系节点，边直接连两个实体。混用会让布局按错误骨架跑。
        kinds = {n["id"]: n["kind"] for n in d.nodes}
        for e in d.edges:
            a, b = kinds.get(e["from"]["node"]), kinds.get(e["to"]["node"])
            if a is None or b is None:
                continue
            if d.notation == "crowsfoot":
                if a != "entity" or b != "entity":
                    _add(d.violations,
                         f"MODEL_ER_EDGE_KIND(edge={e['id']},notation=crowsfoot,from={a},to={b})")
            elif (a == "relationship") == (b == "relationship"):
                _add(d.violations,
                     f"MODEL_ER_EDGE_KIND(edge={e['id']},notation=chen,from={a},to={b})")
        deg = {nid: 0 for nid in nodes}
        for e in d.edges:
            for end in ("from", "to"):
                nid = e[end]["node"]
                if nid in deg:
                    deg[nid] += 1
        for n in d.nodes:
            if n["kind"] == "relationship" and deg[n["id"]] < 2:
                _add(d.violations, f"MODEL_RELATIONSHIP_DEGREE(node={n['id']},degree={deg[n['id']]})")
        # 弱实体/标识联系：弱实体必须挂在至少一个 identifying 联系上；
        # identifying 联系必须同时连一个弱实体和一个非弱实体（属主）。
        adjacent: dict[str, list[str]] = {nid: [] for nid in nodes}
        for e in d.edges:
            a, b = e["from"]["node"], e["to"]["node"]
            if a in adjacent and b in adjacent:
                adjacent[a].append(b)
                adjacent[b].append(a)
        for n in d.nodes:
            if n["kind"] == "entity" and n.get("weak"):
                rels = [nodes[x] for x in adjacent.get(n["id"], [])
                        if nodes[x]["kind"] == "relationship" and nodes[x].get("identifying")]
                if not rels:
                    _add(d.violations,
                         f"MODEL_ER_WEAK_NO_IDENTIFYING(entity={n['id']})")
                if not any(a.get("partial") for a in n.get("attributes") or []):
                    _add(d.warnings, f"W_ER_WEAK_NO_PARTIAL(entity={n['id']})")
            if n["kind"] == "relationship" and n.get("identifying"):
                kinds = [nodes[x]["kind"] for x in adjacent.get(n["id"], [])]
                weaks = [nodes[x] for x in adjacent.get(n["id"], [])
                         if nodes[x]["kind"] == "entity" and nodes[x].get("weak")]
                strongs = [nodes[x] for x in adjacent.get(n["id"], [])
                           if nodes[x]["kind"] == "entity" and not nodes[x].get("weak")]
                if not weaks or not strongs or "relationship" in kinds:
                    _add(d.violations,
                         f"MODEL_ER_IDENTIFYING_ENDPOINTS(node={n['id']})")
        return

    # 建模提示：同一端口挂多条边会让多个箭头共用同一个锚点。它会先表现为
    # 共线重叠（被 ROUTE_EDGE_OVERLAP 拦），而不是布局器能自动分开的交叉。
    # 这里是 warning 而不是硬错：共享端口在少数场景可接受，但应优先拆独立端口。
    in_count: dict[tuple[str, str], int] = {}
    out_count: dict[tuple[str, str], int] = {}
    for e in d.edges:
        for fn, counter in (("from", out_count), ("to", in_count)):
            ep = e[fn]
            if ep["node"] in nodes and ep["port"]:
                key = (ep["node"], ep["port"])
                counter[key] = counter.get(key, 0) + 1
    spread = bool(d.constraints.get("fanInSpread"))
    for (nid, pid), count in sorted(in_count.items()):
        if count > 1 and not spread:
            _add(d.warnings, f"W_PORT_FANIN_SHARED(node={nid},port={pid},count={count})")
    for (nid, pid), count in sorted(out_count.items()):
        if count > 1 and not spread:
            _add(d.warnings, f"W_PORT_FANOUT_SHARED(node={nid},port={pid},count={count})")

    out: dict[str, list[dict]] = {nid: [] for nid in nodes}
    inc: dict[str, list[dict]] = {nid: [] for nid in nodes}
    for e in d.edges:
        if e["from"]["node"] in nodes and e["to"]["node"] in nodes:
            out[e["from"]["node"]].append(e)
            inc[e["to"]["node"]].append(e)

    for n in d.nodes:
        if n["kind"] != "decision":
            continue
        targets: dict[str, int] = {}
        for e in out[n["id"]]:
            targets[e["to"]["node"]] = targets.get(e["to"]["node"], 0) + 1
        for target, count in sorted(targets.items()):
            if count > 1:
                _add(d.warnings,
                     f"W_DECISION_SHARED_TARGET(node={n['id']},target={target},count={count})")

    # 无出口循环：SCC 内所有边都指向 SCC 内且没有一条离开 SCC。
    # 这是 warning，不是硬错：无限循环在程序里合法，但教材流程图应显式标出。
    order: list[str] = []
    seen: set[str] = set()

    def dfs(u: str) -> None:
        seen.add(u)
        for edge in out.get(u, []):
            v = edge["to"]["node"]
            if v not in seen:
                dfs(v)
        order.append(u)

    for n in d.nodes:
        if n["id"] not in seen:
            dfs(n["id"])
    rev: dict[str, list[str]] = {n["id"]: [] for n in d.nodes}
    for u, edges in out.items():
        for edge in edges:
            rev.setdefault(edge["to"]["node"], []).append(u)
    comp_seen: set[str] = set()
    for u in reversed(order):
        if u in comp_seen:
            continue
        comp: list[str] = []
        stack = [u]
        comp_seen.add(u)
        while stack:
            x = stack.pop()
            comp.append(x)
            for y in rev.get(x, []):
                if y not in comp_seen:
                    comp_seen.add(y)
                    stack.append(y)
        comp_set = set(comp)
        self_loop = any(edge["to"]["node"] == x for x in comp for edge in out.get(x, []))
        if len(comp) == 1 and not self_loop:
            continue
        has_exit = any(edge["to"]["node"] not in comp_set
                       for x in comp for edge in out.get(x, []))
        if not has_exit:
            _add(d.warnings, f"W_LOOP_NO_EXIT(nodes={','.join(sorted(comp))})")

    starts = [n for n in d.nodes if n["kind"] == "start"]
    ends = [n for n in d.nodes if n["kind"] == "end"]
    if len(starts) != 1:
        _add(d.violations, f"MODEL_START_COUNT(count={len(starts)})")
    if not ends:
        _add(d.violations, "MODEL_END_MISSING")

    for n in d.nodes:
        nid, kind = n["id"], n["kind"]
        if kind == "start":
            if len(inc[nid]) != 0 or len(out[nid]) != 1:
                _add(d.violations, f"MODEL_START_DEGREE(node={nid},in={len(inc[nid])},out={len(out[nid])})")
        elif kind == "end":
            if len(out[nid]) != 0 or len(inc[nid]) < 1:
                _add(d.violations, f"MODEL_END_DEGREE(node={nid},in={len(inc[nid])},out={len(out[nid])})")
        elif kind == "decision":
            if len(out[nid]) < 2:
                _add(d.violations, f"MODEL_DECISION_DEGREE(node={nid},out={len(out[nid])})")
            if len(inc[nid]) < 1:
                _add(d.violations, f"MODEL_DECISION_NO_INPUT(node={nid})")
            branch_labels: list[str] = []
            for e in out[nid]:
                label = e["label"].strip()
                if not label:
                    _add(d.violations, f"MODEL_EDGE_LABEL_MISSING(edge={e['id']},from={nid})")
                    continue
                if label in branch_labels:
                    _add(d.violations,
                         f"MODEL_DECISION_LABEL_DUPLICATE(node={nid},label={label})")
                branch_labels.append(label)
        elif kind == "subflow":
            # 子流程按 interface 暴露多个出口（如 通过/驳回），不能套单出口处理节点规则。
            if len(out[nid]) < 1:
                _add(d.violations, f"MODEL_SUBFLOW_OUT_DEGREE(node={nid},out={len(out[nid])})")
            if len(inc[nid]) < 1:
                _add(d.violations, f"MODEL_NODE_NO_INPUT(node={nid},kind={kind})")
        elif kind in FLOW_KINDS:
            if len(out[nid]) != 1:
                _add(d.violations, f"MODEL_NODE_OUT_DEGREE(node={nid},kind={kind},out={len(out[nid])})")
            if len(inc[nid]) < 1:
                _add(d.violations, f"MODEL_NODE_NO_INPUT(node={nid},kind={kind})")

    if starts:
        seen: set[str] = set()
        stack = [starts[0]["id"]]
        while stack:
            nid = stack.pop()
            if nid in seen:
                continue
            seen.add(nid)
            stack.extend(e["to"]["node"] for e in out.get(nid, []))
        for n in d.nodes:
            if n["id"] not in seen:
                _add(d.violations, f"MODEL_UNREACHABLE(node={n['id']})")


def _iter_diagrams(root: Diagram):
    yield root
    for sub in root.subgraphs.values():
        yield from _iter_diagrams(sub)


def _finalize(root: Diagram) -> None:
    """挂全局 registry，再校验跨作用域引用、引用环和子图有效性。

    `_parse` 只做单文档内的语法/端口校验；涉及“这个 ref 指向哪个子图”的
    判断必须等整棵树解析完，否则嵌套作用域里无法区分本地名和全局路径。
    """
    diagrams = list(_iter_diagrams(root))
    registry = {d.scope: d for d in diagrams if d.scope}
    for d in diagrams:
        d.root = root
        d.registry = registry
    # 先校验所有 ref，再检测环；反向遍历让最深层先拿到自己的 violations。
    for d in reversed(diagrams):
        _validate_subflow_refs(d)
    _validate_subflow_cycles(diagrams)
    for d in reversed(diagrams):
        for name, sub in d.subgraphs.items():
            if sub.violations:
                _add(d.violations,
                     f"MODEL_SUBGRAPH_INVALID(ref={sub.scope or name},first={sub.violations[0]})")


def _resolve_target(d: Diagram, ref: str) -> Diagram | None:
    """本地名优先；以 `/` 开头或本地不存在时按全局路径查 registry。

    裸名在本地不存在时也查全局：这让嵌套子图能复用顶层公共子图。是否形成
    环由 `_validate_subflow_cycles` 判断，不在这里拒绝。
    """
    ref = str(ref or "").strip()
    if not ref:
        return None
    if ref.startswith("/"):
        return d.registry.get(ref.lstrip("/"))
    if ref in d.subgraphs:
        return d.subgraphs[ref]
    return d.registry.get(ref)


def _ref_target_path(d: Diagram, ref: str) -> str | None:
    ref = str(ref or "").strip()
    if not ref:
        return None
    if ref.startswith("/"):
        return ref.lstrip("/")
    if ref in d.subgraphs:
        return f"{d.scope}/{ref}".strip("/")
    return ref


def _validate_subflow_refs(d: Diagram) -> None:
    for n in d.nodes:
        if n["kind"] != "subflow":
            continue
        ref = _safe_id(n["raw"].get("ref"), "")
        if not ref:
            _add(d.violations, f"MODEL_SUBFLOW_REF_MISSING(node={n['id']})")
            continue
        sub = _resolve_target(d, ref)
        if sub is None:
            _add(d.violations, f"MODEL_SUBFLOW_REF_UNKNOWN(node={n['id']},ref={ref})")
            continue
        if sub.kind != d.kind:
            _add(d.violations, f"MODEL_SUBFLOW_KIND(node={n['id']},ref={ref},kind={sub.kind})")
        iface = set(sub.interface)
        ports = {p["id"] for p in n["ports"]}
        missing, extra = sorted(iface - ports), sorted(ports - iface)
        if missing:
            _add(d.violations,
                 f"MODEL_SUBFLOW_PORT_MISSING(node={n['id']},ref={ref},ports={','.join(missing)})")
        if extra:
            _add(d.violations,
                 f"MODEL_SUBFLOW_PORT_EXTRA(node={n['id']},ref={ref},ports={','.join(extra)})")


def _validate_subflow_cycles(diagrams: list[Diagram]) -> None:
    """在“子图 -> 被引子图”的图上找环，把违规落到发起引用的节点所属文档。

    本地 lexical 嵌套本身是树，不可能成环；只有全局路径引用（`ref: /a`
    或裸名兜底到顶层）才可能让 A→B→A。这里按图算法处理，不靠深度猜。
    """
    known = {d.scope for d in diagrams if d.scope}
    edges: dict[str, list[tuple[str, Diagram, dict]]] = {}
    for d in diagrams:
        if not d.scope:
            continue
        for n in d.nodes:
            if n["kind"] != "subflow":
                continue
            target = _ref_target_path(d, _safe_id(n["raw"].get("ref"), ""))
            if target in known:
                edges.setdefault(d.scope, []).append((target, d, n))
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(scope: str) -> None:
        state[scope] = 1
        stack.append(scope)
        for target, owner, node in edges.get(scope, []):
            if state.get(target, 0) == 0:
                visit(target)
            elif state.get(target) == 1:
                cycle = stack[stack.index(target):] + [target]
                _add(owner.violations,
                     f"MODEL_SUBFLOW_CYCLE(path={'->'.join(cycle)},node={node['id']})")
        stack.pop()
        state[scope] = 2

    for scope in sorted(edges):
        if state.get(scope, 0) == 0:
            visit(scope)


def _flat_endpoint(d: Diagram, ep: dict, prefix: str, stack: tuple[str, ...],
                   problems: list[str]) -> dict | None:
    """把一个端点解析到最终叶子节点；穿过任意层 subflow 接口。"""
    node = d.by_id.get(ep["node"])
    if node is None:
        problems.append(f"MODEL_EXPAND_ENDPOINT_UNKNOWN(node={ep['node'] or 'missing'})")
        return None
    if node["kind"] != "subflow":
        return {"node": prefix + node["id"], "port": ep["port"]}
    ref = _safe_id(node["raw"].get("ref"), "")
    target = _resolve_target(d, ref)
    if target is None:
        problems.append(f"MODEL_EXPAND_REF_UNKNOWN(instance={prefix + node['id']},ref={ref})")
        return None
    iface = target.interface.get(ep["port"])
    if iface is None:
        problems.append(f"MODEL_EXPAND_PORT_UNKNOWN(instance={prefix + node['id']},port={ep['port']})")
        return None
    if target.scope in stack:
        cycle = "->".join([*stack, target.scope])
        problems.append(
            f"MODEL_EXPAND_CYCLE(instance={prefix + node['id']},path={cycle})")
        return None
    return _flat_endpoint(target, iface, f"{prefix}{node['id']}/",
                          (*stack, target.scope), problems)


def _collect_flat(d: Diagram, prefix: str, drop_boundary: bool,
                  stack: tuple[str, ...], problems: list[str],
                  nodes: list[dict], edges: list[dict],
                  groups: list[dict]) -> None:
    boundary: set[str] = set()
    for g in d.groups:
        groups.append({"id": prefix + g["id"], "label": g.get("label") or g["id"],
                       "members": [prefix + m for m in g["nodes"]]})
    if drop_boundary:
        starts = [n for n in d.nodes if n["kind"] == "start"]
        ends = [n for n in d.nodes if n["kind"] == "end"]
        if len(starts) != 1 or len(ends) != 1:
            problems.append(f"MODEL_EXPAND_BOUNDARY(scope={d.scope or 'root'})")
        else:
            boundary = {starts[0]["id"], ends[0]["id"]}
            for key, target in d.interface.items():
                if target["node"] in boundary:
                    problems.append(
                        f"MODEL_EXPAND_INTERFACE_ON_BOUNDARY(scope={d.scope},port={key})")
    for n in d.nodes:
        if n["id"] in boundary:
            continue
        if n["kind"] != "subflow":
            raw = dict(n["raw"])
            raw["id"] = prefix + n["id"]
            nodes.append(raw)
            continue
        ref = _safe_id(n["raw"].get("ref"), "")
        target = _resolve_target(d, ref)
        if target is None:
            problems.append(f"MODEL_EXPAND_REF_UNKNOWN(instance={prefix + n['id']},ref={ref})")
            continue
        if target.scope in stack:
            cycle = "->".join([*stack, target.scope])
            problems.append(f"MODEL_EXPAND_CYCLE(instance={prefix + n['id']},path={cycle})")
            continue
        _collect_flat(target, f"{prefix}{n['id']}/", True,
                      (*stack, target.scope), problems, nodes, edges, groups)
    for e in d.edges:
        if drop_boundary and (e["from"]["node"] in boundary or e["to"]["node"] in boundary):
            continue
        src = _flat_endpoint(d, e["from"], prefix, stack, problems)
        dst = _flat_endpoint(d, e["to"], prefix, stack, problems)
        if src is None or dst is None:
            continue
        raw = dict(e["raw"])
        raw["id"] = prefix + e["id"]
        raw["from"] = src
        raw["to"] = dst
        edges.append(raw)


def expand_subflows(d: Diagram) -> Diagram:
    """递归展平 inline subflow（任意层），接口逐层重接。

    边界：只支持 flowchart；每个被展开子图必须有唯一 start/end；展开时丢掉
    子图内部的 start/end 及其边。接口目标落在 start/end 上直接报 unsupported。
    展开按实例前缀命名（`外层/内层/节点`），同名节点不会互相覆盖。
    """
    if not d.subgraphs and not any(n["kind"] == "subflow" for n in d.nodes):
        return d
    if d.kind != "flowchart":
        bad = Diagram(path=f"{d.path}#expanded")
        _add(bad.violations, "MODEL_EXPAND_KIND_UNSUPPORTED(kind=er)")
        bad.kind = d.kind
        return bad

    nodes: list[dict] = []
    edges: list[dict] = []
    raw_groups: list[dict] = []
    problems: list[str] = []
    _collect_flat(d, "", False, (), problems, nodes, edges, raw_groups)
    all_ids = {n["id"] for n in nodes}
    ordered_ids = [n["id"] for n in nodes]
    groups: list[dict] = []
    taken: set[str] = set()
    expand_warnings: list[str] = []
    for g in raw_groups:
        members: list[str] = []
        for ref in g["members"]:
            if ref in all_ids:
                members.append(ref)
                continue
            # 子流程实例本身已展开，用它的全部内部叶子节点顶替。
            members.extend(x for x in ordered_ids if x.startswith(ref + "/"))
        members = [m for i, m in enumerate(members) if m not in members[:i]]
        overlap = [m for m in members if m in taken]
        if overlap:
            expand_warnings.append(
                f"W_GROUP_EXPAND_OVERLAP(group={g['id']},nodes={','.join(overlap[:4])})")
            continue
        if members:
            taken.update(members)
            groups.append({"id": g["id"], "label": g["label"], "nodes": members})
    constraints = dict(d.constraints)
    # 展开后原先在子图里的“全局美化”开关必须抬到展平图；否则 --expand
    # 会退回未优化的端口分配，出现“不展开绿、展开红”的假回归。
    stack_d = [d]
    while stack_d:
        cur = stack_d.pop()
        for key in ("fanInSpread", "optimizePorts"):
            if (cur.constraints or {}).get(key):
                constraints[key] = True
        stack_d.extend(cur.subgraphs.values())
    if constraints.get("pageBreaks"):
        known = all_ids | {g["id"] for g in groups}
        mapped: list[str] = []
        for pid in constraints["pageBreaks"]:
            if pid in known:
                mapped.append(pid)
                continue
            # 断点在子流程实例上：展开后落到它的第一个内部节点，语义不变。
            leaf = next((nid for nid in ordered_ids if nid.startswith(pid + "/")), None)
            if leaf:
                mapped.append(leaf)
            else:
                expand_warnings.append(f"W_PAGE_BREAK_DROPPED(id={pid})")
        if mapped:
            constraints["pageBreaks"] = list(dict.fromkeys(mapped))
        else:
            constraints.pop("pageBreaks", None)
    expanded = _parse({
        "schema": "diagram/v1", "kind": d.kind, "direction": d.direction,
        "title": d.title, "nodes": nodes, "edges": edges, "groups": groups,
        "constraints": constraints,
    }, Path(f"{d.path}#expanded"))
    _finalize(expanded)
    if expand_warnings:
        expanded.warnings = expand_warnings + expanded.warnings
    if problems:
        expanded.violations = problems + expanded.violations
    return expanded


def model_summary(d: Diagram) -> dict:
    return {
        "schema": d.schema,
        "kind": d.kind,
        "direction": d.direction,
        "notation": d.notation,
        "title": d.title,
        "nodes": len(d.nodes),
        "edges": len(d.edges),
        "auto_ports": sum(1 for n in d.nodes for p in n.get("ports") or []
                          if p.get("auto")),
        "groups": [g["id"] for g in d.groups],
        "lanes": [x["id"] for x in d.lanes],
        "constraints": dict(d.constraints),
        "subgraphs": sorted(d.subgraphs),
        "violations": list(d.violations),
        "warnings": list(d.warnings),
    }
