"""Generate the capstone C1, C2 and C3 draw.io diagrams with explicit coordinates.

Re-run after any change:

    python tools/gen_capstone_diagrams.py            # writes diagrams/src/capstone-*.drawio
    python tools/gen_capstone_diagrams.py --svg DIR  # also writes rough SVG previews to DIR

Before writing anything, a layout check runs on every diagram. It fails (exit code 1) if an
edge segment is not horizontal or vertical, if a segment crosses a box it does not start or end
at, if two edges cross, if an edge label overlaps a box or another edge, if a label has less than
120 px of straight line to sit on, if two boxes overlap, or if a box's text is unlikely to fit.

Edges carry no source or target, only fixed points (`edgeStyle=none;rounded=0`), so the PNG
export keeps the layout exactly. Styles and colours follow 05-assist-deployment.drawio.
"""
import argparse
import html
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "diagrams" / "src"

COLOURS = {
    "blue": ("#dae8fc", "#6c8ebf"),     # services we build
    "purple": ("#e1d5e7", "#9673a6"),   # a model call
    "red": ("#f8cecc", "#b85450"),      # safeguard or control
    "grey": ("#f5f5f5", "#666666"),     # stores
    "yellow": ("#fff2cc", "#d6b656"),   # Tawreed systems and people, tags
    "orange": ("#ffe6cc", "#d79b00"),   # external vendors
    "white": ("#ffffff", "#666666"),
}
GROUP_FILL = {"blue": "#eef4fb", "purple": "#f7f2f9", "grey": "#fafafa", "white": "#fcfcfc",
              "orange": "#fdf6e9", "yellow": "#fffaf0"}
EDGE_COLOURS = {"dark": "#333333", "red": "#b85450", "grey": "#666666"}
BOX_STYLE = "rounded=1;arcSize=8;whiteSpace=wrap;html=1;fontSize=12;spacing=4;"
MIN_LABEL_RUN = 120


