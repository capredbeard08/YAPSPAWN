"""Reusable Engine 3 scene templates. Each returns fn(d, t, du).

Ported as is from the owner's "stick video studio" skill kit.py.
"""
import math
from .engine import line, circle, rect, text, counter, tag, arrow, fig, ground, WHITE, GREY, YEL, FB, FBOLD

G = 1330  # ground y
HY = 800  # header y

def _hdr(d, t, header, col=WHITE, at=0.3, size=56):
    if header: text(d, t, 540, HY, header, size, at, col)

# ---------- props ----------
def cup(d, t, x, y, t0, label=None):
    line(d, t, x - 40, y - 90, x - 30, y, t0, 0.3); line(d, t, x + 40, y - 90, x + 30, y, t0 + 0.1, 0.3)
    line(d, t, x - 30, y, x + 30, y, t0 + 0.2, 0.2); line(d, t, x - 46, y - 90, x + 46, y - 90, t0 + 0.3, 0.2)
    if label: tag(d, t, x, y - 45, label, t0 + 0.5, 26)

def phone(d, t, x, y, t0, check=False, label=None):
    rect(d, t, x - 55, y - 100, x + 55, y + 100, t0, 0.5, 6)
    line(d, t, x - 15, y + 80, x + 15, y + 80, t0 + 0.5, 0.2, 5)
    if check:
        line(d, t, x - 30, y, x - 8, y + 25, t0 + 0.8, 0.2, 7, YEL); line(d, t, x - 8, y + 25, x + 35, y - 30, t0 + 1.0, 0.2, 7, YEL)
    if label: text(d, t, x, y - 10, label, 30, t0 + 0.7)

def coinjar(d, t, x, y, t0, fill=0.5, label="", wdt=160, hgt=210, grow=True, du=2.0):
    line(d, t, x - wdt / 2, y - hgt, x - wdt / 2, y, t0, 0.3); line(d, t, x + wdt / 2, y - hgt, x + wdt / 2, y, t0, 0.3)
    line(d, t, x - wdt / 2, y, x + wdt / 2, y, t0 + 0.3, 0.2)
    line(d, t, x - wdt / 2 - 12, y - hgt, x + wdt / 2 + 12, y - hgt, t0 + 0.4, 0.2)
    f = fill * (min(1, max(0, (t - t0 - 0.5) / max(0.5, du - 0.8))) if grow else 1)
    hh = (hgt - 20) * f
    for i in range(int(hh // 22)):
        yy = y - 14 - i * 22
        d.ellipse([x - wdt / 2 + 14, yy - 9, x + wdt / 2 - 14, yy + 9], outline=WHITE, width=4)
    if label: text(d, t, x, y + 40, label, 32, t0 + 0.5, GREY)

def house(d, t, x, y, t0, s=1.0):
    line(d, t, x - 100 * s, y - 110 * s, x, y - 200 * s, t0, 0.3); line(d, t, x, y - 200 * s, x + 100 * s, y - 110 * s, t0 + 0.2, 0.3)
    rect(d, t, x - 80 * s, y - 110 * s, x + 80 * s, y, t0 + 0.4, 0.5, 6)
    rect(d, t, x - 20 * s, y - 60 * s, x + 20 * s, y, t0 + 0.9, 0.3, 5)

def bag(d, t, x, y, t0, label=None):
    rect(d, t, x - 70, y - 120, x + 70, y, t0, 0.5)
    line(d, t, x - 35, y - 120, x - 25, y - 170, t0 + 0.5, 0.2); line(d, t, x + 35, y - 120, x + 25, y - 170, t0 + 0.5, 0.2)
    line(d, t, x - 25, y - 170, x + 25, y - 170, t0 + 0.7, 0.2)
    if label: text(d, t, x, y - 60, label, 30, t0 + 0.8)

def box(d, t, x, y, t0, label, w=220, h=170):
    rect(d, t, x - w / 2, y - h, x + w / 2, y, t0, 0.5)
    text(d, t, x, y - h / 2, label, 34, t0 + 0.5)

PROPS = {"cup": cup, "phone": phone, "house": house, "bag": bag}

def _prop(d, t, kind, x, y, t0, label=None):
    if kind == "cup": cup(d, t, x, y, t0, label)
    elif kind == "phone": phone(d, t, x, y, t0, label=label)
    elif kind == "phonecheck": phone(d, t, x, y, t0, check=True)
    elif kind == "house": house(d, t, x, y, t0, 0.8)
    elif kind == "bag": bag(d, t, x, y, t0, label)
    elif kind == "jar": coinjar(d, t, x, y, t0, 0.8, "", 130, 170, False)
    elif kind == "box": box(d, t, x, y, t0, label or "")

POSES = {"stand": dict(), "up": dict(la=150, ra=150), "point": dict(ra=95), "hold": dict(ra=75),
         "shrug": dict(la=120, ra=120), "down": dict(la=8, ra=8), "both": dict(la=70, ra=70)}

# ---------- templates ----------
def one(header=None, pose="stand", prop=None, prop_label=None, tagtxt=None, walk=False, bounce=False, hcol=WHITE):
    def f(d, t, du):
        ground(d, t, 0)
        fig(d, t, 420, G, 0.0, walk=walk, bounce=bounce, **POSES[pose])
        if prop: _prop(d, t, prop, 640, G - 120 if prop in ("cup", "phone", "phonecheck") else G, 0.7, prop_label)
        if tagtxt: tag(d, t, 420, 1060, tagtxt, 0.9, 32)
        _hdr(d, t, header, hcol)
    return f

def two(header=None, ltag=None, rtag=None, lpose="stand", rpose="stand", lprop=None, rprop=None, lpl=None, rpl=None, divider=False, rbounce=False, hcol=WHITE):
    def f(d, t, du):
        if divider: line(d, t, 540, 900, 540, G + 20, 0.0, 0.5, 4, GREY)
        else: ground(d, t, 0)
        fig(d, t, 300, G, 0.0, **POSES[lpose])
        fig(d, t, 780, G, 0.3, bounce=rbounce, **POSES[rpose])
        if lprop: _prop(d, t, lprop, 300, 1080 if lprop in ("cup", "phone", "phonecheck") else 1080, 0.8, lpl)
        if rprop: _prop(d, t, rprop, 780, 1080, 1.0, rpl)
        if ltag: tag(d, t, 300, 930, ltag, 0.9, 30)
        if rtag: tag(d, t, 780, 930, rtag, 1.2, 30)
        _hdr(d, t, header, hcol)
    return f

def big(main, sub=None, col=YEL):
    def f(d, t, du):
        size = 110 if len(main) <= 12 else 84 if len(main) <= 18 else 64
        text(d, t, 540, 1040, main, size, 0.1, col, FB)
        if sub: text(d, t, 540, 1170, sub, 44, 0.6, GREY)
    return f

def count(v0, v1, header=None, sub=None, fmt="${:,.0f}", col=WHITE):
    def f(d, t, du):
        _hdr(d, t, header, GREY)
        counter(d, t, 540, 1060, v0, v1, 0.2, max(0.5, du * 0.75), 130, fmt, col)
        if sub: text(d, t, 540, 1190, sub, 44, 0.5, GREY)
    return f

def vs(lname, lval, rname, rval, header=None, fmt="${:,.0f}", rcol=YEL):
    def f(d, t, du):
        _hdr(d, t, header)
        text(d, t, 300, 960, lname, 40, 0.2, GREY); text(d, t, 780, 960, rname, 40, 0.4, GREY)
        counter(d, t, 300, 1060, 0, lval, 0.3, max(0.5, du * 0.6), 84, fmt)
        counter(d, t, 780, 1060, 0, rval, 0.5, max(0.5, du * 0.6), 84, fmt, rcol)
        line(d, t, 540, 930, 540, 1140, 0.1, 0.4, 4, GREY)
    return f

def bars(header=None, n=10, growth=1.27, flat=False, arrow_on=True):
    def f(d, t, du):
        line(d, t, 140, G, 940, G, 0.0, 0.4, 5, GREY)
        for i in range(n):
            tt = 0.3 + i * (du - 0.8) / n
            h = 60 + 18 * i if flat else 40 * (growth ** i)
            if t > tt:
                k = min(1, (t - tt) / 0.35); x = 170 + i * (780 / n)
                d.rectangle([x, G - min(h, 430) * k, x + 780 / n - 26, G], outline=WHITE, width=5)
        _hdr(d, t, header)
        if arrow_on: arrow(d, t, 230, 1220, 880, 900, du * 0.55, 0.6, 6, YEL)
    return f

def dots(n, header=None, cols=19, fill_to=None):
    def f(d, t, du):
        gap = 30; x0 = 540 - (cols - 1) * gap / 2; y0 = 880
        k = int(n * min(1, max(0, (t - 0.2) / max(0.5, du - 1.0))))
        for i in range(k):
            cx = x0 + (i % cols) * gap; cy = y0 + (i // cols) * gap
            col = YEL if fill_to and i < fill_to else WHITE
            d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=col)
        _hdr(d, t, header)
    return f

def _track(d, t, t0, y=1180, x1=150, x2=930, ticks=30):
    line(d, t, x1, y, x2, y, t0, 0.5, 5, GREY)
    for i in range(ticks + 1):
        x = x1 + (x2 - x1) * i / ticks
        line(d, t, x, y - (16 if i % 5 == 0 else 8), x, y + (16 if i % 5 == 0 else 8), t0 + 0.3 + i * 0.01, 0.1, 4, GREY)
    line(d, t, x2, y, x2, y - 150, t0 + 0.6, 0.3, 6)
    if t > t0 + 0.9: d.polygon([(x2, y - 150), (x2 + 70, y - 125), (x2, y - 100)], outline=WHITE, width=5)

def race(header=None, a=0, b=0, a2=None, b2=None, back=False, winner=False, tagtxt=None):
    """two runners on a 30-step track; a/b positions, move to a2/b2 over the beat"""
    def tx(i): return 150 + 780 * i / 30
    def f(d, t, du):
        _track(d, t, 0.0)
        k = min(1, max(0, (t - 0.6) / max(0.4, du - 1.0)))
        pa = a + ((a2 if a2 is not None else a) - a) * k
        pb = b + ((b2 if b2 is not None else b) - b) * k
        moving_a = a2 is not None and k < 1; moving_b = b2 is not None and k < 1
        fig(d, t, tx(pa), 1180, 0.1, s=0.8, walk=moving_a, dur=0.4, **(POSES["up"] if winner and pa >= 29 else {}))
        fig(d, t, tx(pb) - 20, 1180, 0.3, s=0.8, walk=moving_b, dur=0.4)
        if back: arrow(d, t, tx(b), 960, tx(b2 if b2 is not None else 0), 960, 0.5, 0.8, 6, YEL)
        if tagtxt: tag(d, t, 540, 1290, tagtxt, du * 0.5, 30)
        _hdr(d, t, header, YEL)
    return f

def jar(header=None, fill=0.9, label="", who=True, coins=4):
    def f(d, t, du):
        ground(d, t, 0)
        if who: fig(d, t, 330, G, 0.0, **POSES["hold"])
        coinjar(d, t, 720, G, 0.5, fill, label, du=du)
        for i in range(coins):
            tt = 1.0 + i * (du - 1.2) / coins
            if t > tt and who:
                k = min(1, (t - tt) / 0.6)
                cx = 420 + 300 * k; cy = 1200 - math.sin(k * math.pi) * 160 - 20 * k
                if k < 1: d.ellipse([cx - 18, cy - 18, cx + 18, cy + 18], outline=WHITE, width=5)
        _hdr(d, t, header)
    return f

def leaky(header=None, leak=True, label=""):
    def f(d, t, du):
        ground(d, t, 0)
        fig(d, t, 330, G, 0.0, **POSES["hold"])
        x, y = 700, G
        line(d, t, x - 90, y - 220, x - 70, y, 0.5, 0.3); line(d, t, x + 90, y - 220, x + 70, y, 0.5, 0.3); line(d, t, x - 70, y, x + 70, y, 0.8, 0.2)
        line(d, t, x - 100, y - 220, x + 100, y - 220, 0.9, 0.2)
        lvl = 0.6 + 0.2 * math.sin(t * 2) if not leak else max(0.1, 0.7 - 0.25 * (t / max(1, du)))
        if t > 1.0: line(d, t, x - 80 + 10 * (1 - lvl), y - 220 * lvl, x + 80 - 10 * (1 - lvl), y - 220 * lvl, 1.0, 0.3, 5, GREY)
        if leak and t > 1.2:
            for i, hx in enumerate((x - 76, x + 74, x - 50)):
                yy = y - 60 - i * 40
                for j in range(3):
                    p = ((t * 1.5 + j / 3 + i * 0.2) % 1)
                    dx = (-1 if hx < x else 1) * (10 + p * 60)
                    d.ellipse([hx + dx - 6, yy + p * p * 120 - 6, hx + dx + 6, yy + p * p * 120 + 6], fill=WHITE)
        if label: text(d, t, x, y + 40, label, 32, 0.8, GREY)
        _hdr(d, t, header)
    return f

def bridge(header=None, planks=8, walk=True):
    def f(d, t, du):
        line(d, t, 100, 1250, 260, 1250, 0.0, 0.3); line(d, t, 260, 1250, 230, 1400, 0.2, 0.3)
        line(d, t, 820, 1250, 980, 1250, 0.0, 0.3); line(d, t, 820, 1250, 850, 1400, 0.2, 0.3)
        k = min(planks, int(max(0, t - 0.5) / max(0.2, (du - 0.8) / planks)) + 1)
        for i in range(k):
            x = 270 + i * (550 / planks)
            d.rectangle([x, 1240, x + 550 / planks - 10, 1260], outline=WHITE, width=4)
        fx = 200 + (k / planks) * 560
        fig(d, t, min(fx, 900), 1240, 0.2, s=0.8, walk=walk, dur=0.4)
        _hdr(d, t, header)
    return f

def stairs(header=None, steps=7, reach=7, stop=False):
    def f(d, t, du):
        for i in range(steps):
            x = 180 + i * 100; y = G - i * 70
            line(d, t, x, y, x + 100, y, 0.1 + i * 0.1, 0.15); line(d, t, x + 100, y, x + 100, y - 70, 0.15 + i * 0.1, 0.1)
        k = min(reach, int(max(0, t - 0.8) / max(0.2, (du - 1.0) / max(1, reach))))
        fig(d, t, 230 + k * 100, G - k * 70, 0.3, s=0.7, walk=(k < reach), dur=0.4)
        if t > 0.8:
            x = 180 + (steps - 1) * 100 + 50; y = G - (steps - 1) * 70 - 70
            text(d, t, x + 40, y - 10, "GOAL", 34, 0.8, YEL)
        _hdr(d, t, header)
    return f

def rocket(header=None, lift=True):
    def f(d, t, du):
        ground(d, t, 0)
        k = max(0, (t - 1.2) / max(0.5, du - 1.2)) if lift else 0
        oy = -k * k * 420
        x = 540; y = G - 20 + oy
        line(d, t, x, y - 300, x - 50, y - 200, 0.0, 0.3); line(d, t, x, y - 300, x + 50, y - 200, 0.0, 0.3)
        rect(d, t, x - 50, y - 200, x + 50, y, 0.3, 0.5)
        line(d, t, x - 50, y - 50, x - 90, y, 0.8, 0.2); line(d, t, x + 50, y - 50, x + 90, y, 0.8, 0.2)
        circle(d, t, x, y - 130, 22, 0.9, 0.3, 5)
        if k > 0:
            for i in range(5):
                p = (t * 3 + i / 5) % 1
                d.line([(x - 20 + i * 10, y + 10), (x - 20 + i * 10 + (i - 2) * 6, y + 30 + p * 90)], fill=GREY, width=5)
        _hdr(d, t, header)
    return f

def axe(header=None, sharp=False):
    def f(d, t, du):
        ground(d, t, 0)
        # tree
        line(d, t, 760, G, 760, 900, 0.0, 0.5, 10); line(d, t, 840, G, 840, 900, 0.0, 0.5, 10)
        circle(d, t, 800, 840, 130, 0.4, 0.6, 6)
        sw = math.sin(t * (6 if not sharp else 3)) * 30
        fig(d, t, 520, G, 0.2, la=40, ra=80 + sw)
        a = math.radians(80 + sw); hx = 520 + 72 * math.sin(a); hy = G - 128 + 72 * math.cos(a)
        if t > 0.9:
            d.line([(hx, hy), (hx + 90, hy - 40)], fill=WHITE, width=7)
            d.polygon([(hx + 80, hy - 70), (hx + 120, hy - 50), (hx + 100, hy - 10)], outline=YEL if sharp else WHITE, width=5)
        if sharp and t > 1.2:
            for i in range(3):
                d.line([(700, 1120 + i * 30), (650 - i * 20, 1100 + i * 30)], fill=YEL, width=4)
        _hdr(d, t, header)
    return f

def bamboo(header=None, grow=False, years=None):
    def f(d, t, du):
        ground(d, t, 0)
        fig(d, t, 300, G, 0.0, **POSES["hold"])
        h = 30 if not grow else 30 + 480 * min(1, max(0, (t - 0.8) / max(0.5, du - 1.0)))
        x = 680
        line(d, t, x, G, x, G - h, 0.4, 0.3, 9)
        seg = int(h // 70)
        for i in range(seg):
            y = G - 70 * (i + 1)
            d.line([(x - 12, y), (x + 12, y)], fill=WHITE, width=6)
            if i % 2 == 0: d.line([(x, y), (x + 50, y - 30)], fill=WHITE, width=5)
        if years: tag(d, t, x, G + 60, years, 0.6, 30)
        _hdr(d, t, header)
    return f

def shovels(header=None, crowd=4, seller=True):
    def f(d, t, du):
        ground(d, t, 0)
        for i in range(crowd):
            x = 140 + i * 120
            fig(d, t, x, G, 0.1 + i * 0.1, s=0.7, walk=True, dur=0.4)
            if t > 0.8: d.line([(x + 40, G - 80), (x + 70, G - 10)], fill=WHITE, width=5)
        if seller:
            rect(d, t, 700, 1130, 960, G, 0.6, 0.5)
            text(d, t, 830, 1090, "SHOVELS", 34, 1.0, YEL)
            fig(d, t, 830, 1130, 0.9, s=0.6, **POSES["up"])
        _hdr(d, t, header)
    return f

def calendar(header=None, days=30, mark=0, slip=None):
    def f(d, t, du):
        cols = 7; cw = 110; x0 = 540 - cols * cw / 2; y0 = 900
        for i in range(days):
            x = x0 + (i % cols) * cw; y = y0 + (i // cols) * 90
            d.rectangle([x + 6, y, x + cw - 6, y + 80], outline=GREY, width=3)
            k = int(mark * min(1, max(0, (t - 0.3) / max(0.4, du - 0.8))))
            if i < k:
                col = (230, 80, 80) if slip is not None and i == slip else YEL
                d.line([(x + 26, y + 20), (x + cw - 26, y + 60)], fill=col, width=7); d.line([(x + cw - 26, y + 20), (x + 26, y + 60)], fill=col, width=7)
        _hdr(d, t, header)
    return f

def circle_people(header=None, n=5, mid="YOU"):
    def f(d, t, du):
        cx, cy = 540, 1120
        for i in range(n):
            a = 2 * math.pi * i / n - math.pi / 2
            x = cx + 260 * math.cos(a); y = cy + 220 * math.sin(a) + 90
            fig(d, t, x, y, 0.2 + i * 0.15, s=0.55)
        tag(d, t, cx, cy, mid, 0.9, 34)
        _hdr(d, t, header)
    return f

def wave(header=None, dip_at=0.3, label_dip="DAY 3"):
    def f(d, t, du):
        x0, x1, yb = 150, 930, 1250
        k = min(1, max(0, (t - 0.2) / max(0.5, du - 0.6)))
        pts = []
        for i in range(int(100 * k) + 1):
            u = i / 100; x = x0 + (x1 - x0) * u
            yv = 0.9 * math.exp(-((u - 0.05) ** 2) / 0.01) + 0.15 + 1.5 * max(0, u - dip_at) ** 1.1
            pts.append((x, yb - yv * 330))
        if len(pts) > 1: d.line(pts, fill=WHITE, width=7)
        line(d, t, x0, yb, x1, yb, 0.0, 0.4, 4, GREY)
        if k > dip_at + 0.05: text(d, t, x0 + (x1 - x0) * dip_at, yb + 50, label_dip, 36, 0.0, YEL)
        _hdr(d, t, header)
    return f
