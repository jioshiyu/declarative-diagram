"""文字测量与节点尺寸：ELK 只吃宽高，CJK 宽度必须在这里先算。"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path

FS = 14.0
LINE_H = 18.0
_CJK_CLOSING = "，。、；：！？）》】〕〉」』”’…"
_CJK_OPENING = "（《【〔〈「『“‘"


def _apply_cjk_kinsoku(lines: list[str]) -> list[str]:
    """CJK 禁则：行首不放收尾标点，行尾不放起始标点。

    只移动标点本身，不重新做宽度搜索；节点宽度由行宽取最大值，因此
    偶尔多出一个全角标点会让节点略宽，但不会截断文字。
    """
    lines = [line for line in lines if line]
    if len(lines) < 2:
        return lines
    for _ in range(len(lines) * 2):
        changed = False
        for i in range(1, len(lines)):
            while lines[i] and lines[i][0] in _CJK_CLOSING:
                lines[i - 1] += lines[i][0]
                lines[i] = lines[i][1:]
                changed = True
            while lines[i - 1] and lines[i - 1][-1] in _CJK_OPENING:
                ch = lines[i - 1][-1]
                lines[i - 1] = lines[i - 1][:-1]
                lines[i] = ch + lines[i]
                changed = True
        lines = [line for line in lines if line]
        if not changed:
            break
    return lines


def default_font() -> str | None:
    """Find a usable font, preferring CJK-capable faces.

    Set DDIAG_FONT to pin an exact path. The fallback list deliberately spans
    Windows, macOS and common Linux distributions; if none exists the caller
    falls back to a heuristic width table and records a warning.
    """
    env = os.environ.get("DDIAG_FONT") or os.environ.get("WB_DIAGRAM_FONT")
    if env and Path(env).exists():
        return env
    candidates: list[Path] = []
    for root in (os.environ.get("WINDIR"), os.environ.get("SystemRoot")):
        if root:
            candidates += [Path(root) / "Fonts" / n
                           for n in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "arial.ttf")]
    candidates += [
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/STHeiti Light.ttc"),
        Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return None


class Measurer:
    def __init__(self, font_path: str | None = None):
        self.warning = ""
        self._font = None
        self._cache: dict[int, object] = {}
        self._cmap: dict[int, str] | None = None
        self._glyph_missing: set[str] = set()
        try:
            from PIL import ImageFont
            path = font_path or default_font()
            if path:
                self._font_path = path
                self._font_cls = ImageFont
                self._load_cmap(path)
            else:
                self._font_path = ""
                self.warning = "W_FONT_MISSING: no font found; using heuristic widths"
        except ImportError:
            self._font_path = ""
            self.warning = "W_PILLOW_MISSING: Pillow not installed; using heuristic widths"

    def _load_cmap(self, path: str) -> None:
        """用 fontTools 的 cmap 判断字形是否存在；没有 fontTools 就关闭检测。"""
        try:
            from fontTools.ttLib import TTFont
            font = TTFont(path, fontNumber=0, lazy=True)
            self._cmap = font.getBestCmap() or None
        except Exception:
            self._cmap = None

    def note_text(self, text: str) -> None:
        if not self._cmap:
            return
        for ch in str(text):
            if ch in "\n\r\t ":
                continue
            if ord(ch) not in self._cmap:
                self._glyph_missing.add(ch)

    @property
    def glyph_warning(self) -> str:
        if not self._glyph_missing:
            return ""
        chars = "".join(sorted(self._glyph_missing))
        return f"W_GLYPH_MISSING(chars={chars})"

    def width(self, text: str, fs: float = FS) -> float:
        self.note_text(text)
        if self._font_path:
            key = int(round(fs))
            font = self._cache.get(key)
            if font is None:
                try:
                    font = self._font_cls.truetype(self._font_path, key)
                    self._cache[key] = font
                except OSError:
                    self._font_path = ""
                    self.warning = "W_FONT_LOAD_FAILED: font failed to load; using heuristic widths"
        if self._font_path:
            return float(font.getlength(text))
        # 启发式：CJK 1.0em，ASCII 0.55em
        total = 0.0
        for ch in text:
            total += fs * (1.0 if ord(ch) > 127 else 0.55)
        return total

    def wrap(self, text: str, max_width: float, fs: float = FS) -> list[str]:
        """按最大像素宽换行：CJK 逐字，ASCII 词尽量不拆；显式换行保留。"""
        max_width = max(1.0, float(max_width))
        out: list[str] = []
        for para in str(text).split("\n"):
            if not para:
                out.append("")
                continue
            lines: list[str] = []
            tokens = re.findall(r"[A-Za-z0-9]+(?:[._:/%+\-][A-Za-z0-9]+)*|\s+|.", para)
            line = ""
            for token in tokens:
                if token.isspace():
                    if line:
                        line += " "
                    continue
                cand = line + token
                if line and self.width(cand, fs) > max_width:
                    lines.append(line.rstrip())
                    line = token
                else:
                    line = cand
                if self.width(line, fs) > max_width and len(line) > 1:
                    cut = len(line) - 1
                    while cut > 1 and self.width(line[:cut], fs) > max_width:
                        cut -= 1
                    lines.append(line[:cut])
                    line = line[cut:]
            lines.append(line.rstrip())
            out.extend(_apply_cjk_kinsoku(lines))
        return out or [""]

    def wrap_capped(self, text: str, max_width: float, fs: float = FS,
                    max_lines: int = 4, ellipsis: str = "…") -> list[str]:
        """换行后限制行数；超出时最后一行加省略号，宽度仍不超列宽。"""
        lines = self.wrap(text, max_width, fs)
        limit = max(1, int(max_lines))
        if len(lines) <= limit:
            return lines
        kept = lines[:limit]
        last = kept[-1].rstrip()
        while last and self.width(last + ellipsis, fs) > max_width:
            last = last[:-1]
        kept[-1] = (last.rstrip() + ellipsis) if last.strip() else ellipsis
        return kept

    def _wrap_width(self, kind: str) -> float:
        return {"start": 140.0, "end": 140.0, "decision": 150.0,
                "io": 180.0, "predefined": 180.0, "subflow": 200.0}.get(kind, 200.0)

    def node_lines(self, node: dict) -> list[str]:
        label = str(node.get("label") or node.get("id", ""))
        return self.wrap(label, self._wrap_width(str(node.get("kind") or "")), FS)

    def node_line_layout(self, node: dict) -> list[dict]:
        """节点文字行的绝对中心坐标；render 与门禁共用。"""
        lines = self.node_lines(node)
        cx = node["x"] + node["width"] / 2
        cy = node["y"] + node["height"] / 2
        top = cy - (len(lines) - 1) * LINE_H / 2
        return [{"text": line, "x": cx, "y": top + i * LINE_H,
                 "w": self.width(line, FS)} for i, line in enumerate(lines)]

    def node_line_boxes(self, node: dict) -> list[tuple[float, float, float, float]]:
        out = []
        for line in self.node_line_layout(node):
            out.append((line["x"] - line["w"] / 2, line["y"] - FS * 0.82,
                        line["x"] + line["w"] / 2, line["y"] + FS * 0.28))
        return out

    def node_size(self, node: dict, direction: str = "TB") -> tuple[float, float]:
        kind = node.get("kind")
        lines = self.node_lines(node)
        tw = max([self.width(line, FS) for line in lines] + [0.0])
        hint = node.get("sizeHint") or {}
        if kind in ("start", "end"):
            w, h = max(90.0, tw + 36), 44.0
        elif kind == "decision":
            w, h = max(140.0, tw + 70), 84.0
        elif kind == "io":
            w, h = max(120.0, tw + 50), 52.0
        elif kind == "predefined":
            w, h = max(120.0, tw + 36), 56.0
        elif kind in ("document", "preparation"):
            w, h = max(140.0, tw + 44), 56.0
        else:
            w, h = max(120.0, tw + 30), 52.0
        if len(lines) > 1:
            h += (len(lines) - 1) * (26.0 if kind == "decision" else LINE_H)
        if isinstance(hint, dict):
            try:
                w = max(w, float(hint.get("w") or 0))
                h = max(h, float(hint.get("h") or 0))
            except (TypeError, ValueError):
                pass
        return float(math.ceil(w)), float(math.ceil(h))