class Diagram:
    def __init__(self, name, title, subtitle, width, height):
        self.name, self.width, self.height = name, width, height
        self.cells = []          # (kind, data)
        self.boxes = []          # obstacles: dict(id, x, y, w, h, text)
        self.groups = []         # containers: never obstacles
        self.edges = []          # dict(id, points, label_ids)
        self.labels = []         # dict(id, x, y, w, h, edge)
        self._n = 0
        self.dy = 0  # shifts everything below the title and subtitle
        self.text(title, 30, 14, width - 60, 24, size=17, bold=True, colour="#222222")
        self.text(subtitle, 30, 40, width - 60, 18, size=12, colour="#555555")

    def _id(self):
        self._n += 1
        return f"{self.name[:2]}{self._n}"

    # ----- vertices -------------------------------------------------------------------------
    def box(self, x, y, w, h, title, lines=(), colour="blue", align="center", size=12):
        y += self.dy
        fill, stroke = COLOURS[colour]
        parts = [f"<font style='font-size:{size}px'><b>{html.escape(title)}</b></font>"] if title else []
        parts += [f"<font style='font-size:10px'>{html.escape(line)}</font>" for line in lines]
        cid = self._id()
        style = f"{BOX_STYLE}fillColor={fill};strokeColor={stroke};align={align};verticalAlign=middle;"
        self.cells.append(("vertex", dict(id=cid, value="<br>".join(parts), style=style, x=x, y=y, w=w, h=h, layer=2)))
        self.boxes.append(dict(id=cid, x=x, y=y, w=w, h=h, title=title, lines=list(lines), size=size))
        return cid

    def group(self, x, y, w, h, title, colour="white", dashed=True, stroke=None):
        y += self.dy
        fill, line = COLOURS[colour]
        style = (f"rounded=1;arcSize=3;whiteSpace=wrap;html=1;fontSize=12;align=left;verticalAlign=top;"
                 f"spacing=4;spacingLeft=8;spacingTop=4;fillColor={GROUP_FILL[colour]};"
                 f"strokeColor={stroke or line};{'dashed=1;' if dashed else ''}")
        value = f"<font style='font-size:13px'><b>{html.escape(title)}</b></font>"
        cid = self._id()
        self.cells.append(("vertex", dict(id=cid, value=value, style=style, x=x, y=y, w=w, h=h, layer=0)))
        self.groups.append(dict(id=cid, x=x, y=y, w=w, h=h, title=title))
        return cid

    def bar(self, x, y, w, h, title, detail):
        """A full-width orchestrator bar (Airflow). It is an obstacle like any box."""
        y += self.dy
        fill, stroke = COLOURS["blue"]
        value = (f"<font style='font-size:12px'><b>{html.escape(title)}</b></font>"
                 f"<font style='font-size:11px'> · {html.escape(detail)}</font>")
        cid = self._id()
        style = f"{BOX_STYLE}fillColor={fill};strokeColor={stroke};align=left;verticalAlign=middle;spacingLeft=10;"
        self.cells.append(("vertex", dict(id=cid, value=value, style=style, x=x, y=y, w=w, h=h, layer=2)))
        self.boxes.append(dict(id=cid, x=x, y=y, w=w, h=h, title=title + " · " + detail, lines=[], size=12))
        return cid

    def text(self, value, x, y, w, h, size=11, bold=False, colour="#333333", align="left", obstacle=True):
        y += self.dy
        style = (f"text;html=1;align={align};verticalAlign=middle;whiteSpace=wrap;fontSize={size};"
                 f"fontColor={colour};spacing=0;{'fontStyle=1;' if bold else ''}")
        cid = self._id()
        self.cells.append(("vertex", dict(id=cid, value=html.escape(value), style=style, x=x, y=y, w=w, h=h, layer=2)))
        if obstacle:
            self.boxes.append(dict(id=cid, x=x, y=y, w=w, h=h, title=None, lines=[], size=size, plain=value))
        return cid

    # ----- edges ----------------------------------------------------------------------------
    def edge(self, points, colour="dark", dashed=False, both=False, label=None, seg=None, lw=None, lh=16, at=None):
        points = [(x, y + self.dy) for x, y in points]
        at = (at[0], at[1] + self.dy) if at else None
        cid = self._id()
        style = (f"edgeStyle=none;rounded=0;html=1;endArrow=block;endFill=1;strokeColor={EDGE_COLOURS[colour]};"
                 f"fontSize=11;labelBackgroundColor=#ffffff;")
        if dashed:
            style += "dashed=1;"
        if both:
            style += "startArrow=block;startFill=1;"
        self.cells.append(("edge", dict(id=cid, style=style, points=points, layer=1)))
        e = dict(id=cid, points=points, label=None)
        self.edges.append(e)
        if label:
            seg = seg if seg is not None else max(range(len(points) - 1), key=lambda i: _seglen(points[i], points[i + 1]))
            (x1, y1), (x2, y2) = points[seg], points[seg + 1]
            lines = label.split("\n")
            lw = lw or int(max(len(s) for s in lines) * 6.1) + 10
            lh = lh * len(lines)
            cx, cy = at if at else ((x1 + x2) / 2, (y1 + y2) / 2)
            lx, ly = int(cx - lw / 2), int(cy - lh / 2)
            value = "<br>".join(html.escape(s) for s in lines)
            style = ("text;html=1;align=center;verticalAlign=middle;whiteSpace=wrap;fontSize=11;"
                     "fontColor=#333333;labelBackgroundColor=#ffffff;spacing=0;")
            lid = self._id()
            self.cells.append(("vertex", dict(id=lid, value=value, style=style, x=lx, y=ly, w=lw, h=lh, raw=True, layer=3)))
            self.labels.append(dict(id=lid, x=lx, y=ly, w=lw, h=lh, edge=cid, seg=(points[seg], points[seg + 1])))
        return cid

    # ----- output ---------------------------------------------------------------------------
    def ordered(self):
        """Draw order: groups, then edges, then boxes and text, then edge labels."""
        return sorted(self.cells, key=lambda kc: kc[1]["layer"])

    def xml(self):
        out = [f'<mxfile host="app.diagrams.net"><diagram id="{self.name}" name="{self.name}">'
               f'<mxGraphModel dx="{self.width}" dy="{self.height}" grid="1" gridSize="10" guides="1" '
               f'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
               f'pageWidth="{self.width}" pageHeight="{self.height}" math="0" shadow="0"><root>'
               '<mxCell id="0"/><mxCell id="1" parent="0"/>']
        for kind, c in self.ordered():
            if kind == "vertex":
                value = c["value"]
                out.append(f'<mxCell id="{c["id"]}" value="{html.escape(value, quote=True)}" style="{c["style"]}" '
                           f'vertex="1" parent="1"><mxGeometry x="{c["x"]}" y="{c["y"]}" width="{c["w"]}" '
                           f'height="{c["h"]}" as="geometry"/></mxCell>')
            else:
                pts = c["points"]
                mid = "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in pts[1:-1])
                arr = f'<Array as="points">{mid}</Array>' if mid else ""
                out.append(f'<mxCell id="{c["id"]}" value="" style="{c["style"]}" edge="1" parent="1">'
                           f'<mxGeometry relative="1" as="geometry">'
                           f'<mxPoint x="{pts[0][0]}" y="{pts[0][1]}" as="sourcePoint"/>'
                           f'<mxPoint x="{pts[-1][0]}" y="{pts[-1][1]}" as="targetPoint"/>{arr}'
                           f'</mxGeometry></mxCell>')
        out.append("</root></mxGraphModel></diagram></mxfile>")
        return "".join(out)

    def svg(self):
        """Rough preview only: boxes, text, edges. Not committed."""
        side = max(self.width, self.height)  # Quick Look thumbnails are square
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{side}" height="{side}" '
             f'viewBox="0 0 {side} {side}" font-family="Helvetica, Arial, sans-serif">',
             '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
             '<path d="M0,0 L8,4 L0,8 z" fill="#333"/></marker>'
             '<marker id="b" markerWidth="8" markerHeight="8" refX="1" refY="4" orient="auto">'
             '<path d="M8,0 L0,4 L8,8 z" fill="#333"/></marker></defs>',
             f'<rect width="{side}" height="{side}" fill="#fff"/>']
        for kind, c in self.ordered():
            if kind == "edge":
                st = c["style"]
                colour = st.split("strokeColor=")[1].split(";")[0]
                dash = ' stroke-dasharray="6,4"' if "dashed=1" in st else ""
                start = ' marker-start="url(#b)"' if "startArrow" in st else ""
                pts = " ".join(f"{x},{y}" for x, y in c["points"])
                o.append(f'<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="1.3"{dash} '
                         f'marker-end="url(#a)"{start}/>')
                continue
            st = c["style"]
            if not st.startswith("text;"):
                fill = st.split("fillColor=")[-1].split(";")[0]
                stroke = st.split("strokeColor=")[-1].split(";")[0]
                dash = ' stroke-dasharray="6,4"' if "dashed=1" in st else ""
                o.append(f'<rect x="{c["x"]}" y="{c["y"]}" width="{c["w"]}" height="{c["h"]}" rx="6" '
                         f'fill="{fill}" stroke="{stroke}"{dash}/>')
            top = "verticalAlign=top" in st
            align = "left" if "align=left" in st else "center"
            size = st.split("fontSize=")[1].split(";")[0]
            bold = "font-weight:bold;" if "fontStyle=1" in st else ""
            bg = "background:#fff;" if "labelBackgroundColor" in st else ""
            pad = 4 if not st.startswith("text;") else 0
            just = "flex-start" if top else "center"
            o.append(f'<foreignObject x="{c["x"]}" y="{c["y"]}" width="{c["w"]}" height="{c["h"]}">'
                     f'<div xmlns="http://www.w3.org/1999/xhtml" style="display:flex;flex-direction:column;'
                     f'justify-content:{just};height:100%;box-sizing:border-box;padding:{pad}px {pad + (6 if align == "left" and pad else 0)}px;'
                     f'text-align:{align};font-size:{size}px;{bold}color:#222;line-height:1.2;">'
                     f'<span style="{bg}">{c["value"].replace("<br>", "<br/>")}</span></div></foreignObject>')
        o.append("</svg>")
        return "".join(o)


