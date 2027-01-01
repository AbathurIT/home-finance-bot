import csv
import io
import re
from datetime import date, datetime
from pypdf import PdfReader

from expense_parser import guess_category_by_keywords

DATE_RE = re.compile(r"\b(\d{2}\.\d{2}\.(?:20\d{2}|\d{2}))\b")
AMOUNT_RE = re.compile(r"([+-]?\s*\d[\d\s\u00a0]*[.,]\d{2})\s*(?:₽|RUB|руб\.?)?", re.IGNORECASE)

BANK_CAT_HINTS = {
    "супермаркет": "Продукты",
    "продукт": "Продукты",
    "фастфуд": "Кафе",
    "ресторан": "Кафе",
    "кафе": "Кафе",
    "транспорт": "Транспорт",
    "такси": "Транспорт",
    "топливо": "Транспорт",
    "азс": "Транспорт",
    "аптек": "Здоровье",
    "медицин": "Здоровье",
    "здоров": "Здоровье",
    "одежд": "Одежда",
    "обув": "Одежда",
    "дом": "Дом",
    "ремонт": "Дом",
    "развлеч": "Развлечения",
    "кино": "Развлечения",
    "подпис": "Подписки",
    "связ": "Связь",
    "жкх": "ЖКХ",
    "коммунал": "ЖКХ",
}

SKIP_KEYWORDS = (
    "перевод между своими",
    "пополнение счета",
    "пополнение счёта",
    "входящий перевод",
    "кэшбэк",
    "кешбэк",
    "проценты на остаток",
    "возврат покупки",
)


def _parse_date(raw: str) -> date | None:
    s = str(raw or "").strip()
    m = DATE_RE.search(s)
    if m:
        s = m.group(1)
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _parse_signed_amount(raw: str) -> float | None:
    s = str(raw or "").strip().replace("\u00a0", "").replace(" ", "")
    s = re.sub(r"(₽|RUB|руб\.?)$", "", s, flags=re.IGNORECASE).strip()
    if not s:
        return None
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _resolve_category(desc: str, bank_cat: str, valid_categories: list[str]) -> str:
    bc_low = (bank_cat or "").lower()
    if bc_low:
        for vc in valid_categories:
            if bc_low in vc.lower() or vc.lower() in bc_low:
                return vc
        for kw, target in BANK_CAT_HINTS.items():
            if kw in bc_low:
                for vc in valid_categories:
                    if target.lower() in vc.lower():
                        return vc
    return guess_category_by_keywords(f"{bank_cat} {desc}".strip(), valid_categories)


def _detect_bank_name(text: str, filename: str) -> str:
    sample = f"{filename} {text[:1200]}".lower()
    if any(k in sample for k in ("т-банк", "тинькофф", "tinkoff", "tbank")):
        return "Т-Банк"
    if any(k in sample for k in ("альфа-банк", "альфабанк", "alfabank")):
        return "Альфа-Банк"
    if any(k in sample for k in ("сбербанк", "пао сбербанк", "sberbank", "сбер")):
        return "Сбербанк"
    if any(k in sample for k in ("втб", "vtb")):
        return "ВТБ"
    return "Банковская карта"


def parse_csv_statement(raw_bytes: bytes, filename: str, valid_categories: list[str]) -> tuple[list[dict], str]:
    text = None
    for enc in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw_bytes.decode("utf-8", errors="replace")

    bank = _detect_bank_name(text, filename)
    first_lines = "\n".join(text.splitlines()[:5])
    delim = ";" if first_lines.count(";") >= first_lines.count(",") else ","

    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        return [], bank

    fields = {f.strip().lower(): f for f in reader.fieldnames if f}

    def _pick(*cands: str) -> str | None:
        for c in cands:
            for fl, orig in fields.items():
                if c in fl:
                    return orig
        return None

    col_date = _pick("дата операции", "дата платежа", "дата", "date")
    col_amt = _pick("сумма платежа", "сумма операции", "сумма", "amount")
    col_desc = _pick("описание", "назначение", "наименование", "description", "merchant")
    col_cat = _pick("категория", "category")
    col_status = _pick("статус", "status")
    col_type = _pick("тип операции", "вид операции", "type")

    if not col_date or not col_amt:
        return [], bank

    items: list[dict] = []
    for row in reader:
        if col_status and str(row.get(col_status) or "").strip().lower() in ("failed", "отменена", "отклонена"):
            continue
        dt = _parse_date(row.get(col_date, ""))
        if not dt:
            continue

        amt_raw = _parse_signed_amount(row.get(col_amt, ""))
        if amt_raw is None or amt_raw == 0:
            continue

        # Если суммы со знаком (как в Т-Банке: расход < 0, доход > 0) — берём только расходы
        op_type = str(row.get(col_type) or "").strip().lower() if col_type else ""
        if amt_raw > 0:
            if any(k in op_type for k in ("расход", "списан", "покуп", "оплат")):
                amt = amt_raw
            elif any(k in op_type for k in ("доход", "поступл", "зачисл", "пополн")):
                continue
            else:
                # В Т-Банке без знака минус — это пополнение
                if bank == "Т-Банк":
                    continue
                amt = amt_raw
        else:
            amt = abs(amt_raw)

        desc = re.sub(r"\s+", " ", str(row.get(col_desc) or "").strip())[:160]
        bank_cat = str(row.get(col_cat) or "").strip()
        low_full = f"{bank_cat} {desc}".lower()
        if any(sk in low_full for sk in SKIP_KEYWORDS):
            continue

        cat = _resolve_category(desc, bank_cat, valid_categories)
        items.append({
            "date": dt,
            "date_str": dt.strftime("%d.%m.%Y"),
            "category": cat,
            "desc": desc or bank_cat or "Операция по карте",
            "amount": round(amt, 2),
            "payment": bank,
            "note": f"Импорт ({bank})",
        })
    return items, bank


def parse_pdf_statement(raw_bytes: bytes, filename: str, valid_categories: list[str]) -> tuple[list[dict], str]:
    reader = PdfReader(io.BytesIO(raw_bytes))
    full_text = "\n".join((page.extract_text() or "") for page in reader.pages)
    bank = _detect_bank_name(full_text, filename)

    items: list[dict] = []
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in full_text.splitlines() if ln.strip()]

    for idx, line in enumerate(lines):
        dm = DATE_RE.search(line)
        if not dm:
            continue
        dt = _parse_date(dm.group(1))
        if not dt:
            continue

        # Ищем суммы в текущей строке (или в следующей, если PDF перенёс сумму)
        chunk = line
        amounts = AMOUNT_RE.findall(chunk)
        if not amounts and idx + 1 < len(lines) and not DATE_RE.search(lines[idx + 1]):
            chunk = f"{line} {lines[idx + 1]}"
            amounts = AMOUNT_RE.findall(chunk)
        if not amounts:
            continue

        # Отсекаем явные поступления с "+" (в Сбере/Т-Банке доходы идут с "+")
        chosen_amt = None
        for a_str in amounts:
            cleaned = a_str.strip()
            val = _parse_signed_amount(cleaned)
            if val is None or val == 0:
                continue
            if cleaned.startswith("+"):
                chosen_amt = None
                break
            if cleaned.startswith("-"):
                chosen_amt = abs(val)
                break
            if chosen_amt is None:
                chosen_amt = abs(val)

        if not chosen_amt or chosen_amt <= 0:
            continue

        # Описание — строка без дат, времени и чисел сумм
        desc = DATE_RE.sub("", chunk)
        desc = re.sub(r"\b\d{2}:\d{2}(?::\d{2})?\b", "", desc)
        desc = AMOUNT_RE.sub("", desc)
        desc = re.sub(r"\b\d{6,}\b", "", desc)
        desc = re.sub(r"\s+", " ", desc).strip(" -|•,.;:")[:160]

        low_d = desc.lower()
        if not desc or any(sk in low_d for sk in SKIP_KEYWORDS):
            continue
        if any(hdr in low_d for hdr in ("итого", "остаток на", "баланс", "выписка по", "всего списан")):
            continue

        cat = _resolve_category(desc, "", valid_categories)
        items.append({
            "date": dt,
            "date_str": dt.strftime("%d.%m.%Y"),
            "category": cat,
            "desc": desc,
            "amount": round(chosen_amt, 2),
            "payment": bank,
            "note": f"Импорт PDF ({bank})",
        })

    return items, bank


def parse_statement_file(raw_bytes: bytes, filename: str, valid_categories: list[str]) -> tuple[list[dict], str]:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "pdf":
        return parse_pdf_statement(raw_bytes, filename, valid_categories)
    return parse_csv_statement(raw_bytes, filename, valid_categories)
