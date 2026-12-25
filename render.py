"""Pillow drawing for Freefall Helper: droplet companion, pills, voice bar, panel.

Everything is drawn supersampled and scaled down, so edges are smooth. Sizes
are logical pixels times the display scale `s`.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

ORANGE = (238, 118, 72)
ORANGE_LIGHT = (250, 168, 128)
AMBER = (245, 184, 65)
PINK = (233, 84, 120)
GREEN = (52, 199, 123)
PANEL = (23, 24, 28)
CARD = (32, 33, 38)
CARD_HI = (40, 41, 47)
BORDER = (48, 50, 57)
TEXT = (242, 243, 245)
DIM = (152, 155, 164)
FAINT = (92, 95, 104)
WHITE = (255, 255, 255)

STATE_COLOR = {"orange": ORANGE, "amber": AMBER, "pink": PINK, "green": GREEN}


@lru_cache(maxsize=64)
def font(size: float, weight: str = "regular") -> ImageFont.FreeTypeFont:
    names = {"regular": "segoeui.ttf", "semibold": "seguisb.ttf", "bold": "segoeuib.ttf", "mono": "consola.ttf"}
    try:
        return ImageFont.truetype(os.path.join(FONTS, names[weight]), max(1, round(size)))
    except OSError:
        return ImageFont.load_default()


def text_w(text: str, size: float, weight: str = "regular") -> float:
    return font(size, weight).getlength(text)


def lighten(c, k):
    return tuple(round(v + (255 - v) * k) for v in c[:3])


# ---------------------------------------------------------------- droplet

def _drop_poly(cx, cy, r, d, angle=225):
    """Teardrop: a circle plus the triangle from its tip to the tangent points."""
    th = math.radians(angle)
    tx, ty = cx + d * math.cos(th), cy + d * math.sin(th)
    a = math.acos(r / d)
    p1 = (cx + r * math.cos(th + a), cy + r * math.sin(th + a))
    p2 = (cx + r * math.cos(th - a), cy + r * math.sin(th - a))
    return (tx, ty), [(tx, ty), p1, p2]


def _drop_mask(size, cx, cy, r, d):
    m = Image.new("L", size, 0)
    g = ImageDraw.Draw(m)
    g.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    _, poly = _drop_poly(cx, cy, r, d)
    g.polygon(poly, fill=255)
    return m


def droplet(s: float, color=ORANGE, icon: str | None = None, rings: float | None = None,
            shimmer: float | None = None, radius: float = 15, glow: bool = True):
    """Return (RGBA image, (tip_x, tip_y)). rings/shimmer are animation phases 0..1."""
    k = 4
    r = radius * s * k
    d = r * 2.0
    stroke = 2.2 * s * k
    span = r * 3.3 if rings is not None else r * 1.9
    size = int(2 * span + r * 1.2)
    cx = cy = size / 2 + r * 0.35
    W = (size, size)
    img = Image.new("RGBA", W, (0, 0, 0, 0))

    if glow:
        gm = _drop_mask(W, cx, cy, r * 1.05, d * 1.05).filter(ImageFilter.GaussianBlur(r * 0.55))
        gl = Image.new("RGBA", W, color + (0,))
        gl.putalpha(gm.point(lambda v: int(v * 0.55)))
        img.alpha_composite(gl)

    if rings is not None:
        rl = Image.new("RGBA", W, (0, 0, 0, 0))
        g = ImageDraw.Draw(rl)
        for i in range(2):
            ph = (rings + i * 0.5) % 1.0
            rr = r * (1.25 + ph * 1.9)
            alpha = int(200 * (1 - ph) ** 1.3)
            g.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=color + (alpha,), width=int(r * 0.16))
        img.alpha_composite(rl)

    # white outline
    outline = _drop_mask(W, cx, cy, r + stroke, d + stroke * 1.6)
    ol = Image.new("RGBA", W, WHITE + (255,))
    ol.putalpha(outline)
    img.alpha_composite(ol)

    # body with a diagonal gradient
    body_mask = _drop_mask(W, cx, cy, r, d)
    grad = Image.new("RGBA", W)
    gd = ImageDraw.Draw(grad)
    light, dark = lighten(color, 0.35), color
    top, bottom = cy - d * 0.75, cy + r
    steps = 48
    for i in range(steps):
        t = i / (steps - 1)
        c = tuple(round(light[j] + (dark[j] - light[j]) * min(1, t * 1.25)) for j in range(3))
        y0 = top + (bottom - top) * i / steps
        gd.rectangle((0, y0, size, top + (bottom - top) * (i + 1) / steps + 1), fill=c + (255,))
    grad.putalpha(body_mask)
    img.alpha_composite(grad)

    # glossy highlight
    hl = Image.new("RGBA", W, (0, 0, 0, 0))
    hg = ImageDraw.Draw(hl)
    hx, hy = cx - r * 0.38, cy - r * 0.36
    hg.ellipse((hx - r * 0.3, hy - r * 0.24, hx + r * 0.3, hy + r * 0.24), fill=(255, 255, 255, 120))
    hl = hl.filter(ImageFilter.GaussianBlur(r * 0.05))
    img.alpha_composite(hl)

    if shimmer is not None:
        sh = Image.new("RGBA", W, (0, 0, 0, 0))
        sg = ImageDraw.Draw(sh)
        x = cx - r * 2.2 + shimmer * r * 4.4
        sg.polygon([(x, cy - d), (x + r * 0.5, cy - d), (x - r * 0.3, cy + r), (x - r * 0.8, cy + r)],
                   fill=(255, 255, 255, 110))
        sh = sh.filter(ImageFilter.GaussianBlur(r * 0.12))
        clip = Image.new("L", W, 0)
        clip.paste(sh.getchannel("A"), mask=body_mask)
        sh.putalpha(clip)
        img.alpha_composite(sh)

    if icon:
        ig = ImageDraw.Draw(img)
        lw = int(r * 0.2)
        if icon == "check":
            pts = [(cx - r * 0.42, cy + r * 0.02), (cx - r * 0.1, cy + r * 0.34), (cx + r * 0.46, cy - r * 0.3)]
            ig.line(pts, fill=WHITE, width=lw, joint="curve")
            for p in (pts[0], pts[-1]):
                ig.ellipse((p[0] - lw / 2, p[1] - lw / 2, p[0] + lw / 2, p[1] + lw / 2), fill=WHITE)
        elif icon == "pause":
            for dx in (-0.22, 0.22):
                ig.rounded_rectangle((cx + r * dx - lw / 2, cy - r * 0.38, cx + r * dx + lw / 2, cy + r * 0.38),
                                     radius=lw / 2, fill=WHITE)
        elif icon == "error":
            ig.rounded_rectangle((cx - lw / 2, cy - r * 0.48, cx + lw / 2, cy + r * 0.12), radius=lw / 2, fill=WHITE)
            ig.ellipse((cx - lw * 0.6, cy + r * 0.26, cx + lw * 0.6, cy + r * 0.26 + lw * 1.2), fill=WHITE)

    tip, _ = _drop_poly(cx, cy, r + stroke, d + stroke * 1.6)
    out = img.resize((size // k, size // k), Image.LANCZOS)
    return out, (tip[0] / k, tip[1] / k)


# ---------------------------------------------------------------- pills

def _shadowed(w, h, radius, k, fill, border=BORDER):
    pad = int(10 * k)
    img = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("L", img.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 3 * k, pad + w, pad + h + 3 * k), radius=radius, fill=150)
    sh = sh.filter(ImageFilter.GaussianBlur(6 * k))
    img.paste((0, 0, 0, 255), mask=sh)
    g = ImageDraw.Draw(img)
    g.rounded_rectangle((pad, pad, pad + w, pad + h), radius=radius, fill=fill + (255,), outline=border + (255,),
                        width=max(1, int(k)))
    return img, pad, g


def status_pill(s: float, text: str, dot=ORANGE, stop: bool = True):
    k = 3
    f = s * k
    size = 14 * f
    h = int(36 * f)
    tw = text_w(text, size, "semibold")
    w = int(16 * f + 8 * f + 10 * f + tw + (12 * f + 26 * f if stop else 16 * f))
    img, pad, g = _shadowed(w, h, h / 2, f, CARD)
    x, cy = pad + 16 * f, pad + h / 2
    g.ellipse((x, cy - 4 * f, x + 8 * f, cy + 4 * f), fill=dot + (255,))
    x += 18 * f
    g.text((x, cy), text, font=font(size, "semibold"), fill=TEXT + (255,), anchor="lm")
    if stop:
        bx = pad + w - 8 * f - 26 * f
        g.ellipse((bx, cy - 13 * f, bx + 26 * f, cy + 13 * f), fill=(52, 54, 61, 255))
        g.rounded_rectangle((bx + 8.5 * f, cy - 4.5 * f, bx + 17.5 * f, cy + 4.5 * f), radius=2 * f, fill=WHITE + (255,))
    return img.resize((img.width // k, img.height // k), Image.LANCZOS), pad / k


def voice_pill(s: float, text: str, levels: list[float], caret: bool):
    k = 3
    f = s * k
    size = 16 * f
    h = int(48 * f)
    shown = text or "Listening…"
    maxw = 520 * f
    while text_w(shown, size, "semibold") > maxw and len(shown) > 4:
        shown = "…" + shown[2:]
    tw = text_w(shown, size, "semibold")
    w = int(max(220 * f, 18 * f + 34 * f + 12 * f + tw + 22 * f))
    img, pad, g = _shadowed(w, h, h / 2, f, CARD)
    cy = pad + h / 2
    x = pad + 18 * f
    lv = ([0.0] * 7 + list(levels))[-7:]
    for i, v in enumerate(lv):
        bh = (6 + 22 * max(0.0, min(1.0, v))) * f
        bx = x + i * 5 * f
        g.rounded_rectangle((bx, cy - bh / 2, bx + 3 * f, cy + bh / 2), radius=1.5 * f, fill=ORANGE + (255,))
    x += 34 * f + 12 * f
    g.text((x, cy), shown, font=font(size, "semibold"), fill=(TEXT if text else DIM) + (255,), anchor="lm")
    if caret:
        cx = x + tw + 3 * f
        g.rectangle((cx, cy - 11 * f, cx + 2 * f, cy + 11 * f), fill=ORANGE + (255,))
    return img.resize((img.width // k, img.height // k), Image.LANCZOS)


# ---------------------------------------------------------------- panel

class Canvas2:
    """Draw in logical units on a supersampled RGBA image."""

    def __init__(self, s: float, w: float, h: float, k: int = 2):
        self.f, self.k = s * k, k
        self.img = Image.new("RGBA", (int(w * self.f), int(h * self.f)), PANEL + (255,))
        self.g = ImageDraw.Draw(self.img)

    def S(self, *v):
        return [x * self.f for x in v]

    def rrect(self, x, y, w, h, r, fill=None, outline=None, width=1):
        self.g.rounded_rectangle(self.S(x, y, x + w, y + h), radius=r * self.f, fill=fill,
                                 outline=outline, width=max(1, int(width * self.f)) if outline else 0)

    def circle(self, cx, cy, r, fill=None, outline=None, width=1):
        self.g.ellipse(self.S(cx - r, cy - r, cx + r, cy + r), fill=fill, outline=outline,
                       width=max(1, int(width * self.f)) if outline else 0)

    def line(self, pts, fill, width=1):
        self.g.line([(x * self.f, y * self.f) for x, y in pts], fill=fill, width=max(1, int(width * self.f)),
                    joint="curve")

    def text(self, x, y, t, size, weight="regular", fill=TEXT, anchor="la"):
        self.g.text((x * self.f, y * self.f), t, font=font(size * self.f, weight), fill=fill, anchor=anchor)

    def tw(self, t, size, weight="regular"):
        return text_w(t, size * self.f, weight) / self.f

    def paste(self, im, x, y):
        self.img.alpha_composite(im, (int(x * self.f), int(y * self.f)))

    def done(self, s):
        return self.img.resize((round(self.img.width / self.k), round(self.img.height / self.k)), Image.LANCZOS)


def wrap(c: Canvas2, text: str, size: float, maxw: float, weight="regular", max_lines=6) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            trial = (cur + " " + word).strip()
            if c.tw(trial, size, weight) <= maxw or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".") + "…"
    return lines


def ellipsize(c: Canvas2, text: str, size: float, maxw: float, weight="regular") -> str:
    if c.tw(text, size, weight) <= maxw:
        return text
    while text and c.tw(text + "…", size, weight) > maxw:
        text = text[:-1]
    return text + "…"


def mic_glyph(c: Canvas2, cx, cy, color):
    c.rrect(cx - 3.2, cy - 7.5, 6.4, 10.5, 3.2, fill=color)
    c.g.arc(c.S(cx - 6.5, cy - 5, cx + 6.5, cy + 5.5), start=10, end=170, fill=color, width=int(1.7 * c.f))
    c.line([(cx, cy + 5.5), (cx, cy + 8.5)], color, 1.7)


PANEL_W = 400
MODELS = [("haiku", "Haiku", "Fastest, lightest on your plan"),
          ("sonnet", "Sonnet", "Fast and capable (recommended)"),
          ("opus", "Opus", "Most capable, slower, uses more of your plan")]
CHAT_MAX_H = 430


def ktok(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 100_000:
        return f"{n / 1000:.1f}k"
    if n < 1_000_000:
        return f"{n / 1000:.0f}k"
    return f"{n / 1_000_000:.2f}M"


def token_line(u: dict) -> str:
    if not u:
        return ""
    total = u.get("in", 0) + u.get("out", 0)
    return f"{ktok(total)} tokens  ·  {ktok(u.get('in', 0))} in ({ktok(u.get('cached', 0))} cached)  ·  {ktok(u.get('out', 0))} out"


def _icons(c, W, hit):
    x = W - 14
    for name in ("quit", "min", "new"):
        x -= 28
        ix, iy = x + 14, 25
        if name == "quit":
            c.line([(ix - 4.5, iy - 4.5), (ix + 4.5, iy + 4.5)], DIM, 1.5)
            c.line([(ix - 4.5, iy + 4.5), (ix + 4.5, iy - 4.5)], DIM, 1.5)
        elif name == "min":
            c.line([(ix - 5, iy), (ix + 5, iy)], DIM, 1.5)
        else:
            c.g.arc(c.S(ix - 5.5, iy - 5.5, ix + 5.5, iy + 5.5), start=-60, end=230, fill=DIM, width=int(1.5 * c.f))
            ax, ay = ix + 5.5 * math.cos(math.radians(-60)), iy + 5.5 * math.sin(math.radians(-60))
            c.g.polygon(c.S(ax - 3.2, ay - 2.6, ax + 2.4, ay - 3.4, ax + 0.6, ay + 2.4), fill=DIM)
        hit(name, x, 10, 28, 30)
    return x


def _now(c, W, y, task, hit):
    tx = 28
    if not task:
        c.text(16, y + 4, "Nothing running.", 13, "regular", DIM)
        return y + 30
    top = y
    # title row
    right = W - 28
    if task.get("running"):
        sw = 70
        c.rrect(right - sw, top + 14, sw, 30, 15, fill=CARD_HI, outline=BORDER)
        c.rrect(right - sw + 14, top + 24, 10, 10, 2.5, fill=PINK)
        c.text(right - sw + 31, top + 29, "Stop", 13, "semibold", TEXT, "lm")
        hit("stop", right - sw, top + 14, sw, 30)
        right -= sw + 10
    timer = task.get("elapsed", "")
    c.text(right, top + 29, timer, 13, "mono", DIM, "rm")
    right -= c.tw(timer, 13, "mono") + 10
    c.text(tx, top + 29, ellipsize(c, task["title"], 15, right - tx, "semibold"), 15, "semibold", TEXT, "lm")
    y = top + 64
    steps = task["steps"]
    hidden = max(0, len(steps) - 6)
    if hidden:
        c.text(tx + 28, y + 9, f"{hidden} earlier step{'s' if hidden > 1 else ''}", 12, "regular", FAINT, "lm")
        y += 26
    steps = steps[-6:]
    for i, (label, state, dur) in enumerate(steps):
        cy = y + 9
        if i + 1 < len(steps):
            c.line([(tx + 8, cy + 9), (tx + 8, cy + 21)], (58, 60, 67), 1.5)
        if state == "done":
            c.circle(tx + 8, cy, 9, fill=(64, 38, 30))
            c.line([(tx + 4, cy), (tx + 7, cy + 3.2), (tx + 12.5, cy - 3.2)], ORANGE, 1.8)
        elif state == "current":
            c.circle(tx + 8, cy, 8, outline=AMBER, width=2)
        elif state == "failed":
            c.circle(tx + 8, cy, 9, fill=(70, 30, 42))
            c.text(tx + 8, cy, "!", 12, "bold", PINK, "mm")
        else:
            c.circle(tx + 8, cy, 8, outline=FAINT, width=1.5)
        weight = "semibold" if state == "current" else "regular"
        color = TEXT if state in ("done", "current") else DIM
        c.text(tx + 28, cy, ellipsize(c, label, 14, W - 64 - 28 - 50, weight), 14, weight, color, "lm")
        if dur:
            c.text(W - 28, cy, dur, 12, "mono", AMBER if state == "current" else FAINT, "rm")
        y += 30
    if task.get("answer"):
        y += 4
        for line in wrap(c, task["answer"], 14, W - 56, max_lines=8):
            c.text(tx, y, line, 14, "regular", task.get("answer_color", TEXT))
            y += 22
        y += 2
    if task.get("question"):
        y += 4
        for line in wrap(c, task["question"], 14, W - 56, "semibold"):
            c.text(tx, y, line, 14, "semibold", AMBER)
            y += 22
        y += 8
        options, x = task.get("options") or list(YES_NO), tx
        for i, opt in enumerate(options):
            label = ellipsize(c, opt, 13, W - 90, "semibold")
            bw = max(70, c.tw(label, 13, "semibold") + 32)
            if x > tx and x + bw > W - 28:
                x, y = tx, y + 42
            yes = options == list(YES_NO) and i == 0
            c.rrect(x, y, bw, 34, 17, fill=GREEN if yes else CARD_HI, outline=None if yes else BORDER)
            c.text(x + bw / 2, y + 17, label, 13, "semibold", (16, 40, 26) if yes else TEXT, "mm")
            hit(f"opt:{i}", x, y, bw, 34)
            x += bw + 10
        y += 42
    if task.get("tokens"):
        c.line([(tx, y + 4), (W - 28, y + 4)], BORDER, 1)
        c.text(tx, y + 18, token_line(task["tokens"]), 11.5, "mono", FAINT, "lm")
        y += 30
    y += 8
    c.rrect(12, top, W - 24, y - top, 14, outline=BORDER)
    return y


def _turn_height(c, W, t):
    q = wrap(c, t["q"], 13.5, W - 120, max_lines=4)
    a = wrap(c, t.get("a") or "", 13.5, W - 56, max_lines=10) if t.get("a") else []
    return 16 + len(q) * 20 + 12 + len(a) * 20 + 26 + 12, q, a


def _chat(c, W, y, chat, hit):
    turns = chat.get("turns", [])
    tot = chat.get("totals", {})
    summary = f"{len(turns)} request{'s' if len(turns) != 1 else ''}"
    if chat.get("started"):
        summary = f"Started {chat['started']}  ·  " + summary
    c.text(16, y + 8, summary, 12, "regular", DIM, "lm")
    if tot.get("cost"):
        c.text(W - 16, y + 8, f"≈${tot['cost']:.2f} at API rates", 11.5, "mono", FAINT, "rm")
    y += 24
    if not turns:
        c.text(16, y + 6, "No messages yet in this chat.", 13, "regular", DIM)
        return y + 34
    offset = max(0, min(chat.get("offset", 0), len(turns) - 1))
    shown, used = [], 0
    for t in reversed(turns[: len(turns) - offset]):
        h, q, a = _turn_height(c, W, t)
        if shown and used + h > CHAT_MAX_H:
            break
        shown.append((t, h, q, a))
        used += h
    shown.reverse()
    earlier = len(turns) - offset - len(shown)
    if earlier:
        c.text(W / 2, y + 8, f"↑ {earlier} earlier — scroll to see", 11.5, "regular", FAINT, "mm")
        y += 22
    for t, h, q, a in shown:
        # your request, right-aligned bubble
        qw = max(c.tw(line, 13.5) for line in q) + 24
        bx = W - 16 - qw
        c.rrect(bx, y + 4, qw, len(q) * 20 + 14, 12, fill=(58, 36, 28))
        yy = y + 11
        for line in q:
            c.text(bx + 12, yy, line, 13.5, "regular", (255, 226, 212))
            yy += 20
        y = yy + 14
        for line in a:
            c.text(16, y, line, 13.5, "regular", PINK if t.get("status") == "error" else TEXT)
            y += 20
        meta = [t.get("model", "").capitalize(), t.get("time", ""), f"{t.get('secs', 0):.0f} s",
                f"{t.get('steps', 0)} steps", f"{ktok(t.get('in', 0) + t.get('out', 0))} tokens"]
        if t.get("status") == "stopped":
            meta.append("stopped")
        c.text(16, y + 8, "  ·  ".join(m for m in meta if m), 11, "mono", FAINT, "lm")
        y += 26 + 12
    if offset:
        c.text(W / 2, y, f"↓ {offset} newer", 11.5, "regular", FAINT, "mm")
        y += 18
    return y


def _body(c, s, st, logo, hits):
    W = PANEL_W

    def hit(name, x, y, w, hh):
        hits[name] = tuple(round(v * s) for v in (x, y, w, hh))

    # header
    c.paste(logo, 12, 9)
    c.text(44, 25, "Freefall", 15, "semibold", TEXT, "lm")
    x = _icons(c, W, hit)
    stext = st.get("status", "Ready")
    sx = x - 10 - c.tw(stext, 13, "semibold")
    c.text(sx, 25, stext, 13, "semibold", DIM, "lm")
    c.circle(sx - 10, 25, 4, fill=st.get("status_color", FAINT))
    hit("head", 0, 0, sx - 20, 46)

    # input card
    c.rrect(12, 48, W - 24, 54, 14, fill=CARD, outline=BORDER)
    mcx, mcy = 12 + 30, 75
    if st.get("listening"):
        c.circle(mcx, mcy, 17, fill=ORANGE)
        mic_glyph(c, mcx, mcy, WHITE)
    else:
        c.circle(mcx, mcy, 16.5, outline=ORANGE, width=1.6)
        mic_glyph(c, mcx, mcy, ORANGE)
    hit("mic", 12, 48, 50, 54)
    key = st.get("hotkey", "Ctrl Space")
    kw = c.tw(key, 12, "mono") + 16
    kx = W - 12 - 12 - kw
    c.rrect(kx, 62, kw, 26, 7, fill=CARD_HI, outline=BORDER)
    c.text(kx + kw / 2, 75, key, 12, "mono", DIM, "mm")
    entry = tuple(round(v * s) for v in (12 + 56, 62, kx - 8 - (12 + 56), 26))

    # model picker
    y = 112
    c.rrect(12, y, W - 24, 38, 12, fill=CARD)
    seg = (W - 24 - 8) / len(MODELS)
    current = st.get("model", "sonnet")
    for i, (mid, name, _) in enumerate(MODELS):
        sx0 = 16 + i * seg
        if mid == current:
            c.rrect(sx0, y + 4, seg, 30, 9, fill=CARD_HI, outline=BORDER)
        c.text(sx0 + seg / 2, y + 19, name, 13.5, "semibold" if mid == current else "regular",
               TEXT if mid == current else DIM, "mm")
        hit("model:" + mid, sx0, y + 4, seg, 30)
    desc = next((d for m, _, d in MODELS if m == current), "")
    if st.get("model_note"):
        desc = st["model_note"]
    c.text(16, y + 54, desc, 12.5, "regular", DIM, "lm")
    y += 72
    c.line([(0, y), (W, y)], BORDER, 1)

    # tabs
    y += 10
    view = st.get("view", "now")
    tx = 16
    n_turns = len((st.get("chat") or {}).get("turns", []))
    for vid, label in (("now", "Now"), ("chat", f"Chat  {n_turns}" if n_turns else "Chat")):
        on = vid == view
        w_ = c.tw(label, 13.5, "semibold") + 20
        if on:
            c.rrect(tx - 8, y, w_, 28, 9, fill=CARD_HI)
        c.text(tx + 2, y + 14, label, 13.5, "semibold", TEXT if on else FAINT, "lm")
        hit("view:" + vid, tx - 8, y, w_, 28)
        tx += w_ + 6
    stot = (st.get("chat") or {}).get("totals", {})
    if stot:
        c.text(W - 16, y + 14, f"chat: {ktok(stot.get('in', 0) + stot.get('out', 0))} tokens", 12, "mono", FAINT, "rm")
    y += 38

    if view == "chat":
        y = _chat(c, W, y, st.get("chat") or {}, hit)
    else:
        if not st.get("task"):
            c.text(16, y + 4, st.get("hint", "Press Ctrl+Space and talk, or type above."), 13, "regular", DIM)
            c.text(16, y + 26, "Esc twice stops a task.  ↺ starts a new chat.", 12, "regular", FAINT)
            y += 48
        else:
            if st.get("hint"):
                c.text(16, y + 2, st["hint"], 12.5, "regular", AMBER)
                y += 22
            y = _now(c, W, y, st["task"], hit)
    return y + 10, entry


def panel(s: float, st: dict, logo: Image.Image):
    """Render the panel. Returns (image, hits {name: (x, y, w, h)} in physical px, entry box)."""
    probe = Canvas2(s, PANEL_W, 1, 1)
    h, _ = _body(probe, s, st, logo, {})
    c = Canvas2(s, PANEL_W, h)
    hits: dict = {}
    _, entry = _body(c, s, st, logo, hits)
    return c.done(s), hits, entry


# ---------------------------------------------------------------- minimal "glass" style (top bar)

GLASS = (92, 93, 96)
GLASS_ALPHA = 232
GLASS_TEXT_DIM = (224, 226, 230)
TOPBAR_W, TOPBAR_H = 480, 54


def _glass_body(w, h, f, pad, radius=None):
    """The glass shape at any size. Blurring is slow, so one small copy is drawn and its middle stretched."""
    rad = h / 2 if radius is None else radius
    cap = math.ceil(pad + rad + 24 * f)
    iw, ih = int(w + 2 * pad), int(h + 2 * pad)
    if iw <= 2 * cap + 2:
        img = _glass_draw(w, h, f, pad, rad).copy()
        return img, ImageDraw.Draw(img)
    tall = radius is not None and ih > 2 * cap + 2
    bh = 2 * cap + 2 if tall else ih
    base = _glass_draw(2 * cap + 2 - 2 * pad, bh - 2 * pad if tall else h, f, pad, rad)
    xs = ((0, cap, 0, cap), (cap, cap + 2, cap, iw - cap), (cap + 2, 2 * cap + 2, iw - cap, iw))
    ys = ((0, cap, 0, cap), (cap, cap + 2, cap, ih - cap), (cap + 2, bh, ih - cap, ih)) if tall else ((0, bh, 0, ih),)
    img = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
    for a, b, c, d in xs:
        for e, g, i, j in ys:
            part = base.crop((a, e, b, g))
            if part.size != (d - c, j - i):
                part = part.resize((d - c, j - i), Image.NEAREST)
            img.paste(part, (c, i))
    return img, ImageDraw.Draw(img)


@lru_cache(maxsize=12)
def _glass_draw(w, h, f, pad, radius=None):
    """Rounded glass pill (or card): soft shadow, flat, slightly see-through grey body."""
    rad = h / 2 if radius is None else radius
    img = Image.new("RGBA", (int(w + 2 * pad), int(h + 2 * pad)), (0, 0, 0, 0))
    sh = Image.new("L", img.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 2.5 * f, pad + w, pad + h + 2.5 * f), radius=rad, fill=150)
    img.paste((0, 0, 0, 255), mask=sh.filter(ImageFilter.GaussianBlur(4.5 * f)))
    g = ImageDraw.Draw(img)
    g.rounded_rectangle((pad, pad, pad + w, pad + h), radius=rad, fill=GLASS + (GLASS_ALPHA,))
    return img


def _mic(g, cx, cy, f):
    lw = max(1, int(1.8 * f))
    g.rounded_rectangle((cx - 3.7 * f, cy - 9 * f, cx + 3.7 * f, cy + 2.2 * f), radius=3.7 * f,
                        outline=WHITE + (255,), width=lw)
    g.arc((cx - 7 * f, cy - 6 * f, cx + 7 * f, cy + 6 * f), start=15, end=165, fill=WHITE + (255,), width=lw)
    g.line((cx, cy + 6 * f, cx, cy + 9.5 * f), fill=WHITE + (255,), width=lw)


CARD_W = 400


def top_card(s: float, text: str, options=None, footer: str = "", model: str = "", selected: int | None = None):
    """The bar grown into a card: the whole answer with the mic, or a question with a button for each option.
    Returns (image, hits) in image px; an option's hit is named opt:<index>.
    footer: the usage line, shown with the model button. selected: a menu whose current choice is marked."""
    k = 2
    f = s * k
    fnt, bold = font(14 * f, "semibold" if options else "regular"), font(13 * f, "semibold")
    pad, side = 12 * f, 20 * f
    maxw = CARD_W * f - 2 * side - 30 * f  # room for the mic or the stop button
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            trial = (cur + " " + word).strip()
            if fnt.getlength(trial) <= maxw or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    lines = [ln for ln in lines if ln.strip()] or [""]
    if len(lines) > 8:
        lines = lines[:8]
        lines[-1] = lines[-1].rstrip(".") + "…"
    lh, bh, gap = 21 * f, 30 * f, 8 * f
    # buttons, wrapped into rows
    room, rows, x = CARD_W * f - 2 * side, [[]], 0.0
    for i, opt in enumerate(options or []):
        label = opt
        while len(label) > 1 and bold.getlength(label) + 30 * f > room:
            label = label[:-2].rstrip("…") + "…"
        bw = max(56 * f, bold.getlength(label) + 30 * f)
        if rows[-1] and x + bw > room:
            rows.append([])
            x = 0.0
        rows[-1].append((i, label, x, bw))
        x += bw + gap
    h = 24 * f + lh * len(lines) + ((10 * f + len(rows) * (bh + gap) - gap) if options else 0) + (30 * f if footer else 0)
    h = max(h, BAR_H * f)
    w = CARD_W * f
    img, g = _glass_body(w, h, f, pad, radius=20 * f)
    y = pad + 12 * f
    for line in lines:
        g.text((pad + side, y + lh / 2), line, font=fnt, fill=WHITE + (255,), anchor="lm")
        y += lh
    hits = {}

    def hit(name, x, y, ww, hh):
        hits[name] = tuple(round(v / k) for v in (x, y, ww, hh))

    if options:
        cx, cy = pad + w - 25 * f, pad + 12 * f + lh / 2
        if selected is None:
            _stop_button(g, cx, cy, 11 * f, f)
        else:
            d = 4.6 * f
            for sx in (1, -1):
                g.line((cx - d * sx, cy - d, cx + d * sx, cy + d), fill=WHITE + (255,), width=int(1.8 * f))
        hit("stop" if selected is None else "cancel", cx - 15 * f, cy - 15 * f, 30 * f, 30 * f)
    y += 10 * f
    for row in rows:
        for i, label, x, bw in row:
            x += pad + side
            yes = i == (selected if selected is not None else 0 if list(options) == list(YES_NO) else -1)
            g.rounded_rectangle((x, y, x + bw, y + bh), radius=bh / 2,
                                fill=GREEN + (255,) if yes else (126, 128, 132, 255))
            g.text((x + bw / 2, y + bh / 2), label, font=bold, anchor="mm",
                   fill=(14, 40, 25, 255) if yes else WHITE + (255,))
            hit(f"opt:{i}", x, y, bw, bh)
        y += bh + gap
    if not options:
        cx, cy = pad + w - 24 * f, pad + 12 * f + lh / 2
        _mic(g, cx, cy, f)
        hit("mic", cx - 16 * f, cy - 18 * f, 34 * f, 36 * f)
        if footer:
            fy = pad + h - 24 * f
            x, y, cw, ch = _chip(g, pad + side - 2 * f, fy, f, model)
            hit("model", x, y, cw, ch)
            g.text((x + cw + 10 * f, fy), footer, font=font(11.5 * f), fill=GLASS_TEXT_DIM + (255,), anchor="lm")
        hit("details", pad, pad, w, h)
    return img.reduce(k), hits


def _mic_outline(g, cx, cy, f, color):
    g.rounded_rectangle((cx - 5 * f, cy - 12 * f, cx + 5 * f, cy + 3 * f), radius=5 * f, outline=color, width=int(2.4 * f))
    g.arc((cx - 9.5 * f, cy - 8 * f, cx + 9.5 * f, cy + 8 * f), start=15, end=165, fill=color, width=int(2.4 * f))
    g.line((cx, cy + 8 * f, cx, cy + 13 * f), fill=color, width=int(2.4 * f))


def _stop_button(g, cx, cy, r, f, ring=None):
    g.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(250, 251, 252, 255))
    q = r * 0.36
    g.rounded_rectangle((cx - q, cy - q, cx + q, cy + q), radius=q * 0.35, fill=(40, 44, 52, 255))


BAR_H = 40
YES_NO = ("Yes", "No")


def model_name(model: str) -> str:
    return next((name for mid, name, _ in MODELS if mid == model), model.capitalize())


def usage_line(u: dict, secs: str = "") -> str:
    """The short version for the answer card."""
    parts = [f"{ktok(u.get('in', 0) + u.get('out', 0))} tokens"]
    if u.get("cached"):
        parts.append(f"{ktok(u['cached'])} from cache")
    return "  ·  ".join(parts + ([secs] if secs else []))


def _chip_w(model: str) -> float:
    return font(11.5, "semibold").getlength(model_name(model)) + 30


def _chip(g, x, cy, f, model):
    """A small button with the model's name and a down arrow; returns its box."""
    w, h = _chip_w(model) * f, 22 * f
    g.rounded_rectangle((x, cy - h / 2, x + w, cy + h / 2), radius=h / 2, fill=(122, 124, 128, 255))
    g.text((x + 10 * f, cy), model_name(model), font=font(11.5 * f, "semibold"), fill=WHITE + (255,), anchor="lm")
    ax = x + w - 12 * f
    g.line([(ax - 3 * f, cy - 1.5 * f), (ax, cy + 1.7 * f), (ax + 3 * f, cy - 1.5 * f)], fill=WHITE + (255,),
           width=max(1, int(1.5 * f)), joint="curve")
    return x, cy - h / 2, w, h