# ----- geometry checks ------------------------------------------------------------------------
def _seglen(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _seg_hits_rect(a, b, r, pad=0):
    """True if the segment passes through the inside of rectangle r."""
    x0, y0, x1, y1 = r["x"] - pad, r["y"] - pad, r["x"] + r["w"] + pad, r["y"] + r["h"] + pad
    (ax, ay), (bx, by) = a, b
    if ay == by:
        lo, hi = sorted((ax, bx))
        return y0 < ay < y1 and lo < x1 and hi > x0
    lo, hi = sorted((ay, by))
    return x0 < ax < x1 and lo < y1 and hi > y0


def _on_border(p, r, tol=1):
    x, y = p
    inside_x = r["x"] - tol <= x <= r["x"] + r["w"] + tol
    inside_y = r["y"] - tol <= y <= r["y"] + r["h"] + tol
    on_v = abs(x - r["x"]) <= tol or abs(x - r["x"] - r["w"]) <= tol
    on_h = abs(y - r["y"]) <= tol or abs(y - r["y"] - r["h"]) <= tol
    return (on_v and inside_y) or (on_h and inside_x)


def _segs_cross(a, b, c, d):
    """Orthogonal segments: do they touch or overlap anywhere?"""
    def box(p, q):
        return min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])
    ax0, ay0, ax1, ay1 = box(a, b)
    cx0, cy0, cx1, cy1 = box(c, d)
    return ax0 <= cx1 and cx0 <= ax1 and ay0 <= cy1 and cy0 <= ay1


