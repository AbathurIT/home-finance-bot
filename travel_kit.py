import hashlib
import re
from datetime import date, timedelta

# Элементы дорожной аптечки.
# match_keywords ищутся в name + active_substance + note (нижний регистр, ё -> е).
TRAVEL_KIT_ITEMS: list[dict] = [
    # --- Базовый набор (все поездки) ---
    {
        "key": "pain",
        "title": "Обезболивающее / жаропонижающее",
        "buy_name": "Обезболивающее / жаропонижающее (Ибупрофен / Парацетамол)",
        "group": "base",
        "keywords": [
            "ибупрофен", "парацетамол", "нурофен", "панадол", "миг", "фаспик",
            "найз", "нимесил", "нимесулид", "кетонал", "кетопрофен", "кеторол",
            "анальгин", "цитрамон", "пенталгин", "ибуклин", "эффералган",
        ],
        "categories": ["обезболивающее"],
    },
    {
        "key": "spasm",
        "title": "Спазмолитик (от спазмов / живота)",
        "buy_name": "Но-шпа (Дротаверин)",
        "group": "base",
        "keywords": ["но-шпа", "ношпа", "дротаверин", "спазмол", "дюспаталин", "мебеверин", "тримедат", "спазмалгон"],
        "categories": [],
    },
    {
        "key": "sorbent",
        "title": "Сорбент при отравлении",
        "buy_name": "Сорбент (Смекта / Энтеросгель / Полисорб)",
        "group": "base",
        "keywords": ["смекта", "неосмектин", "диосмектит", "энтеросгель", "полисорб", "активированный уголь", "уголь"],
        "categories": [],
    },
    {
        "key": "rehydr",
        "title": "Регидратация (при потере жидкости)",
        "buy_name": "Регидрон / Адиарин Регидро",
        "group": "base",
        "keywords": ["регидрон", "регидро", "регидратац", "гидровит", "орсоль"],
        "categories": [],
    },
    {
        "key": "diarrhea",
        "title": "От диареи / кишечный антисептик",
        "buy_name": "Энтерол / Энтерофурил / Лоперамид",
        "group": "base",
        "keywords": ["лоперамид", "имодиум", "диара", "энтерофурил", "стопдиар", "нифуроксазид", "энтерол"],
        "categories": [],
    },
    {
        "key": "digest",
        "title": "От изжоги / ферменты для пищеварения",
        "buy_name": "Мезим / Креон или Ренни / Фосфалюгель",
        "group": "base",
        "keywords": [
            "мезим", "креон", "панкреатин", "микразим", "омез", "омепразол",
            "ренни", "фосфалюгель", "алмагель", "маалокс", "гевискон", "нольпаза",
        ],
        "categories": [],
    },
    {
        "key": "allergy",
        "title": "От аллергии (антигистаминное)",
        "buy_name": "Антигистаминное (Зиртек / Зодак / Цетрин)",
        "group": "base",
        "keywords": [
            "зиртек", "зодак", "цетрин", "цетиризин", "кларитин", "лоратадин",
            "эриус", "дезлоратадин", "супрастин", "ксизал", "левоцетиризин", "аллервэй", "дезал",
        ],
        "categories": ["аллергия"],
    },
    {
        "key": "nose_vaso",
        "title": "Сосудосуживающие в нос",
        "buy_name": "Капли/спрей в нос (Снуп / Отривин / Називин)",
        "group": "base",
        "keywords": [
            "отривин", "снуп", "тизин", "ксимелин", "ксилометазолин", "риностоп",
            "галазолин", "називин", "оксиметазолин", "африн", "виброцил", "длянос",
        ],
        "categories": [],
    },
    {
        "key": "nose_salt",
        "title": "Морская вода / физраствор",
        "buy_name": "Аквалор / Аква Марис",
        "group": "base",
        "keywords": ["аквалор", "аква марис", "аквамарис", "линаква", "физраствор", "натрия хлорид"],
        "categories": [],
    },
    {
        "key": "throat",
        "title": "От боли в горле",
        "buy_name": "Спрей / пастилки для горла (Тантум Верде / Стрепсилс)",
        "group": "base",
        "keywords": [
            "тантум верде", "оралсепт", "ангидак", "бензидамин", "гексорал",
            "стопангин", "гексэтидин", "стрепсилс", "лизобакт", "граммидин", "грамицидин", "фарингосепт",
        ],
        "categories": [],
    },
    {
        "key": "antiseptic",
        "title": "Антисептик для ран",
        "buy_name": "Хлоргексидин / Мирамистин",
        "group": "base",
        "keywords": ["хлоргексидин", "мирамистин", "бетадин", "повидон-йод", "перекись", "йод", "зеленк"],
        "categories": [],
    },
    {
        "key": "plaster",
        "title": "Пластыри и бинт / перевязка",
        "buy_name": "Набор пластырей и стерильный бинт",
        "group": "base",
        "keywords": ["пластыр", "бинт", "марл", "космопор", "салфетк", "банеоцин"],
        "categories": [],
    },
    {
        "key": "wound_cream",
        "title": "Заживляющий крем / от ожогов",
        "buy_name": "Пантенол / Бепантен",
        "group": "base",
        "keywords": ["бепантен", "пантенол", "декспантенол", "д-пантенол", "левомеколь", "спасатель"],
        "categories": [],
    },
    {
        "key": "therm",
        "title": "Термометр / градусник",
        "buy_name": "Термометр электронный",
        "group": "base",
        "keywords": ["термометр", "градусник"],
        "categories": [],
    },

    # --- Детский блок (Ребёнок / Семья) ---
    {
        "key": "child_fever",
        "title": "Детское жаропонижающее",
        "buy_name": "Нурофен / Панадол детский (суспензия)",
        "group": "child",
        "keywords": [
            "нурофен", "панадол", "калпол", "цефекон", "ибупрофен", "парацетамол",
        ],
        "require_child_marker": True,
        "child_markers": ["дет", "сироп", "суспенз", "свечи", "бэби", "беби", "калпол", "цефекон"],
        "categories": [],
    },
    {
        "key": "child_allergy",
        "title": "Детское от аллергии (капли / гель)",
        "buy_name": "Зиртек капли / Фенистил",
        "group": "child",
        "keywords": ["зиртек", "зодак", "фенистил", "диметинден", "цетиризин", "супрастин"],
        "require_child_marker": True,
        "child_markers": ["дет", "капл", "гель", "фенистил", "сироп"],
        "categories": [],
    },
    {
        "key": "child_nose",
        "title": "Детское для носа",
        "buy_name": "Називин бэби / Назол Беби (детский)",
        "group": "child",
        "keywords": ["називин", "назол", "отривин", "аквалор", "аква марис", "аспиратор", "фенилэфрин"],
        "require_child_marker": True,
        "child_markers": ["дет", "бэби", "беби", "baby", "малыш", "аспиратор"],
        "categories": [],
    },

    # --- Море / солнце / лето / санаторий ---
    {
        "key": "spf",
        "title": "Солнцезащитный крем (SPF)",
        "buy_name": "Солнцезащитный крем SPF 50",
        "group": "sea",
        "keywords": ["spf", "спф", "солнцезащит", "от солнц", "загар"],
        "categories": [],
    },
    {
        "key": "repellent",
        "title": "От комаров и укусов",
        "buy_name": "Репеллент от комаров / Фенистил гель",
        "group": "sea",
        "keywords": ["репеллент", "комар", "москит", "укус", "фенистил гель", "псило-бальзам", "офф"],
        "categories": [],
    },
    {
        "key": "ears_eyes",
        "title": "Ушные / увлажняющие глазные капли",
        "buy_name": "Отипакс / капли для глаз (Оптинол / Хило-Комод)",
        "group": "sea",
        "keywords": ["отипакс", "отикаин", "ушн", "оптинол", "хило-комод", "артелак", "визин", "глазн", "тобрекс"],
        "categories": [],
    },
]

SEA_KEYWORDS = [
    "море", "пляж", "сочи", "анап", "геленджик", "адлер", "крым", "турци",
    "егип", "оаэ", "дубай", "тай", "пхукет", "санатори", "солнц", "юг",
    "океан", "курорт", "бассейн", "озер", "дач", "поход", "лес", "лето", "июн", "июл", "август",
]

CHILD_MEMBER_MARKERS = ["аста", "дочь", "семь", "ребен", "ребён", "дети"]


def _norm(text: str) -> str:
    return (text or "").strip().lower().replace("ё", "е")


def make_trip_sig(trip: dict) -> str:
    raw = f"{trip.get('member', '')}|{trip.get('dates', '')}|{trip.get('plan', '')}".lower().strip()
    return "t_" + hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def parse_trip_dates(dates_text: str, days_raw=None, today: date | None = None) -> tuple[date | None, date | None]:
    if today is None:
        today = date.today()
    text = (dates_text or "").strip()
    found_full = re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b", text)
    parsed: list[date] = []

    for d_s, m_s, y_s in found_full:
        year = int(y_s)
        if year < 100:
            year += 2000
        try:
            parsed.append(date(year, int(m_s), int(d_s)))
        except ValueError:
            pass

    if not parsed:
        # Короткий формат вида "07.06 - 13.06"
        found_short = re.findall(r"(?<!\d)(\d{1,2})\.(\d{1,2})(?!\.\d)(?!\d)", text)
        for d_s, m_s in found_short:
            try:
                cand = date(today.year, int(m_s), int(d_s))
            except ValueError:
                continue
            if not parsed and cand < today - timedelta(days=1):
                try:
                    cand = date(today.year + 1, int(m_s), int(d_s))
                except ValueError:
                    continue
            elif parsed and cand < parsed[0]:
                try:
                    cand = date(parsed[0].year + 1, int(m_s), int(d_s))
                except ValueError:
                    continue
            parsed.append(cand)

    if not parsed:
        return None, None

    start_dt = parsed[0]
    if len(parsed) >= 2 and parsed[1] >= start_dt:
        end_dt = parsed[1]
    else:
        d_digits = re.sub(r"\D", "", str(days_raw or ""))
        if d_digits and int(d_digits) > 0:
            end_dt = start_dt + timedelta(days=int(d_digits) - 1)
        else:
            end_dt = start_dt
    return start_dt, end_dt


def get_upcoming_vacations(trips: list[dict], today: date | None = None) -> list[dict]:
    if today is None:
        today = date.today()
    upcoming = []
    for t in trips:
        status_norm = _norm(t.get("status") or "")
        if status_norm in ("завершен", "отменен"):
            continue
        start_dt, end_dt = parse_trip_dates(t.get("dates") or "", t.get("days"), today)
        if not start_dt:
            continue
        if end_dt and end_dt < today:
            continue
        days_left = (start_dt - today).days
        item = dict(t)
        item["start_dt"] = start_dt
        item["end_dt"] = end_dt or start_dt
        item["days_left"] = days_left
        item["trip_sig"] = make_trip_sig(t)
        upcoming.append(item)

    upcoming.sort(key=lambda x: x["start_dt"])
    return upcoming


def _trip_flags(trip: dict) -> tuple[bool, bool]:
    member_norm = _norm(trip.get("member") or "")
    include_child = any(k in member_norm for k in CHILD_MEMBER_MARKERS)

    sea_haystack = _norm(f"{trip.get('plan', '')} {trip.get('note', '')} {trip.get('month', '')}")
    include_sea = bool(trip.get("force_sea")) or any(k in sea_haystack for k in SEA_KEYWORDS)
    return include_child, include_sea


def _med_earliest_expiry(med: dict) -> tuple[date | None, str | None]:
    cands = []
    if med.get("expiry_date"):
        try:
            cands.append((date.fromisoformat(med["expiry_date"]), "box"))
        except ValueError:
            pass
    if med.get("open_expiry_date"):
        try:
            cands.append((date.fromisoformat(med["open_expiry_date"]), "open"))
        except ValueError:
            pass
    if not cands:
        return None, None
    return min(cands, key=lambda x: x[0])


def _med_matches_item(med: dict, item: dict) -> bool:
    name_sub_note = _norm(f"{med.get('name', '')} {med.get('active_substance') or ''} {med.get('note') or ''}")
    cat_norm = _norm(med.get("category") or "")
    prof_norm = _norm(med.get("for_whom") or "")

    kw_hit = any(kw in name_sub_note for kw in item.get("keywords", []))
    cat_hit = any(c in cat_norm for c in item.get("categories", []))
    if not (kw_hit or cat_hit):
        return False

    if item.get("require_child_marker"):
        is_child_prof = (prof_norm == "аста") or ("дет" in cat_norm)
        has_marker = any(mk in name_sub_note for mk in item.get("child_markers", []))
        return is_child_prof or has_marker

    return True


def _relevant_courses_for_trip(trip: dict, courses: list[dict]) -> list[dict]:
    member_norm = _norm(trip.get("member") or "")
    out = []
    for c in courses:
        if c.get("status") != "active":
            continue
        rec_norm = _norm(c.get("recipient_label") or "")
        if "семь" in member_norm or not member_norm:
            out.append(c)
        elif "кост" in member_norm and ("кост" in rec_norm or "обоим" in rec_norm):
            out.append(c)
        elif "вик" in member_norm and ("вик" in rec_norm or "обоим" in rec_norm):
            out.append(c)
        elif "аст" in member_norm and ("аст" in rec_norm or "обоим" in rec_norm):
            out.append(c)
    return out


def evaluate_travel_kit(
    trip: dict,
    all_meds: list[dict],
    courses: list[dict] | None = None,
    today: date | None = None,
) -> dict:
    if today is None:
        today = date.today()

    start_dt, end_dt = parse_trip_dates(trip.get("dates") or "", trip.get("days"), today)
    check_until = end_dt or today
    include_child, include_sea = _trip_flags(trip)

    selected_items = [
        it for it in TRAVEL_KIT_ITEMS
        if it["group"] == "base"
        or (it["group"] == "child" and include_child)
        or (it["group"] == "sea" and include_sea)
    ]

    ok_items = []
    warn_items = []
    missing_items = []

    for it in selected_items:
        matches = [m for m in all_meds if _med_matches_item(m, it)]
        good_meds = []
        warn_meds = []

        for m in matches:
            qty = float(m.get("qty") or 0)
            if qty <= 0:
                continue
            exp_dt, exp_src = _med_earliest_expiry(m)
            if exp_dt is not None and exp_dt < today:
                continue
            if exp_dt is not None and exp_dt < check_until:
                tag = "после вскрытия" if exp_src == "open" else "упаковка"
                warn_meds.append((m, f"истечёт до конца поездки ({exp_dt.strftime('%d.%m.%Y')}, {tag})"))
            elif float(m.get("low_threshold") or 0) > 0 and qty <= float(m["low_threshold"]):
                warn_meds.append((m, "мало осталось"))
            else:
                good_meds.append((m, ""))

        if good_meds:
            ok_items.append({"item": it, "meds": good_meds})
        elif warn_meds:
            warn_items.append({"item": it, "meds": warn_meds})
        else:
            missing_items.append({"item": it, "meds": []})

    trip_courses = _relevant_courses_for_trip(trip, courses or [])
    return {
        "include_child": include_child,
        "include_sea": include_sea,
        "check_until": check_until if end_dt else None,
        "ok": ok_items,
        "warn": warn_items,
        "missing": missing_items,
        "courses": trip_courses,
        "total_items": len(selected_items),
        "all_items": selected_items,
    }
