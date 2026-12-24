import asyncio
from datetime import datetime
from urllib.parse import parse_qs

from PIL import Image, ImageOps
from pyzbar.pyzbar import decode, ZBarSymbol


def _resize_if_needed(img: Image.Image, max_side: int = 1600) -> Image.Image:
    w, h = img.size
    if max(w, h) <= max_side:
        return img
    scale = max_side / float(max(w, h))
    return img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)


def _extract_qr_payloads(image_path: str) -> list[str]:
    with Image.open(image_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        img = _resize_if_needed(img, max_side=1600)

        # 1. Пробуем исходное изображение
        found = decode(img, symbols=[ZBarSymbol.QRCODE])
        if not found:
            # 2. Пробуем ч/б с автоконтрастом (помогает на бледных чеках)
            gray = ImageOps.autocontrast(ImageOps.grayscale(img))
            found = decode(gray, symbols=[ZBarSymbol.QRCODE])

        return [obj.data.decode("utf-8", errors="ignore").strip() for obj in found if obj.data]


def _parse_receipt_sync(image_path: str) -> dict:
    payloads = _extract_qr_payloads(image_path)
    if not payloads:
        return {"ok": False, "error": "no_qr"}

    for payload in payloads:
        # Убираем возможный префикс URL, если ОФД завернул параметры в ссылку
        query_part = payload.split("?", 1)[1] if "?" in payload else payload
        params = parse_qs(query_part)

        if "s" not in params:
            continue

        raw_sum = params["s"][0].strip().replace(",", ".")
        try:
            amount_float = float(raw_sum)
        except ValueError:
            continue

        if amount_float <= 0:
            continue

        amount_val = int(amount_float) if amount_float.is_integer() else amount_float

        # Парсим дату вида 20261207T1835 или 20261207T183500
        date_str = datetime.now().strftime("%d.%m.%Y")
        if "t" in params and params["t"]:
            raw_t = params["t"][0].strip()
            digits = "".join(ch for ch in raw_t.split("T")[0] if ch.isdigit())
            if len(digits) >= 8:
                try:
                    dt = datetime.strptime(digits[:8], "%Y%m%d")
                    date_str = dt.strftime("%d.%m.%Y")
                except ValueError:
                    pass

        fd_num = params.get("i", [""])[0].strip()
        return {
            "ok": True,
            "amount": amount_val,
            "date": date_str,
            "fd": fd_num,
        }

    return {"ok": False, "error": "not_receipt", "raw": payloads[0]}


async def decode_receipt_qr(image_path: str) -> dict:
    return await asyncio.to_thread(_parse_receipt_sync, image_path)