def _rects_overlap(r, s):
    return r["x"] < s["x"] + s["w"] and s["x"] < r["x"] + r["w"] and r["y"] < s["y"] + s["h"] and s["y"] < r["y"] + r["h"]


def _text_fits(b):
    if b.get("plain") is not None:
        return len(b["plain"]) * b["size"] * 0.55 <= b["w"] * max(1, b["h"] // (b["size"] + 4)) + 4
    usable = b["w"] - 12
    lines = 0
    height = 8
    if b["title"]:
        per = max(1, int(usable / (b["size"] * 0.62)))
        n = -(-len(b["title"]) // per)
        lines += n
        height += n * (b["size"] + 4)
    for line in b["lines"]:
        per = max(1, int(usable / 5.6))
        height += -(-len(line) // per) * 13
    return height <= b["h"]


def check(d):
    problems = []
    for e in d.edges:
        pts = e["points"]
        for a, b in zip(pts, pts[1:]):
            if a[0] != b[0] and a[1] != b[1]:
                problems.append(f"{d.name}: edge {e['id']} has a diagonal segment {a}->{b}")
        ends = [bx for bx in d.boxes if _on_border(pts[0], bx) or _on_border(pts[-1], bx)]
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            for bx in d.boxes:
                if bx in ends and (i == 0 or i == len(pts) - 2):
                    continue
                if _seg_hits_rect(a, b, bx):
                    problems.append(f"{d.name}: edge {e['id']} segment {a}->{b} crosses box "
                                    f"'{bx.get('title') or bx.get('plain')}'")
    for i, e in enumerate(d.edges):
        for f in d.edges[i + 1:]:
            shared = {tuple(e["points"][0]), tuple(e["points"][-1])} & {tuple(f["points"][0]), tuple(f["points"][-1])}
            for a, b in zip(e["points"], e["points"][1:]):
                for c, dd in zip(f["points"], f["points"][1:]):
                    if _segs_cross(a, b, c, dd):
                        touch = {tuple(a), tuple(b)} & {tuple(c), tuple(dd)} & shared
                        if not touch:
                            problems.append(f"{d.name}: edges {e['id']} and {f['id']} cross near {a}->{b} / {c}->{dd}")
    for lab in d.labels:
        (a, b) = lab["seg"]
        run = _seglen(a, b)
        horizontal = a[1] == b[1]
        need = lab["w"] if horizontal else lab["h"]
        if run < MIN_LABEL_RUN or run < need + 20:
            problems.append(f"{d.name}: label {lab['id']} sits on a {run}px run (needs {max(MIN_LABEL_RUN, need + 20)})")
        for bx in d.boxes:
            if _rects_overlap(lab, bx):
                problems.append(f"{d.name}: label {lab['id']} overlaps '{bx.get('title') or bx.get('plain')}'")
        for e in d.edges:
            if e["id"] == lab["edge"]:
                continue
            for a2, b2 in zip(e["points"], e["points"][1:]):
                if _seg_hits_rect(a2, b2, lab):
                    problems.append(f"{d.name}: label {lab['id']} is crossed by edge {e['id']}")
        for other in d.labels:
            if other is not lab and _rects_overlap(lab, other):
                problems.append(f"{d.name}: labels {lab['id']} and {other['id']} overlap")
    for i, r in enumerate(d.boxes):
        for s in d.boxes[i + 1:]:
            if _rects_overlap(r, s):
                problems.append(f"{d.name}: boxes '{r.get('title') or r.get('plain')}' and "
                                f"'{s.get('title') or s.get('plain')}' overlap")
        if not _text_fits(r):
            problems.append(f"{d.name}: text may not fit in '{r.get('title') or r.get('plain')}' ({r['w']}x{r['h']})")
        if r["x"] < 0 or r["y"] < 0 or r["x"] + r["w"] > d.width or r["y"] + r["h"] > d.height:
            problems.append(f"{d.name}: '{r.get('title') or r.get('plain')}' is outside the page")
    return list(dict.fromkeys(problems))


# ----- shared legend --------------------------------------------------------------------------
def legend(d, y):
    """One row of swatches; wraps to a second row when the page is narrow."""
    items = [("box", c, w) for c, w in [("blue", "service we build"), ("purple", "model call"),
                                         ("red", "safeguard or control"), ("grey", "store"),
                                         ("yellow", "Tawreed system, person or tag"), ("orange", "external vendor")]]
    items += [("edge", "red", "leaves the in-country region"), ("dash", "dark", "async or failover"),
              ("group", "white", "trust boundary or group")]
    d.text("Legend:", 30, y, 60, 18, size=11, bold=True)
    x = 96
    for kind, colour, words in items:
        tw = int(len(words) * 6.4) + 10
        swatch = 40 if kind in ("edge", "dash") else 30
        if x + swatch + 6 + tw > d.width - 20:
            x, y = 96, y + 26
        if kind == "box":
            d.box(x, y + 1, swatch, 16, None, (), colour)
        elif kind == "group":
            d.group(x, y - 1, swatch, 20, "", colour)
        else:
            d.edge([(x, y + 9), (x + swatch, y + 9)], colour, dashed=(kind == "dash"))
        d.text(words, x + swatch + 6, y, tw, 18, size=11)
        x += swatch + 6 + tw + 18


# ----- C1 · system context --------------------------------------------------------------------
def c1():
    d = Diagram("capstone-c1-context", "Nabd: system context (capstone C1)",
                "Context view. Who uses Nabd, which Tawreed systems it sits behind, and what leaves the country.",
                1500, 900)
    d.group(250, 80, 710, 720, "In-country region (Egypt)", "white")
    d.group(1255, 110, 220, 510, "Outside Egypt", "orange")

    d.box(30, 120, 150, 70, "Retailer", ["grocery, kiosk, mini-market"], "yellow")
    d.box(30, 300, 150, 70, "Distributor", ["publishes offers and terms"], "yellow")
    d.box(30, 450, 150, 70, "Marketer", ["approves campaigns (P2)"], "yellow")
    d.box(30, 600, 150, 70, "Ops reviewer", ["reviews scans and answers"], "yellow")

    d.box(280, 110, 210, 90, "Tawreed Mobile App", ["retailers chat with Nabd Assist", "and get pushes"], "yellow")
    d.box(280, 280, 210, 160, "Tawreed Dashboard",
          ["distributors publish offers and terms", "marketers approve campaigns", "ops review queue"], "yellow")
    d.box(280, 480, 210, 120, "Tawreed Backend",
          ["orders, offers, carts", "Nabd reads changes through CDC,", "never queries it (ADR-0004)"], "yellow")
    d.box(280, 660, 210, 80, "Support desk", ["receives handoffs with the transcript"], "yellow")

    d.box(660, 110, 280, 650, "Nabd",
          ["marketing automation + Nabd Assist, in-country region", "",
           "Nightly campaigns, abandoned-cart nudges,", "and Nabd Assist answering retailer questions", "",
           "P1 only approved offers and prices", "P2 a person approves anything sent at scale",
           "P3 retailer data minimal and in-country", "P4 every send measured against a holdout"], "blue", size=16)

    d.box(1275, 150, 180, 80, "LLM API (provider A)", ["primary"], "orange")
    d.box(1275, 290, 180, 80, "LLM API (provider B)", ["same model, failover"], "orange")
    d.box(1275, 500, 180, 80, "Push (FCM)", ["delivers pushes to the", "Tawreed Mobile App"], "orange")

    d.edge([(180, 155), (280, 155)], both=True)
    d.edge([(180, 335), (280, 335)], both=True)
    d.edge([(180, 485), (215, 485), (215, 380), (280, 380)], both=True)
    d.edge([(180, 635), (240, 635), (240, 420), (280, 420)], both=True)

    d.edge([(490, 155), (660, 155)], both=True, label="chat, pushes")
    d.edge([(490, 360), (660, 360)], both=True, label="offers, approvals")
    d.edge([(490, 520), (660, 520)], label="CDC (ADR-0004)")
    d.edge([(660, 570), (490, 570)], label="read-only lookups")
    d.edge([(660, 700), (490, 700)], label="handoff + transcript")

    d.edge([(940, 190), (1275, 190)], "red", label="de-identified text only, DPA (P3)")
    d.edge([(940, 330), (1275, 330)], "red", dashed=True, label="de-identified text only, DPA (P3)")
    d.edge([(940, 540), (1275, 540)], "red", label="device token + message, DPA")
    legend(d, 840)
    return d


# ----- C2 · service deployment ----------------------------------------------------------------
def c2():
    d = Diagram("capstone-c2-deployment", "Nabd: service deployment (capstone C2)",
                "Deployment view. Replicas and sizes from SDD section 8, costs from SDD 8.2. Airflow drives the batch work from the top.",
                1900, 1200)
    d.dy = 20
    d.group(20, 50, 1520, 1040, "In-country region (Egypt) · Kubernetes", "white")
    d.group(1580, 80, 300, 250, "Outside Egypt", "orange")
    d.bar(30, 80, 1480, 42, "Airflow (own scheduler, not on the app nodes)",
          "nightly campaign DAG · assist_ingest · hourly reconciliation · weekly churn training")

    # row 1: entry
    d.box(560, 165, 450, 75, "API Gateway", ["Tawreed shared · JWT · rate limit 20 msg / 10 min per retailer",
                                             "chat to the RAG service, dashboard to the Approval Console"], "yellow")
    # row 2: online services
    d.box(330, 330, 190, 100, "Send Service", ["2 pods", "outbox, consent, holdout", "P3 P4"], "blue")
    d.box(560, 330, 190, 100, "Approval Console", ["2 pods", "marketer approval, kill switch", "P2"], "blue")
    d.box(800, 330, 210, 100, "RAG service (Assist)", ["3 pods, stateless", "HPA on CPU"], "blue")
    d.box(1060, 330, 220, 120, "LLMClient", ["2 pods", "the only egress", "circuit breaker, A then B",
                                             "PII tokenization, cost per call"], "blue")
    d.box(1320, 330, 180, 100, "Event Rules", ["2 to 6 pods", "one per Kafka partition",
                                               "nudges go to the Send Service"], "blue")
    d.box(1080, 460, 190, 24, None, ["API ~$200 / month (SDD 8.2)"], "yellow")

    # row 3: batch and models
    d.group(60, 520, 230, 290, "Campaign drafting · runs from Airflow", "white")
    d.box(75, 575, 200, 60, "Agent Orchestrator", ["drafts per segment x offer"], "blue")
    d.box(75, 650, 200, 60, "Guardrail Scanner", ["scans prompt and draft"], "red")
    d.box(75, 725, 200, 70, "Offer Validator", ["numbers must match the offer (P1)", "drafts go through LLMClient"], "red")

    d.group(860, 520, 440, 290, "Model serving node · 1 GPU node, 24 GB L4 class, warm 24/7", "purple")
    d.box(875, 575, 130, 165, "Embedding service", ["TEI", "BGE-M3 v1, pinned", "/v1/embed returns", "model + version"], "purple")
    d.box(1015, 575, 120, 165, "Re-ranker", ["TEI", "bge-reranker-v2-m3", "~100 ms for 20", "candidates"], "purple")
    d.box(1145, 575, 140, 165, "Small LLM", ["vLLM, Qwen2.5-7B AWQ", "intent, rewrite,", "Input safeguard,",
                                             "Output safeguard", "max_model_len 4,096"], "purple")
    d.box(875, 760, 180, 24, None, ["~$585 / month (SDD 8.2)"], "yellow")

    # row 4: data
    d.box(60, 860, 230, 100, "Object storage", ["raw/ restricted", "clean/ for Assist", "versioned, in-country"], "grey")
    d.group(560, 840, 720, 140, "Nabd store (Postgres) · primary + read replica", "grey")
    d.box(600, 885, 280, 80, "Vector DB (pgvector)", ["audience + valid_until filter in the SQL",
                                                      "RAG service reads the replica"], "grey")
    d.box(920, 885, 330, 80, "Chatbot DB", ["assist_chat, masked, 90 days",
                                            "conversations and turns"], "grey")
    d.box(1320, 860, 140, 80, "Debezium + Kafka", ["3 brokers", "CDC from Tawreed"], "grey")

    d.box(60, 1010, 1440, 50, "Observability (Langfuse, Prometheus, Grafana, Loki)",
          ["one trace per message and per draft, p95 per API, Kafka lag, S0/S1/S2 alerts"], "white")

    # vendors
    d.box(1600, 110, 260, 60, "Push (FCM)", ["device token + message"], "orange")
    d.box(1600, 185, 260, 55, "LLM API (provider A)", ["primary · DPA"], "orange")
    d.box(1600, 255, 260, 55, "LLM API (provider B)", ["failover, same model · DPA"], "orange")

    # Airflow drops
    d.edge([(175, 122), (175, 520)], "grey", dashed=True, label="nightly campaign DAG", seg=0)
    d.edge([(40, 122), (40, 910), (60, 910)], "grey", dashed=True)
    # entry
    d.edge([(655, 240), (655, 330)])
    d.edge([(905, 240), (905, 330)])
    # online
    d.edge([(560, 380), (520, 380)])
    d.edge([(1010, 380), (1060, 380)])
    d.edge([(370, 330), (370, 140), (1600, 140)], "red", label="device token + message, DPA", seg=1)
    d.edge([(1120, 330), (1120, 212), (1600, 212)], "red", label="de-identified text only, DPA (P3)", seg=1)
    d.edge([(1200, 330), (1200, 282), (1600, 282)], "red", dashed=True, label="failover, same model", seg=1)
    d.edge([(905, 430), (905, 520)])
    d.edge([(820, 430), (820, 840)], label="vectors, chat turns", seg=0, at=(820, 480))
    d.edge([(290, 590), (655, 590), (655, 430)], label="drafts for approval (P2)", seg=0)
    d.edge([(1390, 860), (1390, 430)], dashed=True, label="cart events", seg=0)
    d.edge([(1320, 910), (1280, 910)], dashed=True)
    d.edge([(1480, 430), (1480, 1010)], "grey", dashed=True, label="traces and metrics\nfrom every service", seg=0)
    legend(d, 1120)
    return d


# ----- C3 · dual path -------------------------------------------------------------------------
def c3():
    d = Diagram("capstone-c3-dual-path", "Nabd Assist: offline ingestion vs online inference (capstone C3)",
                "Dual-path view. Lane A builds the index, nobody waits. Lane B answers a retailer within 6 s. The band at the bottom is how both are evaluated.",
                1900, 1200)
    d.bar(30, 70, 1840, 36, "Airflow", "assist_ingest on new or changed documents · hourly reconciliation")

    # Lane A
    d.group(20, 120, 1860, 265, "Lane A · Offline ingestion (batch, nobody waits)", "blue", dashed=False)
    d.box(40, 175, 160, 95, "Object storage", ["raw/ restricted", "clean/ for Assist"], "grey")
    d.box(240, 175, 220, 95, "Detect + parse", ["text layer → parser", "scanned → Arabic OCR",
                                                 "conf < 0.85 → Ops review queue"], "blue")
    d.box(500, 175, 180, 95, "PII scrub", ["keyed HMAC tokens", "Data Eng task"], "red")
    d.box(720, 175, 240, 95, "Chunking & metadata tagging", ["doc_id, version, audience,", "valid_until"], "blue")
    d.box(240, 300, 220, 60, "Ops review queue", ["low-confidence scans; old version stays live"], "grey")
    d.box(720, 300, 240, 60, "Reconciliation DAG", ["hourly, registry vs index"], "blue")
    d.edge([(350, 106), (350, 175)], "grey", dashed=True)
    d.edge([(200, 222), (240, 222)])
    d.edge([(460, 222), (500, 222)])
    d.edge([(680, 222), (720, 222)])
    d.edge([(350, 270), (350, 300)])

    # Shared middle
    d.box(560, 412, 340, 70, None, ["Shared by both lanes:", "same pinned model version for index and query (correctness)"],
          "yellow")
    d.box(930, 400, 200, 100, "Embedding service", ["BGE-M3 v1, pinned", "batch lane + interactive lane"], "purple")
    d.box(1170, 400, 200, 100, "Vector DB (pgvector)", ["chunks + vectors", "audience, valid_until"], "grey")
    d.edge([(960, 222), (1030, 222), (1030, 400)], label="batch lane", seg=1)
    d.edge([(1130, 450), (1170, 450)])

    # Lane B
    d.group(20, 530, 1860, 425, "Lane B · Online inference (p95 < 6 s)", "white", dashed=False)
    d.box(30, 605, 90, 90, "Retailer", [], "yellow")
    d.box(145, 605, 130, 90, "Tawreed Mobile App", [], "yellow")
    d.box(300, 605, 120, 90, "API Gateway", ["JWT, rate limit"], "yellow")
    d.box(445, 605, 140, 90, "Input safeguard", ["PII, injection", "fail closed"], "red")
    d.box(610, 600, 180, 120, "Context builder", ["intent + standalone query", "routes by intent"], "blue")
    d.box(610, 780, 180, 60, "History manager", ["last 6 turns + summary"], "blue")
    d.box(610, 870, 180, 60, "Chatbot DB", ["masked, 90 days"], "grey")
    d.box(930, 600, 320, 100, "Retrieve + re-rank", ["audience + valid_until filter in the SQL", "K 20 → 5"], "blue")
    d.box(930, 760, 170, 60, "Read-only lookup", ["(a) retailer id from JWT"], "blue")
    d.box(930, 850, 170, 70, "Support desk", ["(c) high-risk: complaint,", "legal threat, payment dispute"], "yellow")
    d.box(1150, 820, 180, 70, "Fallback", ["FAQ, extractive answer,", "rule menu"], "blue")
    d.box(1300, 600, 160, 100, "LLMClient", ["answer from these", "chunks only"], "blue")
    d.box(1490, 600, 160, 100, "Output safeguard", ["numbers must match", "a source (P1)"], "red")
    d.box(1680, 600, 180, 100, "Response", ["answer, sources,", "\"talk to support\""], "blue")
    # p95 tags
    d.box(430, 707, 170, 36, None, ["550 ms, in parallel with", "the Context builder"], "yellow")
    d.box(940, 708, 200, 22, None, ["embed + search 80 · re-rank 120"], "yellow")
    d.box(1300, 708, 120, 22, None, ["generate 3,500"], "yellow")
    d.box(1490, 708, 90, 22, None, ["300 ms"], "yellow")
    d.box(1680, 708, 180, 22, None, ["total ~4.7 s of 6 s"], "yellow")

    d.edge([(120, 650), (145, 650)])
    d.edge([(275, 650), (300, 650)])
    d.edge([(420, 650), (445, 650)])
    d.edge([(585, 650), (610, 650)])
    d.edge([(790, 650), (930, 650)], label="(b) documents")
    d.edge([(790, 690), (900, 690), (900, 790), (930, 790)])
    d.edge([(790, 710), (880, 710), (880, 885), (930, 885)])
    d.edge([(700, 720), (700, 780)], both=True)
    d.edge([(700, 840), (700, 870)], both=True)
    d.edge([(1030, 600), (1030, 500)])
    d.edge([(1200, 600), (1200, 500)])
    d.edge([(1250, 650), (1300, 650)])
    d.edge([(1460, 650), (1490, 650)])
    d.edge([(1650, 650), (1680, 650)])
    d.edge([(1240, 700), (1240, 820)], dashed=True,
           label="Vector DB or provider down:\nFAQ, extractive answer, rule menu", seg=0, lw=200)
    d.edge([(1100, 790), (1125, 790), (1125, 935), (1620, 935), (1620, 700)], label="(a) template with slots, no LLM (P1)", seg=2)

    # Evaluation band
    d.group(20, 975, 1860, 135, "Evaluation (Session 6)", "grey", dashed=False)
    d.box(40, 1010, 200, 60, "Golden set (120 cases)", ["assist_golden_v1, masked"], "grey")
    d.box(290, 1010, 300, 60, "assist-eval gate in CI", ["blocks merge if faithfulness or", "recall@5 drop > 2 pts"], "red")
    d.box(800, 1010, 200, 60, "Langfuse traces", ["one per message, masked"], "grey")
    d.box(1050, 1010, 260, 60, "Judge", ["5% sample + thumbs-down + handoffs"], "purple")
    d.box(1360, 1010, 260, 60, "Feedback loop", ["weekly review, 6 causes"], "blue")
    d.edge([(240, 1040), (290, 1040)])
    d.edge([(1000, 1040), (1050, 1040)])
    d.edge([(1310, 1040), (1360, 1040)])
    d.edge([(1490, 1070), (1490, 1092), (140, 1092), (140, 1070)], label="fixed cases join the golden set", seg=1)
    legend(d, 1135)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", help="directory for rough SVG previews (keep it outside the repo)")
    args = ap.parse_args()
    diagrams = [c1(), c2(), c3()]
    problems = [p for d in diagrams for p in check(d)]
    for p in problems:
        print("FAIL", p)
    if problems:
        return 1
    for d in diagrams:
        (OUT / f"{d.name}.drawio").write_text(d.xml(), encoding="utf-8")
        print(f"wrote diagrams/src/{d.name}.drawio: {len(d.boxes)} boxes, {len(d.edges)} edges, layout check OK")
        if args.svg:
            pathlib.Path(args.svg).mkdir(parents=True, exist_ok=True)
            (pathlib.Path(args.svg) / f"{d.name}.svg").write_text(d.svg(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