def _bar_parts(text: str, right: str, model: str = ""):
    """Widths (logical px) of the parts of the top bar, for its natural width."""
    tw = font(15, "semibold").getlength(text)
    if right == "mic":
        tail = 12 + 34 + 28 + (_chip_w(model) + 4 if model else 0)  # model, mic, close
    elif right == "wave":
        tail = 10 + 34 + 4
    else:
        tail = 10 + 30 + 6
    return 18 + tw + tail


def bar_width(text: str, right: str, model: str = "") -> float:
    w = _bar_parts(text, right, model)
    lo, hi = (120, 300) if right == "stop" else (250 if right == "mic" else 150, 440)
    return max(lo, min(hi, w))


def top_pill(s: float, text: str, right: str = "mic", dim: bool = False, levels=None,
             width: float | None = None, model: str = ""):
    """The compact top-of-screen bar. right: mic | wave | stop. Returns (image, hits, text_box) in image px."""
    k = 2
    f = s * k
    W = width or bar_width(text, right, model)
    w, h = W * f, BAR_H * f
    pad = 12 * f
    img, g = _glass_body(w, h, f, pad)
    hits = {}

    def hit(name, x, y, ww, hh):
        hits[name] = tuple(round(v / k) for v in (x, y, ww, hh))

    cy = pad + h / 2
    right_x = pad + w - 12 * f
    ix = right_x - 12 * f
    if right == "wave":
        lv = ([0.15] * 5 + list(levels or []))[-5:]
        for i, v in enumerate(lv):
            bh = (5 + 15 * max(0.0, min(1.0, v))) * f
            bx = ix - 10 * f + i * 4.6 * f
            g.rounded_rectangle((bx, cy - bh / 2, bx + 2.6 * f, cy + bh / 2), radius=1.3 * f, fill=WHITE + (255,))
        hit("wave", ix - 18 * f, pad, 34 * f, h)
        text_right = ix - 22 * f
    elif right == "stop":
        _stop_button(g, ix, cy, 11.5 * f, f)
        hit("stop", ix - 16 * f, pad, 30 * f, h)
        text_right = ix - 20 * f
    else:
        d = 4.6 * f
        for sx in (1, -1):
            g.line((ix - d * sx, cy - d, ix + d * sx, cy + d), fill=(222, 224, 228, 255), width=max(1, int(1.8 * f)))
        hit("close", ix - 14 * f, pad, 28 * f, h)
        ix -= 28 * f
        _mic(g, ix, cy, f)
        hit("mic", ix - 16 * f, pad, 30 * f, h)
        text_right = ix - 22 * f
        if model:
            x, y, cw, ch = _chip(g, ix - 16 * f - _chip_w(model) * f, cy, f, model)
            hit("model", x - 3 * f, pad, cw + 3 * f, h)
            text_right = x - 8 * f
    tx = pad + 18 * f
    fnt = font(15 * f, "semibold")
    shown = text
    if fnt.getlength(shown) > text_right - tx:
        while shown and fnt.getlength(shown + "…") > text_right - tx:
            shown = shown[:-1]
        shown = shown.rstrip() + "…" if shown else ""
    g.text((tx, cy), shown, font=fnt, fill=(GLASS_TEXT_DIM if dim else WHITE) + (255,), anchor="lm")
    hit("text", tx - 8 * f, pad, max(0, text_right - tx), h)
    out = img.reduce(k)  # an exact 2:1 step; a general resize is several times slower
    box = tuple(round(v / k) for v in (tx, cy - 11 * f, max(10 * f, text_right - tx), 22 * f))
    return out, hits, box


