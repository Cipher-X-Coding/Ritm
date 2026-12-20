"""Link-preview cards (1200x630 PNG) for the member and client pages.

Needs Pillow (server: apt python3-pil / pip pillow) + the vendored shapers; without
Pillow the routes fall back to the static cards in static/ — never a 500.
Pillow>=9 API only (Ubuntu 22.04 ships 9.0).
"""
import os

W, H = 1200, 630
RENDER = 2  # bump when the renderer changes: app.py abandons cached cards of older renders
BASE = os.path.dirname(os.path.abspath(__file__))
F_REG = os.path.join(BASE, "static", "fonts", "Vazirmatn-Regular.ttf")
F_BOLD = os.path.join(BASE, "static", "fonts", "Vazirmatn-Bold.ttf")
ICON = os.path.join(BASE, "static", "icons", "icon-192.png")

FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa(s):
    return str(s).translate(FA)


def available():
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(F_REG) and os.path.isfile(F_BOLD)


def _shape(s):
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(str(s)))


def _font(path, size):
    """Vazirmatn pinned to the basic engine: our text is already shaped (reshape+bidi), and a complex-text
    engine (libraqm, bundled with stock Pillow on Windows) would shape it a second time — Persian comes out
    backwards and jumbled. Same pixels on every machine, with or without raqm."""
    from PIL import ImageFont
    try:
        return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
    except TypeError:                       # Pillow < 8: no layout engines at all, plain drawing is basic
        return ImageFont.truetype(path, size)


def _fit(draw, s, font, max_w):
    s = str(s)
    if draw.textlength(s, font=font) <= max_w:
        return s
    while s and draw.textlength(s + "…", font=font) > max_w:
        s = s[:-1]
    return (s + "…") if s else ""


def render(kind, title, subtitle, stats):
    """kind: 'me' | 'c'. stats: [str] chips. -> PNG bytes."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    fb, fr = _font(F_BOLD, 72), _font(F_REG, 36)
    fb30, fb34 = _font(F_BOLD, 30), _font(F_BOLD, 34)
    fr26 = _font(F_REG, 26)

    # deep-green gradient + glow (the family's cover feel)
    g = Image.new("RGB", (24, 120))
    gd = ImageDraw.Draw(g)
    top, bot = (16, 122, 84), (5, 55, 39)
    for y in range(120):
        k = y / 119
        gd.line([(0, y), (24, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * k) for i in range(3)))
    img = g.resize((W, H)).convert("RGBA")
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([W - 620, -420, W + 180, 380], fill=(255, 255, 255, 26))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(60)))

    # everything translucent goes on one overlay (ImageDraw does not blend alpha itself)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for r, a in ((560, 16), (660, 11), (760, 7)):
        d.arc([-260 - r, H - 260 - r, -260 + r, H - 260 + r], 270, 360, fill=(255, 255, 255, a), width=3)
    d.text((120, 450), _shape("ر"), font=_font(F_BOLD, 420), fill=(255, 255, 255, 12), anchor="lm")
    R = 1090  # right margin (RTL)

    # kind chip
    ct = _shape("صفحه همکار" if kind == "me" else "صفحه کارفرما")
    cw = d.textlength(ct, font=fb30) + 56
    d.rounded_rectangle([R - cw, 58, R, 116], radius=29, fill=(255, 255, 255, 42))
    d.text((R - 28, 87), ct, font=fb30, fill="white", anchor="rm")

    # title + accent bar + subtitle
    d.text((R, 150), _shape(_fit(d, fa(title), fb, 880)), font=fb, fill="white", anchor="ra")
    d.rounded_rectangle([R - 130, 252, R, 260], radius=4, fill=(52, 211, 153, 255))
    d.text((R, 292), _shape(_fit(d, fa(subtitle), fr, 880)), font=fr, fill=(255, 255, 255, 225), anchor="ra")

    # stat chips, right-aligned
    x = R
    for st in (stats or [])[:3]:
        t = _shape(fa(st))
        w = d.textlength(t, font=fb34) + 64
        d.rounded_rectangle([x - w, 372, x, 440], radius=32, fill=(255, 255, 255, 30))
        d.text((x - 32, 406), t, font=fb34, fill="white", anchor="rm")
        x -= w + 18

    d.text((R, 566), _shape("ریتم"), font=fr26, fill=(255, 255, 255, 170), anchor="ra")
    img = Image.alpha_composite(img, ov)

    # app icon, bottom-left
    try:
        ic = Image.open(ICON).convert("RGBA").resize((176, 176))
        mask = Image.new("L", (176, 176), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, 176, 176], radius=42, fill=255)
        img.paste(ic, (72, 396), mask)
    except OSError:
        pass

    import io as _io
    buf = _io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    return buf.getvalue()
