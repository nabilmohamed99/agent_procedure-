"""
flowchart_renderer.py — Professional flowchart renderer for Entreprise Demo.

Produces:
  • SVG string (vector, editable in Inkscape / draw.io, downloadable)
  • PNG bytes  (for Streamlit display and DOCX embedding)

Input diagram format:
  {
    "title": "Titre du workflow",
    "nodes": [{"id": str, "type": "start|process|decision|end|connector", "label": "Ligne1\\nLigne2"}],
    "edges": [{"from": str, "to": str, "label": "Oui|Non|<vide>"}]
  }

Public API:
  render_svg(diagram_data)           → str (SVG)
  render_png(diagram_data)           → bytes (PNG)
  render_diagram(diagram_data)       → (svg_str, png_bytes)
"""

from __future__ import annotations
import io
from collections import deque
from xml.sax.saxutils import escape as _xml_esc

# ── Design constants ───────────────────────────────────────────────────────
ORANGE      = "#FF7900"
DARK        = "#595959"
WHITE       = "#FFFFFF"
TEXT_DARK   = "#333333"
LBL_ORANGE  = "#FF6600"
LIGHT_FILL  = "#FFF3E0"   # decision diamond fill
FONT        = "Arial Narrow, Arial, Helvetica, sans-serif"

# Column x-positions (px) — supports col -1, 0, 1, 2
# Increased spacing (210 → 230px) to avoid horizontal overlap of wide nodes
SVG_COL_X   = {-1: 90, 0: 320, 1: 550, 2: 780}
SVG_COL_GAP = 230       # gap between adjacent columns (px)
SVG_RANK_H  = 150       # vertical step per rank (px) — increased for breathing room
SVG_TOP_Y   = 70        # y of rank-0 node centre (below title bar, px)
SVG_MARGIN  = 24

# Matplotlib column x-positions (layout units)
MPL_COL_X  = {-1: 0.0, 0: 4.5, 1: 9.5, 2: 14.5}
MPL_Y_STEP = 3.0    # vertical step per rank (layout units) — increased

# Node half-sizes — SVG (px) and MPL (layout units)
_SVG_HW = {
    "process":   (90, 34),
    "decision":  (98, 55),
    "start":     (84, 30),
    "end":       (84, 30),
    "connector": (22, 22),
}
_MPL_HW = {
    "process":   (2.2, 0.62),
    "decision":  (2.0, 0.88),
    "start":     (1.6, 0.50),
    "end":       (1.6, 0.50),
    "connector": (0.45, 0.45),
}


def _svg_hw(ntype: str) -> tuple:
    return _SVG_HW.get(ntype, _SVG_HW["process"])


def _mpl_hw(ntype: str) -> tuple:
    return _MPL_HW.get(ntype, _MPL_HW["process"])


# ── Advanced layout algorithm (supports multi-column: -1, 0, 1, 2) ────────
def _compute_layout(nodes: list, edges: list) -> tuple:
    """
    Topological-sort + DP longest-path rank + multi-column assignment.

    Columns:
      -1 = far-left branch
       0 = main path (Oui / unlabelled)
       1 = right branch (Non)
       2 = far-right branch

    3-way decision nodes get their targets pre-assigned via forced_col
    so they spread evenly: [-1, 0, 1] or [0, 1, 2].

    Returns (rank, col, back_edges):
      rank       : {node_id: int}
      col        : {node_id: int}  (-1 / 0 / 1 / 2)
      back_edges : set of (src, dst) tuples
    """
    node_ids = [n["id"] for n in nodes]
    node_map = {n["id"]: n for n in nodes}

    succ: dict = {nid: [] for nid in node_ids}
    pred: dict = {nid: [] for nid in node_ids}
    for e in edges:
        s, t, lbl = e.get("from", ""), e.get("to", ""), e.get("label", "")
        if s in succ and t in pred:
            succ[s].append((t, lbl))
            pred[t].append((s, lbl))

    # Find start node (fewest predecessors)
    start = next((n["id"] for n in nodes if n.get("type") == "start"), None)
    if start is None and node_ids:
        start = min(node_ids, key=lambda nid: len(pred[nid]))

    # Detect back-edges via DFS
    back_edges: set = set()
    color = {nid: 0 for nid in node_ids}

    def _dfs(u):
        color[u] = 1
        for v, _ in succ.get(u, []):
            if color.get(v) == 1:
                back_edges.add((u, v))
            elif color.get(v) == 0:
                _dfs(v)
        color[u] = 2

    if start:
        _dfs(start)
    for nid in node_ids:
        if color.get(nid) == 0:
            _dfs(nid)

    # Kahn topological sort (ignoring back-edges)
    in_deg = {nid: 0 for nid in node_ids}
    for e in edges:
        s, t = e.get("from", ""), e.get("to", "")
        if s in in_deg and t in in_deg and (s, t) not in back_edges:
            in_deg[t] += 1

    topo: list = []
    q = deque(nid for nid in in_deg if in_deg[nid] == 0)
    while q:
        u = q.popleft()
        topo.append(u)
        for v, _ in succ.get(u, []):
            if (u, v) not in back_edges:
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)

    # DP longest-path rank
    rank = {nid: 0 for nid in node_ids}
    for u in topo:
        for v, _ in succ.get(u, []):
            if (u, v) not in back_edges:
                rank[v] = max(rank[v], rank[u] + 1)

    # Pre-pass: handle multi-branch decisions (3+ outgoing edges)
    forced_col: dict = {}
    for nid in topo:
        if node_map.get(nid, {}).get("type") != "decision":
            continue
        out = [(v, lbl) for v, lbl in succ.get(nid, []) if (nid, v) not in back_edges]
        if len(out) < 3:
            continue
        # Main branch = Oui / unlabelled / middle
        main_idx = next(
            (i for i, (_, lbl) in enumerate(out)
             if "oui" in lbl.lower() or lbl.strip() == ""),
            len(out) // 2,
        )
        for i, (v, _) in enumerate(out):
            forced_col[v] = i - main_idx   # e.g. -1, 0, 1 for 3-way

    # Column assignment
    col = {nid: 0 for nid in node_ids}
    ordered_ids = sorted(rank, key=lambda nid: rank[nid])
    for nid in ordered_ids:
        if nid in forced_col:
            col[nid] = forced_col[nid]
            continue

        parents = [(s, lbl) for s, lbl in pred.get(nid, []) if (s, nid) not in back_edges]
        if not parents:
            col[nid] = 0
            continue

        parent_cols = [col.get(s, 0) for s, _ in parents]

        # Convergence: parents from multiple different columns → back to col 0
        if len(parents) > 1 and len(set(parent_cols)) > 1:
            col[nid] = 0
            continue

        # If any col-0 parent sends a non-"Non" edge → main path
        non_branch = any(
            col.get(s, 0) == 0 and not lbl.lower().startswith("non")
            for s, lbl in parents
            if (s, nid) not in back_edges
        )
        if non_branch or (len(parents) > 1 and 0 in parent_cols):
            col[nid] = 0
        else:
            for s, lbl in parents:
                ll = lbl.lower()
                pc = col.get(s, 0)
                if ll.startswith("non") and pc == 0:
                    col[nid] = 1
                elif ll.startswith("non") and pc == 1:
                    col[nid] = 2
                elif "prépayé" in ll or "left" in ll:
                    col[nid] = -1
                elif pc != 0:
                    col[nid] = pc
                else:
                    col[nid] = 0
                break

    # ── Resolve vertical collisions within each column ────────────────────
    # If two nodes share the same (rank, col), bump the lower one down.
    from collections import defaultdict
    col_nodes_map: dict = defaultdict(list)
    for nid in node_ids:
        col_nodes_map[col[nid]].append(nid)

    for nids_in_col in col_nodes_map.values():
        nids_sorted = sorted(nids_in_col, key=lambda n: rank[n])
        for i in range(1, len(nids_sorted)):
            prev = nids_sorted[i - 1]
            curr = nids_sorted[i]
            if rank[curr] <= rank[prev]:
                rank[curr] = rank[prev] + 1

    # ── Resolve cross-column rank collisions ──────────────────────────────
    # Nodes in different columns at the same rank can cause horizontal arrow
    # crossings. Ensure that branch nodes (col != 0) that share a rank with
    # a main-path node are pushed one step further down so their horizontal
    # exit arrows don't overlap with the main-path node body.
    changed = True
    passes = 0
    while changed and passes < 10:
        changed = False
        passes += 1
        rank_to_nodes: dict = defaultdict(list)
        for nid in node_ids:
            rank_to_nodes[rank[nid]].append(nid)
        for r, nids_at_rank in rank_to_nodes.items():
            if len(nids_at_rank) < 2:
                continue
            cols_at_rank = {nid: col[nid] for nid in nids_at_rank}
            # If a decision node and its branch target share the same rank,
            # push the branch target down by 1
            for nid in nids_at_rank:
                if node_map.get(nid, {}).get("type") == "decision":
                    for v, lbl in succ.get(nid, []):
                        if (nid, v) not in back_edges and rank.get(v) == r:
                            rank[v] = r + 1
                            changed = True

    return rank, col, back_edges


# ═══════════════════════════════════════════════════════════════════════════
# SVG RENDERER
# ═══════════════════════════════════════════════════════════════════════════

def _svg_multiline_text(x, y, label, fill=TEXT_DARK, size=11, bold=False):
    """SVG <text> with <tspan> for each line, vertically centred on y."""
    lines = label.replace("\\n", "\n").split("\n")
    n = len(lines)
    lh = size * 1.35
    dy0 = -(n - 1) * lh / 2
    fw = "bold" if bold else "normal"

    parts = [
        f'<text x="{x}" y="{y}" text-anchor="middle" '
        f'font-family="{FONT}" font-size="{size}" font-weight="{fw}" '
        f'fill="{fill}" dominant-baseline="central">'
    ]
    for i, line in enumerate(lines):
        dy = dy0 + i * lh
        parts.append(f'  <tspan x="{x}" dy="{dy:.1f}">{_xml_esc(line)}</tspan>')
    parts.append("</text>")
    return "\n".join(parts)


def _svg_node(x, y, label, ntype):
    """SVG elements for one flowchart node."""
    hw, hh = _svg_hw(ntype)
    parts = []

    if ntype == "decision":
        pts = f"{x},{y-hh} {x+hw},{y} {x},{y+hh} {x-hw},{y}"
        parts.append(
            f'<polygon points="{pts}" fill="{LIGHT_FILL}" '
            f'stroke="{ORANGE}" stroke-width="2" stroke-linejoin="round"/>'
        )
        parts.append(_svg_multiline_text(x, y, label, size=10))

    elif ntype == "connector":
        parts.append(
            f'<circle cx="{x}" cy="{y}" r="{hw}" '
            f'fill="{WHITE}" stroke="{DARK}" stroke-width="2"/>'
        )
        parts.append(_svg_multiline_text(x, y, label, size=11, bold=True))

    elif ntype in ("start", "end"):
        parts.append(
            f'<ellipse cx="{x}" cy="{y}" rx="{hw}" ry="{hh}" '
            f'fill="{DARK}" stroke="{DARK}" stroke-width="2"/>'
        )
        parts.append(_svg_multiline_text(x, y, label, fill=WHITE, size=11, bold=True))

    else:  # process
        parts.append(
            f'<rect x="{x-hw}" y="{y-hh}" width="{hw*2}" height="{hh*2}" '
            f'rx="8" ry="8" fill="{WHITE}" stroke="{ORANGE}" stroke-width="2"/>'
        )
        parts.append(_svg_multiline_text(x, y, label, size=10))

    return "\n".join(parts)


def _svg_edge_label(x, y, text, anchor="middle"):
    """Floating label with white background pill."""
    if not text:
        return ""
    est_w = len(text) * 5.8 + 14
    return (
        f'<rect x="{x - est_w/2:.0f}" y="{y - 9:.0f}" '
        f'width="{est_w:.0f}" height="17" rx="3" fill="white" fill-opacity="0.92"/>\n'
        f'<text x="{x:.0f}" y="{y:.0f}" text-anchor="{anchor}" '
        f'font-family="{FONT}" font-size="10" font-style="italic" '
        f'font-weight="700" fill="{LBL_ORANGE}" dominant-baseline="central">'
        f'{_xml_esc(text)}</text>'
    )


def _svg_edge(x1, y1, x2, y2, label, src_type, dst_type, is_back, left_rail):
    """
    SVG path for one edge — clean orthogonal routing.
    SVG coordinate system: y increases DOWNWARD.

    Routing rules:
      • Back-edge / loop-up  → left rail arc (avoids all nodes)
      • Same column          → straight vertical with label offset right
      • Right branch         → exit right side → horizontal → enter top (L-shape)
      • Left branch          → exit left side → horizontal → enter top (L-shape)
      • Cross-rank same col  → straight vertical
    """
    sw, sh = _svg_hw(src_type)
    dw, dh = _svg_hw(dst_type)

    going_up = y2 < y1
    same_col = abs(x2 - x1) < 8

    def path(pts, lbl="", lx=None, ly=None, anchor="middle"):
        d = "M " + " L ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        line = (
            f'<path d="{d}" fill="none" stroke="{DARK}" stroke-width="1.6" '
            f'marker-end="url(#arr)" stroke-linecap="round" stroke-linejoin="round"/>'
        )
        return line + ("\n" + _svg_edge_label(lx, ly, lbl, anchor) if lbl and lx is not None else "")

    # Back-edge / loop arc on the left rail
    if is_back or going_up:
        sx, sy = x1 - sw, y1
        ex, ey = x2 - dw, y2
        # Add intermediate waypoints for cleaner routing
        pts = [(sx, sy), (left_rail, sy), (left_rail, ey), (ex, ey)]
        lbl_x = left_rail - 8
        lbl_y = (sy + ey) / 2
        return path(pts, label, lbl_x, lbl_y, anchor="end")

    # Straight vertical (same column)
    if same_col:
        sy = y1 + sh
        ty = y2 - dh
        # Ensure minimum gap so arrow doesn't overlap node border
        if ty <= sy:
            ty = sy + 4
        pts = [(x1, sy), (x2, ty)]
        lbl_x = x1 + 14
        lbl_y = (sy + ty) / 2
        return path(pts, label, lbl_x, lbl_y, anchor="start")

    # Right branch (x2 > x1): exit right side → horizontal → down to target top
    if x2 > x1:
        sx = x1 + sw          # right edge of source
        ty = y2 - dh          # top of target
        # Orthogonal L-shape: horizontal first, then vertical
        # Use a mid-y waypoint if source and target are at different ranks
        if abs(y1 - y2) > 10:
            pts = [(sx, y1), (x2, y1), (x2, ty)]
        else:
            pts = [(sx, y1), (x2, ty)]
        lbl_x = (sx + x2) / 2
        lbl_y = y1 - 14
        return path(pts, label, lbl_x, lbl_y)

    # Left branch (x2 < x1): exit left side → horizontal → down to target top
    lx_src = x1 - sw          # left edge of source
    ty = y2 - dh              # top of target
    if abs(y1 - y2) > 10:
        pts = [(lx_src, y1), (x2, y1), (x2, ty)]
    else:
        pts = [(lx_src, y1), (x2, ty)]
    lbl_x = (lx_src + x2) / 2
    lbl_y = y1 - 14
    return path(pts, label, lbl_x, lbl_y)


def render_svg(diagram_data: dict) -> str:
    """Render a professional flowchart as an SVG string."""
    title = diagram_data.get("title", "Diagramme")
    nodes = diagram_data.get("nodes", [])
    edges = diagram_data.get("edges", [])

    if not nodes:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="60"><text x="10" y="40">No nodes</text></svg>'

    rank, col, back_edges = _compute_layout(nodes, edges)
    node_map = {n["id"]: n for n in nodes}

    used_cols = sorted(set(col.values()))
    has_loop = bool(back_edges)
    max_rank = max(rank.values()) if rank else 0

    # ── Dynamic column x-positions ────────────────────────────────────────
    # Compute minimum required gap based on widest node in each column
    col_max_hw: dict = {}
    for n in nodes:
        nid = n["id"]
        c = col.get(nid, 0)
        hw, _ = _svg_hw(n.get("type", "process"))
        col_max_hw[c] = max(col_max_hw.get(c, 0), hw)

    # Place columns with uniform gap, centred around col-0 at x=320
    col_x: dict = {}
    if used_cols:
        # Determine gap: max of SVG_COL_GAP and widest pair of adjacent columns
        gap = SVG_COL_GAP
        for i in range(len(used_cols) - 1):
            c1, c2 = used_cols[i], used_cols[i + 1]
            needed = col_max_hw.get(c1, 90) + col_max_hw.get(c2, 90) + 40
            gap = max(gap, needed)

        # Anchor col-0 at 320; spread others by gap
        anchor_x = 320
        col_x[0] = anchor_x
        for c in used_cols:
            if c != 0:
                col_x[c] = anchor_x + c * gap

    # SVG positions
    pos = {}
    for n in nodes:
        nid = n["id"]
        x = col_x.get(col.get(nid, 0), 320)
        y = SVG_TOP_Y + rank[nid] * SVG_RANK_H
        pos[nid] = (x, y)

    # Left rail for loop-back arcs — clear of all node left edges
    left_edges = [pos[n["id"]][0] - _svg_hw(n.get("type", "process"))[0] for n in nodes]
    left_rail = min(left_edges) - 40 if left_edges else SVG_MARGIN

    # Canvas size — add right margin beyond rightmost node
    all_x = [pos[n["id"]][0] for n in nodes]
    right_hw = max(_svg_hw(n.get("type", "process"))[0] for n in nodes)
    svg_w = max(all_x) + right_hw + 40 + (55 if has_loop else 0)
    svg_w = max(svg_w, 420)
    # Left margin for loop rail
    left_offset = max(0, SVG_MARGIN - left_rail)
    if left_offset > 0:
        # Shift everything right
        for nid in pos:
            pos[nid] = (pos[nid][0] + left_offset, pos[nid][1])
        left_rail += left_offset
        svg_w += left_offset

    svg_h = SVG_TOP_Y + max_rank * SVG_RANK_H + 90 + 60  # 60 = title bar

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}">',
        "<defs>",
        '<marker id="arr" markerWidth="10" markerHeight="7" '
        'refX="9" refY="3.5" orient="auto" markerUnits="userSpaceOnUse">',
        f'  <polygon points="0 0, 10 3.5, 0 7" fill="{DARK}"/>',
        "</marker>",
        "</defs>",
        f'<rect width="{svg_w}" height="{svg_h}" fill="white"/>',
        # Title bar
        f'<rect x="{SVG_MARGIN}" y="8" width="{svg_w-2*SVG_MARGIN}" height="40" '
        f'rx="6" fill="#F5F5F5" stroke="#DDDDDD" stroke-width="1"/>',
        f'<text x="{svg_w//2}" y="28" text-anchor="middle" '
        f'font-family="{FONT}" font-size="13" font-weight="bold" '
        f'fill="{DARK}" dominant-baseline="central">{_xml_esc(title)}</text>',
        '<g transform="translate(0, 58)">',
    ]

    # Edges first (behind nodes)
    for edge in edges:
        src, dst = edge.get("from", ""), edge.get("to", "")
        if src not in pos or dst not in pos:
            continue
        x1, y1 = pos[src]
        x2, y2 = pos[dst]
        lbl = edge.get("label", "")
        is_back = (src, dst) in back_edges
        s_type = node_map.get(src, {}).get("type", "process")
        d_type = node_map.get(dst, {}).get("type", "process")
        parts.append(_svg_edge(x1, y1, x2, y2, lbl, s_type, d_type, is_back, left_rail))

    # Nodes on top
    for n in nodes:
        nid = n["id"]
        if nid in pos:
            x, y = pos[nid]
            parts.append(_svg_node(x, y, n.get("label", nid), n.get("type", "process")))

    parts.append("</g>")
    parts.append("</svg>")
    return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════════════
# PNG RENDERER (matplotlib)
# ═══════════════════════════════════════════════════════════════════════════

def render_png(diagram_data: dict, dpi: int = 150) -> bytes:
    """Render diagram as PNG bytes using matplotlib."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches

    nodes    = diagram_data.get("nodes", [])
    edges    = diagram_data.get("edges", [])
    title    = diagram_data.get("title", "")
    node_map = {n["id"]: n for n in nodes}

    if not nodes:
        return b""

    rank, col, back_edges = _compute_layout(nodes, edges)
    max_rank = max(rank.values()) if rank else 0
    used_cols = sorted(set(col.values()))

    # Matplotlib positions (y increases UPWARD, rank 0 at top = high y)
    top_y = (max_rank + 1) * MPL_Y_STEP
    pos = {}
    for n in nodes:
        nid = n["id"]
        x = MPL_COL_X.get(col.get(nid, 0), MPL_COL_X[0])
        y = top_y - rank[nid] * MPL_Y_STEP
        pos[nid] = (x, y)

    # Left rail for loop-back arcs — clear of all node left edges
    left_edges_mpl = [
        pos[n["id"]][0] - _mpl_hw(n.get("type", "process"))[0]
        for n in nodes
    ]
    left_rail_mpl = min(left_edges_mpl) - 2.0 if left_edges_mpl else 0.5

    # Canvas bounds — generous margins for labels and arrows
    all_y = [v[1] for v in pos.values()]
    all_x = [v[0] for v in pos.values()]
    y_min = min(all_y) - 2.0
    y_max = max(all_y) + 2.8
    x_min = left_rail_mpl - 0.6
    x_max = max(all_x) + 3.2

    fig_h = max(7, (y_max - y_min) * 0.72)
    fig_h = min(fig_h, 36)
    n_cols = len(used_cols)
    fig_w = max(9, n_cols * 5.8)
    fig_w = min(fig_w, 22)

    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)
    ax.axis("off")
    ax.set_aspect("equal")
    fig.patch.set_facecolor("white")

    CLR = "#595959"
    LBLCLR = "#FF7900"
    LW = 1.5

    lbl_kw = dict(
        fontsize=6.8, color=LBLCLR,
        fontstyle="italic", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.14", facecolor="white",
                  edgecolor="none", alpha=0.95),
        zorder=6
    )

    def _arrowhead(x, y, direction="down"):
        S = 0.22
        if direction == "down":
            pts = [(x, y), (x-S, y+S*1.4), (x+S, y+S*1.4)]
        elif direction == "right":
            pts = [(x, y), (x-S*1.4, y-S), (x-S*1.4, y+S)]
        elif direction == "left":
            pts = [(x, y), (x+S*1.4, y-S), (x+S*1.4, y+S)]
        else:  # up
            pts = [(x, y), (x-S, y-S*1.4), (x+S, y-S*1.4)]
        ax.add_patch(mpatches.Polygon(pts, closed=True,
                     facecolor=CLR, edgecolor=CLR, linewidth=0, zorder=5))

    # ── Draw edges ──
    for edge in edges:
        src, dst = edge.get("from", ""), edge.get("to", "")
        if src not in pos or dst not in pos:
            continue
        x1, y1 = pos[src]
        x2, y2 = pos[dst]
        lbl     = edge.get("label", "")
        is_back = (src, dst) in back_edges
        sw, sh  = _mpl_hw(node_map.get(src, {}).get("type", "process"))
        dw, dh  = _mpl_hw(node_map.get(dst, {}).get("type", "process"))
        going_up = y2 > y1   # matplotlib y UP = going back to earlier rank
        same_col = abs(x2 - x1) < 0.4

        if is_back or going_up:
            # Loop-back: exit left side → left rail → up → enter left side
            lx = left_rail_mpl
            sx, sy = x1 - sw, y1
            ex, ey = x2 - dw, y2
            ax.plot([sx, lx, lx, ex], [sy, sy, ey, ey],
                    color=CLR, lw=LW, zorder=2, solid_capstyle="round",
                    solid_joinstyle="round")
            _arrowhead(ex, ey, "right")
            if lbl:
                ax.text(lx - 0.22, (sy + ey)/2, lbl, ha="right", va="center", **lbl_kw)

        elif same_col:
            # Straight vertical — exit bottom, enter top
            sy = y1 - sh
            ty = y2 + dh
            if ty >= sy:
                ty = sy - 0.1  # safety gap
            ax.plot([x1, x2], [sy, ty], color=CLR, lw=LW, zorder=2,
                    solid_capstyle="round")
            _arrowhead(x2, ty, "down")
            if lbl:
                ax.text(x1 + 0.65, (sy + ty)/2, lbl, ha="left", va="center", **lbl_kw)

        elif x2 > x1:
            # Right branch: exit right side → horizontal → enter top
            sx = x1 + sw
            ty = y2 + dh
            ax.plot([sx, x2, x2], [y1, y1, ty],
                    color=CLR, lw=LW, zorder=2, solid_capstyle="round",
                    solid_joinstyle="round")
            _arrowhead(x2, ty, "down")
            if lbl:
                ax.text((sx + x2)/2, y1 + 0.20, lbl, ha="center", va="bottom", **lbl_kw)

        else:
            # Left branch: exit left side → horizontal → enter top
            lx = x1 - sw
            ty = y2 + dh
            ax.plot([lx, x2, x2], [y1, y1, ty],
                    color=CLR, lw=LW, zorder=2, solid_capstyle="round",
                    solid_joinstyle="round")
            _arrowhead(x2, ty, "down")
            if lbl:
                ax.text((lx + x2)/2, y1 + 0.20, lbl,
                        ha="center", va="bottom", **lbl_kw)

    # ── Draw nodes ──
    for n in nodes:
        nid   = n["id"]
        if nid not in pos:
            continue
        x, y  = pos[nid]
        label = n.get("label", nid).replace("\\n", "\n")
        ntype = n.get("type", "process")
        hw, hh = _mpl_hw(ntype)

        if ntype == "decision":
            ax.add_patch(mpatches.Polygon(
                [(x, y+hh), (x+hw, y), (x, y-hh), (x-hw, y)],
                closed=True, facecolor="#FFF3E0", edgecolor="#FF7900",
                linewidth=1.6, zorder=3))
            ax.text(x, y, label, ha="center", va="center",
                    fontsize=7, color="#333333", multialignment="center", zorder=4)

        elif ntype == "connector":
            ax.add_patch(mpatches.Circle(
                (x, y), hw, facecolor="#FFFFFF", edgecolor="#595959",
                linewidth=1.6, zorder=3))
            ax.text(x, y, label.replace("\\n", " "), ha="center", va="center",
                    fontsize=9, color="#333333", fontweight="bold", zorder=4)

        elif ntype in ("start", "end"):
            ax.add_patch(mpatches.Ellipse(
                (x, y), hw*2, hh*2, facecolor="#595959", edgecolor="#404040",
                linewidth=1.6, zorder=3))
            ax.text(x, y, label, ha="center", va="center", fontsize=8,
                    color="white", fontweight="bold", multialignment="center", zorder=4)

        else:   # process
            ax.add_patch(mpatches.FancyBboxPatch(
                (x-hw, y-hh), hw*2, hh*2,
                boxstyle="round,pad=0.12",
                facecolor="white", edgecolor="#FF7900",
                linewidth=1.6, zorder=3))
            ax.text(x, y, label, ha="center", va="center",
                    fontsize=7, color="#333333", multialignment="center", zorder=4)

    # ── Title ──
    cx = (x_min + x_max) / 2
    ax.text(cx, y_max - 0.8, title, ha="center", va="center",
            fontsize=10, fontweight="bold", color="#595959",
            bbox=dict(boxstyle="round,pad=0.48", facecolor="#F5F5F5",
                      edgecolor="#CCCCCC", linewidth=1.2), zorder=7)

    plt.tight_layout(pad=0.25)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight",
                facecolor="white", edgecolor="none")
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def render_diagram(diagram_data: dict) -> tuple:
    """
    Generate both SVG and PNG for a diagram.

    Returns:
      (svg_string, png_bytes)
    """
    svg = render_svg(diagram_data)
    png = render_png(diagram_data)
    return svg, png


# ═══════════════════════════════════════════════════════════════════════════
# MERMAID RENDERER
# ═══════════════════════════════════════════════════════════════════════════

import re as _re


def diagram_to_mermaid(diagram_data: dict) -> str:
    """
    Convert internal nodes/edges format to Mermaid flowchart TD syntax.

    Node shapes:
      start / end  → (["label"])   stadium
      process      → ["label"]     rectangle
      decision     → {"label"}     diamond
      connector    → (("label"))   circle
    """
    title = diagram_data.get("title", "Workflow")
    nodes = diagram_data.get("nodes", [])
    edges = diagram_data.get("edges", [])

    def _safe_id(raw: str) -> str:
        """Sanitize node ID to valid Mermaid identifier."""
        return _re.sub(r"[^a-zA-Z0-9_]", "_", raw) or "n"

    def _safe_label(lbl: str) -> str:
        """Escape label for Mermaid quoted strings."""
        return lbl.replace("\\n", "<br/>").replace("\n", "<br/>").replace('"', "'")

    lines = [f"flowchart TD", f"    %% {title}", ""]

    # Node definitions
    for node in nodes:
        nid = _safe_id(node.get("id", "n"))
        lbl = _safe_label(node.get("label", nid))
        ntype = node.get("type", "process")

        if ntype in ("start", "end"):
            lines.append(f'    {nid}(["{lbl}"])')
        elif ntype == "decision":
            lines.append(f'    {nid}{{"{lbl}"}}')
        elif ntype == "connector":
            lines.append(f'    {nid}(("{lbl}"))')
        else:
            lines.append(f'    {nid}["{lbl}"]')

    lines.append("")

    # Edge definitions
    for edge in edges:
        src = _safe_id(edge.get("from", ""))
        dst = _safe_id(edge.get("to", ""))
        lbl = edge.get("label", "")
        if src and dst:
            if lbl:
                lines.append(f'    {src} -- "{lbl}" --> {dst}')
            else:
                lines.append(f"    {src} --> {dst}")

    lines.append("")

    # Style: Entreprise Demo colors
    _STYLES = {
        "start":     "fill:#595959,color:#fff,stroke:#595959",
        "end":       "fill:#595959,color:#fff,stroke:#595959",
        "decision":  "fill:#FFF3E0,stroke:#FF7900,color:#333333",
        "connector": "fill:#fff,stroke:#595959,color:#333333",
        "process":   "fill:#fff,stroke:#FF7900,color:#333333",
    }
    for node in nodes:
        nid = _safe_id(node.get("id", "n"))
        ntype = node.get("type", "process")
        style = _STYLES.get(ntype, _STYLES["process"])
        lines.append(f"    style {nid} {style}")

    return "\n".join(lines)


def _sanitize_mermaid_code(code: str) -> str:
    """
    Sanitize Mermaid code coming from an LLM:
    - Converts literal \\n / \\t sequences to real whitespace (fallback-parser artifact)
    - Strips %%{init}%% blocks (we apply theme via mermaid.initialize)
    - Collapses real newlines inside quoted labels to a space
    - Strips ```mermaid fences
    - Converts single-quoted labels to double-quoted (Mermaid 11 safer)
    """
    import re as _re

    # 0. Convert literal escape sequences → real characters
    #    Happens when the fallback JSON parser returns un-decoded strings,
    #    or when the LLM writes \\n literally instead of a real newline.
    code = code.replace('\\n', '\n').replace('\\t', '    ').replace('\\r', '')

    # 1. Remove %%{init: ...}%% blocks (single-line or multi-line)
    code = _re.sub(r'%%\{[\s\S]*?\}%%\s*\n?', '', code, flags=_re.DOTALL)

    # 2. Strip fence code blocks (```mermaid ... ```)
    code = _re.sub(r'^```(?:mermaid)?\s*\n?', '', code, flags=_re.MULTILINE)
    code = _re.sub(r'\n?```\s*$', '', code, flags=_re.MULTILINE)

    # 3. Collapse real newlines INSIDE double-quoted labels → single space
    def _collapse_label(m):
        inner = m.group(1).replace('\n', ' ').replace('\r', '').strip()
        q = m.group(0)[0]
        qc = ']' if q == '[' else ')'
        return f'{q}"{inner}"{qc}'
    code = _re.sub(r'[\[("]\s*"([^"]*?)"[\]")]', _collapse_label, code)

    # 4. Convert single-quoted labels to double-quoted
    #    'text d\'Achat' with inner apostrophes would break Mermaid — use double quotes.
    def _sq_to_dq(m):
        inner = m.group(1).replace('"', '\\"')   # escape any existing double quotes
        prefix = m.group(0)[0]                    # [ or (
        suffix = ']' if prefix == '[' else ')'
        return f'{prefix}"{inner}"{suffix}'
    # Match ['...'] and (['...']) — single-quoted labels
    code = _re.sub(r"([\[(])'([^']*?)'([\])])", lambda m: f'{m.group(1)}"{m.group(2)}"{m.group(3)}', code)

    return code.strip()