@lru_cache(maxsize=8)
def _bar_full(s: float, text: str, right: str, dim: bool, levels: tuple, width: float, model: str):
    return top_pill(s, text, right, dim, list(levels), width=width, model=model)


def bar_frame(s: float, text: str, right: str, dim: bool, levels, target: float, width: float, model: str = ""):
    """The bar part-way to its `target` width: drawn once in full, then cut and slid together or apart."""
    img, hits, box = _bar_full(s, text, right, dim, tuple(levels or ()), target, model)
    dx = round((width - target) * s)
    if not dx:
        return img, hits, box
    tail = _bar_parts("", right, model) - 18 + 12 - 4  # icons, right end and shadow, up to the gap after the text
    cut = img.width - round(tail * s)
    out = Image.new("RGBA", (img.width + dx, img.height), (0, 0, 0, 0))
    out.paste(img.crop((0, 0, min(cut, cut + dx), img.height)), (0, 0))
    if dx > 0:
        out.paste(img.crop((cut - 1, 0, cut, img.height)).resize((dx, img.height), Image.NEAREST), (cut, 0))
    out.paste(img.crop((cut, 0, img.width, img.height)), (cut + dx, 0))
    moved = {n: (x, y, max(0, w + dx), h) if n == "text" else (x + dx, y, w, h) for n, (x, y, w, h) in hits.items()}
    return out, moved, (box[0], box[1], max(1, box[2] + dx), box[3])


def glass_status_pill(s: float, text: str, stop: bool = True):
    k = 3
    f = s * k
    size = 13 * f
    h = 32 * f
    tw = font(size, "semibold").getlength(text)
    w = 14 * f + tw + (10 * f + 22 * f + 6 * f if stop else 14 * f)
    pad = 10 * f
    img, g = _glass_body(w, h, f, pad)
    cy = pad + h / 2
    g.text((pad + 14 * f, cy), text, font=font(size, "semibold"), fill=WHITE + (255,), anchor="lm")
    if stop:
        _stop_button(g, pad + w - 6 * f - 11 * f, cy, 11 * f, f)
    return img.resize((img.width // k, img.height // k), Image.LANCZOS), pad / k


ORB_TINTS = {
    "blue": ((238, 244, 251), (151, 184, 222)),
    "amber": ((255, 243, 214), (236, 186, 92)),
    "pink": ((255, 226, 234), (226, 112, 146)),
    "green": ((224, 250, 236), (96, 196, 142)),
}


def glass_orb(s: float, tint: str = "blue", icon: str = "arrow", halo: float | None = None,
              shimmer: float | None = None, radius: float = 15):
    """Soft pastel glass orb with a dark pointer. Returns (image, hotspot) — the hotspot is the
    orb's upper-left edge, where the pointer points."""
    k = 4
    r = radius * s * k
    span = r * (2.6 if halo is not None else 1.6)
    size = int(2 * span)
    cx = cy = size / 2
    W = (size, size)
    img = Image.new("RGBA", W, (0, 0, 0, 0))
    light, deep = ORB_TINTS[tint]
    # shadow
    sh = Image.new("L", W, 0)
    ImageDraw.Draw(sh).ellipse((cx - r * 0.95, cy - r * 0.8, cx + r * 0.95, cy + r * 1.15), fill=120)
    img.paste((10, 20, 40, 255), mask=sh.filter(ImageFilter.GaussianBlur(r * 0.28)))
    if halo is not None:
        hl = Image.new("RGBA", W, (0, 0, 0, 0))
        hg = ImageDraw.Draw(hl)
        for i in range(2):
            ph = (halo + i * 0.5) % 1.0
            rr = r * (1.05 + ph * 1.4)
            hg.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=deep + (int(170 * (1 - ph) ** 1.4),),
                       width=int(r * 0.09))
        img.alpha_composite(hl.filter(ImageFilter.GaussianBlur(r * 0.03)))
    # body: radial-ish gradient from upper-left light to lower-right deep
    body = Image.new("RGBA", W, (0, 0, 0, 0))
    bg = ImageDraw.Draw(body)
    steps = 40
    for i in range(steps, 0, -1):
        t = i / steps
        c = tuple(round(light[j] + (deep[j] - light[j]) * t) for j in range(3))
        rr = r * t
        ox, oy = cx - r * 0.28 * (1 - t), cy - r * 0.32 * (1 - t)
        bg.ellipse((ox - rr, oy - rr, ox + rr, oy + rr), fill=c + (255,))
    mask = Image.new("L", W, 0)
    ImageDraw.Draw(mask).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    body.putalpha(ImageChops_multiply(body.getchannel("A"), mask))
    img.alpha_composite(body)
    if shimmer is not None:
        shl = Image.new("RGBA", W, (0, 0, 0, 0))
        x = cx - r * 1.6 + shimmer * r * 3.2
        ImageDraw.Draw(shl).polygon([(x, cy - r), (x + r * 0.45, cy - r), (x - r * 0.25, cy + r), (x - r * 0.7, cy + r)],
                                    fill=(255, 255, 255, 120))
        shl = shl.filter(ImageFilter.GaussianBlur(r * 0.1))
        shl.putalpha(ImageChops_multiply(shl.getchannel("A"), mask))
        img.alpha_composite(shl)
    g = ImageDraw.Draw(img)
    g.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 255, 255, 200), width=int(r * 0.07))
    # gloss
    gl = Image.new("RGBA", W, (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse((cx - r * 0.62, cy - r * 0.78, cx + r * 0.1, cy - r * 0.38), fill=(255, 255, 255, 110))
    img.alpha_composite(gl.filter(ImageFilter.GaussianBlur(r * 0.08)))
    dark = (34, 40, 52, 255)
    if icon == "arrow":
        # a rounded pointer, pointing up-left
        a = r * 0.62
        pts = [(cx - a * 0.62, cy - a * 0.62), (cx + a * 0.62, cy - a * 0.12), (cx + a * 0.08, cy + a * 0.05),
               (cx - a * 0.12, cy + a * 0.62)]
        g.polygon(pts, fill=dark)
        g.line(pts + [pts[0]], fill=dark, width=int(r * 0.16), joint="curve")
    elif icon == "check":
        lw = int(r * 0.17)
        g.line([(cx - r * 0.38, cy + r * 0.02), (cx - r * 0.08, cy + r * 0.3), (cx + r * 0.4, cy - r * 0.28)],
               fill=dark, width=lw, joint="curve")
    elif icon == "pause":
        lw = r * 0.17
        for dx in (-0.2, 0.2):
            g.rounded_rectangle((cx + r * dx - lw / 2, cy - r * 0.34, cx + r * dx + lw / 2, cy + r * 0.34), radius=lw / 2,
                                fill=dark)
    elif icon == "error":
        lw = r * 0.17
        g.rounded_rectangle((cx - lw / 2, cy - r * 0.42, cx + lw / 2, cy + r * 0.1), radius=lw / 2, fill=dark)
        g.ellipse((cx - lw * 0.6, cy + r * 0.22, cx + lw * 0.6, cy + r * 0.22 + lw * 1.2), fill=dark)
    hot = (cx - r * 0.72, cy - r * 0.72)
    out = img.resize((size // k, size // k), Image.LANCZOS)
    return out, (hot[0] / k, hot[1] / k)


def ImageChops_multiply(a, b):
    from PIL import ImageChops
    return ImageChops.multiply(a, b)


# ---------------------------------------------------------------- the flower companion

FLOWER_R = 27  # logical px from the centre to a petal's edge
PETALS = 6
FLOWER_TINTS = {  # pale edge, top, bottom, icon
    "idle": ((206, 235, 253), (146, 214, 251), (26, 128, 236), (12, 82, 176)),
    "listening": ((206, 235, 253), (146, 214, 251), (26, 128, 236), (12, 82, 176)),
    "done": ((212, 248, 228), (150, 234, 190), (30, 172, 108), (6, 98, 62)),
    "paused": ((255, 241, 206), (255, 220, 134), (240, 156, 36), (140, 78, 4)),
    "error": ((255, 220, 229), (255, 172, 192), (230, 66, 106), (136, 18, 52)),
}


def _petals(cx, cy, r, turn, n=192):
    """A scalloped circle, `turn` in petals (1.0 looks the same as 0.0)."""
    # petals are circles set around the centre; averaging nearby radii softens the valleys between them
    d, rho, step = 0.6, 0.4, 2 * math.pi / PETALS

    def edge(a):
        b = (a - turn * step + step / 2) % step - step / 2
        return d * math.cos(b) + math.sqrt(rho * rho - (d * math.sin(b)) ** 2)

    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        rr = r * sum(edge(a + o) for o in (-0.07, -0.035, 0, 0.035, 0.07)) / 5
        out.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return out


def _pointer(x, y, size):
    """The arrow of a mouse pointer with its tip at (x, y)."""
    return [(x + size * u, y + size * v) for u, v in ((0, 0), (1.0, 0.36), (0.57, 0.57), (0.36, 1.0))]


def _round_line(g, pts, fill, width):
    g.line(pts + pts[:2], fill=fill, width=max(1, int(width)), joint="curve")
    for x, y in pts:
        g.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=fill)


def agent_cursor(s: float) -> tuple[Image.Image, tuple[float, float]]:
    """The helper's own pointer: black with a white edge. Returns (image, tip)."""
    k = 4
    f = s * k
    out = round(40 * s)
    img = Image.new("RGBA", (out * k, out * k), (0, 0, 0, 0))
    tip, size = 10 * f, 17 * f
    pts = _pointer(tip, tip, size)
    sh = Image.new("L", img.size, 0)
    g = ImageDraw.Draw(sh)
    low = [(x, y + 1.8 * f) for x, y in pts]
    g.polygon(low, fill=120)
    _round_line(g, low, 120, 8 * f)
    img.putalpha(sh.filter(ImageFilter.GaussianBlur(2.2 * f)))
    g = ImageDraw.Draw(img)
    for colour, width in ((WHITE + (255,), 8.4 * f), ((8, 8, 10, 255), 3.6 * f)):
        g.polygon(pts, fill=colour)
        _round_line(g, pts, colour, width)
    return img.resize((out, out), Image.LANCZOS), ((tip - 3 * f) / k, (tip - 3 * f) / k)


@lru_cache(maxsize=16)
def _flower_base(size: int, r: float, kind: str):
    """The parts that stay the same in every frame: body colour and icon."""
    _, light, deep, ink = FLOWER_TINTS[kind]
    c = size / 2
    ramp = Image.linear_gradient("L").rotate(6, Image.BICUBIC, expand=True)
    m = ramp.width * 0.2
    ramp = ramp.crop((int(m), int(m), int(ramp.width - m), int(ramp.height - m)))
    span = int(2 * r)
    full = Image.new("L", (size, size), 128)
    full.paste(ramp.resize((span, span), Image.BICUBIC), (int(c - r), int(c - r)))
    body = Image.composite(Image.new("RGB", (size, size), deep), Image.new("RGB", (size, size), light), full)
    icon = Image.new("L", (size, size), 0)
    g = ImageDraw.Draw(icon)
    lw = r * 0.15
    if kind in ("idle", "listening"):
        pts = _pointer(c - r * 0.25, c - r * 0.25, r * 0.6)
        g.polygon(pts, fill=255)
        _round_line(g, pts, 255, r * 0.17)
    elif kind == "done":
        g.line([(c - r * 0.32, c + r * 0.02), (c - r * 0.07, c + r * 0.26), (c + r * 0.34, c - r * 0.24)], fill=255,
               width=int(lw), joint="curve")
    elif kind == "paused":
        for dx in (-0.17, 0.17):
            g.rounded_rectangle((c + r * dx - lw / 2, c - r * 0.3, c + r * dx + lw / 2, c + r * 0.3), radius=lw / 2,
                                fill=255)
    else:
        g.rounded_rectangle((c - lw / 2, c - r * 0.38, c + lw / 2, c + r * 0.1), radius=lw / 2, fill=255)
        g.ellipse((c - lw * 0.6, c + r * 0.2, c + lw * 0.6, c + r * 0.2 + lw * 1.2), fill=255)
    return body, icon, Image.new("RGB", (size, size), ink)


def flower(s: float, kind: str, phase: float) -> Image.Image:
    """One frame of the loop. phase 0..1 turns the flower by one petal, with a slow breath."""
    k = 2
    out = round(84 * s)
    size = out * k
    c = size / 2
    r0 = FLOWER_R * s * k
    breath = math.sin(2 * math.pi * phase)
    r = r0 * (1 + (0.05 if kind == "listening" else 0.018) * breath)
    body, icon, ink = _flower_base(size, r0 * 1.06, kind)
    edge, _, deep, _ = FLOWER_TINTS[kind]
    img = Image.new("RGBA", (size, size), deep + (0,))

    # the glow is blurry, so a quarter-size layer is enough
    q = 4
    small = Image.new("L", (size // q, size // q), 0)
    ImageDraw.Draw(small).polygon([(x / q, (y + r * 0.07) / q) for x, y in _petals(c, c, r * 1.0, phase)], fill=135)
    img.putalpha(small.filter(ImageFilter.GaussianBlur(r * 0.13 / q)).resize((size, size), Image.BICUBIC))
    shape = Image.new("L", (size, size), 0)
    ImageDraw.Draw(shape).polygon(_petals(c, c, r, phase), fill=238)
    layer = Image.new("RGBA", (size, size), edge + (0,))
    layer.putalpha(shape)
    img.alpha_composite(layer)
    # the colour sits inside and melts into the pale edge
    small = Image.new("L", (size // q, size // q), 0)
    ImageDraw.Draw(small).polygon([(x / q, y / q) for x, y in _petals(c, c, r * 0.86, phase)], fill=255)
    layer = body.convert("RGBA")
    layer.putalpha(small.filter(ImageFilter.GaussianBlur(r * 0.065 / q)).resize((size, size), Image.BICUBIC))
    img.alpha_composite(layer)
    top = ink.convert("RGBA")
    top.putalpha(icon)
    img.alpha_composite(top)
    return img.reduce(k)


def task_pill(s: float, text: str, stop: bool):
    """The grey pill under the flower; a second line of `text` is drawn small (model and tokens). Returns ([normal, stop hovered], body box, stop button (cx, cy, r)) in image px."""
    k = 3
    f = s * k
    text, _, sub = text.partition("\n")
    fnt, small = font(13 * f, "semibold"), font(10.5 * f)
    maxw = 210 * f
    if fnt.getlength(text) > maxw:
        while text and fnt.getlength(text + "…") > maxw:
            text = text[:-1]
        text = text.rstrip() + "…"
    h, pad = (46 if sub else 34) * f, 12 * f
    wd = 15 * f + max(fnt.getlength(text), small.getlength(sub)) + (9 * f + 24 * f + 5 * f if stop else 15 * f)
    size = (math.ceil(wd + 2 * pad), math.ceil(h + 2 * pad))
    cy = pad + h / 2
    imgs = []
    for hover in ((False, True) if stop else (False,)):
        sh = Image.new("L", size, 0)
        ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 2 * f, pad + wd, pad + h + 2 * f), radius=h / 2, fill=95)
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        img.putalpha(sh.filter(ImageFilter.GaussianBlur(4 * f)))
        g = ImageDraw.Draw(img)
        # drawn directly (not blended) so the pill itself stays see-through, without its shadow inside
        g.rounded_rectangle((pad, pad, pad + wd, pad + h), radius=h / 2, fill=(84, 85, 88, 226),
                            outline=(58, 59, 62, 235), width=max(1, int(1.1 * f)))
        g.text((pad + 15 * f, cy - (7 * f if sub else 0)), text, font=fnt, fill=WHITE + (255,), anchor="lm")
        if sub:
            g.text((pad + 15 * f, cy + 10 * f), sub, font=small, fill=GLASS_TEXT_DIM + (255,), anchor="lm")
        if stop:
            bx, br = pad + wd - 5 * f - 12 * f, (12.4 if hover else 11.4) * f
            g.ellipse((bx - br, cy - br, bx + br, cy + br), fill=(226, 58, 66, 255) if hover else (250, 250, 251, 255))
            q = 4.3 * f
            g.rounded_rectangle((bx - q, cy - q, bx + q, cy + q), radius=1.7 * f,
                                fill=WHITE + (255,) if hover else (62, 63, 66, 255))
        imgs.append(img.reduce(k))
    body = tuple(v / k for v in (pad, pad, wd, h))
    return imgs, body, ((bx / k, cy / k, 14 * s) if stop else None)


def close_button(s: float) -> list[Image.Image]:
    """[normal, hovered]"""
    k = 4
    f = s * k
    out = round(26 * s)
    c = out * k / 2
    imgs = []
    for fill in ((92, 92, 98, 205), (40, 40, 44, 245)):
        img = Image.new("RGBA", (out * k, out * k), (0, 0, 0, 0))
        g = ImageDraw.Draw(img)
        g.ellipse((c - 10 * f, c - 10 * f, c + 10 * f, c + 10 * f), fill=fill, outline=(255, 255, 255, 120),
                  width=max(1, int(0.9 * f)))
        d = 3.4 * f
        for sx in (1, -1):
            g.line((c - d * sx, c - d, c + d * sx, c + d), fill=WHITE + (255,), width=int(1.7 * f))
        imgs.append(img.resize((out, out), Image.LANCZOS))
    return imgs
