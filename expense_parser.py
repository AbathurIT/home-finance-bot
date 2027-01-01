from currency import extract_currency_amount
import re
from datetime import date, timedelta

# Короткие подписи и иконки для кнопок (в Google Таблицу пишется точное имя категории)
CATEGORY_BUTTON_LABELS = {
    "Продукты питания": "🛒 Продукты",
    "Кафе и обеды": "☕ Кафе и обеды",
    "Коммунальные платежи": "🏠 ЖКХ",
    "Транспорт и авто": "🚗 Транспорт",
    "Здоровье и аптека": "💊 Здоровье",
    "Уход и косметика": "💇 Уход и косметика",
    "Питомцы": "🐾 Питомцы",
    "Одежда и покупки": "👕 Одежда",
    "Дом": "🛋 Дом",
    "Ипотека": "🏦 Ипотека",
    "Садик": "🧸 Садик",
    "Облако и связь": "☁️ Связь и облако",
    "Работа и софт": "💻 Работа и софт",
    "Развлечения и отдых": "🎮 Отдых",
    "Подарки": "🎁 Подарки",
    "Иностранная карта": "🌍 Ин. карта",
    "Чаевые и помощь": "💛 Чаевые",
    "Прочее": "📦 Прочее",
}

CATEGORY_KEYWORDS = {
    "Продукты питания": (
        "продукт", "пятёрочк", "пятерочк", "магнит", "перекрест", "вкусвилл", "лент", "ашан",
        "дикси", "молоко", "хлеб", "сыр", "мясо", "фрукт", "овощ", "рыб", "яйц", "магазин", "самокат", "лавк",
    ),
    "Кафе и обеды": (
        "обед", "завтрак", "ужин", "кофе", "кафе", "ресторан", "бургер", "пицц", "суши",
        "роллы", "шаурм", "столов", "бизнес", "ланч", "додо", "вкусно", "пекарн", "чай",
    ),
    "Транспорт и авто": (
        "такси", "яндекс го", "убер", "бензин", "заправк", "азс", "мойк", "парковк",
        "метро", "автобус", "проезд", "шина", "шиномонтаж", "осаго", "каско", "то ", "авто", "штраф",
    ),
    "Здоровье и аптека": (
        "аптек", "лекарств", "таблетк", "врач", "клиник", "анализ", "стоматолог", "зуб",
        "психолог", "терапевт", "педиатр", "витамин", "медицин",
    ),
    "Одежда и покупки": (
        "одежд", "обув", "кроссовк", "куртк", "джинс", "футболк", "озон", "ozon",
        "валдбер", "wildberries", "вб", "wb", "яндекс маркет", "маркет", "вещи", "косметик",
    ),
    "Дом": (
        "дом", "бытов", "хоз", "порошок", "шампун", "бумаг", "леруа", "икеа",
        "ремонт", "мебель", "посуд", "фильтр", "лампочк", "химчистк",
    ),
    "Коммунальные платежи": (
        "жкх", "коммунал", "квартплат", "электричеств", "свет", "вода", "отоплен", "газ", "капремонт",
    ),
    "Облако и связь": (
        "связь", "телефон", "мобильн", "интернет", "мтс", "билайн", "мегафон", "теле2",
        "ростелеком", "облако", "icloud", "гугл диск", "vpn", "впн",
    ),
    "Работа и софт": (
        "софт", "подписк", "сервер", "vps", "впс", "хостинг", "домен", "нейросет", "chatgpt", "работа",
    ),
    "Развлечения и отдых": (
        "кино", "театр", "концерт", "парк", "отдых", "игр", "steam", "стим", "спорт",
        "зал", "фитнес", "бассейн", "секци", "музык", "подкаст", "книг", "творчеств", "боулинг",
    ),
    "Уход и косметика": (
        "барбер", "стрижк", "парикмахер", "педикюр", "маникюр", "ногт", "бров", "ресниц",
        "косметик", "крем", "шампун", "парфюм", "духи", "салон", "спа", "массаж", "уход",
        "золотое яблоко", "лэтуаль", "рив гош", "эпиляц", "косметолог",
    ),
    "Питомцы": (
        "питомц", "кот", "кошк", "собак", "корм", "наполнител", "лоток", "ветеринар",
        "ветклиник", "зоомагазин", "четыре лапы", "груминг", "прививк", "ошейник", "игрушк для",
    ),
    "Подарки": ("подарок", "подарк", "цветы", "букет", "торт", "др", "день рождения"),
    "Ипотека": ("ипотек",),
    "Садик": ("садик", "детсад", "детский сад"),
    "Иностранная карта": ("иностран", "зарубеж", "доллар", "евро", "крипт", "байбит", "bybit"),
    "Чаевые и помощь": ("чаев", "благотворит", "помощ", "донат"),
}

# Синонимы банков для кредитных карт
_BANK_ALIASES = {
    "альфа": ("альфа-банк", "альфа банк", "альфабанк", "альфа", "альфы", "альфу", "альфе", "alfa"),
    "т-банк": ("т-банк", "т банк", "тбанк", "тбанка", "тбанку", "тинькофф", "тиньков", "тиньк", "тинька", "t-bank", "tbank", "tinkoff"),
    "сбер": ("сбербанк", "сбера", "сберу", "сбер", "sber"),
    "втб": ("втб", "vtb"),
    "газпром": ("газпромбанк", "газпром"),
}

_REPAY_INTENT_RE = re.compile(
    r"(?i)\b(?:"
    r"пополни\w*|погаси\w*|погашен\w*|закры\w*|закину\w*|переве\w*|внес\w*|оплат\w*\s+долг"
    r"|минимальн\w*\s+плат[её]ж\w*|мин\.?\s*плат[её]ж\w*"
    r")\b"
)
_CC_WORD_RE = re.compile(r"(?i)\b(?:кредитк\w*|кредитн\w*\s+карт\w*|кк)\b")


def format_category_btn(category: str) -> str:
    return CATEGORY_BUTTON_LABELS.get(category, f"📂 {category[:18]}")


def _norm(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def match_credit_card(text: str, cards: list[dict]) -> tuple[dict | None, str]:
    """Ищет упоминание конкретной кредитки в тексте. Возвращает (card | None, очищенный_текст)."""
    low = _norm(text)
    if not cards:
        return None, text

    # 1. Проверяем синонимы банков и сопоставляем с названиями карт в БД
    for bank_key, aliases in _BANK_ALIASES.items():
        found_alias = None
        for al in sorted(aliases, key=len, reverse=True):
            if re.search(rf"(?<![а-яa-z0-9]){re.escape(al)}(?![а-яa-z0-9])", low):
                found_alias = al
                break
        if not found_alias:
            continue

        # Ищем карту в БД, чьё название соответствует этому банку
        for c in cards:
            c_low = _norm(c["name"])
            if bank_key == "т-банк" and any(k in c_low for k in ("т-банк", "т банк", "тбанк", "тиньк")):
                cleaned = re.sub(rf"(?i)(?<![а-яa-z0-9]){re.escape(found_alias)}(?![а-яa-z0-9])", " ", text)
                return c, cleaned
            if bank_key == "альфа" and any(k in c_low for k in ("альф", "alfa")):
                cleaned = re.sub(rf"(?i)(?<![а-яa-z0-9]){re.escape(found_alias)}(?![а-яa-z0-9])", " ", text)
                return c, cleaned
            if bank_key in c_low:
                cleaned = re.sub(rf"(?i)(?<![а-яa-z0-9]){re.escape(found_alias)}(?![а-яa-z0-9])", " ", text)
                return c, cleaned

    # 2. Прямое совпадение по первым словам названия карты из БД (для кастомных карт)
    for c in cards:
        words = [w for w in re.split(r"[\s-]+", _norm(c["name"])) if len(w) >= 4 and "кредит" not in w and "карт" not in w]
        for w in words:
            if re.search(rf"(?<![а-яa-z0-9]){re.escape(w)}(?![а-яa-z0-9])", low):
                cleaned = re.sub(rf"(?i)(?<![а-яa-z0-9]){re.escape(w)}(?![а-яa-z0-9])", " ", text)
                return c, cleaned

    return None, text


def _extract_amount(text: str) -> tuple[float | None, str]:
    """Извлекает сумму (включая '15 000', '1500.50', '1500,5') и возвращает (сумма, текст_без_суммы)."""
    # Сначала ищем суммы с пробелом-разделителем тысяч: 15 000 или 150 000
    m = re.search(r"(?<!\d)(\d{1,3}(?:\s\d{3})+)(?:[.,](\d{1,2}))?(?!\d)", text)
    if not m:
        m = re.search(r"(?<!\d)(\d+(?:[.,]\d{1,2})?)(?!\d)", text)
    if not m:
        return None, text

    raw = m.group(0).replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
    except ValueError:
        return None, text
    if val <= 0:
        return None, text

    rest = (text[:m.start()] + " " + text[m.end():]).strip()
    return val, rest


def parse_cc_repayment(text: str, cards: list[dict]) -> dict | None:
    """Распознаёт команды пополнения / погашения / минимального платежа по кредитке.

    Примеры:
      - 'пополнить кредитку т-банк 15000'
      - 'внести минимальный платеж по кредитке альфа 6000'
      - 'погасить тинькофф 20000'
      - 'закрыть кредитку альфа'
      - 'закинул на кредитку 5000'
    """
    low = _norm(text)
    if not _REPAY_INTENT_RE.search(low):
        return None

    card, _ = match_credit_card(text, cards)
    has_cc_word = bool(_CC_WORD_RE.search(low))
    if not card and not has_cc_word:
        return None

    amt, _ = _extract_amount(text)
    is_full_close = bool(re.search(r"(?i)\b(?:закры\w*|полностью|весь\s+долг)\b", low)) and amt is None
    if amt is None and not is_full_close:
        return None

    is_min_pay = bool(re.search(r"(?i)минимальн\w*|мин\.?\s*плат", low))
    return {
        "card": card,
        "amount": (int(amt) if amt and amt.is_integer() else round(amt, 2)) if amt else None,
        "is_full": is_full_close,
        "is_min_pay": is_min_pay,
    }


def detect_payment_method(text: str, cards: list[dict]) -> tuple[str, dict | None, str]:
    """Определяет способ оплаты и (если кредитка) конкретную карту."""
    low = _norm(text)

    # 1. Сначала проверяем явное упоминание кредитной карты / банка
    card, cleaned = match_credit_card(text, cards)
    has_cc_word = bool(_CC_WORD_RE.search(low))
    if card or has_cc_word:
        cleaned = re.sub(r"(?i)\b(?:по\s+|с\s+|на\s+)?(?:кредитк\w*|кредитн\w*\s+карт\w*|кк)\b", " ", cleaned)
        return "Кредитная карта", card, cleaned

    # 2. СБП / Перевод
    if re.search(r"(?i)\b(?:сбп|перевод\w*|по\s+сбп)\b", low):
        cleaned = re.sub(r"(?i)\b(?:по\s+)?(?:сбп|перевод\w*)\b", " ", text)
        return "СБП / Перевод", None, cleaned

    # 3. Наличные
    if re.search(r"(?i)\b(?:нал|наличн\w*|наличк\w*|кэш\w*|кеш\w*)\b", low):
        cleaned = re.sub(r"(?i)\b(?:нал|наличн\w*|наличк\w*|кэш\w*|кеш\w*)\b", " ", text)
        return "Наличные", None, cleaned

    # 4. Обычная банковская карта (по умолчанию)
    cleaned = re.sub(r"(?i)\b(?:по\s+|с\s+)?(?:дебетов\w*\s+)?карт\w*\b", " ", text)
    return "Банковская карта", None, cleaned


def guess_category_by_keywords(text: str, valid_categories: list[str]) -> str:
    low = _norm(text)
    norm_map = {_norm(c).strip(): c for c in valid_categories}
    for norm_c, orig_c in norm_map.items():
        if norm_c and norm_c in low:
            return orig_c
    for cat, kws in CATEGORY_KEYWORDS.items():
        target = norm_map.get(_norm(cat).strip())
        if not target:
            continue
        if any(kw in low for kw in kws):
            return target
    return norm_map.get("прочее", valid_categories[-1])


def parse_quick_expense_v2(
    text: str,
    valid_categories: list[str],
    cards: list[dict],
    memory_category: str | None = None,
) -> dict | None:
    """Умный парсер траты из текста или расшифрованной речи."""
    raw = (text or "").strip()
    if not raw or raw.startswith("/"):
        return None

    # Дата (сегодня или вчера)
    dt = date.today()
    if re.search(r"(?i)\bвчера\b", raw):
        dt = dt - timedelta(days=1)
        raw = re.sub(r"(?i)\bвчера\b", " ", raw)
    raw = re.sub(r"(?i)\bсегодня\b", " ", raw)

    # Сумма (сначала проверяем иностранную валюту: 5$, 40 aed, 120 eur)
    orig_currency = None
    orig_amount = None
    cur_amt, cur_code, cur_rest = extract_currency_amount(raw)
    if cur_amt is not None and cur_code:
        amt, rest = cur_amt, cur_rest
        orig_currency = cur_code
        orig_amount = int(cur_amt) if float(cur_amt).is_integer() else round(float(cur_amt), 2)
    else:
        amt, rest = _extract_amount(raw)
        if amt is None:
            return None

    # Способ оплаты и кредитка
    payment, cc_card, rest = detect_payment_method(rest, cards)

    # Чистим разговорные слова-паразиты
    rest = re.sub(
        r"(?i)\b(?:потратил\w*|купил\w*|оплатил\w*|заплатил\w*|списал\w*|отдал\w*|взял\w*|на\s+сумму|рублей|рубля|руб\.?|р\.?)\b",
        " ",
        rest,
    )
    rest = re.sub(r"\s+", " ", rest).strip(" ,.-:;")
    if not rest:
        return None

    # Убираем предлоги в самом начале ("на обед" -> "Обед", "в пятёрочке" -> "Пятёрочке")
    desc = re.sub(r"(?i)^(?:на|в|во|за|по|из|для)\s+", "", rest).strip() or rest
    desc = desc[0].upper() + desc[1:]

    # Определяем категорию: сначала автопамять, затем словарь
    if memory_category and memory_category in valid_categories:
        category = memory_category
    else:
        category = guess_category_by_keywords(desc, valid_categories)

    amt_val = int(amt) if float(amt).is_integer() else round(float(amt), 2)
    return {
        "date": dt.strftime("%d.%m.%Y"),
        "category": category,
        "desc": desc[:100],
        "amount": amt_val,
        "payment": payment,
        "cc_card": cc_card,
        "currency": orig_currency,
        "orig_amount": orig_amount,
    }
