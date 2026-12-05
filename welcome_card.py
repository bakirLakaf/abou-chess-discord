# -*- coding: utf-8 -*-
"""
welcome_card.py — بطاقة ترحيب نيون بـ Pillow (صورة العضو + اسمو + رقمو).
- إذا حطيت assets/welcome_bg.png تولي هي الخلفية (1200x450 أحسن)
- الخط: Cairo (موجود في assets/fonts)
- العربية: إذا Pillow فيه raqm يرسمها مباشرة، وإلا نستعملو arabic-reshaper + python-bidi
"""
import io
import logging
import os
import random
import urllib.request

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

import config

W, H = 1200, 450
CYAN = (0, 229, 255)
MAGENTA = (255, 43, 214)
WHITE = (255, 255, 255)
GREY = (190, 190, 210)

_HAS_RAQM = features.check("raqm")
log = logging.getLogger("abou.card")

# إذا ملفات الخط ناقصة (مثلًا في GitHub/Railway) نحمّلوها مرة وحدة
FONT_URLS = {
    "Cairo_800ExtraBold.ttf": "https://cdn.jsdelivr.net/npm/@expo-google-fonts/cairo@0.4.2/800ExtraBold/Cairo_800ExtraBold.ttf",
    "Cairo_600SemiBold.ttf": "https://cdn.jsdelivr.net/npm/@expo-google-fonts/cairo@0.4.2/600SemiBold/Cairo_600SemiBold.ttf",
}


def ensure_fonts() -> None:
    os.makedirs(config.FONTS_DIR, exist_ok=True)
    for name, url in FONT_URLS.items():
        path = os.path.join(config.FONTS_DIR, name)
        if os.path.exists(path) and os.path.getsize(path) > 10_000:
            continue
        try:
            urllib.request.urlretrieve(url, path)
            log.info("تحمّل الخط: %s", name)
        except Exception as e:
            log.warning("ما قدرتش نحمّل الخط %s: %s", name, e)
PIECES = "♔♕♖♗♘♙"


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    # بلا raqm نستعملو المحرك البسيط (النص يتحضّر بـ arabic-reshaper + bidi)
    engine = ImageFont.Layout.RAQM if _HAS_RAQM else ImageFont.Layout.BASIC
    path = os.path.join(config.FONTS_DIR, name)
    try:
        return ImageFont.truetype(path, size, layout_engine=engine)
    except OSError:
        for fallback in ("C:/Windows/Fonts/tahomabd.ttf", "C:/Windows/Fonts/arialbd.ttf"):
            if os.path.exists(fallback):
                return ImageFont.truetype(fallback, size, layout_engine=engine)
        return ImageFont.load_default()


def _ar(text: str) -> str:
    """يحضّر النص العربي للرسم إذا raqm ما كانش."""
    if _HAS_RAQM:
        return text
    try:
        from arabic_reshaper import ArabicReshaper
        # بلا ligatures: خط Cairo ما فيهش رموز "لا" المدمجة
        reshaper = ArabicReshaper(configuration={"support_ligatures": False})
        try:
            from bidi import get_display
        except ImportError:
            from bidi.algorithm import get_display
        shaped = reshaper.reshape(text)
        # الأشكال "المعزولة" نرجعوها للحرف الأصلي (نفس الشكل، والخط فيه الحرف الأصلي أكيد)
        try:
            from arabic_reshaper.letters import LETTERS_ARABIC
            isolated = {forms[0]: base for base, forms in LETTERS_ARABIC.items() if forms[0]}
            shaped = "".join(isolated.get(c, c) for c in shaped)
        except Exception:
            pass
        return get_display(shaped)
    except ImportError:
        return text


def _draw_text(draw: ImageDraw.ImageDraw, xy, text, font, fill, anchor="mm"):
    kwargs = {"direction": "rtl"} if _HAS_RAQM and any("\u0600" <= c <= "\u06FF" for c in text) else {}
    draw.text(xy, _ar(text), font=font, fill=fill, anchor=anchor, **kwargs)


