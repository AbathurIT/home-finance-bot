import calendar
import re
from datetime import date, datetime, timedelta

MONTH_PATTERNS = [
    (r"январ[ьяею]?|янв\.?", 1),
    (r"феврал[ьяею]?|фев\.?", 2),
    (r"март[аеу]?|мар\.?", 3),
    (r"апрел[ьяею]?|апр\.?", 4),
    (r"ма[йяюе]", 5),
    (r"июн[ьяею]?", 6),
    (r"июл[ьяею]?", 7),
    (r"август[аеу]?|авг\.?", 8),
    (r"сентябр[ьяею]?|сен\.?|сент\.?", 9),
    (r"октябр[ьяею]?|окт\.?", 10),
    (r"ноябр[ьяею]?|ноя\.?|нояб\.?", 11),
    (r"декабр[ьяею]?|дек\.?", 12),
]

WEEKDAY_PATTERNS = [
    (r"понедельник[ауе]?|пн", 0),
    (r"вторник[ауе]?|вт", 1),
    (r"сред[ауые]|ср", 2),
    (r"четверг[ауе]?|чт", 3),
    (r"пятниц[ауые]|пт", 4),
    (r"суббот[ауые]|сб", 5),
    (r"воскресень[еяю]|вск?|вс", 6),
]

WEEKDAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

WORD_NUMS = {
    "один": 1, "одну": 1, "пол": 1,
    "два": 2, "две": 2, "пару": 2, "пара": 2,
    "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
    "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
}

UNIT_BLOCKLIST = r"(?:руб|р\.|₽|шт|кг|г|л|км|дн|мес|лет|год|раз|этаж|кв|дом|корп|минут|мин)"


def _add_months(d: date, months: int) -> date:
    total_m = (d.month - 1) + months
    year = d.year + total_m // 12
    month = total_m % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _adjust_hour_by_part_of_day(hour: int, pod: str | None) -> int:
    if not pod:
        return hour
    p = pod.lower()
    if p == "утра":
        return 0 if hour == 12 else hour
    if p == "дня":
        return hour + 12 if 1 <= hour <= 5 else hour
    if p == "вечера":
        return hour + 12 if 1 <= hour <= 11 else hour
    if p == "ночи":
        if hour == 12:
            return 0
        return hour + 12 if 9 <= hour <= 11 else hour
    return hour


def _cut_span(text: str, start: int, end: int) -> str:
    return (text[:start] + " " + text[end:]).strip()


def _clean_title(text: str) -> str:
    text = re.sub(r"[\s,;:–—-]+", " ", text).strip(" ,.;:–—-")
    # Убираем вводное «напомни(ть) (мне/нам)» в самом начале, если написали внутри сценария
    text = re.sub(r"(?i)^напомни(?:ть)?(?:\s+(?:мне|нам))?\s+", "", text).strip(" ,.;:–—-")
    if not text:
        return ""
    return text[0].upper() + text[1:]


def format_date_with_wd(date_str: str) -> str:
    dt = datetime.strptime(date_str, "%d.%m.%Y").date()
    return f"{date_str} ({WEEKDAY_SHORT[dt.weekday()]})"


def parse_freeform_event(raw_text: str, now: datetime | None = None) -> dict:
    """Разбирает свободную русскую фразу на дату, время и название события."""
    if now is None:
        now = datetime.now()
    today = now.date()

    work = " " + raw_text.strip() + " "
    target_date: date | None = None
    time_str: str | None = None
    has_date = False
    has_time = False

    # 1. «через N час(а/ов)»
    m_rel_h = re.search(
        r"(?i)(?<![а-яёa-z0-9])через\s+(?:(\d+|" + "|".join(WORD_NUMS) + r")\s+)?час(?:а|ов)?(?![а-яёa-z0-9])",
        work,
    )
    if m_rel_h:
        raw_n = (m_rel_h.group(1) or "").lower()
        n = int(raw_n) if raw_n.isdigit() else WORD_NUMS.get(raw_n, 1)
        future_dt = now + timedelta(hours=n)
        target_date = future_dt.date()
        time_str = future_dt.strftime("%H:%M")
        has_date = True
        has_time = True
        work = _cut_span(work, m_rel_h.start(), m_rel_h.end())

    # 2. Числовая дата: ДД.ММ.ГГГГ, ДД.ММ, ДД/ММ, ДД-ММ-ГГГГ
    if not has_date:
        for m in re.finditer(
            r"(?i)(?:(?P<prep>на|в|во|к)\s+)?(?<!\d)(?P<d>\d{1,2})(?P<sep>[./-])(?P<m>\d{1,2})(?:[./-](?P<y>\d{2,4}))?(?!\d)",
            work,
        ):
            d_num = int(m.group("d"))
            m_num = int(m.group("m"))
            sep = m.group("sep")
            yr_s = m.group("y")
            prep = (m.group("prep") or "").lower()

            # Не путаем «в 14.30» или «в 10.05» со временем
            if sep == "." and not yr_s and prep in ("в", "во", "к", "около") and 0 <= d_num <= 23 and 0 <= m_num <= 59:
                continue

            if not (1 <= m_num <= 12 and 1 <= d_num <= 31):
                continue

            if yr_s:
                year = int(yr_s)
                if year < 100:
                    year += 2000
            else:
                year = today.year

            try:
                cand = date(year, m_num, d_num)
            except ValueError:
                continue

            if not yr_s and cand < today:
                try:
                    cand = date(year + 1, m_num, d_num)
                except ValueError:
                    continue

            target_date = cand
            has_date = True
            work = _cut_span(work, m.start(), m.end())
            break

    # 3. Дата со словесным месяцем: «25 декабря», «5 янв 2027», «12-го марта»
    if not has_date:
        for pat, m_num in MONTH_PATTERNS:
            full_pat = (
                r"(?i)(?:(?:на|к|в|во)\s+)?(?<!\d)(\d{1,2})(?:-?(?:го|е|й))?\s+"
                r"(?:" + pat + r")(?:\s+(\d{4})(?:\s*г(?:ода|\.)?)?)?(?![а-яёa-z0-9])"
            )
            m = re.search(full_pat, work)
            if not m:
                continue
            d_num = int(m.group(1))
            yr_s = m.group(2)
            year = int(yr_s) if yr_s else today.year
            try:
                cand = date(year, m_num, d_num)
            except ValueError:
                continue
            if not yr_s and cand < today:
                try:
                    cand = date(year + 1, m_num, d_num)
                except ValueError:
                    continue
            target_date = cand
            has_date = True
            work = _cut_span(work, m.start(), m.end())
            break

    # 4. Относительные даты: «через 3 дня», «через неделю», «через месяц»
    if not has_date:
        m_rel = re.search(
            r"(?i)(?<![а-яёa-z0-9])через\s+(?:(\d+|" + "|".join(WORD_NUMS) + r")\s+)?(д(?:ень|ня|ней)|сут(?:ки|ок)|недел[юиь]|месяц(?:а|ев)?)(?![а-яёa-z0-9])",
            work,
        )
        if m_rel:
            raw_n = (m_rel.group(1) or "").lower()
            n = int(raw_n) if raw_n.isdigit() else WORD_NUMS.get(raw_n, 1)
            unit = m_rel.group(2).lower()
            if unit.startswith("нед"):
                target_date = today + timedelta(days=7 * n)
            elif unit.startswith("мес"):
                target_date = _add_months(today, n)
            else:
                target_date = today + timedelta(days=n)
            has_date = True
            work = _cut_span(work, m_rel.start(), m_rel.end())

    # 5. «послезавтра» / «завтра» / «сегодня»
    if not has_date:
        for word, offset in (("послезавтра", 2), ("завтра", 1), ("сегодня", 0)):
            m_kw = re.search(
                r"(?i)(?:(?:на|к)\s+)?(?<![а-яёa-z0-9])" + word + r"(?![а-яёa-z0-9])",
                work,
            )
            if m_kw:
                target_date = today + timedelta(days=offset)
                has_date = True
                work = _cut_span(work, m_kw.start(), m_kw.end())
                break

    # 6. День недели: «в пятницу», «в следующую пятницу», «пн»
    if not has_date:
        for pat, wd in WEEKDAY_PATTERNS:
            full_pat = (
                r"(?i)(?:(?:в|во|на|к)\s+)?(?P<mod>(?:эт(?:от|у|о)|ближайш(?:ий|ую|ее)|следующ(?:ий|ую|ее)|след\.?)\s+)?"
                r"(?<![а-яёa-z0-9])(?:" + pat + r")(?![а-яёa-z0-9])"
            )
            m_wd = re.search(full_pat, work)
            if not m_wd:
                continue
            mod = (m_wd.group("mod") or "").strip().lower()
            days_ahead = (wd - today.weekday()) % 7
            if days_ahead == 0 and not mod.startswith("эт"):
                days_ahead = 7
            cand = today + timedelta(days=days_ahead)
            if mod.startswith("след") and cand.isocalendar()[:2] == today.isocalendar()[:2]:
                cand += timedelta(days=7)
            target_date = cand
            has_date = True
            work = _cut_span(work, m_wd.start(), m_wd.end())
            break

    # 7. «28 числа» / «28-го»
    if not has_date:
        m_day = re.search(
            r"(?i)(?:(?:на|к)\s+)?(?<!\d)(\d{1,2})(?:-?го\s+числа|\s+числа|-?го)(?![а-яёa-z0-9])",
            work,
        )
        if m_day:
            d_num = int(m_day.group(1))
            if 1 <= d_num <= 31:
                try:
                    cand = date(today.year, today.month, d_num)
                except ValueError:
                    cand = None
                if cand is None or cand < today:
                    next_m = _add_months(today, 1)
                    last_day = calendar.monthrange(next_m.year, next_m.month)[1]
                    if d_num <= last_day:
                        cand = date(next_m.year, next_m.month, d_num)
                if cand:
                    target_date = cand
                    has_date = True
                    work = _cut_span(work, m_day.start(), m_day.end())

    # ================= ПОИСК ВРЕМЕНИ =================

    # 1. «полдень» / «полночь»
    if not has_time:
        m_noon = re.search(r"(?i)(?:(?:в|к|около)\s+)?(?<![а-яёa-z0-9])(полдень|полночь)(?![а-яёa-z0-9])", work)
        if m_noon:
            time_str = "12:00" if m_noon.group(1).lower() == "полдень" else "00:00"
            has_time = True
            work = _cut_span(work, m_noon.start(), m_noon.end())

    # 2. «14:30» / «в 14:30» / «в 9:05 утра»
    if not has_time:
        m_col = re.search(
            r"(?i)(?:(?:в|во|к|на|около)\s+)?(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)(?:\s*(утра|дня|вечера|ночи))?",
            work,
        )
        if m_col:
            hh = _adjust_hour_by_part_of_day(int(m_col.group(1)), m_col.group(3))
            mm = int(m_col.group(2))
            if 0 <= hh <= 23:
                time_str = f"{hh:02d}:{mm:02d}"
                has_time = True
                work = _cut_span(work, m_col.start(), m_col.end())

    # 3. «в 14.30» (с точкой и обязательным предлогом)
    if not has_time:
        m_dot = re.search(
            r"(?i)(?:в|во|к|около)\s+(?<!\d)([01]?\d|2[0-3])\.([0-5]\d)(?!\d)(?:\s*(утра|дня|вечера|ночи))?",
            work,
        )
        if m_dot:
            hh = _adjust_hour_by_part_of_day(int(m_dot.group(1)), m_dot.group(3))
            mm = int(m_dot.group(2))
            if 0 <= hh <= 23:
                time_str = f"{hh:02d}:{mm:02d}"
                has_time = True
                work = _cut_span(work, m_dot.start(), m_dot.end())

    # 4. «в 9 утра», «в 6 вечера», «в 15 часов 30 минут», «в 3 дня»
    if not has_time:
        m_pod = re.search(
            r"(?i)(?:(?:в|во|к|около)\s+)?(?<!\d)([01]?\d|2[0-3])(?:\s+([0-5]\d))?"
            r"(?:\s*(?:час(?:а|ов)?|ч\.?)(?:\s+([0-5]?\d)\s*(?:мин(?:ут[ы]?)?|м\.?)?)?)?"
            r"\s+(утра|дня|вечера|ночи)(?![а-яёa-z0-9])",
            work,
        )
        if m_pod:
            hh = _adjust_hour_by_part_of_day(int(m_pod.group(1)), m_pod.group(4))
            mm = int(m_pod.group(2) or m_pod.group(3) or 0)
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                time_str = f"{hh:02d}:{mm:02d}"
                has_time = True
                work = _cut_span(work, m_pod.start(), m_pod.end())

    # 5. «в 15 часов (30 минут)»
    if not has_time:
        m_hr = re.search(
            r"(?i)(?:(?:в|во|к|около)\s+)(?<!\d)([01]?\d|2[0-3])\s*(?:час(?:а|ов)?|ч\.?)"
            r"(?:\s+([0-5]?\d)\s*(?:мин(?:ут[ы]?)?|м\.?)?)?(?![а-яёa-z0-9])",
            work,
        )
        if m_hr:
            hh = int(m_hr.group(1))
            mm = int(m_hr.group(2) or 0)
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                time_str = f"{hh:02d}:{mm:02d}"
                has_time = True
                work = _cut_span(work, m_hr.start(), m_hr.end())

    # 6. «в 18 30 встреча» или «в 18 встреча» (без слов «руб/кг/...»)
    if not has_time:
        m_bare_hm = re.search(
            r"(?i)(?:в|во|к|около)\s+(?<!\d)([01]?\d|2[0-3])\s+([0-5]\d)(?!\d|\s*" + UNIT_BLOCKLIST + r")",
            work,
        )
        if m_bare_hm:
            hh, mm = int(m_bare_hm.group(1)), int(m_bare_hm.group(2))
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                time_str = f"{hh:02d}:{mm:02d}"
                has_time = True
                work = _cut_span(work, m_bare_hm.start(), m_bare_hm.end())

    if not has_time:
        m_bare_h = re.search(
            r"(?i)(?:в|во|к|около)\s+(?<!\d)([7-9]|1\d|2[0-3])(?![\d.,:/-]|\s*" + UNIT_BLOCKLIST + r")",
            work,
        )
        if m_bare_h:
            hh = int(m_bare_h.group(1))
            time_str = f"{hh:02d}:00"
            has_time = True
            work = _cut_span(work, m_bare_h.start(), m_bare_h.end())

    # Если указано только время без даты, а оно сегодня уже прошло — переносим на завтра
    if not has_date and has_time and time_str:
        hh, mm = map(int, time_str.split(":"))
        if datetime(today.year, today.month, today.day, hh, mm) <= now:
            target_date = today + timedelta(days=1)
        else:
            target_date = today

    title = _clean_title(work)
    return {
        "has_date": has_date,
        "has_time": has_time,
        "date_str": target_date.strftime("%d.%m.%Y") if target_date else None,
        "time_str": time_str,
        "title": title,
    }
