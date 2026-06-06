"""
BPMN Swimlane Diagram → PNG  (Pillow / PIL)
Vertical layout — lanes are columns, flow runs top-to-bottom.
Orange brand identity, Liberation Sans Bold (Helvetica substitute), 20-24pt bold.

Dependency : pip install pillow
"""

import math
import textwrap
from PIL import Image, ImageDraw, ImageFont

# ─────────────────────────────────────────────────────────────
# SCALE & LAYOUT  (vertical orientation)
# ─────────────────────────────────────────────────────────────
SCALE = 2

POOL_LABEL_H  = 44      # horizontal pool title strip at top
LANE_LABEL_H  = 50      # lane header height (top of each column)
LANE_W        = 200     # width of each lane column
ROW_STEP      = 160     # vertical step between rows
TOP_PAD       = 70      # space below lane header before first node
BOT_PAD       = 70      # trailing space at bottom

TASK_W, TASK_H = 140, 56
EVENT_D        = 40
GW_HALF        = 26

# ─────────────────────────────────────────────────────────────
# TYPOGRAPHY — Liberation Sans Bold ≈ Helvetica Bold
# ─────────────────────────────────────────────────────────────
_FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
_FONT_REG  = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

def font(pt, bold=True):
    path = _FONT_BOLD if bold else _FONT_REG
    size = int(pt * 1.15) * SCALE
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

FNT_POOL  = font(13, bold=True)
FNT_LANE  = font(12, bold=True)
FNT_TASK  = font(11, bold=True)
FNT_EVENT = font(9,  bold=True)
FNT_COND  = font(8,  bold=True)

# ─────────────────────────────────────────────────────────────
# COLOUR PALETTE — Orange Brand
# ─────────────────────────────────────────────────────────────
ORANGE        = (255, 100,   0, 255)
ORANGE_DARK   = (200,  65,   0, 255)
ORANGE_LIGHT  = (255, 210, 170, 255)
BLACK         = (10,   10,  10, 255)
WHITE         = (255, 255, 255, 255)
GREY_LIGHT    = (238, 238, 238, 255)
GREY_MID      = (200, 200, 200, 255)
GREY_DARK     = (70,   70,  70, 255)

C_CANVAS      = (245, 245, 245, 255)
C_POOL_BG     = BLACK
C_POOL_FG     = WHITE
C_LANE_HDR    = ORANGE
C_LANE_FG     = WHITE
C_LANE_BG     = [WHITE, GREY_LIGHT, (248, 248, 248, 255)]
C_LANE_DIV    = GREY_MID
C_TASK_FILL   = WHITE
C_TASK_BORDER = ORANGE_DARK
C_TASK_TXT    = BLACK
C_START_FILL  = ORANGE_LIGHT
C_START_STK   = ORANGE
C_END_FILL    = BLACK
C_END_STK     = ORANGE_DARK
C_GW_FILL     = ORANGE
C_GW_STK      = ORANGE_DARK
C_FLOW        = (40, 40, 40, 255)
C_COND_TXT    = ORANGE_DARK

# ─────────────────────────────────────────────────────────────
# PROCESS DEFINITION
# ─────────────────────────────────────────────────────────────
# Vertical layout: lane = column, col = row index (top→bottom), row = horizontal slot within column
def order_fulfillment():
    lanes = ["Customer", "Sales", "Warehouse"]

    nodes = {
        # id: lane(col), col(row), row(h-slot), type, label
        "start":         dict(lane="Customer",  col=0, row=0, type="startEvent",       label="Start"),
        "place_order":   dict(lane="Customer",  col=1, row=0, type="task",             label="Place Order"),
        "receive_order": dict(lane="Sales",     col=2, row=0, type="task",             label="Receive Order"),
        "check_stock":   dict(lane="Sales",     col=3, row=0, type="exclusiveGateway", label="Check\nStock"),
        "confirm_order": dict(lane="Sales",     col=4, row=0, type="task",             label="Confirm Order"),
        "notify_cust":   dict(lane="Sales",     col=4, row=1, type="task",             label="Notify Customer"),
        "end_cancelled": dict(lane="Sales",     col=5, row=1, type="endEvent",         label="Cancelled"),
        "pick_pack":     dict(lane="Warehouse", col=4, row=0, type="task",             label="Pick & Pack"),
        "ship_order":    dict(lane="Warehouse", col=5, row=0, type="task",             label="Ship Order"),
        "end_shipped":   dict(lane="Warehouse", col=6, row=0, type="endEvent",         label="Shipped"),
    }

    flows = [
        dict(src="start",         tgt="place_order",   label=""),
        dict(src="place_order",   tgt="receive_order", label=""),
        dict(src="receive_order", tgt="check_stock",   label=""),
        dict(src="check_stock",   tgt="confirm_order", label="In Stock"),
        dict(src="check_stock",   tgt="notify_cust",   label="Out of\nStock"),
        dict(src="notify_cust",   tgt="end_cancelled", label=""),
        dict(src="confirm_order", tgt="pick_pack",     label=""),
        dict(src="pick_pack",     tgt="ship_order",    label=""),
        dict(src="ship_order",    tgt="end_shipped",   label=""),
    ]
    return lanes, nodes, flows

# ─────────────────────────────────────────────────────────────
# VERTICAL LAYOUT ENGINE
# lanes → column x positions
# col   → row y positions (top-to-bottom flow)
# row   → horizontal offset within a lane column
# ─────────────────────────────────────────────────────────────
def compute_layout(lanes, nodes):
    # lane_x: left edge of each lane column's content area
    lane_x = {lane: i * LANE_W for i, lane in enumerate(lanes)}

    centers = {}
    for nid, n in nodes.items():
        # siblings sharing same lane+col → split horizontally
        siblings = [v for v in nodes.values()
                    if v["lane"] == n["lane"] and v["col"] == n["col"]]
        slot_w = LANE_W / (len(siblings) + 1)
        cx = lane_x[n["lane"]] + slot_w * (n["row"] + 1)
        cy = POOL_LABEL_H + LANE_LABEL_H + TOP_PAD + n["col"] * ROW_STEP
        centers[nid] = (cx, cy)

    return lane_x, centers

def canvas_size(lanes, nodes):
    max_col = max(n["col"] for n in nodes.values())
    W = len(lanes) * LANE_W
    H = POOL_LABEL_H + LANE_LABEL_H + TOP_PAD + max_col * ROW_STEP + BOT_PAD
    return W, H

# ─────────────────────────────────────────────────────────────
# DRAWING PRIMITIVES
# ─────────────────────────────────────────────────────────────
def s(v):
    return int(v * SCALE)

def sp(x, y):
    return (s(x), s(y))

def draw_rect(draw, x, y, w, h, fill, outline, lw=2, rx=0):
    if rx:
        draw.rounded_rectangle([s(x), s(y), s(x+w), s(y+h)],
                               radius=s(rx), fill=fill, outline=outline, width=s(lw))
    else:
        draw.rectangle([s(x), s(y), s(x+w), s(y+h)],
                       fill=fill, outline=outline, width=s(lw))

def draw_circle(draw, cx, cy, r, fill, outline, lw=2):
    draw.ellipse([s(cx-r), s(cy-r), s(cx+r), s(cy+r)],
                 fill=fill, outline=outline, width=s(lw))

def draw_diamond(draw, cx, cy, half, fill, outline, lw=2):
    h = s(half)
    scx, scy = s(cx), s(cy)
    pts = [(scx, scy-h), (scx+h, scy), (scx, scy+h), (scx-h, scy)]
    draw.polygon(pts, fill=fill)
    for i in range(len(pts)):
        draw.line([pts[i], pts[(i+1) % len(pts)]], fill=outline, width=s(lw))

def draw_arrow(draw, points, color=None, lw=2):
    color = color or C_FLOW
    scaled = [sp(x, y) for x, y in points]
    w = s(lw)
    for i in range(len(scaled) - 1):
        draw.line([scaled[i], scaled[i+1]], fill=color, width=w)
    x1, y1 = scaled[-2]
    x2, y2 = scaled[-1]
    angle = math.atan2(y2 - y1, x2 - x1)
    sz, spread = s(11), 0.38
    a1 = (x2 - sz*math.cos(angle-spread), y2 - sz*math.sin(angle-spread))
    a2 = (x2 - sz*math.cos(angle+spread), y2 - sz*math.sin(angle+spread))
    draw.polygon([(x2, y2), a1, a2], fill=color)