def _fit(draw, text, font_name, max_size, max_width):
    """يصغّر الخط حتى يدخل النص في العرض."""
    size = max_size
    while size > 24:
        font = _font(font_name, size)
        if draw.textlength(_ar(text), font=font) <= max_width:
            return font
        size -= 4
    return _font(font_name, size)


def _background() -> Image.Image:
    if os.path.exists(config.WELCOME_BG_PATH):
        bg = Image.open(config.WELCOME_BG_PATH).convert("RGB")
        ratio = max(W / bg.width, H / bg.height)
        bg = bg.resize((int(bg.width * ratio) + 1, int(bg.height * ratio) + 1))
        left, top = (bg.width - W) // 2, (bg.height - H) // 2
        bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(3))
        dark = Image.new("RGB", (W, H), (8, 6, 20))
        return Image.blend(bg, dark, 0.45)

    # خلفية مولّدة: تدرّج داكن + قطع شطرنج مضبّبة
    img = Image.new("RGB", (W, H), (10, 8, 24))
    grad = ImageDraw.Draw(img)
    for x in range(W):
        t = x / W
        grad.line([(x, 0), (x, H)], fill=(int(10 + 30 * t), int(8 + 4 * t), int(24 + 30 * (1 - t))))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    piece_font = None
    for candidate in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/seguisym.ttf"):
        if os.path.exists(candidate):
            piece_font = candidate
            break
    rnd = random.Random(7)
    if piece_font:
        for _ in range(14):
            size = rnd.randint(60, 170)
            color = (*rnd.choice([CYAN, MAGENTA]), rnd.randint(40, 90))
            ld.text((rnd.randint(-40, W), rnd.randint(-40, H)), rnd.choice(PIECES),
                    font=ImageFont.truetype(piece_font, size), fill=color)
    layer = layer.filter(ImageFilter.GaussianBlur(4))
    img.paste(layer, (0, 0), layer)
    return img


def _neon_circle_avatar(avatar_bytes: bytes | None, size: int) -> Image.Image:
    out = Image.new("RGBA", (size + 40, size + 40), (0, 0, 0, 0))
    glow = Image.new("RGBA", out.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((8, 8, size + 32, size + 32), outline=(*CYAN, 255), width=10)
    glow = glow.filter(ImageFilter.GaussianBlur(8))
    out.alpha_composite(glow)

    if avatar_bytes:
        av = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA").resize((size, size))
    else:
        av = Image.new("RGBA", (size, size), (40, 40, 60, 255))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    out.paste(av, (20, 20), mask)
    ImageDraw.Draw(out).ellipse((18, 18, size + 22, size + 22), outline=(*CYAN, 255), width=5)
    return out


def make_welcome_card(display_name: str, member_number: int, avatar_bytes: bytes | None) -> io.BytesIO:
    """يرجع صورة PNG في الذاكرة."""
    ensure_fonts()
    img = _background().convert("RGBA")
    draw = ImageDraw.Draw(img)

    # إطار نيون
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rounded_rectangle((14, 14, W - 14, H - 14), radius=28, outline=(*MAGENTA, 255), width=6)
    img.alpha_composite(frame.filter(ImageFilter.GaussianBlur(6)))
    draw.rounded_rectangle((14, 14, W - 14, H - 14), radius=28, outline=(*MAGENTA, 255), width=3)

    # الصورة الشخصية على اليمين
    avatar = _neon_circle_avatar(avatar_bytes, 250)
    img.alpha_composite(avatar, (W - avatar.width - 60, (H - avatar.height) // 2))

    # النصوص على اليسار (وسط المساحة المتبقية)
    cx = (W - avatar.width - 60) // 2 + 20
    _draw_text(draw, (cx, 115), "مرحبا بك في", _font("Cairo_600SemiBold.ttf", 46), GREY)
    _draw_text(draw, (cx, 185), "ABOU CHESS", _font("Cairo_800ExtraBold.ttf", 86), CYAN)
    name_font = _fit(draw, display_name, "Cairo_800ExtraBold.ttf", 64, 640)
    _draw_text(draw, (cx, 285), display_name, name_font, WHITE)
    _draw_text(draw, (cx, 365), f"العضو رقم {member_number}", _font("Cairo_600SemiBold.ttf", 38), MAGENTA)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf
