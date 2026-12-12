"""Inline SVG overview of the model: how rain becomes the brook level at Steventon.

Two layouts of the same diagram, as with the charts: a left-to-right one for wide screens
and a top-to-bottom one for phones (CSS shows one or the other). Colours come from the
page's CSS variables, so it follows light and dark mode.
"""
from html import escape

TITLE = "How rain becomes the brook level"
DESC = ("Rain fills a soil tank, which loses water to evaporation. What the soil cannot hold passes on after a delay "
        "of about {delay} hours and splits three ways: 54% to a fast tank that drains in days, 36% to a slow tank "
        "standing for the chalk that drains over months, and 10% straight to the brook. All three swap water with "
        "neighbouring chalk. Their outflows add up to the flow, which a fitted curve turns into a level. Heavy rain on "
        "the day and the day before adds a quick storm rise on top, sized by how high the brook already is. That "
        "gives the daily peak level at Steventon. In a forecast, the latest gauge readings correct the result.")


class _Svg:
    def __init__(self, cls, w, h, uid, title_size, sub_size):
        self.cls, self.w, self.h, self.uid = cls, w, h, uid
        self.ts, self.ss = title_size, sub_size
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, cls="dg-lab", anchor="middle", size=None):
        sz = f' font-size="{size}"' if size else ""
        self.add(f'<text class="{cls}" x="{x}" y="{y}" text-anchor="{anchor}"{sz}>{escape(s)}</text>')

    def lines(self, cx, cy, title, sub=()):
        """Bold title line(s) then sub lines, centred as a block on (cx, cy)."""
        title = [title] if isinstance(title, str) else list(title)
        lh_t, lh_s = self.ts * 1.2, self.ss * 1.3
        total = len(title) * lh_t + len(sub) * lh_s
        y = cy - total / 2
        for t in title:
            y += lh_t
            self.text(cx, round(y - lh_t * .22, 1), t, "dg-title", size=self.ts)
        for s in sub:
            y += lh_s
            self.text(cx, round(y - lh_s * .25, 1), s, "dg-sub", size=self.ss)

    def box(self, x, y, w, h, title, sub=(), cls="dg-box"):
        self.add(f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/>')
        self.lines(x + w / 2, y + h / 2, title, sub)

    def tank(self, x, y, w, h, fill, title, sub=()):
        """Open-topped tank with water up to `fill` of its height."""
        wy = y + h * (1 - fill)
        self.add(f'<path class="dg-water" d="M{x + 1.5},{wy:.1f} H{x + w - 1.5} V{y + h - 6} '
                 f'Q{x + w - 1.5},{y + h - 1.5} {x + w - 6},{y + h - 1.5} H{x + 6} '
                 f'Q{x + 1.5},{y + h - 1.5} {x + 1.5},{y + h - 6} Z"/>')
        self.add(f'<path class="dg-tank" d="M{x},{y} V{y + h - 8} Q{x},{y + h} {x + 8},{y + h} '
                 f'H{x + w - 8} Q{x + w},{y + h} {x + w},{y + h - 8} V{y}"/>')
        self.lines(x + w / 2, y + h / 2 + 2, title, sub)

    def path(self, d, cls="dg-flow", arrow=True):
        m = f' marker-end="url(#dg-head-{self.uid})"' if arrow else ""
        self.add(f'<path class="{cls}" d="{d}"{m}/>')

    def render(self, delay):
        head = (f'<defs><marker id="dg-head-{self.uid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                f'markerHeight="7" orient="auto-start-reverse"><path class="dg-head" d="M0,0 L10,5 L0,10 z"/>'
                f'</marker></defs>')
        return (f'<svg class="chart diagram {self.cls}" viewBox="0 0 {self.w} {self.h}" role="img" '
                f'aria-labelledby="dg-t-{self.uid} dg-d-{self.uid}" xmlns="http://www.w3.org/2000/svg">'
                f'<title id="dg-t-{self.uid}">{TITLE}</title><desc id="dg-d-{self.uid}">'
                f'{escape(DESC.format(delay=delay))}</desc>{head}{"".join(self.parts)}</svg>')


def _wide(soil, delay):
    s = _Svg("wide", 720, 332, "w", 13, 11.5)
    # inputs and the soil
    s.box(0, 128, 88, 64, "Rain", ["gauges, then", "forecasts"], "dg-box dg-in")
    s.path("M88,160 H110")
    s.tank(114, 112, 100, 96, .45, "Soil tank", [f"holds ~{soil} mm"])
    s.path("M164,106 V70")
    s.text(164, 60, "Evaporation", "dg-lab")
    # delay and the three-way split
    s.path("M214,160 H270", arrow=False)
    s.text(242, 140, "delay", "dg-lab")
    s.text(242, 153, f"~{delay} h", "dg-lab")
    for y, pct in ((76, "54%"), (160, "36%"), (244, "10%")):
        s.path(f"M270,160 V{y} H314")
        s.text(292, y - 6, pct, "dg-lab")
    s.text(388, 32, "all three swap water with neighbouring chalk", "dg-lab")
    s.tank(318, 48, 140, 56, .4, "Fast tank", ["drains in days"])
    s.tank(318, 124, 140, 72, .7, "Slow tank", ["the chalk: months"])
    s.box(318, 220, 140, 48, "Direct", ["straight to the brook"])
    # flow to level
    s.path("M458,76 H482 V160", arrow=False)
    s.path("M458,244 H482 V160", arrow=False)
    s.path("M458,160 H504")
    s.box(508, 124, 92, 72, ["Flow to", "level"], ["fitted curve"])
    s.path("M600,160 H622")
    s.box(626, 116, 94, 88, "Brook level", ["daily peak at", "Steventon"], "dg-box dg-out")
    # the storm rise: a second, quick route from rain to the peak
    s.box(626, 238, 94, 48, "+ Storm rise", ["after heavy rain"])
    s.path("M673,238 V208")
    s.path("M554,196 V262 H622", "dg-effect")
    s.text(590, 255, "sets size", "dg-lab")
    s.path("M44,192 V318 H690 V290", "dg-effect")
    s.text(360, 312, "heavy rain on the day and the day before", "dg-lab")
    # forecasts only: correct to the gauge
    s.box(626, 26, 94, 48, "Gauge", ["latest readings"], "dg-box dg-in")
    s.path("M673,74 V112", "dg-effect")
    s.text(667, 98, "corrects", "dg-lab", anchor="end")
    return s.render(delay)


def _narrow(soil, delay):
    s = _Svg("narrow", 360, 662, "n", 15, 13)
    cx = 170
    s.box(110, 8, 120, 66, "Rain", ["gauges, then", "forecasts"], "dg-box dg-in")
    s.path(f"M{cx},74 V96")
    s.tank(110, 100, 120, 80, .45, "Soil tank", [f"holds ~{soil} mm"])
    s.path("M122,96 L72,56")
    s.text(56, 44, "Evaporation", "dg-lab", size=13)
    s.path(f"M{cx},180 V214", arrow=False)
    s.text(cx + 8, 202, f"delay ~{delay} h", "dg-lab", anchor="start", size=13)
    for x, pct in ((58, "54%"), (170, "36%"), (282, "10%")):
        s.path(f"M{cx},214 H{x} V240")
        s.text(x + 9, 233, pct, "dg-lab", anchor="start", size=13)
    s.tank(8, 244, 100, 78, .4, "Fast tank", ["drains in", "days"])
    s.tank(120, 244, 100, 78, .7, "Slow tank", ["the chalk:", "months"])
    s.box(232, 244, 100, 78, "Direct", ["straight to", "the brook"])
    for x in (58, 170, 282):
        s.path(f"M{x},322 V346", arrow=False)
    s.path("M58,346 H282", arrow=False)
    s.path(f"M{cx},346 V394")
    for i, t in enumerate(["all three swap water", "with neighbouring chalk"]):
        s.text(cx + 10, 368 + i * 16, t, "dg-lab", anchor="start", size=13)
    s.box(110, 398, 120, 66, "Flow to level", ["fitted curve"])
    # storm rise on the right, fed by rain directly; gauge on the left
    s.path("M230,41 H342 V482", "dg-effect")
    s.text(286, 34, "heavy rain", "dg-lab", size=13)
    s.box(246, 486, 106, 66, "+ Storm rise", ["after heavy", "rain"])
    s.path("M230,431 H299 V482", "dg-effect")
    s.text(266, 424, "sets size", "dg-lab", size=13)
    s.box(8, 486, 100, 66, "Gauge", ["latest", "readings"], "dg-box dg-in")
    s.path(f"M{cx},464 V584")
    s.path("M299,552 V621 H244")
    s.path("M58,552 V621 H96", "dg-effect")
    s.text(64, 576, "corrects", "dg-lab", anchor="start", size=13)
    s.box(100, 588, 140, 66, "Brook level", ["daily peak at", "Steventon"], "dg-box dg-out")
    return s.render(delay)


def model_diagram(params):
    soil = round(params.get("X1", 130) / 10) * 10
    delay = round(params.get("X4", 1.66) * 24)
    return _wide(soil, delay) + _narrow(soil, delay)


CSS = """
.diagram{width:100%;height:auto;display:block;margin:6px 0}
.diagram .dg-box{fill:var(--surface);stroke:var(--axis);stroke-width:1.5}
.diagram .dg-in{fill:var(--plane)}
.diagram .dg-out{stroke:var(--fc);stroke-width:2.5}
.diagram .dg-tank{fill:none;stroke:var(--ink2);stroke-width:2}
.diagram .dg-water{fill:var(--water);opacity:.2}
@media (prefers-color-scheme:dark){.diagram .dg-water{opacity:.34}}
.diagram .dg-flow{fill:none;stroke:var(--ink2);stroke-width:2}
.diagram .dg-effect{fill:none;stroke:var(--ink2);stroke-width:1.6;stroke-dasharray:5 4}
.diagram .dg-head{fill:var(--ink2)}
.diagram .dg-title{fill:var(--ink);font-weight:600}
.diagram .dg-sub{fill:var(--ink2)}
.diagram .dg-lab{fill:var(--ink2);font-size:11.5px;stroke:var(--surface);stroke-width:4px;paint-order:stroke;
stroke-linejoin:round}
@media (forced-colors:active){.diagram .dg-box,.diagram .dg-tank,.diagram .dg-flow,.diagram .dg-effect{stroke:CanvasText}
.diagram .dg-head,.diagram .dg-title,.diagram .dg-sub,.diagram .dg-lab{fill:CanvasText}
.diagram .dg-water{fill:Highlight}.diagram .dg-out{stroke:Highlight}}
"""
