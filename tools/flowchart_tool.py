#!/usr/bin/env python3
"""
flowchart_tool.py — v3 (Entreprise Demo corporate quality)
═══════════════════════════════════════════════════════════════════════

LangChain tool for generating professional process flowcharts and
swimlane diagrams matching Entreprise Demo / Méditel corporate style.

Shapes      : rect | diamond | oval | circle | parallelogram
              pentagon | pentagon_left | process | subprocess
Presets     : dark | pink | blue | purple | red_hdr | orange
Routing     : orthogonal with via-waypoints, lateral offset, corner_radius
Edge labels : auto-placed for diamond conditions (RULE A/B/C)
Layout      : swimlanes (vertical) | actor_zones (horizontal) | free
Output      : PNG (default 150 dpi) or PNG bytes

Quick examples (3 most common patterns):

1) Swimlane with preset colors and circle step number:
{
  "title": "Process",
  "swimlanes": [{"label": "Actor A", "col": 0, "fill": "#C0415A"}],
  "nodes": [
    {"id":"n1", "label":"3", "shape":"circle", "col":0, "row":0, "preset":"pink"},
    {"id":"n2", "label":"Step", "shape":"rect", "col":0, "row":1, "preset":"blue"}
  ],
  "edges": [{"src":"n1", "dst":"n2"}]
}

2) Diamond decision with auto-positioned condition labels:
{"id":"dec", "label":"OK?", "shape":"diamond", "col":1, "row":2}
{"src":"dec", "dst":"yes_node", "label":"Oui"}                    # RULE A: bottom
{"src":"dec", "dst":"no_node",  "label":"Non", "exit_dir":"left"} # RULE C: below

3) Loop-back via external column (right margin):
{"src":"check", "dst":"start", "exit_dir":"right", "enter_dir":"right",
 "via":[[4.5, 3.0], [4.5, 0.0]]}

═══════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import io
import json
import math
import os
import threading
from typing import List, Optional

from pydantic import BaseModel, Field

import matplotlib
matplotlib.use("Agg")  # before pyplot import
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle, Polygon, Circle, Ellipse
import numpy as np

# Set consistent font for headless rendering (GAP 15)
plt.rcParams["font.family"] = "DejaVu Sans"

# matplotlib/pyplot is NOT thread-safe
_MPL_LOCK = threading.Lock()


# ═════════════════════════════════════════════════════════════════════
# COLOR PRESETS (GAP 2)
# ═════════════════════════════════════════════════════════════════════
PRESETS = {
    "dark":    dict(fill="#2C2C2C", stroke="#000000", text_color="#FFFFFF"),
    "pink":    dict(fill="#F4C7D0", stroke="#C0415A", text_color="#000000"),
    "blue":    dict(fill="#C8B8E8", stroke="#4472C4", text_color="#000000"),
    "purple":  dict(fill="#9B59B6", stroke="#7D3C98", text_color="#FFFFFF"),
    "red_hdr": dict(fill="#C0415A", stroke="#C0415A", text_color="#FFFFFF"),
    "orange":  dict(fill="#FF7900", stroke="#CC6100", text_color="#FFFFFF"),
    "white":   dict(fill="#FFFFFF", stroke="#000000", text_color="#000000"),
}


# ═════════════════════════════════════════════════════════════════════
# 1. PYDANTIC MODELS
# ═════════════════════════════════════════════════════════════════════
class NodeSpec(BaseModel):
    id: str
    label: str
    shape: str = "rect"   # rect|diamond|oval|circle|parallelogram|pentagon|pentagon_left|process|subprocess
    col: float
    row: float
    fill: str = "#FFFFFF"
    stroke: str = "#000000"
    text_color: str = "#000000"
    w_frac: float = 0.78
    h_frac: float = 0.55
    font_size: float = 7.5
    bold: bool = False
    # ── v3 ──
    actor: str = ""
    actor_above: bool = False
    preset: str = ""
    # ── v4 ── auto_size now defaults True; LLM-generated specs are sized from real text bbox
    auto_size: bool = True
    max_label_lines: int = 4


class EdgeSpec(BaseModel):
    src: str
    dst: str
    label: str = ""
    label_at: str = "auto"        # auto|start|mid|end
    label_side: str = "auto"      # auto|right|left|center
    label_bg: bool = True
    label_rotate: bool = False
    color: str = "#000000"
    style: str = "solid"          # solid|dashed
    via: List[List[float]] = Field(default_factory=list)
    exit_dir: str = "auto"        # auto|top|bottom|left|right
    enter_dir: str = "auto"
    route: str = "orthogonal"     # orthogonal|direct
    offset: float = 0.0           # lateral offset (inches)
    corner_radius: float = 0.0    # rounded corners (inches)
    arrow_style: str = "filled"   # filled|open|none


class SwimlaneSpec(BaseModel):
    label: str
    col: int
    fill: str = "#4472C4"
    text_color: str = "#FFFFFF"
    text_orientation: str = "horizontal"  # horizontal|vertical


class DiagramSpec(BaseModel):
    title: str = ""
    swimlanes: List[SwimlaneSpec] = Field(default_factory=list)
    nodes: List[NodeSpec]
    edges: List[EdgeSpec]
    output_path: str = "/tmp/flowchart.png"
    col_width: float = 2.6      # increased from 2.5 for better horizontal spacing
    row_height: float = 1.25    # increased from 1.2 for better vertical spacing
    margin: float = 0.50        # increased from 0.45 for cleaner borders
    swimlane_header_h: float = 0.50
    title_h: float = 0.54
    dpi: int = 150
    bg_color: str = "#FFFFFF"
    stroke_width: float = 1.0
    outer_border: bool = True
    show_actor_zones: bool = False
    # ── v4 ── if True keep legacy fixed-grid behaviour; default False = dynamic per-column widths
    legacy_uniform_grid: bool = False
    # padding added around the measured bbox of the widest node in each column (inches)
    col_padding: float = 0.35
    # minimum visible gap between two adjacent nodes in the same column (inches)
    min_row_gap: float = 0.30


# ═════════════════════════════════════════════════════════════════════
# 2. RENDERER
# ═════════════════════════════════════════════════════════════════════
class Renderer:
    def __init__(self, spec: DiagramSpec):
        self.spec = spec
        # measured per-node bbox (incl. padding) when auto_size kicked in
        self._measured: dict[str, tuple[float, float]] = {}
        col_width_min = spec.col_width if spec.legacy_uniform_grid else max(2.0, spec.col_width)
        # Apply presets + measure at init so node_bounds() etc see resolved colors / sizes
        for n in spec.nodes:
            self._apply_preset(n)
            mw, mh = self._apply_auto_size(n, col_width_min=col_width_min)
            if mw > 0 and mh > 0:
                self._measured[n.id] = (mw, mh)
        self.nid = {n.id: n for n in spec.nodes}

        # ── Auto-déchevauchement : si 2 noeuds sont à la même (col, row), décale le 2nd
        seen: dict[tuple[float, float], str] = {}
        for n in spec.nodes:
            key = (round(float(n.col), 2), round(float(n.row), 2))
            if key in seen:
                # Décale ce noeud d'une demi-row vers le bas pour éviter le chevauchement
                n.row = float(n.row) + 0.6
            seen[key] = n.id

        # ── Force minimum vertical gap between nodes in the same column
        nodes_by_col: dict[float, list] = {}
        for n in spec.nodes:
            col_key = round(float(n.col), 2)
            nodes_by_col.setdefault(col_key, []).append(n)
        for col_nodes in nodes_by_col.values():
            col_nodes.sort(key=lambda nn: float(nn.row))
            for i in range(1, len(col_nodes)):
                prev_n = col_nodes[i - 1]
                cur_n  = col_nodes[i]
                # min row gap = (h_prev/2 + h_cur/2 + 0.15) for breathing room
                min_gap = (prev_n.h_frac / 2 + cur_n.h_frac / 2 + 0.30)
                actual_gap = float(cur_n.row) - float(prev_n.row)
                if actual_gap < min_gap:
                    delta = min_gap - actual_gap
                    cur_n.row = float(cur_n.row) + delta
                    # Cascade to following nodes in the same column
                    for j in range(i + 1, len(col_nodes)):
                        col_nodes[j].row = float(col_nodes[j].row) + delta

        # ── grid extent (include via waypoints to avoid arrows escaping) ─
        # FIX : Le node de centre (col, row) s'étend de -0.5 à +0.5 row, plus h_frac/2
        # Donc le bord BAS du noeud = (row + 0.5 + h_frac/2) * row_height depuis content_top.
        # Idem horizontalement : col + 0.5 + w_frac/2.
        all_cols = [n.col + 0.5 + n.w_frac / 2 for n in spec.nodes] or [1]
        all_rows = [n.row + 0.5 + n.h_frac / 2 for n in spec.nodes] or [1]

        # Include negative-col via waypoints (loop-backs to the LEFT) and
        # positive-col via beyond the lanes (loop-backs to the RIGHT)
        min_col_via = 0.0
        for e in spec.edges:
            for v in (e.via or []):
                if len(v) >= 2:
                    all_cols.append(float(v[0]) + 0.5 + 0.4)
                    all_rows.append(float(v[1]) + 0.5 + 0.4)
                    if float(v[0]) < min_col_via:
                        min_col_via = float(v[0])

        # Left margin if any via has a negative col (e.g. col=-0.7 for retour)
        max_col_extent = max(all_cols)
        if spec.swimlanes:
            n_lanes = max(s.col for s in spec.swimlanes) + 1
        else:
            n_lanes = 0

        # ── DYNAMIC PER-COLUMN WIDTH (v4) ─────────────────────────────
        # Compute width for each integer column from the measured bboxes of nodes whose
        # int(round(col)) lands there. Falls back to spec.col_width for empty cols.
        n_cols = max(int(math.ceil(max_col_extent)) + 1, n_lanes)
        col_widths_in: list[float] = []
        if spec.legacy_uniform_grid:
            col_widths_in = [spec.col_width] * max(n_cols, 1)
        else:
            for c in range(max(n_cols, 1)):
                widest = 0.0
                for n in spec.nodes:
                    if int(round(float(n.col))) != c:
                        continue
                    mw = self._measured.get(n.id, (0.0, 0.0))[0]
                    if mw == 0:
                        mw = n.w_frac * spec.col_width  # legacy fallback
                    widest = max(widest, mw)
                col_widths_in.append(max(spec.col_width, widest + spec.col_padding))
        self.col_widths_in = col_widths_in
        # Compute left edges of each column (column index → x position relative to margin+left_extra)
        self.col_left_in: list[float] = []
        running = 0.0
        for w in col_widths_in:
            self.col_left_in.append(running)
            running += w
        total_col_w = running

        self.left_extra = max(0.0, -min_col_via) * (col_widths_in[0] if col_widths_in else spec.col_width)

        # ── DYNAMIC PER-ROW HEIGHT (v4) ──────────────────────────────
        n_rows = int(math.ceil(max(all_rows))) + 1
        row_heights_in: list[float] = []
        if spec.legacy_uniform_grid:
            row_heights_in = [spec.row_height] * max(n_rows, 1)
        else:
            for r in range(max(n_rows, 1)):
                tallest = 0.0
                for n in spec.nodes:
                    if int(round(float(n.row))) != r:
                        continue
                    mh = self._measured.get(n.id, (0.0, 0.0))[1]
                    if mh == 0:
                        mh = n.h_frac * spec.row_height
                    tallest = max(tallest, mh)
                row_heights_in.append(max(spec.row_height, tallest + spec.min_row_gap))
        self.row_heights_in = row_heights_in
        self.row_top_in: list[float] = []
        running = 0.0
        for h in row_heights_in:
            self.row_top_in.append(running)
            running += h
        total_row_h = running

        if spec.swimlanes:
            content_w = max(total_col_w, n_lanes * (col_widths_in[0] if col_widths_in else spec.col_width)) + self.left_extra
        else:
            content_w = total_col_w + self.left_extra
        content_h = total_row_h

        self.sl_h  = spec.swimlane_header_h if spec.swimlanes else 0
        self.ttl_h = spec.title_h if spec.title else 0

        self.fw = content_w + 2 * spec.margin
        self.fh = content_h + self.sl_h + self.ttl_h + 2 * spec.margin

        self.content_bottom = spec.margin
        self.content_top    = spec.margin + content_h
        self.header_bottom  = self.content_top
        self.header_top     = self.content_top + self.sl_h
        self.title_bottom   = self.header_top
        self.title_top      = self.header_top + self.ttl_h

        # for actor_zones / outer_border
        self.n_lanes = n_lanes
        self.lane_total_w = sum(col_widths_in[: max(n_lanes, 1)]) if self.n_lanes else content_w

    # ── preset & auto-size ────────────────────────────────────────
    @staticmethod
    def _apply_preset(n: NodeSpec) -> None:
        if n.preset and n.preset in PRESETS:
            p = PRESETS[n.preset]
            # only override if user kept defaults
            if n.fill == "#FFFFFF":
                n.fill = p["fill"]
            if n.stroke == "#000000":
                n.stroke = p["stroke"]
            if n.text_color == "#000000":
                n.text_color = p["text_color"]

    # cache (label, font_size, bold) → (w_in, h_in) for bbox measurements
    _BBOX_CACHE: dict = {}

    @classmethod
    def _measure_text_bbox(cls, text: str, font_size: float, bold: bool = False) -> tuple[float, float]:
        """Return (width_in, height_in) of text at font_size.

        Uses matplotlib's TextPath which is much faster than creating a figure per call
        (~0.5ms vs ~50ms). Handles multi-line via per-line max width + sum heights.
        """
        key = (text, round(float(font_size), 2), bool(bold))
        if key in cls._BBOX_CACHE:
            return cls._BBOX_CACHE[key]
        try:
            from matplotlib.textpath import TextPath
            from matplotlib.font_manager import FontProperties
            fp = FontProperties(
                family="DejaVu Sans",
                weight="bold" if bold else "normal",
                size=font_size,
            )
            lines = text.split("\n") if text else [""]
            max_w_pt = 0.0
            total_h_pt = 0.0
            line_h_pt = font_size * 1.30  # leading factor
            for line in lines:
                if not line:
                    total_h_pt += line_h_pt
                    continue
                tp = TextPath((0, 0), line, prop=fp)
                bb = tp.get_extents()
                max_w_pt = max(max_w_pt, bb.width)
                total_h_pt += line_h_pt
            # Convert points → inches (1 inch = 72 pt)
            w_in = max_w_pt / 72.0
            h_in = total_h_pt / 72.0
        except Exception:
            # Pure-Python fallback (no matplotlib involvement)
            lines = text.split("\n") if text else [""]
            max_chars = max((len(line) for line in lines), default=0)
            # Average glyph width ≈ 0.55 × font_size pt for DejaVu Sans
            w_in = (max_chars * font_size * 0.55) / 72.0
            h_in = (len(lines) * font_size * 1.30) / 72.0
        cls._BBOX_CACHE[key] = (w_in, h_in)
        return w_in, h_in

    @classmethod
    def _wrap_label(cls, text: str, font_size: float, target_w_in: float,
                    max_lines: int = 4, bold: bool = False) -> str:
        """Word-wrap text so that no line exceeds target_w_in. Preserves explicit \n.

        - Never splits words mid-syllable (break_long_words=False).
        - Caps at max_lines; remaining content joined into last line.
        """
        import textwrap as _tw
        normalized = text.replace("\\n", "\n")
        # Process each pre-broken paragraph independently
        out_lines: list[str] = []
        for para in normalized.split("\n"):
            if not para.strip():
                out_lines.append("")
                continue
            # Estimate avg char width at this font size by measuring a probe word.
            probe_w, _ = cls._measure_text_bbox("Demande", font_size, bold)
            avg_char_w = max(probe_w / 7.0, 0.01)  # 7 chars in "Demande"
            cols = max(6, int(target_w_in / avg_char_w))
            wrapped = _tw.wrap(para, width=cols, break_long_words=False,
                               break_on_hyphens=True)
            if not wrapped:
                out_lines.append(para)
            else:
                out_lines.extend(wrapped)
        # Cap at max_lines (merge overflow into last line)
        if len(out_lines) > max_lines:
            head = out_lines[: max_lines - 1]
            tail = " ".join(out_lines[max_lines - 1:])
            out_lines = head + [tail]
        return "\n".join(out_lines)

    @classmethod
    def _apply_auto_size(cls, n: NodeSpec, col_width_min: float = 2.0) -> tuple[float, float]:
        """Size a node from the actual rendered text bbox.

        Returns the (measured_w_in, measured_h_in) including padding, so the renderer
        can use them to compute per-column widths. When auto_size is False, returns
        (0, 0) (caller falls back to w_frac/h_frac × col_width).
        """
        if not n.auto_size:
            return 0.0, 0.0
        label = n.label.replace("\\n", "\n")
        w_raw, h_raw = cls._measure_text_bbox(label, n.font_size, n.bold or n.shape == "circle")
        target_w = col_width_min * 0.70
        if w_raw > target_w:
            label = cls._wrap_label(label, n.font_size, target_w,
                                    max_lines=n.max_label_lines, bold=n.bold)
            n.label = label
            w_raw, h_raw = cls._measure_text_bbox(label, n.font_size, n.bold)
        pad_w = 0.32
        pad_h = 0.22
        if n.shape == "diamond":
            pad_w += 0.35 * w_raw
            pad_h += 0.30 * h_raw
        elif n.shape in ("oval", "circle"):
            pad_w += 0.15 * w_raw
            pad_h += 0.18 * h_raw
        w_total = w_raw + pad_w
        h_total = h_raw + pad_h
        n.w_frac = max(0.40, min(0.75, w_total / col_width_min))
        n.h_frac = max(0.32, min(0.85, h_total / 1.25))
        return w_total, h_total

    # ── coordinate helpers ────────────────────────────────────────
    def _col_center_x(self, col: float) -> float:
        """Resolve a (possibly fractional) col index → x center in inches (within content area).

        Fractional col supported via linear interpolation between adjacent integer columns.
        Negative col supported (loop-back retour via left margin).
        """
        if not self.col_widths_in:
            return col * self.spec.col_width + self.spec.col_width / 2
        if col < 0:
            return col * self.col_widths_in[0] + self.col_widths_in[0] / 2
        c_int = int(math.floor(col))
        c_frac = col - c_int
        if c_int >= len(self.col_widths_in):
            # Past last column → extrapolate using last column width
            last_left = self.col_left_in[-1]
            last_w = self.col_widths_in[-1]
            return last_left + (col - (len(self.col_widths_in) - 1)) * last_w + last_w / 2
        cur_left = self.col_left_in[c_int]
        cur_w = self.col_widths_in[c_int]
        if c_frac < 1e-6:
            return cur_left + cur_w / 2
        # Interpolate center between this column center and next column center
        cur_center = cur_left + cur_w / 2
        if c_int + 1 < len(self.col_widths_in):
            nxt_center = self.col_left_in[c_int + 1] + self.col_widths_in[c_int + 1] / 2
        else:
            nxt_center = cur_center + cur_w
        return cur_center + (nxt_center - cur_center) * c_frac

    def _row_center_y(self, row: float) -> float:
        """Resolve a (possibly fractional) row → y center in inches, top-anchored."""
        if not self.row_heights_in:
            return self.content_top - (row * self.spec.row_height + self.spec.row_height / 2)
        if row < 0:
            return self.content_top - (row * self.row_heights_in[0] + self.row_heights_in[0] / 2)
        r_int = int(math.floor(row))
        r_frac = row - r_int
        if r_int >= len(self.row_heights_in):
            last_top = self.row_top_in[-1]
            last_h = self.row_heights_in[-1]
            offset = last_top + (row - (len(self.row_heights_in) - 1)) * last_h + last_h / 2
            return self.content_top - offset
        cur_top = self.row_top_in[r_int]
        cur_h = self.row_heights_in[r_int]
        if r_frac < 1e-6:
            return self.content_top - (cur_top + cur_h / 2)
        cur_center_off = cur_top + cur_h / 2
        if r_int + 1 < len(self.row_heights_in):
            nxt_center_off = self.row_top_in[r_int + 1] + self.row_heights_in[r_int + 1] / 2
        else:
            nxt_center_off = cur_center_off + cur_h
        offset = cur_center_off + (nxt_center_off - cur_center_off) * r_frac
        return self.content_top - offset

    def to_xy(self, col: float, row: float):
        x = self.spec.margin + self.left_extra + self._col_center_x(float(col))
        y = self._row_center_y(float(row))
        return x, y

    def _col_width_at(self, col: float) -> float:
        if not self.col_widths_in:
            return self.spec.col_width
        c_int = int(round(float(col)))
        if 0 <= c_int < len(self.col_widths_in):
            return self.col_widths_in[c_int]
        return self.col_widths_in[-1] if self.col_widths_in else self.spec.col_width

    def _row_height_at(self, row: float) -> float:
        if not self.row_heights_in:
            return self.spec.row_height
        r_int = int(round(float(row)))
        if 0 <= r_int < len(self.row_heights_in):
            return self.row_heights_in[r_int]
        return self.row_heights_in[-1] if self.row_heights_in else self.spec.row_height

    def node_bounds(self, nid: str):
        n = self.nid[nid]
        cx, cy = self.to_xy(n.col, n.row)
        # Use measured bbox+padding when available (auto_size path)
        meas = self._measured.get(n.id)
        if meas is not None and not self.spec.legacy_uniform_grid:
            w, h = meas
        else:
            w = n.w_frac * self._col_width_at(n.col)
            h = n.h_frac * self._row_height_at(n.row)
        # Force perfect circle (GAP 3)
        if n.shape == "circle":
            d = min(w, h)
            w = h = d
        # Clamp to its swimlane horizontal bounds (v4): avoid lane-bleed.
        if self.spec.swimlanes and self.n_lanes > 0:
            lane_idx = int(round(float(n.col)))
            if 0 <= lane_idx < self.n_lanes and lane_idx < len(self.col_widths_in):
                lane_left_abs = self.spec.margin + self.left_extra + self.col_left_in[lane_idx]
                lane_w = self.col_widths_in[lane_idx]
                lane_right_abs = lane_left_abs + lane_w
                # Shrink width if necessary
                max_w = lane_w - 0.20  # 0.10" padding each side
                if w > max_w:
                    w = max_w
                # Clamp center horizontally
                half = w / 2
                cx = max(lane_left_abs + half + 0.05, min(lane_right_abs - half - 0.05, cx))
        return cx, cy, w, h

    def connection_pt(self, nid: str, direction: str):
        cx, cy, w, h = self.node_bounds(nid)
        n = self.nid[nid]
        if n.shape == "diamond":
            pts = {"top": (cx, cy + h/2), "bottom": (cx, cy - h/2),
                   "left": (cx - w/2, cy), "right": (cx + w/2, cy)}
        elif n.shape == "parallelogram":
            sk = w * 0.12
            pts = {"top": (cx + sk/2, cy + h/2), "bottom": (cx - sk/2, cy - h/2),
                   "left": (cx - w/2 - sk/2, cy), "right": (cx + w/2 + sk/2, cy)}
        elif n.shape == "circle":
            r = min(w, h) / 2
            pts = {"top": (cx, cy + r), "bottom": (cx, cy - r),
                   "left": (cx - r, cy), "right": (cx + r, cy)}
        else:
            pts = {"top": (cx, cy + h/2), "bottom": (cx, cy - h/2),
                   "left": (cx - w/2, cy), "right": (cx + w/2, cy)}
        return pts.get(direction, (cx, cy))

    def auto_dirs(self, src_id: str, dst_id: str):
        sn, dn = self.nid[src_id], self.nid[dst_id]
        dx = dn.col - sn.col
        dy = dn.row - sn.row
        if abs(dy) >= abs(dx):
            return ("bottom" if dy >= 0 else "top",
                    "top"    if dy >= 0 else "bottom")
        return ("right" if dx >= 0 else "left",
                "left"  if dx >= 0 else "right")

    # ── main render ────────────────────────────────────────────────
    def render(self) -> str:
        os.makedirs(
            os.path.dirname(self.spec.output_path) if os.path.dirname(self.spec.output_path) else ".",
            exist_ok=True,
        )
        with _MPL_LOCK:
            fig, ax = self._make_figure()
            self._draw_all(ax)
            fig.savefig(self.spec.output_path, dpi=self.spec.dpi,
                        bbox_inches="tight", facecolor=self.spec.bg_color, edgecolor="none")
            plt.close(fig)
        return self.spec.output_path

    def render_to_bytes(self) -> bytes:
        with _MPL_LOCK:
            fig, ax = self._make_figure()
            self._draw_all(ax)
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=self.spec.dpi,
                        bbox_inches="tight", facecolor=self.spec.bg_color, edgecolor="none")
            plt.close(fig)
            buf.seek(0)
            return buf.read()

    def _make_figure(self):
        fig, ax = plt.subplots(figsize=(self.fw, self.fh))
        ax.set_xlim(0, self.fw)
        ax.set_ylim(0, self.fh)
        ax.set_aspect("equal")
        ax.axis("off")
        fig.patch.set_facecolor(self.spec.bg_color)
        return fig, ax

    def _draw_all(self, ax) -> None:
        spec = self.spec
        if spec.title:
            self._draw_title(ax)
        if spec.show_actor_zones and not spec.swimlanes:
            self._draw_actor_zones(ax)
        if spec.swimlanes:
            self._draw_swimlanes(ax)
        for edge in spec.edges:
            self._draw_edge(ax, edge)
        for node in spec.nodes:
            self._draw_node(ax, node)
        if spec.outer_border:
            self._draw_outer_border(ax)

    # ── title ──────────────────────────────────────────────────────
    def _draw_title(self, ax):
        spec = self.spec
        x0 = spec.margin
        y0 = self.title_bottom
        w  = self.fw - 2 * spec.margin
        h  = self.ttl_h
        ax.add_patch(Rectangle((x0, y0), w, h,
                               facecolor="#FFFFFF", edgecolor="#000000",
                               linewidth=spec.stroke_width, zorder=1))
        ax.text(x0 + w/2, y0 + h/2, spec.title,
                ha="center", va="center", fontsize=10, fontweight="bold",
                color="#000000", zorder=2)

    # ── outer border (GAP 14) ──────────────────────────────────────
    def _draw_outer_border(self, ax):
        spec = self.spec
        x0 = spec.margin
        y0 = self.content_bottom
        w  = self.fw - 2 * spec.margin
        # Cover content + swimlane header + title (if present)
        h  = (self.title_top if spec.title else self.header_top) - y0
        ax.add_patch(Rectangle((x0, y0), w, h,
                               facecolor="none", edgecolor="#000000",
                               linewidth=spec.stroke_width * 1.4, zorder=10))

    # ── swimlanes (GAP 8: vertical text) ───────────────────────────
    def _draw_swimlanes(self, ax):
        spec = self.spec
        n_lanes = self.n_lanes
        # Per-lane widths (dynamic since v4)
        lane_widths = [self.col_widths_in[i] if i < len(self.col_widths_in) else spec.col_width
                       for i in range(n_lanes)]
        lane_lefts_rel = [self.col_left_in[i] if i < len(self.col_left_in) else i * spec.col_width
                          for i in range(n_lanes)]
        total_w = sum(lane_widths)
        total_h = (self.content_top - self.content_bottom) + self.sl_h
        x0 = spec.margin + self.left_extra
        y0 = self.content_bottom

        ax.add_patch(Rectangle((x0, y0), total_w, total_h,
                               facecolor="#FFFFFF", edgecolor="#000000",
                               linewidth=spec.stroke_width, zorder=0))

        for lane in spec.swimlanes:
            if lane.col >= n_lanes:
                continue
            lx = x0 + lane_lefts_rel[lane.col]
            lw = lane_widths[lane.col]
            hy = self.header_bottom
            hh = self.sl_h
            ax.add_patch(Rectangle((lx, hy), lw, hh,
                                   facecolor=lane.fill, edgecolor="#000000",
                                   linewidth=spec.stroke_width * 0.9, zorder=1))
            raw = lane.label.replace("\\n", "\n")
            rotation = 90 if lane.text_orientation == "vertical" else 0
            ax.text(lx + lw/2, hy + hh/2, raw,
                    ha="center", va="center", fontsize=7.5, fontweight="bold",
                    color=lane.text_color, multialignment="center",
                    rotation=rotation, zorder=2, linespacing=1.3)
            if lane.col < n_lanes - 1:
                ax.plot([lx + lw, lx + lw],
                        [y0, self.header_top],
                        color="#000000", linewidth=spec.stroke_width * 0.8, zorder=1)

    # ── actor zones (GAP 11) ──────────────────────────────────────
    def _draw_actor_zones(self, ax):
        """Light gray horizontal bands behind node rows when no swimlanes."""
        spec = self.spec
        # group nodes by integer row
        rows_used = sorted({int(round(n.row)) for n in spec.nodes})
        for i, r in enumerate(rows_used):
            if i % 2 == 0:
                continue
            x0 = spec.margin
            y_center = self.content_top - (r * spec.row_height + spec.row_height / 2)
            y0 = y_center - spec.row_height / 2
            w  = self.fw - 2 * spec.margin
            ax.add_patch(Rectangle((x0, y0), w, spec.row_height,
                                   facecolor="#F5F5F5", edgecolor="none", zorder=0))

    # ═════════════════════════════════════════════════════════════
    # NODES
    # ═════════════════════════════════════════════════════════════
    def _draw_node(self, ax, n: NodeSpec):
        cx, cy, w, h = self.node_bounds(n.id)
        label = n.label.replace("\\n", "\n")
        fs    = n.font_size
        fw    = "bold" if n.bold else "normal"
        spec  = self.spec
        kw    = dict(facecolor=n.fill, edgecolor=n.stroke,
                     linewidth=spec.stroke_width * 0.95, zorder=3)

        # ─ shape rendering ─
        if n.shape == "rect":
            ax.add_patch(FancyBboxPatch((cx - w/2, cy - h/2), w, h,
                                        boxstyle="round,pad=0.04", **kw))

        elif n.shape == "diamond":
            pts = np.array([[cx, cy + h/2], [cx + w/2, cy],
                            [cx, cy - h/2], [cx - w/2, cy]])
            ax.add_patch(Polygon(pts, **kw))

        elif n.shape == "oval":
            ax.add_patch(Ellipse((cx, cy), w, h, **kw))

        elif n.shape == "circle":
            r = min(w, h) / 2
            ax.add_patch(Circle((cx, cy), r, **kw))

        elif n.shape == "parallelogram":
            sk  = w * 0.12
            pts = np.array([[cx - w/2 + sk, cy + h/2],
                            [cx + w/2 + sk, cy + h/2],
                            [cx + w/2 - sk, cy - h/2],
                            [cx - w/2 - sk, cy - h/2]])
            ax.add_patch(Polygon(pts, **kw))

        elif n.shape == "pentagon":
            pts = np.array([[cx - w/2, cy + h/2],
                            [cx + w/4, cy + h/2],
                            [cx + w/2, cy],
                            [cx + w/4, cy - h/2],
                            [cx - w/2, cy - h/2]])
            ax.add_patch(Polygon(pts, **kw))

        elif n.shape == "pentagon_left":
            pts = np.array([[cx + w/2, cy + h/2],
                            [cx - w/4, cy + h/2],
                            [cx - w/2, cy],
                            [cx - w/4, cy - h/2],
                            [cx + w/2, cy - h/2]])
            ax.add_patch(Polygon(pts, **kw))

        elif n.shape == "process":
            ax.add_patch(Rectangle((cx - w/2, cy - h/2), w, h, **kw))
            bar_offset = w * 0.12
            for bx in (cx - w/2 + bar_offset, cx + w/2 - bar_offset):
                ax.plot([bx, bx], [cy - h/2, cy + h/2],
                        color=n.stroke, linewidth=spec.stroke_width * 0.8, zorder=4)

        elif n.shape == "subprocess":  # GAP 13: rect with proper inner border
            ax.add_patch(Rectangle((cx - w/2, cy - h/2), w, h, **kw))
            inset = min(w, h) * 0.06
            ax.add_patch(Rectangle((cx - w/2 + inset, cy - h/2 + inset),
                                   w - 2 * inset, h - 2 * inset,
                                   facecolor="none", edgecolor=n.stroke,
                                   linewidth=spec.stroke_width * 0.7, zorder=4))

        else:  # default to rect
            ax.add_patch(FancyBboxPatch((cx - w/2, cy - h/2), w, h,
                                        boxstyle="round,pad=0.04", **kw))

        # ─ actor_above (GAP 4): floating label ABOVE the box ─
        if n.actor_above and n.actor:
            ax.text(cx, cy + h/2 + 0.15, n.actor,
                    ha="center", va="bottom",
                    fontsize=max(6.0, fs - 1.5), fontstyle="italic",
                    color="#333333", zorder=5)

        # ─ inner-actor sub-label (GAP 1) ─
        if n.actor and not n.actor_above:
            actor_y = cy + h/2 - h * 0.22
            ax.text(cx, actor_y, n.actor,
                    ha="center", va="center",
                    fontsize=max(5.5, fs - 2),
                    fontstyle="italic",
                    color=n.text_color,
                    zorder=5)
            label_y = cy - h * 0.10
        else:
            label_y = cy

        # ─ main label (with optional bold for circle "step number") ─
        ax.text(cx, label_y, label,
                ha="center", va="center",
                fontsize=fs if n.shape != "circle" else fs + 1.5,
                fontweight="bold" if (n.shape == "circle" or n.bold) else fw,
                color=n.text_color, multialignment="center",
                zorder=5, linespacing=1.25)

    # ═════════════════════════════════════════════════════════════
    # EDGES — ROUTING + LABEL POSITIONING
    # ═════════════════════════════════════════════════════════════
    def _segment_crosses_node(self, p_a, p_b, exclude_ids: set[str]) -> Optional[str]:
        """Return id of any node the segment p_a→p_b passes through (excluding src/dst)."""
        ax_, ay_ = p_a
        bx_, by_ = p_b
        for nid, n in self.nid.items():
            if nid in exclude_ids:
                continue
            cx, cy, w, h = self.node_bounds(nid)
            x0, x1 = cx - w / 2, cx + w / 2
            y0, y1 = cy - h / 2, cy + h / 2
            # Segment-vs-rectangle intersection (axis-aligned segments only)
            if abs(ax_ - bx_) < 1e-3:  # vertical segment
                if x0 < ax_ < x1:
                    seg_lo, seg_hi = sorted((ay_, by_))
                    if seg_hi > y0 + 0.05 and seg_lo < y1 - 0.05:
                        return nid
            elif abs(ay_ - by_) < 1e-3:  # horizontal segment
                if y0 < ay_ < y1:
                    seg_lo, seg_hi = sorted((ax_, bx_))
                    if seg_hi > x0 + 0.05 and seg_lo < x1 - 0.05:
                        return nid
        return None

    def _draw_edge(self, ax, e: EdgeSpec):
        if e.src not in self.nid or e.dst not in self.nid:
            print(f"[flowchart_tool] WARNING: unknown node in edge {e.src}→{e.dst}")
            return

        # Resolve directions
        if e.exit_dir == "auto" or e.enter_dir == "auto":
            a_exit, a_enter = self.auto_dirs(e.src, e.dst)
            exit_dir  = a_exit  if e.exit_dir  == "auto" else e.exit_dir
            enter_dir = a_enter if e.enter_dir == "auto" else e.enter_dir
        else:
            exit_dir, enter_dir = e.exit_dir, e.enter_dir

        p0 = self.connection_pt(e.src, exit_dir)
        pN = self.connection_pt(e.dst, enter_dir)

        # Build path (orthogonal from explicit via, else direct/auto)
        if e.via:
            mid_pts = [self.to_xy(v[0], v[1]) for v in e.via]
            points  = [p0] + mid_pts + [pN]
        elif e.route == "orthogonal" and exit_dir in ("top", "bottom") and enter_dir in ("top", "bottom") and abs(p0[0] - pN[0]) > 0.05:
            # Auto orthogonal: vertical-horizontal-vertical via midpoint y
            mid_y = p0[1] + (pN[1] - p0[1]) * 0.5
            points = [p0, (p0[0], mid_y), (pN[0], mid_y), pN]
        elif e.route == "orthogonal" and exit_dir in ("left", "right") and enter_dir in ("left", "right") and abs(p0[1] - pN[1]) > 0.05:
            mid_x = (p0[0] + pN[0]) / 2
            points = [p0, (mid_x, p0[1]), (mid_x, pN[1]), pN]
        elif e.route == "orthogonal" and exit_dir in ("top", "bottom") and enter_dir in ("left", "right"):
            # Vertical exit → horizontal enter: L-shape
            points = [p0, (p0[0], pN[1]), pN]
        elif e.route == "orthogonal" and exit_dir in ("left", "right") and enter_dir in ("top", "bottom"):
            # Horizontal exit → vertical enter: L-shape
            points = [p0, (pN[0], p0[1]), pN]
        else:
            points = [p0, pN]

        # ── ANTI-CROSSING (v4) : two-candidate routing
        # For each blocking segment, generate detour A (right/below) and B (left/above),
        # score them by number of remaining blockers + total path length, pick min.
        if not e.via:
            exclude = {e.src, e.dst}
            for _pass in range(8):
                # Find first crossing segment
                i_blk = -1
                blocker = None
                for i in range(len(points) - 1):
                    blk = self._segment_crosses_node(points[i], points[i + 1], exclude)
                    if blk:
                        i_blk = i
                        blocker = blk
                        break
                if i_blk == -1:
                    break
                p_a, p_b = points[i_blk], points[i_blk + 1]
                bx_, by_, bw_, bh_ = self.node_bounds(blocker)
                is_horizontal = abs(p_a[1] - p_b[1]) < 1e-3
                is_vertical   = abs(p_a[0] - p_b[0]) < 1e-3
                gap = 0.45

                def _detour(pos: str) -> list:
                    """Build a candidate point list with detour around blocker."""
                    npts = list(points[: i_blk + 1])
                    if is_horizontal:
                        dy = (by_ - bh_ / 2 - gap) if pos == "below" else (by_ + bh_ / 2 + gap)
                        npts.append((p_a[0], dy))
                        npts.append((p_b[0], dy))
                    else:  # vertical or diagonal
                        dx = (bx_ + bw_ / 2 + gap) if pos == "right" else (bx_ - bw_ / 2 - gap)
                        npts.append((dx, p_a[1]))
                        npts.append((dx, p_b[1]))
                    npts.extend(points[i_blk + 1:])
                    return npts

                if is_horizontal:
                    cand_a = _detour("below")
                    cand_b = _detour("above")
                else:
                    cand_a = _detour("right")
                    cand_b = _detour("left")

                def _score(cand: list) -> tuple[int, float]:
                    blocks = 0
                    length = 0.0
                    for k in range(len(cand) - 1):
                        if self._segment_crosses_node(cand[k], cand[k + 1], exclude):
                            blocks += 1
                        length += math.hypot(cand[k + 1][0] - cand[k][0],
                                             cand[k + 1][1] - cand[k][1])
                    return blocks, length

                sa = _score(cand_a)
                sb = _score(cand_b)
                points = cand_a if sa <= sb else cand_b

        # Lateral offset (GAP 7)
        if abs(e.offset) > 1e-6 and len(points) >= 3:
            shifted = [points[0]]
            for i in range(1, len(points) - 1):
                px, py = points[i]
                # Determine if this segment is vertical or horizontal vs neighbors
                prev = points[i - 1]
                nxt  = points[i + 1]
                dx_in  = px - prev[0]; dy_in  = py - prev[1]
                dx_out = nxt[0] - px;  dy_out = nxt[1] - py
                # Shift x for vertical segments, y for horizontal
                if abs(dx_in) < 1e-3 or abs(dx_out) < 1e-3:
                    px += e.offset
                if abs(dy_in) < 1e-3 or abs(dy_out) < 1e-3:
                    py += e.offset
                shifted.append((px, py))
            shifted.append(points[-1])
            points = shifted

        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        ls = "--" if e.style == "dashed" else "-"
        lw = self.spec.stroke_width * 0.95

        # ── arrowhead style ──
        if e.arrow_style == "filled":
            arrowstyle = "-|>"
        elif e.arrow_style == "open":
            arrowstyle = "->"
        else:  # none
            arrowstyle = "-"

        # ── corner radius (GAP 7) ──
        if e.corner_radius > 0 and len(points) >= 3:
            cr = e.corner_radius
            new_pts = [points[0]]
            for i in range(1, len(points) - 1):
                a, b, c = np.array(points[i-1]), np.array(points[i]), np.array(points[i+1])
                v1 = a - b; v2 = c - b
                d1 = np.linalg.norm(v1); d2 = np.linalg.norm(v2)
                if d1 < 1e-6 or d2 < 1e-6:
                    new_pts.append(tuple(b)); continue
                k = min(cr, d1 * 0.45, d2 * 0.45)
                p_a = tuple(b + v1 / d1 * k)
                p_c = tuple(b + v2 / d2 * k)
                new_pts.append(p_a)
                new_pts.append(tuple(b))
                new_pts.append(p_c)
            new_pts.append(points[-1])
            xs = [p[0] for p in new_pts]
            ys = [p[1] for p in new_pts]
            points = new_pts

        # Draw all but last segment as a polyline
        if len(points) > 2:
            ax.plot(xs[:-1], ys[:-1],
                    color=e.color, linewidth=lw,
                    linestyle=ls, zorder=2,
                    solid_capstyle="round", solid_joinstyle="round")

        # Final segment with arrowhead
        if e.arrow_style == "none":
            ax.plot([points[-2][0], points[-1][0]], [points[-2][1], points[-1][1]],
                    color=e.color, linewidth=lw, linestyle=ls,
                    zorder=2, solid_capstyle="round")
        else:
            ax.annotate(
                "",
                xy=points[-1], xytext=points[-2],
                xycoords="data", textcoords="data",
                arrowprops=dict(
                    arrowstyle=arrowstyle,
                    color=e.color,
                    lw=lw,
                    mutation_scale=12,
                    linestyle=ls,
                ),
                zorder=2,
            )

        # ── label (GAP 5, 6) ──
        if e.label:
            self._draw_edge_label(ax, e, points, exit_dir)

    def _label_bbox_collides(self, lx: float, ly: float,
                             label_w: float, label_h: float,
                             exclude_ids: set[str]) -> bool:
        """AABB collision check between a label rect and every non-excluded node."""
        x0, x1 = lx - label_w / 2, lx + label_w / 2
        y0, y1 = ly - label_h / 2, ly + label_h / 2
        for nid in self.nid:
            if nid in exclude_ids:
                continue
            nx, ny, nw, nh = self.node_bounds(nid)
            if x1 < nx - nw / 2 or x0 > nx + nw / 2:
                continue
            if y1 < ny - nh / 2 or y0 > ny + nh / 2:
                continue
            return True
        return False

    def _draw_edge_label(self, ax, e: EdgeSpec, points, exit_dir: str):
        """Position edge label using 4-candidate placement with AABB collision check."""
        src = self.nid[e.src]
        is_diamond_cond = src.shape == "diamond" and e.label_at == "auto"

        if is_diamond_cond:
            sx, sy = points[0]
            label_w, label_h = self._measure_text_bbox(e.label, 6.8)
            label_w += 0.20
            label_h += 0.12
            # Build 4 candidate positions ordered by preference per exit_dir.
            # Each candidate: (lx, ly, ha, va, exclude_dst_too)
            candidates: list[tuple[float, float, str, str]] = []
            if exit_dir == "bottom":
                candidates = [
                    (sx + 0.18 + label_w / 2, sy - 0.20, "center", "center"),
                    (sx - 0.18 - label_w / 2, sy - 0.20, "center", "center"),
                    (sx + 0.18 + label_w / 2, sy - 0.45, "center", "center"),
                    (sx, sy - 0.30 - label_h / 2, "center", "center"),
                ]
            elif exit_dir == "right":
                candidates = [
                    (sx + 0.30 + label_w / 2, sy + 0.18, "center", "center"),
                    (sx + 0.30 + label_w / 2, sy - 0.18, "center", "center"),
                    (sx + 0.50, sy, "center", "center"),
                    (sx + 0.25, sy + 0.25 + label_h / 2, "center", "center"),
                ]
            elif exit_dir == "left":
                candidates = [
                    (sx - 0.30 - label_w / 2, sy + 0.18, "center", "center"),
                    (sx - 0.30 - label_w / 2, sy - 0.18, "center", "center"),
                    (sx - 0.50, sy, "center", "center"),
                    (sx - 0.25, sy + 0.25 + label_h / 2, "center", "center"),
                ]
            else:  # top
                candidates = [
                    (sx + 0.18 + label_w / 2, sy + 0.20, "center", "center"),
                    (sx - 0.18 - label_w / 2, sy + 0.20, "center", "center"),
                    (sx, sy + 0.30 + label_h / 2, "center", "center"),
                    (sx + 0.18 + label_w / 2, sy + 0.45, "center", "center"),
                ]
            exclude = {e.src, e.dst}
            chosen = None
            for lx, ly, ha, va in candidates:
                if not self._label_bbox_collides(lx, ly, label_w, label_h, exclude):
                    chosen = (lx, ly, ha, va)
                    break
            if chosen is None:
                # All collide → pick the one farthest from any node center (least-bad).
                def _far(c):
                    lx, ly, _, _ = c
                    return min(((lx - self.node_bounds(nid)[0]) ** 2 +
                                (ly - self.node_bounds(nid)[1]) ** 2)
                               for nid in self.nid if nid not in exclude)
                chosen = max(candidates, key=_far)
            lx, ly, ha, va = chosen
            self._render_label(ax, lx, ly, e, ha=ha, va=va, rotation=0)
            return

        # Non-condition edge: place at midpoint of LONGEST segment, perpendicular offset
        if e.label_at == "start" and len(points) >= 2:
            seg = (points[0], points[1])
        elif e.label_at == "end" and len(points) >= 2:
            seg = (points[-2], points[-1])
        else:
            # auto/mid → longest segment
            best_len = -1.0
            best = (points[0], points[-1])
            for i in range(len(points) - 1):
                a, b = points[i], points[i + 1]
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                if L > best_len:
                    best_len = L; best = (a, b)
            seg = best

        a, b = seg
        mx = (a[0] + b[0]) / 2
        my = (a[1] + b[1]) / 2
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = max(math.hypot(dx, dy), 1e-6)
        nx, ny = -dy / L, dx / L  # unit normal
        offset = 0.15

        if e.label_side == "left":
            ox, oy = -nx * offset, -ny * offset
        elif e.label_side == "center":
            ox, oy = 0.0, 0.0
        else:  # auto / right
            ox, oy = nx * offset, ny * offset

        rotation = 0
        if e.label_rotate:
            rotation = math.degrees(math.atan2(dy, dx))
            # keep text upright
            if rotation > 90: rotation -= 180
            if rotation < -90: rotation += 180

        self._render_label(ax, mx + ox, my + oy, e,
                           ha="center", va="center", rotation=rotation)

    def _render_label(self, ax, x, y, e: EdgeSpec, ha="center", va="center", rotation=0):
        bbox = None
        if e.label_bg:
            bbox = dict(boxstyle="round,pad=0.18",
                        facecolor="white", edgecolor="none", alpha=0.92)
        ax.text(x, y, e.label,
                ha=ha, va=va,
                fontsize=6.8, color=e.color,
                rotation=rotation, zorder=6,
                bbox=bbox)


# ═════════════════════════════════════════════════════════════════════
# 3. PUBLIC API
# ═════════════════════════════════════════════════════════════════════
def _generate_flowchart(diagram_spec_json: str) -> str:
    try:
        raw  = json.loads(diagram_spec_json)
        spec = DiagramSpec(**raw)
        path = Renderer(spec).render()
        return f"OK Flowchart generated: {path}"
    except json.JSONDecodeError as ex:
        return f"ERR JSON parse: {ex}"
    except Exception as ex:
        import traceback
        return f"ERR Render: {ex}\n{traceback.format_exc()}"


def render_spec_to_bytes(spec_dict: dict) -> bytes:
    """Render DiagramSpec dict → PNG bytes. Returns b'' on error."""
    try:
        spec = DiagramSpec(**spec_dict)
        return Renderer(spec).render_to_bytes()
    except Exception as ex:
        import traceback
        print(f"[flowchart_tool] render_spec_to_bytes error: {ex}\n{traceback.format_exc()}")
        return b""


# ═════════════════════════════════════════════════════════════════════
# 4. LANGCHAIN TOOL WRAPPER
# ═════════════════════════════════════════════════════════════════════
try:
    from langchain.tools import tool as _lc_tool

    @_lc_tool
    def generate_flowchart_tool(diagram_spec_json: str) -> str:
        """
        Generate a professional Entreprise Demo-style process flowchart / swimlane PNG.

        FEATURES:
          • presets: dark|pink|blue|purple|red_hdr|orange (auto fill+stroke+text)
          • shapes: rect|diamond|oval|circle|parallelogram|pentagon|pentagon_left|process|subprocess
          • actor labels: inside node (top, italic) or above node
          • orthogonal routing with via=[[col,row],…] waypoints
          • diamond condition labels auto-placed (RULE A/B/C)
          • outer_border flag for full diagram border
          • show_actor_zones for horizontal actor bands (no swimlanes)

        EXAMPLES:

        1) Swimlane with presets + circle step number:
        {
          "title": "Process",
          "swimlanes": [
            {"label":"Actor A","col":0,"fill":"#C0415A","text_color":"#FFFFFF"}
          ],
          "nodes": [
            {"id":"n1","label":"3","shape":"circle","col":0,"row":0,"preset":"pink"},
            {"id":"n2","label":"Step","shape":"rect","col":0,"row":1,"preset":"blue"}
          ],
          "edges": [{"src":"n1","dst":"n2"}]
        }

        2) Diamond decision with auto-positioned labels:
        {"id":"dec","label":"OK?","shape":"diamond","col":1,"row":2}
        {"src":"dec","dst":"yes_node","label":"Oui"}
        {"src":"dec","dst":"no_node","label":"Non","exit_dir":"left"}

        3) Loop-back via right margin:
        {"src":"check","dst":"start","exit_dir":"right","enter_dir":"right",
         "via":[[4.5,3.0],[4.5,0.0]]}

        Returns the PNG file path.
        """
        return _generate_flowchart(diagram_spec_json)

except ImportError:
    generate_flowchart_tool = None


# ═════════════════════════════════════════════════════════════════════
# 5. EXAMPLES
# ═════════════════════════════════════════════════════════════════════
EXAMPLE_SIMPLE = {
    "title": "Procédé de formulation des demandes d'accès",
    "nodes": [
        {"id": "p1", "label": "Processus de\nformulation des\ndemandes d'accès",
         "shape": "pentagon", "col": 1.5, "row": 0, "fill": "#FFFFFF",
         "w_frac": 0.80, "h_frac": 0.55},
        {"id": "c1", "label": "Circuit de validation\nde l'accès à\nl'application",
         "shape": "diamond", "col": 1.5, "row": 1.3, "fill": "#FFFFFF",
         "w_frac": 0.82, "h_frac": 0.75},
        {"id": "a1", "label": "Administrateurs droit d'accès\nTraitement de la demande",
         "shape": "rect", "col": 1.5, "row": 2.7, "fill": "#FFFFFF",
         "w_frac": 0.85, "h_frac": 0.55},
        {"id": "p2", "label": "Processus de\nCommunication du\ncompte aux\nUtilisateurs",
         "shape": "pentagon_left", "col": 1.5, "row": 4.0, "fill": "#FFFFFF",
         "w_frac": 0.80, "h_frac": 0.70},
    ],
    "edges": [
        {"src": "p1", "dst": "c1"},
        {"src": "c1", "dst": "a1"},
        {"src": "a1", "dst": "p2"},
    ],
    "output_path": "/tmp/fc_simple.png",
    "col_width": 3.0, "row_height": 1.4, "dpi": 150,
}

# Image 2 style — 2-column colored swimlane with circle node
EXAMPLE_IMAGE2 = {
    "title": "",
    "swimlanes": [
        {"label": "GPP ou CP (1)\nconcerné", "col": 0,
         "fill": "#4472C4", "text_color": "#FFFFFF"},
        {"label": "Utilisateur clé et autres\nutilisateurs ayant suivi le projet",
         "col": 1, "fill": "#C0415A", "text_color": "#FFFFFF"},
    ],
    "nodes": [
        {"id": "n3",    "label": "3", "shape": "circle", "col": 1, "row": 0,
         "fill": "#F4C7D0", "w_frac": 0.25, "h_frac": 0.35},
        {"id": "cpv",   "label": "Consultation du PV\nde recette",
         "shape": "rect", "col": 1, "row": 0.9, "preset": "pink", "w_frac": 0.80},
        {"id": "ok",    "label": "OK?", "shape": "diamond", "col": 1, "row": 2.0,
         "fill": "#FFFFFF", "w_frac": 0.55, "h_frac": 0.65},
        {"id": "avis",  "label": "Avis explicatif",
         "shape": "rect", "col": 0, "row": 2.0, "preset": "blue", "w_frac": 0.80},
        {"id": "etab",  "label": "Etablissement\nd'une nouvelle\ndemande",
         "shape": "rect", "col": 1, "row": 3.2, "preset": "pink", "w_frac": 0.80},
        {"id": "trait", "label": "Traitement d'une\ndemande\nutilisateur",
         "shape": "rect", "col": 1, "row": 4.4, "preset": "blue", "w_frac": 0.80},
        {"id": "val",   "label": "Validation du\nPV de recette",
         "shape": "rect", "col": 0, "row": 5.5, "preset": "blue", "w_frac": 0.80},
        {"id": "fin",   "label": "Fin", "shape": "oval", "col": 0, "row": 6.5,
         "preset": "blue", "w_frac": 0.40, "h_frac": 0.40},
    ],
    "edges": [
        {"src": "n3",    "dst": "cpv"},
        {"src": "cpv",   "dst": "ok"},
        {"src": "ok",    "dst": "avis", "label": "N", "label_at": "start",
         "exit_dir": "left",  "enter_dir": "right"},
        {"src": "ok",    "dst": "etab", "label": "O", "label_at": "start"},
        {"src": "etab",  "dst": "trait"},
        {"src": "trait", "dst": "val",  "label": "WF",
         "exit_dir": "left", "enter_dir": "right"},
        {"src": "val",   "dst": "fin"},
        {"src": "avis",  "dst": "etab", "exit_dir": "bottom", "enter_dir": "left",
         "via": [[0.0, 3.7]]},
    ],
    "output_path": "/tmp/fc_image2.png",
    "col_width": 2.8, "row_height": 1.1, "dpi": 150,
}

# Image 4 style — no swimlane, actor sub-labels, dark nodes, subprocess
EXAMPLE_IMAGE4 = {
    "title": "",
    "swimlanes": [],
    "nodes": [
        {"id": "recv",   "label": "Réception de\nl'interaction",
         "shape": "rect", "col": 1.5, "row": 0, "actor": "Service Desk",
         "preset": "dark", "w_frac": 0.55},
        {"id": "new_i",  "label": "Nouvelle\nInteraction?", "shape": "diamond",
         "col": 1.5, "row": 1.2, "fill": "#FFFFFF", "w_frac": 0.65, "h_frac": 0.68},
        {"id": "relance","label": "Communiquer l'état\nd'avancement",
         "shape": "rect", "col": 2.8, "row": 0.0, "actor": "Service Desk",
         "fill": "#FFFFFF", "stroke": "#CC0000", "w_frac": 0.75},
        {"id": "compl",  "label": "Compléter les\ninformations\nmanquantes",
         "shape": "rect", "col": 0.2, "row": 0.5, "actor": "Service Desk",
         "fill": "#FFFFFF", "stroke": "#CC0000", "w_frac": 0.72},
        {"id": "enreg",  "label": "Enregistrement de\nl'Interaction",
         "shape": "rect", "col": 1.5, "row": 2.4, "actor": "Service Desk",
         "preset": "dark", "w_frac": 0.55},
        {"id": "gest_c", "label": "Gestion des\nconfigurations",
         "shape": "subprocess", "col": 2.8, "row": 2.4,
         "fill": "#2C2C2C", "stroke": "#000000", "text_color": "#FFFFFF", "w_frac": 0.65},
        {"id": "dmq",    "label": "Données\nManquantes?", "shape": "diamond",
         "col": 1.5, "row": 3.7, "fill": "#FFFFFF", "w_frac": 0.60, "h_frac": 0.65},
        {"id": "susp",   "label": "Suspension de\nl'interaction",
         "shape": "rect", "col": 0.2, "row": 3.7, "actor": "Service Desk",
         "fill": "#FFFFFF", "stroke": "#CC0000", "w_frac": 0.72},
        {"id": "valid",  "label": "Interaction valide?", "shape": "diamond",
         "col": 1.5, "row": 5.0, "fill": "#FFFFFF", "w_frac": 0.60, "h_frac": 0.65},
        {"id": "qual",   "label": "Qualification de\nl'Interaction",
         "shape": "rect", "col": 1.5, "row": 6.2, "actor": "Service Desk",
         "preset": "dark", "w_frac": 0.55},
        {"id": "gest_i", "label": "Gestion des\nincidents",
         "shape": "subprocess", "col": 0.2, "row": 6.2,
         "fill": "#2C2C2C", "stroke": "#000000", "text_color": "#FFFFFF", "w_frac": 0.65},
        {"id": "trait",  "label": "Traitement de\nl'Interaction",
         "shape": "rect", "col": 1.5, "row": 7.5, "actor": "Service Desk | Intervenant",
         "preset": "dark", "w_frac": 0.55},
        {"id": "verif",  "label": "Vérifier le\ntraitement de\nl'interaction",
         "shape": "rect", "col": 1.5, "row": 8.8, "actor": "Utilisateur",
         "fill": "#FFFFFF", "stroke": "#CC0000", "w_frac": 0.55},
        {"id": "traitee","label": "Interaction\ntraitée?", "shape": "diamond",
         "col": 1.5, "row": 10.0, "fill": "#FFFFFF", "w_frac": 0.60, "h_frac": 0.65},
        {"id": "sat",    "label": "Remplir la fiche\nde satisfaction",
         "shape": "rect", "col": 1.5, "row": 11.2, "actor": "Utilisateur",
         "fill": "#FFFFFF", "stroke": "#CC0000", "w_frac": 0.55},
        {"id": "clot",   "label": "Clôturer l'Interaction",
         "shape": "rect", "col": 1.5, "row": 12.4, "actor": "Service Desk",
         "preset": "dark", "w_frac": 0.55},
    ],
    "edges": [
        {"src": "recv",   "dst": "new_i"},
        {"src": "new_i",  "dst": "relance", "label": "Oui", "label_at": "start",
         "exit_dir": "right", "enter_dir": "top", "color": "#CC0000"},
        {"src": "new_i",  "dst": "compl",   "label": "Relance", "label_at": "mid",
         "exit_dir": "left", "enter_dir": "top", "color": "#CC0000"},
        {"src": "new_i",  "dst": "enreg",   "color": "#CC0000"},
        {"src": "compl",  "dst": "enreg",   "exit_dir": "bottom", "enter_dir": "left",
         "via": [[0.2, 2.4]], "color": "#CC0000"},
        {"src": "enreg",  "dst": "gest_c",  "exit_dir": "right", "enter_dir": "left",
         "color": "#CC0000"},
        {"src": "enreg",  "dst": "dmq",     "color": "#CC0000"},
        {"src": "dmq",    "dst": "susp",    "label": "Oui", "label_at": "start",
         "exit_dir": "left", "enter_dir": "right", "color": "#CC0000"},
        {"src": "dmq",    "dst": "valid",   "label": "Non", "label_at": "start",
         "color": "#CC0000"},
        {"src": "valid",  "dst": "qual",    "label": "Oui", "label_at": "start",
         "color": "#CC0000"},
        {"src": "valid",  "dst": "recv",    "label": "Non", "exit_dir": "right",
         "enter_dir": "right", "via": [[3.2, 5.0], [3.2, 0.0]], "color": "#CC0000"},
        {"src": "qual",   "dst": "gest_i",  "label": "Incident", "label_at": "start",
         "exit_dir": "left", "enter_dir": "right", "color": "#CC0000"},
        {"src": "qual",   "dst": "trait",   "label": "Demande de support",
         "label_at": "mid", "color": "#CC0000"},
        {"src": "trait",  "dst": "verif",   "color": "#CC0000"},
        {"src": "verif",  "dst": "traitee", "color": "#CC0000"},
        {"src": "traitee","dst": "sat",     "label": "Oui", "label_at": "start",
         "color": "#CC0000"},
        {"src": "traitee","dst": "verif",   "label": "Non", "label_at": "start",
         "exit_dir": "right", "enter_dir": "right",
         "via": [[3.0, 10.0], [3.0, 8.8]], "color": "#CC0000"},
        {"src": "sat",    "dst": "clot",    "color": "#CC0000"},
    ],
    "output_path": "/tmp/fc_image4.png",
    "col_width": 2.6, "row_height": 1.1, "dpi": 150,
    "outer_border": False,
}


# ═════════════════════════════════════════════════════════════════════
# 6. CLI / TEST
# ═════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=== Test 1: Simple flowchart ===")
    print(_generate_flowchart(json.dumps(EXAMPLE_SIMPLE)))

    print("=== Test 2: Image 2 style (2-col swimlane + circle) ===")
    print(_generate_flowchart(json.dumps(EXAMPLE_IMAGE2)))

    print("=== Test 3: Image 4 style (no swimlane, actor sub-labels, dark nodes) ===")
    print(_generate_flowchart(json.dumps(EXAMPLE_IMAGE4)))