def render_mermaid_html(diagram_data: dict, height: int = 500) -> str:
    """
    Render a diagram dict (nodes/edges format) as Mermaid HTML.
    Converts to Mermaid code via diagram_to_mermaid() then calls render_mermaid_from_code().
    """
    title = diagram_data.get("title", "Workflow")
    mermaid_code = diagram_to_mermaid(diagram_data)
    return render_mermaid_from_code(mermaid_code, title, height)


def render_mermaid_from_code(mermaid_code: str, title: str = "", height: int = 500) -> str:
    """
    Render raw Mermaid code as a self-contained HTML page with Mermaid CDN.
    Supports ALL Mermaid diagram types (flowchart, sequence, gantt, ER, state, mindmap…).
    Use with: st.components.v1.html(render_mermaid_from_code(code, title), height=height, scrolling=True)

    Uses mermaid.run() with <pre class="mermaid"> — the code lives in the HTML, never
    in a JS string, which avoids SyntaxErrors from unescaped newlines.
    After rendering, sends a postMessage with the real SVG height so the Streamlit
    parent can dynamically resize the iframe (use with the auto_height helper).
    """
    clean_code = _sanitize_mermaid_code(mermaid_code)
    # HTML-escape for embedding inside <pre> tag
    code_html = (clean_code
                 .replace("&", "&amp;")
                 .replace("<", "&lt;")
                 .replace(">", "&gt;"))
    title_safe = _xml_esc(title) if title else ""
    filename_safe = (title_safe.replace(" ", "_").replace("/", "-") or "diagram")
    # Make the iframe body scrollable so tall diagrams aren't clipped
    inner_h = max(height - 36, 200)

    return f"""<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:100%;min-height:{height}px;overflow-x:hidden;overflow-y:auto;background:#fff;font-family:Arial,sans-serif}}
.titlebar{{height:36px;background:#FF7900;color:#fff;
           display:flex;align-items:center;justify-content:space-between;
           padding:0 14px;font-size:13px;font-weight:700;position:sticky;top:0;z-index:10}}
.dl-btn{{background:#fff;color:#FF7900;border:none;border-radius:4px;
          padding:3px 12px;font-size:11px;font-weight:700;cursor:pointer;white-space:nowrap}}
.dl-btn:hover{{background:#FFF3E0}}
#diagram{{width:100%;min-height:{inner_h}px;padding:16px;background:#fff;
          display:flex;align-items:flex-start;justify-content:center}}
.mermaid{{width:100%}}
.mermaid svg{{display:block;max-width:100%;height:auto !important}}
.err{{background:#fff8f0;border-left:4px solid #FF7900;color:#333;padding:12px 14px;
      font-family:monospace;white-space:pre-wrap;font-size:11px;line-height:1.5;width:100%}}
.err b{{color:#c0392b;display:block;margin-bottom:6px}}
</style>
</head><body>
<div class="titlebar">
  <span>{title_safe}</span>
  <button class="dl-btn" id="dlBtn" style="display:none" onclick="downloadPNG()">&#11015; PNG</button>
</div>
<div id="diagram">
  <pre id="mmd-pre" class="mermaid">{code_html}</pre>
</div>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
mermaid.initialize({{
  startOnLoad: false,
  securityLevel: 'loose',
  theme: 'base',
  themeVariables: {{
    primaryColor: '#FFF3E0',
    primaryBorderColor: '#FF7900',
    primaryTextColor: '#333333',
    lineColor: '#595959',
    secondaryColor: '#ffffff',
    tertiaryColor: '#f5f5f5',
    edgeLabelBackground: '#ffffff',
    fontFamily: 'Arial,sans-serif',
    fontSize: '13px',
  }},
  flowchart: {{curve: 'linear', htmlLabels: true}},
  gantt: {{axisFormat: '%d/%m', useWidth: 900}},
  mindmap: {{padding: 16}},
}});

(async function() {{
  try {{
    await mermaid.run({{ querySelector: '#mmd-pre' }});
    var svgEl = document.querySelector('#diagram svg');
    if (svgEl) {{
      svgEl.style.width = '100%';
      svgEl.removeAttribute('height');
      // Let SVG set its own height naturally
      svgEl.style.height = 'auto';
    }}
    document.getElementById('dlBtn').style.display = 'inline-block';
    // Notify parent iframe about real content height for auto-resize
    setTimeout(function() {{
      var realH = document.body.scrollHeight || document.documentElement.scrollHeight;
      try {{ window.parent.postMessage({{type:'mermaid-height', height: realH}}, '*'); }} catch(ignored) {{}}
    }}, 300);
  }} catch(e) {{
    var msg = ((e && e.message) ? e.message : String(e)).split('\\n').slice(0,3).join(' | ');
    var pre = document.getElementById('mmd-pre');
    pre.style.display = 'none';
    var err = document.createElement('div');
    err.className = 'err';
    err.innerHTML = '<b>Erreur Mermaid — ' + msg.replace(/</g,'&lt;') + '</b>'
                  + 'Corrigez le code dans l\\'editeur ci-dessous.';
    pre.parentNode.insertBefore(err, pre);
  }}
}})();

function downloadPNG() {{
  var svgEl = document.querySelector('#diagram svg');
  if (!svgEl) return;
  var scale = 2;
  var vb = svgEl.viewBox.baseVal;
  var bbox = svgEl.getBoundingClientRect();
  var w = Math.round((vb.width  || bbox.width  || 900) * scale);
  var h = Math.round((vb.height || bbox.height || 600) * scale);
  var clone = svgEl.cloneNode(true);
  clone.setAttribute('width', w);
  clone.setAttribute('height', h);
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  var url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(clone)],
                                         {{type:'image/svg+xml;charset=utf-8'}}));
  var img = new Image();
  img.onload = function() {{
    var canvas = document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    var ctx = canvas.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(img, 0, 0, w, h);
    URL.revokeObjectURL(url);
    var a = document.createElement('a');
    a.download = '{filename_safe}.png';
    a.href = canvas.toDataURL('image/png');
    a.click();
  }};
  img.src = url;
}}
</script>
</body></html>"""