def text_center(draw, cx, cy, text, fnt, fill, max_w=None):
    if max_w:
        avg = (fnt.size if hasattr(fnt, 'size') else 14) * 0.52
        chars = max(1, int(max_w * SCALE / avg))
        lines = []
        for raw in text.split("\n"):
            lines.extend(textwrap.wrap(raw, chars) or [raw])
    else:
        lines = text.split("\n")
    fsize  = fnt.size if hasattr(fnt, 'size') else 14
    line_h = fsize * 1.3
    total  = line_h * len(lines)
    y0     = s(cy) - total / 2
    for i, ln in enumerate(lines):
        bb = draw.textbbox((0, 0), ln, font=fnt)
        tw = bb[2] - bb[0]
        draw.text((s(cx) - tw//2, int(y0 + i*line_h)), ln, font=fnt, fill=fill)

# ─────────────────────────────────────────────────────────────
# EDGE ROUTING  (vertical: primary flow is top-to-bottom)
# ─────────────────────────────────────────────────────────────
def _port(nid, direction, centers, nodes):
    cx, cy = centers[nid]
    ntype  = nodes[nid]["type"]
    if ntype in ("startEvent", "endEvent"):
        r = EVENT_D / 2
    elif ntype == "exclusiveGateway":
        r = GW_HALF
        offs = dict(right=(r,0), left=(-r,0), down=(0,r), up=(0,-r))
        dx, dy = offs.get(direction, (0, 0))
        return (cx+dx, cy+dy)
    else:
        if direction in ("down", "up"):
            return (cx, cy + (TASK_H/2 if direction == "down" else -TASK_H/2))
        else:
            return (cx + (TASK_W/2 if direction == "right" else -TASK_W/2), cy)
    offs = dict(right=(r,0), left=(-r,0), down=(0,r), up=(0,-r))
    dx, dy = offs.get(direction, (0, 0))
    return (cx+dx, cy+dy)

def edge_ports(src, tgt, centers, nodes):
    cx1, cy1 = centers[src]
    cx2, cy2 = centers[tgt]
    dy, dx   = cy2 - cy1, cx2 - cx1
    # In vertical layout prefer up/down connections
    if abs(dy) >= abs(dx):
        do, di = ("down", "up") if dy >= 0 else ("up", "down")
    else:
        do, di = ("right", "left") if dx >= 0 else ("left", "right")
    return _port(src, do, centers, nodes), _port(tgt, di, centers, nodes)

def route(p1, p2, src, tgt, nodes):
    x1, y1 = p1
    x2, y2 = p2
    # Same lane, nearly same x → straight vertical
    if nodes[src]["lane"] == nodes[tgt]["lane"] and abs(x1 - x2) < 8:
        return [p1, p2]
    # Cross-lane: elbow via mid-y
    my = (y1 + y2) / 2
    return [p1, (x1, my), (x2, my), p2]

# ─────────────────────────────────────────────────────────────
# RENDERER
# ─────────────────────────────────────────────────────────────
def render(lanes, nodes, flows, centers, lane_x, W, H):
    img  = Image.new("RGBA", (s(W), s(H)), C_CANVAS)
    draw = ImageDraw.Draw(img)

    # Canvas border
    draw.rectangle([0, 0, s(W)-1, s(H)-1], outline=GREY_MID, width=s(2))

    # ── Pool header strip (top horizontal bar) ───────────────
    draw.rectangle([0, 0, s(W), s(POOL_LABEL_H)], fill=C_POOL_BG)
    # Orange bottom accent on pool bar
    draw.line([(0, s(POOL_LABEL_H)-s(3)), (s(W), s(POOL_LABEL_H)-s(3))],
              fill=ORANGE, width=s(3))
    text_center(draw, W//2, POOL_LABEL_H//2,
                "ORDER FULFILLMENT", FNT_POOL, C_POOL_FG)

    # ── Lane columns ─────────────────────────────────────────
    for i, lane in enumerate(lanes):
        lx = lane_x[lane]
        bg = C_LANE_BG[i % len(C_LANE_BG)]

        # lane body
        draw.rectangle([s(lx), s(POOL_LABEL_H), s(lx+LANE_W), s(H)],
                       fill=bg, outline=C_LANE_DIV, width=s(1))

        # lane header block (below pool bar)
        draw_rect(draw, lx, POOL_LABEL_H, LANE_W, LANE_LABEL_H,
                  C_LANE_HDR, C_LANE_HDR)
        # Orange right accent on lane header
        draw.rectangle([s(lx+LANE_W-4), s(POOL_LABEL_H),
                        s(lx+LANE_W),   s(POOL_LABEL_H+LANE_LABEL_H)],
                       fill=ORANGE_DARK)
        text_center(draw, lx + LANE_W//2, POOL_LABEL_H + LANE_LABEL_H//2,
                    lane.upper(), FNT_LANE, C_LANE_FG)

    # Vertical lane dividers
    for i in range(1, len(lanes)):
        x = i * LANE_W
        draw.line([s(x), s(POOL_LABEL_H), s(x), s(H)],
                  fill=GREY_MID, width=s(2))

    # ── Sequence flows ───────────────────────────────────────
    for f in flows:
        src, tgt = f["src"], f["tgt"]
        p1, p2   = edge_ports(src, tgt, centers, nodes)
        pts      = route(p1, p2, src, tgt, nodes)
        draw_arrow(draw, pts, color=C_FLOW, lw=2)

        lbl = f.get("label", "")
        if lbl:
            mid  = len(pts) // 2
            mx   = (pts[mid-1][0] + pts[mid][0]) / 2
            my   = (pts[mid-1][1] + pts[mid][1]) / 2
            lines = lbl.split("\n")
            fsize = FNT_COND.size if hasattr(FNT_COND, 'size') else 10
            pw    = max(len(l) for l in lines) * int(fsize * 0.55) + s(10)
            ph    = len(lines) * int(fsize * 1.3) + s(6)
            draw.rounded_rectangle(
                [s(mx)-pw//2-s(2), s(my)-ph//2-s(2),
                 s(mx)+pw//2+s(2), s(my)+ph//2+s(2)],
                radius=s(3), fill=(255, 247, 237, 255),
                outline=ORANGE_DARK, width=s(1))
            text_center(draw, mx, my, lbl, FNT_COND, fill=C_COND_TXT)

    # ── Nodes ────────────────────────────────────────────────
    for nid, n in nodes.items():
        cx, cy = centers[nid]
        ntype  = n["type"]
        label  = n["label"]

        if ntype == "startEvent":
            draw_circle(draw, cx, cy, EVENT_D//2+3, GREY_LIGHT, ORANGE, lw=1)
            draw_circle(draw, cx, cy, EVENT_D//2,   C_START_FILL, ORANGE, lw=3)
            bb = draw.textbbox((0,0), label, font=FNT_EVENT)
            tw = bb[2]-bb[0]
            draw.text((s(cx)-tw//2, s(cy+EVENT_D//2+6)), label, font=FNT_EVENT, fill=GREY_DARK)

        elif ntype == "endEvent":
            draw_circle(draw, cx, cy, EVENT_D//2+3, GREY_LIGHT, ORANGE_DARK, lw=1)
            draw_circle(draw, cx, cy, EVENT_D//2,   C_END_FILL,  ORANGE_DARK, lw=4)
            sq = s(EVENT_D//6)
            scx, scy = s(cx), s(cy)
            draw.rectangle([scx-sq, scy-sq, scx+sq, scy+sq], fill=WHITE)
            bb = draw.textbbox((0,0), label, font=FNT_EVENT)
            tw = bb[2]-bb[0]
            draw.text((s(cx)-tw//2, s(cy+EVENT_D//2+6)), label, font=FNT_EVENT, fill=GREY_DARK)

        elif ntype == "exclusiveGateway":
            draw_diamond(draw, cx, cy, GW_HALF, C_GW_FILL, C_GW_STK, lw=2)
            o = s(int(GW_HALF*0.42))
            scx, scy = s(cx), s(cy)
            lw = s(3)
            draw.line([(scx-o, scy-o),(scx+o, scy+o)], fill=WHITE, width=lw)
            draw.line([(scx+o, scy-o),(scx-o, scy+o)], fill=WHITE, width=lw)
            text_center(draw, cx, cy+GW_HALF+14, label, FNT_EVENT, GREY_DARK)

        else:  # task
            draw_rect(draw, cx-TASK_W//2, cy-TASK_H//2,
                      TASK_W, TASK_H, C_TASK_FILL, C_TASK_BORDER, lw=2, rx=3)
            # Orange left accent bar (vertical orientation)
            draw.rectangle(
                [s(cx-TASK_W//2),     s(cy-TASK_H//2),
                 s(cx-TASK_W//2)+s(4),s(cy+TASK_H//2)],
                fill=ORANGE)
            text_center(draw, cx+3, cy, label, FNT_TASK,
                        fill=C_TASK_TXT, max_w=TASK_W-18)

    return img.convert("RGB")

# ─────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────
def generate(output_path="bpmn_pillow.png"):
    lanes, nodes, flows = order_fulfillment()
    lane_x, centers     = compute_layout(lanes, nodes)
    W, H                = canvas_size(lanes, nodes)
    img = render(lanes, nodes, flows, centers, lane_x, W, H)
    img.save(output_path, dpi=(150*SCALE, 150*SCALE))
    print(f"OK  {output_path}  ({img.width}x{img.height}px)")

if __name__ == "__main__":
    generate()