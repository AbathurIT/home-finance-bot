import io
import os
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

from version import APP_NAME, APP_VERSION, RELEASE_NOTES


def _load_font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0])


def _truncate_px(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    if _text_width(draw, text, font) <= max_w:
        return text
    s = text.rstrip()
    while len(s) > 3 and _text_width(draw, s + "…", font) > max_w:
        s = s[:-1]
    return s.rstrip() + "…"


def build_startup_banner(
    is_maintenance: bool = False,
    subtitle: str = "Финансы · Аптечка · Цели · Календарь · ЖКХ",
    notes: list[str] | None = None,
) -> io.BytesIO:
    w, h = 1000, 540
    img = Image.new("RGB", (w, h), (13, 20, 36))
    draw = ImageDraw.Draw(img)

    # Плавный тёмный градиент фона
    for y in range(h):
        ratio = y / h
        r = int(13 + (24 - 13) * ratio)
        g = int(20 + (36 - 20) * ratio)
        b = int(36 + (62 - 36) * ratio)
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    if is_maintenance:
        accent = (245, 158, 11)      # янтарный
        accent_glow = (92, 48, 14)
        badge_text = "ТЕХРАБОТЫ"
    else:
        accent = (16, 185, 129)      # изумрудный
        accent_glow = (12, 74, 58)
        badge_text = "ОНЛАЙН"

    # Декоративные мягкие сферы справа
    draw.ellipse((700, -110, 1140, 330), fill=(25, 48, 82))
    draw.ellipse((770, 220, 1120, 570), fill=accent_glow)

    # Внешняя тонкая рамка карточки
    draw.rounded_rectangle((18, 18, w - 18, h - 18), radius=22, outline=(42, 56, 82), width=2)

    # Левая вертикальная акцентная полоса
    draw.rounded_rectangle((46, 48, 55, h - 48), radius=4, fill=accent)

    font_title = _load_font(50, bold=True)
    font_sub = _load_font(21, bold=False)
    font_badge = _load_font(19, bold=True)
    font_sec = _load_font(17, bold=True)
    font_note = _load_font(19, bold=False)
    font_meta = _load_font(18, bold=False)

    # --- Верхняя строка бейджей ---
    x_cur = 82
    ver_text = f"v{APP_VERSION}"
    vw = _text_width(draw, ver_text, font_badge) + 34
    draw.rounded_rectangle((x_cur, 48, x_cur + vw, 86), radius=19, fill=(43, 58, 82))
    draw.text((x_cur + 17, 56), ver_text, font=font_badge, fill=(226, 232, 240))

    x_cur += vw + 14
    bw = _text_width(draw, badge_text, font_badge) + 34
    draw.rounded_rectangle((x_cur, 48, x_cur + bw, 86), radius=19, fill=accent)
    draw.text((x_cur + 17, 56), badge_text, font=font_badge, fill=(13, 20, 36))

    # --- Заголовок и подзаголовок ---
    draw.text((82, 108), APP_NAME, font=font_title, fill=(248, 250, 252))
    draw.text((82, 174), subtitle, font=font_sub, fill=(148, 163, 184))

    # --- Блок «Что нового» ---
    card_x1, card_y1, card_x2, card_y2 = 82, 222, w - 58, 434
    draw.rounded_rectangle(
        (card_x1, card_y1, card_x2, card_y2),
        radius=16,
        fill=(22, 33, 54),
        outline=(47, 64, 94),
        width=2,
    )
    draw.text(
        (card_x1 + 24, card_y1 + 18),
        f"ЧТО НОВОГО В v{APP_VERSION}",
        font=font_sec,
        fill=accent,
    )

    items = (notes if notes is not None else RELEASE_NOTES)[:4]
    if not items:
        items = ["Стабильная работа всех модулей и фоновых уведомлений"]

    y_note = card_y1 + 52
    max_note_w = (card_x2 - card_x1) - 68
    for item in items:
        # Аккуратная цветная точка-маркер
        draw.ellipse((card_x1 + 26, y_note + 8, card_x1 + 35, y_note + 17), fill=accent)
        clean_line = _truncate_px(draw, str(item).strip(), font_note, max_note_w)
        draw.text((card_x1 + 48, y_note), clean_line, font=font_note, fill=(226, 232, 240))
        y_note += 38

    # --- Нижняя строка статуса ---
    foot_y1, foot_y2 = 452, 496
    draw.rounded_rectangle(
        (82, foot_y1, w - 58, foot_y2),
        radius=12,
        fill=(18, 28, 46),
        outline=(38, 52, 76),
        width=1,
    )
    now_s = datetime.now().strftime("%d.%m.%Y · %H:%M")
    left_status = f"Обновлено: {now_s}"
    right_status = "Доступ ограничен (техработы)" if is_maintenance else "Все модули активны"

    draw.text((102, foot_y1 + 11), left_status, font=font_meta, fill=(148, 163, 184))
    rw = _text_width(draw, right_status, font_meta)
    draw.text((w - 78 - rw, foot_y1 + 11), right_status, font=font_meta, fill=accent)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf
