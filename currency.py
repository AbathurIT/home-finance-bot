import re
import time
import aiohttp

_RATES_CACHE: dict[str, float] = {}
_RATES_TS: float = 0.0
_CACHE_TTL = 6 * 3600  # 6 часов

CURRENCY_ALIASES: dict[str, str] = {
    "$": "USD", "usd": "USD", "бакс": "USD", "баксов": "USD", "бакса": "USD",
    "доллар": "USD", "доллара": "USD", "долларов": "USD", "дол": "USD",
    "€": "EUR", "eur": "EUR", "евро": "EUR",
    "aed": "AED", "дирхам": "AED", "дирхама": "AED", "дирхамов": "AED", "дирх": "AED",
    "£": "GBP", "gbp": "GBP", "фунт": "GBP", "фунта": "GBP", "фунтов": "GBP",
    "try": "TRY", "лир": "TRY", "лира": "TRY", "лиры": "TRY", "₺": "TRY",
    "thb": "THB", "бат": "THB", "бата": "THB", "батов": "THB", "฿": "THB",
    "cny": "CNY", "юань": "CNY", "юаня": "CNY", "юаней": "CNY", "¥": "CNY",
    "kzt": "KZT", "тенге": "KZT", "₸": "KZT",
    "gel": "GEL", "лари": "GEL", "₾": "GEL",
    "amd": "AMD", "драм": "AMD", "драмов": "AMD",
    "uzs": "UZS", "сум": "UZS", "сумов": "UZS",
    "byn": "BYN",
}

_SYMBOLS = r"[$€£₺฿¥₸₾]"
_WORDS = "|".join(
    sorted(
        (re.escape(k) for k in CURRENCY_ALIASES if len(k) > 1),
        key=len,
        reverse=True,
    )
)

# 1) Символ перед числом: $12.5, €120
_RE_SYM_PRE = re.compile(rf"(?<!\w)({_SYMBOLS})\s*(\d+(?:[.,]\d{{1,2}})?)(?!\w)")
# 2) Число + символ: 12.5$, 120€
_RE_SYM_POST = re.compile(rf"(?<!\w)(\d+(?:[.,]\d{{1,2}})?)\s*({_SYMBOLS})(?!\w)")
# 3) Число + код/слово валюты: 40 aed, 120 eur, 500 лир
_RE_WORD_POST = re.compile(
    rf"(?i)(?<!\w)(\d+(?:[.,]\d{{1,2}})?)\s*({_WORDS})(?!\w)"
)


def extract_currency_amount(raw: str) -> tuple[float | None, str | None, str]:
    """Ищет иностранную валюту в тексте. Возвращает (amount, code, rest_text)."""
    for pattern, sym_first in ((_RE_SYM_PRE, True), (_RE_SYM_POST, False), (_RE_WORD_POST, False)):
        m = pattern.search(raw)
        if not m:
            continue
        if sym_first:
            token, num_s = m.group(1), m.group(2)
        else:
            num_s, token = m.group(1), m.group(2)
        code = CURRENCY_ALIASES.get(token.lower())
        if not code:
            continue
        val = float(num_s.replace(",", "."))
        if val <= 0:
            continue
        rest = (raw[:m.start()] + " " + raw[m.end():]).strip()
        return val, code, rest
    return None, None, raw


async def _fetch_rates_to_rub() -> dict[str, float]:
    timeout = aiohttp.ClientTimeout(total=6)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        # Основной источник: open.er-api.com (160+ валют, включая AED, THB, GEL)
        try:
            async with session.get("https://open.er-api.com/v6/latest/RUB") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    rates = data.get("rates") or {}
                    out = {}
                    for code, per_rub in rates.items():
                        if per_rub and float(per_rub) > 0:
                            out[code.upper()] = 1.0 / float(per_rub)
                    if "USD" in out:
                        return out
        except Exception:
            pass

        # Резервный источник: ЦБ РФ
        try:
            async with session.get("https://www.cbr-xml-daily.ru/daily_json.js") as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    valute = data.get("Valute") or {}
                    out = {}
                    for code, info in valute.items():
                        nom = float(info.get("Nominal", 1) or 1)
                        val = float(info.get("Value", 0) or 0)
                        if val > 0:
                            out[code.upper()] = val / nom
                    if out:
                        return out
        except Exception:
            pass
    return {}


async def convert_to_rub(amount: float, currency: str) -> tuple[float, float] | None:
    """Конвертирует сумму в рубли. Возвращает (rub_amount, rate) или None."""
    global _RATES_CACHE, _RATES_TS
    code = currency.upper()
    now = time.monotonic()
    if not _RATES_CACHE or (now - _RATES_TS) > _CACHE_TTL or code not in _RATES_CACHE:
        fresh = await _fetch_rates_to_rub()
        if fresh:
            _RATES_CACHE = fresh
            _RATES_TS = now
    rate = _RATES_CACHE.get(code)
    if not rate:
        return None
    rub = round(float(amount) * rate, 2)
    return rub, round(rate, 2)
