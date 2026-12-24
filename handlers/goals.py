import html
import re
from datetime import date, datetime

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, FAMILY_PROFILES, USERS
from database import (
    add_annual_goal,
    get_annual_goals,
    get_annual_goal_by_id,
    get_goal_years,
    complete_annual_goal,
    reopen_annual_goal,
    update_annual_goal_field,
    delete_annual_goal,
    carry_over_goals_to_year,
    get_annual_goals_summary,
    set_annual_goal_counter,
    change_annual_goal_progress,
    get_goal_progress_logs,
    delete_goal_progress_log,
    set_goal_rhythm,
    update_goal_rhythm_field,
    clear_goal_rhythm,
    get_rhythm_week_counts_map,
    get_goal_rhythm_stats,
    record_manual_rhythm_log,
    get_rhythm_log_by_id,
    complete_rhythm_reminder_log,
    skip_rhythm_reminder_log,
    delete_rhythm_log,
    get_goal_stages,
    get_project_stages_stats_map,
    add_goal_stages_bulk,
    set_goal_project_mode,
    clear_goal_project_mode,
    toggle_goal_stage,
    move_goal_stage,
    delete_goal_stage,
)
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

GOAL_CATEGORIES = [
    ("Книги", "📚"),
    ("Здоровье и спорт", "🏃"),
    ("Учёба и работа", "💼"),
    ("Дом и быт", "🏠"),
    ("Путешествия", "✈️"),
    ("Финансы", "💰"),
    ("Другое", "🎯"),
]
CAT_ICON_MAP = {name: icon for name, icon in GOAL_CATEGORIES}

GOAL_OWNERS = FAMILY_PROFILES
OWNER_ICON_MAP = {name: icon for name, icon in GOAL_OWNERS}
FILTER_OWNER_MAP = {f"p{i}": name for i, (name, _) in enumerate(GOAL_OWNERS)}

CAT_KEYWORDS = {
    "Книги": ("прочит", "книг", "роман", "аудиокниг", "дочит"),
    "Здоровье и спорт": (
        "пробеж", "бег", "спорт", "похуд", "трениров", "зал", "шаг", "плав",
        "подтян", "отжим", "врач", "чекап", "анализ", "зарядк", "йог",
    ),
    "Учёба и работа": (
        "курс", "учеб", "экзам", "диплом", "магистр", "вшэ", "сертификат",
        "английск", "повышен", "проект", "работ", "программир", "python", "код",
        "алгоритм", "сервис", "игр", "бот", "сайт", "приложен",
    ),
    "Дом и быт": ("ремонт", "уборк", "шкаф", "разобр", "купить в дом", "квартир", "балкон", "мебель", "датчик"),
    "Путешествия": ("поездк", "слетать", "отпуск", "море", "путешеств", "город", "стран"),
    "Финансы": ("накоп", "подушк", "ипотек", "кредит", "вклад", "инвест", "погас", "доход", "бюджет"),
}

COUNTABLE_UNITS_RE = (
    r"(?:книг[иау]?|трениров(?:ок|ки|ку|ка)|раз[а]?|км|километр(?:ов|а)?|"
    r"фильм(?:ов|а)?|сериал(?:ов|а)?|урок(?:ов|а)?|занят(?:ий|ия|ие)|"
    r"отжиман(?:ий|ия)|подтягиван(?:ий|ия)|страниц[ыу]?|глав[ыу]?|"
    r"час(?:ов|а)?|дн(?:ей|я)|недел[ьиь]|месяц(?:ев|а)?|шт\.?|"
    r"музе(?:ев|я)|город(?:ов|а)?|стран[ыу]?|стат(?:ей|ьи)|подход(?:ов|а)?)"
)

WD_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

DEFAULT_DAYS_BY_TARGET = {
    1: [0],
    2: [0, 3],
    3: [0, 2, 4],
    4: [0, 1, 3, 4],
    5: [0, 1, 2, 3, 4],
    6: [0, 1, 2, 3, 4, 5],
    7: [0, 1, 2, 3, 4, 5, 6],
}

TAG_PRESETS = {
    "gym": "Зал,Дом",
    "code": "Теория,Практика",
    "eng": "Урок,Разговор",
}

PROJECT_PRESETS = {
    "service": (
        "💻 Сервис / бот",
        [
            "Идея и список функций",
            "Архитектура и схема данных",
            "Рабочий прототип (MVP)",
            "Интерфейс и удобство",
            "Тест и правки",
            "Запуск / релиз",
        ],
    ),
    "game": (
        "🎮 Написать игру",
        [
            "Идея, жанр и механика",
            "Прототип геймплея",
            "Уровни и баланс",
            "Графика и звук",
            "Тестирование и баги",
            "Релиз / сборка",
        ],
    ),
    "generic": (
        "🛠 Свой проект",
        [
            "Планирование и цель",
            "Подготовка материалов",
            "Основная работа",
            "Проверка и доводка",
            "Завершение",
        ],
    ),
}

PAGE_SIZE = 10


class GoalsFSM(StatesGroup):
    add_title = State()
    add_cat = State()
    add_owner = State()
    add_counter = State()
    add_note = State()

    # Мастер недельного ритма (добавление новой цели)
    add_rh_target = State()
    add_rh_days = State()
    add_rh_time = State()
    add_rh_tags = State()

    # Мастер этапов проекта (добавление новой цели и редактирование)
    add_proj_stages = State()
    edit_proj_add_stages = State()

    # Редактирование существующей цели
    edit_note = State()
    edit_title = State()
    edit_counter_target = State()
    edit_counter_current = State()
    add_progress_item = State()

    # Настройка ритма существующей цели
    edit_rh_days = State()
    edit_rh_time = State()
    edit_rh_tags = State()
    add_rh_session_note = State()


def progress_bar(pct: float, length: int = 10) -> str:
    filled = max(0, min(length, int(round((pct / 100.0) * length))))
    return "▓" * filled + "░" * (length - filled)


def plural_raz(n: int) -> str:
    return "раза" if n in (2, 3, 4) else "раз"


def parse_days_csv(csv_str: str | None) -> list[int]:
    out = set()
    for part in (csv_str or "").split(","):
        p = part.strip()
        if p.isdigit() and 0 <= int(p) <= 6:
            out.add(int(p))
    return sorted(out)


def fmt_days_list(days: list[int]) -> str:
    if not days:
        return "не выбраны"
    if len(days) == 7:
        return "каждый день"
    return ", ".join(WD_SHORT[d] for d in sorted(set(days)) if 0 <= d <= 6)


def parse_tags_csv(csv_str: str | None) -> list[str]:
    return [t.strip() for t in (csv_str or "").split(",") if t.strip()][:6]


def clean_tags_input(raw: str) -> str:
    parts = [p.strip()[:18] for p in re.split(r"[,;/]+", raw or "") if p.strip()]
    seen = []
    for p in parts:
        if p.lower() not in {x.lower() for x in seen}:
            seen.append(p)
        if len(seen) >= 4:
            break
    return ",".join(seen)


def parse_stages_text(raw: str) -> list[str]:
    """Разбивает текст по строкам или «;», очищая маркеры списка."""
    lines = re.split(r"[\r\n;]+", raw or "")
    result = []
    for line in lines:
        cleaned = re.sub(r"^\s*(?:\d+[.)]\s*|[-•*⬜✅☑️]\s*)+", "", line).strip()
        if cleaned:
            result.append(cleaned[:90])
        if len(result) >= 20:
            break
    return result


def parse_time_str(raw: str) -> str | None:
    s = (raw or "").strip().replace(".", ":").replace(" ", ":")
    m = re.match(r"^([01]?\d|2[0-3])(?::([0-5]\d))?$", s)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2)) if m.group(2) is not None else 0
    return f"{hh:02d}:{mm:02d}"


def encode_time_cb(t_str: str) -> str:
    return t_str.replace(":", "")


def decode_time_cb(val: str) -> str | None:
    if val == "off":
        return None
    if len(val) == 4 and val.isdigit():
        return f"{val[:2]}:{val[2:]}"
    return None


def guess_goal_category(title: str) -> str:
    low = (title or "").lower().replace("ё", "е")
    for cat_name, kws in CAT_KEYWORDS.items():
        if any(kw in low for kw in kws):
            return cat_name
    return "Другое"


def parse_counter_spec(raw: str) -> tuple[int, str] | None:
    m = re.match(r"^\s*(\d{1,5})\s*(.*)$", (raw or "").strip())
    if not m:
        return None
    val = int(m.group(1))
    if val < 1 or val > 100000:
        return None
    unit = m.group(2).strip()[:24]
    return val, unit


def detect_counter_from_title(title: str) -> tuple[int, str] | None:
    low = (title or "").lower().replace("ё", "е")
    if re.search(r"(?:раз[а]?|р\.?|занят(?:ий|ия)|трениров(?:ок|ки))\s*(?:в\s*|/\s*)нед", low):
        return None
    m = re.search(
        r"(?<![а-яa-z0-9])(\d{1,5})\s+(" + COUNTABLE_UNITS_RE + r")(?![а-яa-z0-9])",
        low,
    )
    if not m:
        return None
    val = int(m.group(1))
    if val < 2 or val > 10000:
        return None
    return val, m.group(2).strip()


def detect_rhythm_from_title(title: str) -> int | None:
    low = (title or "").lower().replace("ё", "е")
    if "каждый день" in low or "ежедневн" in low:
        return 7
    m = re.search(
        r"(?<![а-яa-z0-9])([1-7])\s*(?:раз[а]?|р\.?|занят(?:ий|ия)|трениров(?:ок|ки)|урок(?:ов|а)?)\s*(?:в\s*|/\s*)нед",
        low,
    )
    if m:
        return int(m.group(1))
    return None


def detect_project_from_title(title: str) -> str | None:
    """Возвращает ключ шаблона ('game', 'service') или None."""
    low = (title or "").lower().replace("ё", "е")
    if re.search(r"(?:напис|созда|сдела|разраб)[а-я]*\s+(?:[а-яa-z0-9-]+\s+){0,2}игр[уа]", low):
        return "game"
    if re.search(
        r"(?<![а-яa-z])(?:сервис|приложени[ея]|сайт|стартап|mvp|веб-?апп|пет-?проект|pet-?project|чат-?бот|телеграм-?бот)(?![а-яa-z])",
        low,
    ):
        return "service"
    if re.search(r"(?:напис|созда|сдела|разраб)[а-я]*\s+(?:[а-яa-z0-9-]+\s+){0,2}бот[ау]?(?![а-яa-z])", low):
        return "service"
    return None


def is_rhythm_goal(goal: dict) -> bool:
    return (goal.get("goal_type") or "standard") == "rhythm"


def is_project_goal(goal: dict) -> bool:
    return (goal.get("goal_type") or "standard") == "project"


def has_counter(goal: dict) -> bool:
    tgt = goal.get("target_count")
    return bool(tgt and int(tgt) > 0)


def fmt_counter_badge(goal: dict) -> str:
    if is_project_goal(goal):
        st_t = int(goal.get("stage_total") or 0)
        st_d = int(goal.get("stage_done") or 0)
        return f" [{st_d}/{st_t} эт.]" if st_t > 0 else " [проект]"
    if is_rhythm_goal(goal):
        wt = int(goal.get("weekly_target") or 1)
        cur = int(goal.get("current_count") or 0)
        tgt = goal.get("target_count")
        if tgt and int(tgt) > 0:
            return f" [{cur}/{tgt} зан., {wt}/нед.]"
        return f" [{cur} зан., {wt}/нед.]"
    if not has_counter(goal):
        return ""
    cur = int(goal.get("current_count") or 0)
    tgt = int(goal["target_count"])
    unit = (goal.get("count_unit") or "").strip()
    u_part = f" {unit}" if unit else ""
    return f" [{cur} / {tgt}{u_part}]"


def fmt_counter_short(
    goal: dict,
    week_map: dict[int, int] | None = None,
    stage_map: dict[int, dict] | None = None,
) -> str:
    if is_project_goal(goal):
        info = (stage_map or {}).get(goal["id"])
        if info and info["total"] > 0:
            return f" [{info['done']}/{info['total']}]"
        return ""
    if is_rhythm_goal(goal):
        wt = int(goal.get("weekly_target") or 1)
        w_done = (week_map or {}).get(goal["id"], 0)
        return f" [{w_done}/{wt}]"
    if not has_counter(goal):
        return ""
    cur = int(goal.get("current_count") or 0)
    tgt = int(goal["target_count"])
    return f" [{cur}/{tgt}]"


def fmt_rhythm_schedule(goal: dict) -> str:
    wt = int(goal.get("weekly_target") or 1)
    days = parse_days_csv(goal.get("schedule_days"))
    r_time = (goal.get("reminder_time") or "").strip()
    days_s = fmt_days_list(days)
    time_s = f" в {r_time}" if r_time else " (без напоминания)"
    return f"{wt} {plural_raz(wt)}/нед. · {days_s}{time_s}"


def fmt_cat(cat: str | None) -> str:
    name = (cat or "Другое").strip() or "Другое"
    return f"{CAT_ICON_MAP.get(name, '🎯')} {name}"


def fmt_owner(owner: str | None) -> str:
    name = (owner or "Общее").strip() or "Общее"
    return f"{OWNER_ICON_MAP.get(name, '👤')} {name}"


def cancel_row(year: int) -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:y:{year}")]


async def _available_years(selected_year: int) -> list[int]:
    cur_y = date.today().year
    db_years = await get_goal_years()
    years = sorted(set(db_years) | {cur_y, cur_y + 1, int(selected_year)})
    return years[-4:]


def _should_notify_partner(owner: str, actor_id: int) -> bool:
    if (owner or "Общее") == "Общее":
        return True
    actor_name = (USERS.get(actor_id) or "").lower()
    if owner.lower() in actor_name:
        return False
    return True


def format_weekly_goals_block(digest: dict, max_lines: int = 8) -> str:
    """Компактный блок прогресса по активным ритм-привычкам и проектам для воскресного отчёта."""
    if not digest or not digest.get("has_items"):
        return ""
    lines = ["", "<b>🎯 Цели за неделю:</b>"]
    shown = 0

    for r in digest.get("rhythm", []):
        if shown >= max_lines:
            break
        w_done = int(r["week_done"])
        wt = int(r["weekly_target"])
        mark = "✅" if w_done >= wt else "▫️"
        tags_s = ""
        if r.get("week_tags"):
            tags_s = " (" + ", ".join(f"{html.escape(k)}: {v}" for k, v in r["week_tags"].items()) + ")"
        streak_s = f" 🔥{r['streak_weeks']}" if r.get("streak_weeks", 0) >= 2 else ""
        raw_t = r["title"]
        t_short = html.escape(raw_t[:24] + ("…" if len(raw_t) > 24 else ""))
        lines.append(f"{mark} {t_short}: <b>{w_done}/{wt}</b>{tags_s}{streak_s}")
        shown += 1

    for p in digest.get("projects", []):
        if shown >= max_lines:
            break
        raw_p = p["title"]
        p_short = html.escape(raw_p[:22] + ("…" if len(raw_p) > 22 else ""))
        nxt = p.get("next_title")
        nxt_s = (
            f" → <i>{html.escape(nxt[:22] + ('…' if len(nxt) > 22 else ''))}</i>"
            if nxt
            else ""
        )
        lines.append(f"🗂 {p_short}: <b>{p['done']}/{p['total']}</b>{nxt_s}")
        shown += 1

    total_items = len(digest.get("rhythm", [])) + len(digest.get("projects", []))
    if total_items > shown:
        lines.append(f"<i>…и ещё {total_items - shown} шт.</i>")
    return "\n".join(lines)


def format_annual_summary_text(summary: dict, header: str | None = None) -> str:
    year = summary["year"]
    title = header or f"📊 <b>Сводка целей за {year} год</b>"
    total = summary["total"]
    done = summary["done"]
    active = summary["active"]
    pct = summary["pct"]

    if total == 0:
        return (
            f"{title}\n\n"
            f"На {year} год целей пока не добавлено.\n"
            "Нажмите <b>➕ Добавить цель</b> или напишите в чат:\n"
            f"<i>«цель {year} английский 3 раза в неделю»</i>"
        )

    bar = progress_bar(pct)
    lines = [
        title,
        "",
        f"{bar} <b>{pct:.0f}%</b>",
        f"• Всего целей: <b>{total}</b>",
        f"• Выполнено: <b>{done}</b> | Осталось: <b>{active}</b>",
    ]

    if summary["by_owner"]:
        lines.append("\n<b>По участникам:</b>")
        for ow, st in summary["by_owner"].items():
            o_pct = (st["done"] / st["total"] * 100.0) if st["total"] else 0.0
            lines.append(
                f"• {html.escape(fmt_owner(ow))}: <b>{st['done']} / {st['total']}</b> ({o_pct:.0f}%)"
            )

    if summary["by_category"]:
        lines.append("\n<b>По категориям:</b>")
        for cat, st in sorted(summary["by_category"].items(), key=lambda x: x[1]["total"], reverse=True):
            lines.append(
                f"• {html.escape(fmt_cat(cat))}: <b>{st['done']} / {st['total']}</b>"
            )

    if summary["done_items"]:
        lines.append("\n<b>✅ Выполнено:</b>")
        for g in summary["done_items"][:20]:
            d_part = ""
            if g.get("completed_at"):
                try:
                    d_part = f" ({datetime.fromisoformat(g['completed_at']).strftime('%d.%m')})"
                except ValueError:
                    pass
            ow_i = OWNER_ICON_MAP.get(g.get("owner") or "Общее", "👤")
            cnt_s = html.escape(fmt_counter_badge(g))
            lines.append(f"• {ow_i} {html.escape(g['title'])}{cnt_s}{d_part}")
        if len(summary["done_items"]) > 20:
            lines.append(f"<i>…и ещё {len(summary['done_items']) - 20} шт.</i>")

    if summary["active_items"]:
        lines.append("\n<b>⏳ Не выполнено (в работе):</b>")
        for g in summary["active_items"][:15]:
            ow_i = OWNER_ICON_MAP.get(g.get("owner") or "Общее", "👤")
            cnt_s = html.escape(fmt_counter_badge(g))
            lines.append(f"• {ow_i} {html.escape(g['title'])}{cnt_s}")
        if len(summary["active_items"]) > 15:
            lines.append(f"<i>…и ещё {len(summary['active_items']) - 15} шт.</i>")

    return "\n".join(lines)


def format_annual_monthly_reminder(summary: dict, month_ru: str) -> str:
    year = summary["year"]
    bar = progress_bar(summary["pct"])
    lines = [
        f"🎯 <b>Ежемесячная проверка целей — {month_ru} {year}</b>",
        "",
        f"{bar} <b>{summary['pct']:.0f}%</b> (выполнено <b>{summary['done']}</b> из <b>{summary['total']}</b>)",
        f"В работе осталось: <b>{summary['active']}</b>",
        "",
        "<b>Что ещё предстоит сделать:</b>",
    ]
    for g in summary["active_items"][:12]:
        cat_i = CAT_ICON_MAP.get(g.get("category") or "Другое", "🎯")
        ow_i = OWNER_ICON_MAP.get(g.get("owner") or "Общее", "👤")
        cnt_raw = fmt_counter_badge(g)
        cnt_s = f"<b>{html.escape(cnt_raw)}</b>" if cnt_raw else ""
        lines.append(f"• {cat_i}{ow_i} {html.escape(g['title'])}{cnt_s}")
    if len(summary["active_items"]) > 12:
        lines.append(f"<i>…и ещё {len(summary['active_items']) - 12} шт.</i>")
    return "\n".join(lines)


async def render_goals_menu(year: int) -> tuple[str, InlineKeyboardMarkup]:
    s = await get_annual_goals_summary(year)
    years = await _available_years(year)
    rhythm_cnt = sum(1 for g in s["active_items"] if is_rhythm_goal(g))
    proj_cnt = sum(1 for g in s["active_items"] if is_project_goal(g))
    bar = progress_bar(s["pct"])

    lines = [
        f"🎯 <b>Цели на {year} год</b>",
        "",
        f"{bar} <b>{s['pct']:.0f}%</b>",
        f"• Всего: <b>{s['total']}</b> | ✅ Выполнено: <b>{s['done']}</b> | ⏳ В работе: <b>{s['active']}</b>",
    ]
    if rhythm_cnt or proj_cnt:
        parts = []
        if rhythm_cnt:
            parts.append(f"ритм-привычек: <b>{rhythm_cnt}</b>")
        if proj_cnt:
            parts.append(f"проектов: <b>{proj_cnt}</b>")
        lines.append("• Активных " + " | ".join(parts))

    lines.extend([
        "",
        "<i>Быстрый ввод в чат:</i>",
        "• <code>цель прочитать 12 книг</code>",
        "• <code>цель английский 3 раза в неделю</code>",
        "• <code>цель написать игру</code>",
    ])

    rows: list[list[InlineKeyboardButton]] = []
    rows.append([
        InlineKeyboardButton(
            text=f"{'• ' if y == year else ''}{y}",
            callback_data=f"goal:y:{y}",
        )
        for y in years
    ])
    rows.append([
        InlineKeyboardButton(text=f"📋 Все цели ({s['total']})", callback_data=f"goal:list:{year}:all:0"),
        InlineKeyboardButton(text=f"⏳ В работе ({s['active']})", callback_data=f"goal:list:{year}:act:0"),
    ])
    rows.append([
        InlineKeyboardButton(text="➕ Добавить цель", callback_data=f"goal:add:{year}"),
        InlineKeyboardButton(text="📊 Итоги года", callback_data=f"goal:sum:{year}"),
    ])
    if s["active"] > 0 and year <= date.today().year:
        rows.append([InlineKeyboardButton(
            text=f"➡️ Перенести оставшиеся ({s['active']}) в {year + 1}",
            callback_data=f"goal:carry:{year}",
        )])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_goal_card(goal: dict) -> tuple[str, InlineKeyboardMarkup]:
    gid = goal["id"]
    year = goal["year"]
    is_done = goal["status"] == "done"
    with_cnt = has_counter(goal)
    is_rh = is_rhythm_goal(goal)
    is_proj = is_project_goal(goal)

    status_disp = "✅ Выполнено" if is_done else "⏳ В работе"
    if is_done and goal.get("completed_at"):
        try:
            dt_s = datetime.fromisoformat(goal["completed_at"]).strftime("%d.%m.%Y")
            who_s = USERS.get(goal.get("completed_by"), "")
            tail = f" ({dt_s}" + (f", {who_s}" if who_s else "") + ")"
            status_disp += tail
        except ValueError:
            pass

    note_raw = (goal.get("note") or "").strip()
    note_line = f"• Заметка: <i>{html.escape(note_raw)}</i>" if note_raw else ""

    head_icon = "✅" if is_done else ("🗂" if is_proj else ("🔄" if is_rh else "🎯"))
    lines = [
        f"{head_icon} <b>{html.escape(goal['title'])}</b>",
        "",
        f"• Год: <b>{year}</b>",
        f"• Статус: <b>{html.escape(status_disp)}</b>",
        f"• Категория: {html.escape(fmt_cat(goal.get('category')))}",
        f"• Чья цель: {html.escape(fmt_owner(goal.get('owner')))}",
    ]

    toggle_btn = (
        InlineKeyboardButton(text="↩️ Вернуть в работу", callback_data=f"goal:reopen:{gid}")
        if is_done
        else InlineKeyboardButton(text="✅ Выполнено!", callback_data=f"goal:done:{gid}")
    )

    # --- Режим «Проект (этапы)» ---
    if is_proj:
        stages = await get_goal_stages(gid)
        total_st = len(stages)
        done_st = sum(1 for st in stages if int(st.get("is_done") or 0) == 1)
        pct = (done_st / total_st * 100.0) if total_st > 0 else 0.0
        next_stage = next((st for st in stages if int(st.get("is_done") or 0) == 0), None)

        lines.append(f"• Этапы: {progress_bar(pct)} <b>{pct:.0f}%</b> — <b>{done_st} / {total_st}</b>")
        if next_stage:
            lines.append(f"• Следующий шаг: <b>{html.escape(next_stage['title'])}</b>")

        if stages:
            lines.append("\n<b>Дорожная карта:</b>")
            for idx, st in enumerate(stages[:12], start=1):
                st_done = int(st.get("is_done") or 0) == 1
                s_title = html.escape(st["title"])
                if st_done:
                    d_part = ""
                    if st.get("done_at"):
                        try:
                            d_part = f" ({datetime.fromisoformat(st['done_at']).strftime('%d.%m')})"
                        except ValueError:
                            pass
                    lines.append(f"{idx}. ✅ <s>{s_title}</s>{d_part}")
                elif next_stage and st["id"] == next_stage["id"]:
                    lines.append(f"{idx}. ⬜ <b>{s_title}</b>")
                else:
                    lines.append(f"{idx}. ⬜ {s_title}")
            if len(stages) > 12:
                lines.append(f"<i>…и ещё {len(stages) - 12} эт. (см. «🗂 Этапы»)</i>")
        else:
            lines.append("\n<i>Этапов пока нет — нажмите «➕ Этап» или «🗂 Этапы», чтобы задать дорожную карту.</i>")

        if note_line:
            lines.append("\n" + note_line)

        rows: list[list[InlineKeyboardButton]] = []
        if next_stage:
            nxt_short = next_stage["title"][:26] + ("…" if len(next_stage["title"]) > 26 else "")
            rows.append([InlineKeyboardButton(
                text=f"✅ Готово: {nxt_short}",
                callback_data=f"goal:stg:next:{next_stage['id']}",
            )])
        rows.append([
            InlineKeyboardButton(text=f"🗂 Этапы ({done_st}/{total_st})", callback_data=f"goal:pview:{gid}:0"),
            InlineKeyboardButton(text="➕ Этап", callback_data=f"goal:padd:{gid}"),
        ])
        rows.extend([
            [
                toggle_btn,
                InlineKeyboardButton(text="💬 Заметка", callback_data=f"goal:note:{gid}"),
            ],
            [
                InlineKeyboardButton(text="✏️ Название", callback_data=f"goal:title:{gid}"),
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"goal:cat:{gid}"),
            ],
            [
                InlineKeyboardButton(text="👤 Чья цель", callback_data=f"goal:who:{gid}"),
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"goal:del:{gid}"),
            ],
            [
                InlineKeyboardButton(text="📋 К списку", callback_data=f"goal:list:{year}:all:0"),
                InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}"),
            ],
        ])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    # --- Режим «Недельный ритм» ---
    if is_rh:
        wt = int(goal.get("weekly_target") or 1)
        tags = parse_tags_csv(goal.get("session_tags_csv"))
        stats = await get_goal_rhythm_stats(gid, weekly_target=wt)
        w_done = stats["week_done"]
        w_pct = min(100.0, (w_done / wt * 100.0)) if wt > 0 else 0.0
        w_tags_s = ""
        if stats["week_tags"]:
            w_tags_s = " (" + ", ".join(f"{html.escape(k)}: {v}" for k, v in stats["week_tags"].items()) + ")"

        lines.append(f"• Ритм: <b>{html.escape(fmt_rhythm_schedule(goal))}</b>")
        lines.append(f"• Эта неделя: {progress_bar(w_pct, 8)} <b>{w_done} / {wt}</b>{w_tags_s}")
        if stats["streak_weeks"] > 0:
            lines.append(f"• Серия: <b>🔥 {stats['streak_weeks']} нед. подряд</b>")
        if with_cnt:
            cur = int(goal.get("current_count") or 0)
            tgt = int(goal["target_count"])
            g_pct = min(100.0, (cur / tgt * 100.0)) if tgt > 0 else 0.0
            lines.append(f"• За год: {progress_bar(g_pct, 8)} <b>{cur} / {tgt}</b> зан.")
        else:
            t_tags_s = ""
            if stats["total_tags"]:
                t_tags_s = " (" + ", ".join(f"{html.escape(k)}: {v}" for k, v in stats["total_tags"].items()) + ")"
            lines.append(f"• Всего занятий: <b>{stats['total_done']}</b>{t_tags_s}")

        if stats["recent_done"]:
            lines.append(f"\n<b>Последние занятия ({len(stats['recent_done'])}):</b>")
            for idx, entry in enumerate(stats["recent_done"][:4], start=1):
                try:
                    d_s = datetime.fromisoformat(entry["log_date"]).strftime("%d.%m")
                except Exception:
                    d_s = entry.get("log_date") or ""
                parts = [d_s]
                if entry.get("tag"):
                    parts.append(html.escape(entry["tag"]))
                if entry.get("note"):
                    parts.append(html.escape(entry["note"]))
                lines.append(f"{idx}. " + " — ".join(parts))

        if note_line:
            lines.append("\n" + note_line)

        rows = []
        if tags:
            for i in range(0, len(tags), 2):
                rows.append([
                    InlineKeyboardButton(
                        text=f"➕ {t}",
                        callback_data=f"goal:rinc:{gid}:{i + j}",
                    )
                    for j, t in enumerate(tags[i:i + 2])
                ])
            rows.append([
                InlineKeyboardButton(text="➕ +Заметка", callback_data=f"goal:rincn:{gid}"),
                InlineKeyboardButton(text=f"📜 Журнал ({stats['total_done']})", callback_data=f"goal:rlogl:{gid}"),
            ])
        else:
            rows.append([
                InlineKeyboardButton(text="➕ +1 занятие", callback_data=f"goal:rinc:{gid}:-1"),
                InlineKeyboardButton(text="➕ +Заметка", callback_data=f"goal:rincn:{gid}"),
            ])
            if stats["total_done"] > 0:
                rows.append([InlineKeyboardButton(
                    text=f"📜 Журнал ({stats['total_done']})",
                    callback_data=f"goal:rlogl:{gid}",
                )])

        rows.extend([
            [
                InlineKeyboardButton(text="🔄 Настроить ритм", callback_data=f"goal:rcfg:{gid}"),
                InlineKeyboardButton(text="🔢 Годовая цель", callback_data=f"goal:cnt:{gid}"),
            ],
            [
                toggle_btn,
                InlineKeyboardButton(text="💬 Заметка", callback_data=f"goal:note:{gid}"),
            ],
            [
                InlineKeyboardButton(text="✏️ Название", callback_data=f"goal:title:{gid}"),
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"goal:cat:{gid}"),
            ],
            [
                InlineKeyboardButton(text="👤 Чья цель", callback_data=f"goal:who:{gid}"),
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"goal:del:{gid}"),
            ],
            [
                InlineKeyboardButton(text="📋 К списку", callback_data=f"goal:list:{year}:all:0"),
                InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}"),
            ],
        ])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    # --- Обычная цель или цель со счётчиком ---
    logs: list[dict] = []
    if with_cnt:
        cur = int(goal.get("current_count") or 0)
        tgt = int(goal["target_count"])
        unit = (goal.get("count_unit") or "").strip()
        u_part = f" {html.escape(unit)}" if unit else ""
        pct = min(100.0, (cur / tgt * 100.0)) if tgt > 0 else 0.0
        bonus = " (сверх плана!)" if cur > tgt else ""
        lines.append(
            f"• Прогресс: {progress_bar(pct)} <b>{pct:.0f}%</b> — <b>{cur} / {tgt}</b>{u_part}{bonus}"
        )
        logs = await get_goal_progress_logs(gid, limit=30)
        if logs:
            lines.append(f"\n<b>Закрытые позиции ({len(logs)}):</b>")
            for idx, entry in enumerate(logs[:5], start=1):
                d_s = ""
                try:
                    d_s = f" ({datetime.fromisoformat(entry['created_at']).strftime('%d.%m')})"
                except Exception:
                    pass
                lines.append(f"{idx}. {html.escape(entry.get('item_note') or '')}{d_s}")
            if len(logs) > 5:
                lines.append(f"<i>…и ещё {len(logs) - 5} шт. (см. «📜 Позиции»)</i>")

    if note_line:
        lines.append(note_line)

    if with_cnt:
        rows = [
            [
                InlineKeyboardButton(text="➖ 1", callback_data=f"goal:inc:{gid}:-1"),
                InlineKeyboardButton(text="➕ 1", callback_data=f"goal:inc:{gid}:1"),
                InlineKeyboardButton(text="➕ +Позиция", callback_data=f"goal:incn:{gid}"),
            ],
            [
                toggle_btn,
                InlineKeyboardButton(text="🔢 Счётчик", callback_data=f"goal:cnt:{gid}"),
            ],
            [
                InlineKeyboardButton(text="🔄 Ритм", callback_data=f"goal:rcfg:{gid}"),
                InlineKeyboardButton(text="🗂 Этапы", callback_data=f"goal:pmenu:{gid}"),
            ],
        ]
        if logs:
            rows.append([InlineKeyboardButton(
                text=f"📜 Позиции ({len(logs)})",
                callback_data=f"goal:plog:{gid}",
            )])
        rows.extend([
            [
                InlineKeyboardButton(text="✏️ Название", callback_data=f"goal:title:{gid}"),
                InlineKeyboardButton(text="💬 Заметка", callback_data=f"goal:note:{gid}"),
            ],
            [
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"goal:cat:{gid}"),
                InlineKeyboardButton(text="👤 Чья цель", callback_data=f"goal:who:{gid}"),
            ],
            [
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"goal:del:{gid}"),
                InlineKeyboardButton(text="📋 К списку", callback_data=f"goal:list:{year}:all:0"),
            ],
            [InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}")],
        ])
    else:
        rows = [
            [toggle_btn],
            [
                InlineKeyboardButton(text="🔄 Ритм", callback_data=f"goal:rcfg:{gid}"),
                InlineKeyboardButton(text="🗂 Этапы", callback_data=f"goal:pmenu:{gid}"),
                InlineKeyboardButton(text="🔢 Счётчик", callback_data=f"goal:cnt:{gid}"),
            ],
            [
                InlineKeyboardButton(text="✏️ Название", callback_data=f"goal:title:{gid}"),
                InlineKeyboardButton(text="💬 Заметка", callback_data=f"goal:note:{gid}"),
            ],
            [
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"goal:cat:{gid}"),
                InlineKeyboardButton(text="👤 Чья цель", callback_data=f"goal:who:{gid}"),
            ],
            [
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"goal:del:{gid}"),
                InlineKeyboardButton(text="📋 К списку", callback_data=f"goal:list:{year}:all:0"),
            ],
            [InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}")],
        ]

    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


# ================= ГЛАВНОЕ МЕНЮ =================

@router.message(F.text == "🎯 Цели на год")
async def open_goals_menu(message: Message, state: FSMContext):
    await state.clear()
    year = date.today().year
    text, kb = await render_goals_menu(year)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:y:"))
async def switch_goals_year(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    year = int(cb.data.split(":")[-1])
    text, kb = await render_goals_menu(year)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("goal:sum:"))
async def show_annual_summary_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    year = int(cb.data.split(":")[-1])
    s = await get_annual_goals_summary(year)
    text = format_annual_summary_text(s)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"📋 Список ({s['total']})", callback_data=f"goal:list:{year}:all:0"),
            InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}"),
        ],
    ])
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


# ================= СПИСОК И ФИЛЬТРЫ =================

@router.callback_query(F.data.startswith("goal:list:"))
async def show_goals_list(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    _, _, year_s, flt, page_s = cb.data.split(":")
    year = int(year_s)
    page = int(page_s)

    if flt == "act":
        goals = await get_annual_goals(year, status="active")
        label = "в работе"
    elif flt == "done":
        goals = await get_annual_goals(year, status="done")
        label = "выполненные"
    elif flt == "rhy":
        goals = [g for g in await get_annual_goals(year) if is_rhythm_goal(g)]
        label = "ритм"
    elif flt == "prj":
        goals = [g for g in await get_annual_goals(year) if is_project_goal(g)]
        label = "проекты"
    elif flt in FILTER_OWNER_MAP:
        ow = FILTER_OWNER_MAP[flt]
        goals = await get_annual_goals(year, owner=ow)
        label = ow
    else:
        flt = "all"
        goals = await get_annual_goals(year)
        label = "все"

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text=f"{'• ' if flt == 'all' else ''}Все", callback_data=f"goal:list:{year}:all:0"),
            InlineKeyboardButton(text=f"{'• ' if flt == 'act' else ''}⏳ В работе", callback_data=f"goal:list:{year}:act:0"),
            InlineKeyboardButton(text=f"{'• ' if flt == 'done' else ''}✅ Готово", callback_data=f"goal:list:{year}:done:0"),
        ],
        [
            InlineKeyboardButton(text=f"{'• ' if flt == 'rhy' else ''}🔄 Ритм", callback_data=f"goal:list:{year}:rhy:0"),
            InlineKeyboardButton(text=f"{'• ' if flt == 'prj' else ''}🗂 Проекты", callback_data=f"goal:list:{year}:prj:0"),
        ],
        [
            InlineKeyboardButton(
                text=f"{'• ' if flt == f'p{i}' else ''}{ic} {nm}",
                callback_data=f"goal:list:{year}:p{i}:0",
            )
            for i, (nm, ic) in enumerate(GOAL_OWNERS[:4])
        ],
    ]

    if not goals:
        text = f"📋 <b>Цели на {year} ({label}):</b>\n\nСписок пока пуст."
        rows.append([
            InlineKeyboardButton(text="➕ Добавить цель", callback_data=f"goal:add:{year}"),
            InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}"),
        ])
        try:
            await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
        except Exception:
            pass
        await cb.answer()
        return

    total_pages = max(1, (len(goals) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = goals[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    week_map = await get_rhythm_week_counts_map([g["id"] for g in chunk if is_rhythm_goal(g)])
    stage_map = await get_project_stages_stats_map([g["id"] for g in chunk if is_project_goal(g)])

    lines = [f"📋 <b>Цели на {year} — {html.escape(label)}</b> ({len(goals)} шт.)", ""]
    for idx, g in enumerate(chunk, start=page * PAGE_SIZE + 1):
        is_done = g["status"] == "done"
        is_rh = is_rhythm_goal(g)
        is_prj = is_project_goal(g)
        st_i = "✅" if is_done else ("🗂" if is_prj else ("🔄" if is_rh else "▫️"))
        cat_i = CAT_ICON_MAP.get(g.get("category") or "Другое", "🎯")
        ow_i = OWNER_ICON_MAP.get(g.get("owner") or "Общее", "👤")
        title_s = html.escape(g["title"])
        title_disp = f"<s>{title_s}</s>" if is_done else f"<b>{title_s}</b>"
        if is_prj:
            info = stage_map.get(g["id"])
            cnt_line = f" [эт. {info['done']}/{info['total']}]" if (info and info["total"] > 0) else " [проект]"
        elif is_rh:
            wt = int(g.get("weekly_target") or 1)
            w_done = week_map.get(g["id"], 0)
            cnt_line = f" [нед. {w_done}/{wt}]"
        else:
            cnt_line = html.escape(fmt_counter_badge(g))
        cnt_btn = fmt_counter_short(g, week_map, stage_map)
        lines.append(f"{idx}. {st_i} {cat_i}{ow_i} {title_disp}{cnt_line}")
        max_len = 18 if cnt_btn else 24
        short = g["title"][:max_len] + ("…" if len(g["title"]) > max_len else "")
        rows.append([InlineKeyboardButton(
            text=f"{st_i} {ow_i} {short}{cnt_btn}",
            callback_data=f"goal:view:{g['id']}",
        )])

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"goal:list:{year}:{flt}:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="goal:noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=f"goal:list:{year}:{flt}:{page + 1}"))
        rows.append(nav)

    rows.append([
        InlineKeyboardButton(text="➕ Добавить", callback_data=f"goal:add:{year}"),
        InlineKeyboardButton(text=f"🏠 Цели {year}", callback_data=f"goal:y:{year}"),
    ])
    try:
        await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data == "goal:noop")
async def goal_noop_cb(cb: CallbackQuery):
    await cb.answer()


# ================= ДОБАВЛЕНИЕ ЦЕЛИ =================

@router.callback_query(F.data.startswith("goal:add:"))
async def goal_add_start(cb: CallbackQuery, state: FSMContext):
    year = int(cb.data.split(":")[-1])
    await state.clear()
    await state.update_data(goal_year=year)
    await state.set_state(GoalsFSM.add_title)
    await cb.message.edit_text(
        f"➕ <b>Новая цель на {year} год</b>\n\n"
        "Напишите цель (например: <i>«Английский 3 раза в неделю»</i>, <i>«Написать игру»</i>, <i>«Прочитать 12 книг»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row(year)]),
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_goal_category(target: Message | CallbackQuery, state: FSMContext, year: int, title: str):
    suggested = guess_goal_category(title)
    await state.update_data(goal_title=title, goal_cat_suggest=suggested)
    await state.set_state(GoalsFSM.add_cat)

    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(GOAL_CATEGORIES), 2):
        row = []
        for j, (name, icon) in enumerate(GOAL_CATEGORIES[i:i + 2]):
            mark = "• " if name == suggested else ""
            row.append(InlineKeyboardButton(
                text=f"{mark}{icon} {name}",
                callback_data=f"goal:addc:{i + j}",
            ))
        rows.append(row)
    rows.append(cancel_row(year))

    text = f"🎯 <b>{html.escape(title)}</b> ({year})\n\nВыберите категорию:"
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(GoalsFSM.add_title)
async def goal_input_title(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        await message.answer("Введите текст цели:")
        return
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    await _ask_goal_category(message, state, year, title)


@router.callback_query(GoalsFSM.add_cat, F.data.startswith("goal:addc:"))
async def goal_pick_add_cat(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    cat_name, cat_icon = GOAL_CATEGORIES[idx]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    await state.update_data(goal_cat=cat_name)
    await state.set_state(GoalsFSM.add_owner)

    rows = []
    for i in range(0, len(GOAL_OWNERS), 2):
        rows.append([
            InlineKeyboardButton(text=f"{icon} {name}", callback_data=f"goal:addo:{i + j}")
            for j, (name, icon) in enumerate(GOAL_OWNERS[i:i + 2])
        ])
    rows.append(cancel_row(year))
    await cb.message.edit_text(
        f"Категория: <b>{cat_icon} {html.escape(cat_name)}</b>\n\n👤 Чья это цель?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


def _build_days_toggle_kb(
    selected_days: list[int],
    toggle_prefix: str,
    ok_callback: str,
    cancel_callback: str,
) -> InlineKeyboardMarkup:
    sel = set(selected_days)
    row1 = [
        InlineKeyboardButton(text=f"{'✅ ' if d in sel else ''}{WD_SHORT[d]}", callback_data=f"{toggle_prefix}:{d}")
        for d in range(0, 4)
    ]
    row2 = [
        InlineKeyboardButton(text=f"{'✅ ' if d in sel else ''}{WD_SHORT[d]}", callback_data=f"{toggle_prefix}:{d}")
        for d in range(4, 7)
    ]
    row3 = [
        InlineKeyboardButton(text="Пн/Ср/Пт", callback_data=f"{toggle_prefix}:mwf"),
        InlineKeyboardButton(text="Вт/Чт/Сб", callback_data=f"{toggle_prefix}:tts"),
        InlineKeyboardButton(text="Каждый день", callback_data=f"{toggle_prefix}:all"),
    ]
    ok_lbl = f"✅ Готово ({len(sel)} дн.)" if sel else "✅ Готово (без дней)"
    row4 = [
        InlineKeyboardButton(text=ok_lbl, callback_data=ok_callback),
        InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_callback),
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row1, row2, row3, row4])


def _apply_day_toggle(current_days: list[int], token: str) -> list[int]:
    if token == "mwf":
        return [0, 2, 4]
    if token == "tts":
        return [1, 3, 5]
    if token == "all":
        return [0, 1, 2, 3, 4, 5, 6]
    if token.isdigit() and 0 <= int(token) <= 6:
        d = int(token)
        s = set(current_days)
        if d in s:
            s.remove(d)
        else:
            s.add(d)
        return sorted(s)
    return current_days


def _build_time_pick_kb(prefix: str, cancel_callback: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="08:00", callback_data=f"{prefix}:0800"),
            InlineKeyboardButton(text="09:00", callback_data=f"{prefix}:0900"),
            InlineKeyboardButton(text="18:00", callback_data=f"{prefix}:1800"),
        ],
        [
            InlineKeyboardButton(text="19:00", callback_data=f"{prefix}:1900"),
            InlineKeyboardButton(text="20:00", callback_data=f"{prefix}:2000"),
            InlineKeyboardButton(text="21:00", callback_data=f"{prefix}:2100"),
        ],
        [
            InlineKeyboardButton(text="✏️ Своё время", callback_data=f"{prefix}:cust"),
            InlineKeyboardButton(text="🔕 Без напоминания", callback_data=f"{prefix}:off"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_callback)],
    ])


def _build_tags_pick_kb(prefix: str, cancel_callback: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏋️ Зал / Дом", callback_data=f"{prefix}:gym")],
        [
            InlineKeyboardButton(text="💻 Теория / Практика", callback_data=f"{prefix}:code"),
            InlineKeyboardButton(text="🇬🇧 Урок / Разговор", callback_data=f"{prefix}:eng"),
        ],
        [
            InlineKeyboardButton(text="✏️ Свои теги", callback_data=f"{prefix}:cust"),
            InlineKeyboardButton(text="⏭ Без тегов", callback_data=f"{prefix}:skip"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_callback)],
    ])


def _build_project_template_kb(prefix: str, cancel_callback: str, highlight_key: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    for key in ("service", "game", "generic"):
        label, steps = PROJECT_PRESETS[key]
        mark = "• " if key == highlight_key else ""
        rows.append([InlineKeyboardButton(
            text=f"{mark}{label} ({len(steps)} эт.)",
            callback_data=f"{prefix}:{key}",
        )])
    rows.append([InlineKeyboardButton(text="✏️ Написать свои этапы", callback_data=f"{prefix}:cust")])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_callback)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _ask_project_template(
    target: Message | CallbackQuery,
    title: str,
    prefix: str,
    cancel_callback: str,
    highlight_key: str | None = None,
):
    lines = [
        f"🗂 <b>Дорожная карта этапов: {html.escape(title)}</b>",
        "",
        "Выберите готовый шаблон или введите свои этапы списком:",
    ]
    kb = _build_project_template_kb(prefix, cancel_callback, highlight_key=highlight_key)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text("\n".join(lines), reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer("\n".join(lines), reply_markup=kb, parse_mode="HTML")


@router.callback_query(GoalsFSM.add_owner, F.data.startswith("goal:addo:"))
async def goal_pick_add_owner(cb: CallbackQuery, state: FSMContext, bot: Bot):
    idx = int(cb.data.split(":")[-1])
    ow_name, ow_icon = GOAL_OWNERS[idx]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    await state.update_data(goal_owner=ow_name)

    if data.get("goal_quick"):
        if data.get("goal_is_rhythm") and data.get("goal_rh_target"):
            wt = int(data["goal_rh_target"])
            days = DEFAULT_DAYS_BY_TARGET.get(wt, [0, 2, 4])
            await state.update_data(goal_rh_days=days)
            await state.set_state(GoalsFSM.add_rh_days)
            await cb.message.edit_text(
                f"🔄 <b>{html.escape(data['goal_title'])}</b> — <b>{wt} {plural_raz(wt)}/нед.</b>\n\n"
                "📅 В какие дни напоминать? (нажимайте для выбора):",
                reply_markup=_build_days_toggle_kb(days, "goal:addday", "goal:addday:ok", f"goal:y:{year}"),
                parse_mode="HTML",
            )
            await cb.answer()
            return
        if data.get("goal_is_project"):
            await state.set_state(GoalsFSM.add_proj_stages)
            await _ask_project_template(
                cb,
                data["goal_title"],
                "goal:addptpl",
                f"goal:y:{year}",
                highlight_key=data.get("goal_proj_suggest"),
            )
            await cb.answer()
            return
        await _finalize_add_goal(cb, state, bot, note="")
        await cb.answer("Цель сохранена!")
        return

    title = data.get("goal_title") or ""
    rh_detected = detect_rhythm_from_title(title)
    proj_detected = detect_project_from_title(title)
    cnt_detected = detect_counter_from_title(title)
    await state.set_state(GoalsFSM.add_counter)

    rows: list[list[InlineKeyboardButton]] = []
    if rh_detected:
        await state.update_data(goal_rh_suggest=rh_detected)
        rows.append([InlineKeyboardButton(
            text=f"🔄 Ритм: {rh_detected} {plural_raz(rh_detected)}/нед.",
            callback_data="goal:addcnt:rhsug",
        )])
    if proj_detected:
        await state.update_data(goal_proj_suggest=proj_detected)
        p_lbl = PROJECT_PRESETS[proj_detected][0]
        rows.append([InlineKeyboardButton(
            text=f"🗂 Проект: {p_lbl}",
            callback_data=f"goal:addcnt:prjsug",
        )])
    if cnt_detected:
        d_val, d_unit = cnt_detected
        await state.update_data(goal_cnt_suggest=d_val, goal_unit_suggest=d_unit)
        rows.append([InlineKeyboardButton(
            text=f"🔢 Счётчик: {d_val} {d_unit}",
            callback_data="goal:addcnt:sug",
        )])

    rows.append([
        InlineKeyboardButton(text="🔄 Недельный ритм", callback_data="goal:addcnt:rhythm"),
        InlineKeyboardButton(text="🗂 Проект (этапы)", callback_data="goal:addcnt:project"),
    ])
    rows.append([InlineKeyboardButton(text="🎯 Обычная цель (без счётчика)", callback_data="goal:addcnt:0")])
    rows.append([
        InlineKeyboardButton(text="12", callback_data="goal:addcnt:12"),
        InlineKeyboardButton(text="24", callback_data="goal:addcnt:24"),
        InlineKeyboardButton(text="50", callback_data="goal:addcnt:50"),
        InlineKeyboardButton(text="100", callback_data="goal:addcnt:100"),
    ])
    rows.append([InlineKeyboardButton(text="✏️ Свой счётчик (число и ед.)", callback_data="goal:addcnt:cust")])
    rows.append(cancel_row(year))

    await cb.message.edit_text(
        f"Чья цель: <b>{ow_icon} {html.escape(ow_name)}</b>\n\n"
        "Выберите формат цели:\n"
        "• <b>Недельный ритм</b> — привычки (код, английский, зал/дом) с напоминаниями\n"
        "• <b>Проект (этапы)</b> — сервис, игра или дело с дорожной картой шагов\n"
        "• <b>Счётчик / Обычная</b> — объём за год (<code>0 / 12 книг</code>) или галочка",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_add_goal_note(target: Message | CallbackQuery, state: FSMContext):
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    if data.get("goal_is_project"):
        st_list = data.get("goal_proj_stages") or []
        cnt_info = f"Этапов в проекте: <b>{len(st_list)}</b>\n\n"
    elif data.get("goal_is_rhythm"):
        wt = int(data.get("goal_rh_target") or 3)
        days_s = fmt_days_list(data.get("goal_rh_days") or [])
        tm_s = data.get("goal_rh_time") or "без напоминания"
        tags_s = (data.get("goal_rh_tags") or "").replace(",", ", ") or "нет"
        cnt_info = (
            f"Ритм: <b>{wt} {plural_raz(wt)}/нед.</b> · {days_s} · {tm_s}\n"
            f"Теги: <i>{html.escape(tags_s)}</i>\n\n"
        )
    elif data.get("goal_target_count"):
        tgt = data["goal_target_count"]
        unit = (data.get("goal_count_unit") or "").strip()
        u_s = f" {html.escape(unit)}" if unit else ""
        cnt_info = f"Счётчик: <b>0 / {tgt}{u_s}</b>\n\n"
    else:
        cnt_info = "Формат: <b>Обычная цель</b>\n\n"

    await state.set_state(GoalsFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="goal:addn:skip")],
        cancel_row(year),
    ])
    text = f"{cnt_info}💬 Добавьте короткую заметку (необязательно) или нажмите «Пропустить»:"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(GoalsFSM.add_counter, F.data.startswith("goal:addcnt:"))
async def goal_pick_add_counter(cb: CallbackQuery, state: FSMContext):
    val = cb.data.split(":")[-1]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))

    if val in ("project", "prjsug"):
        await state.update_data(goal_is_project=True, goal_is_rhythm=False)
        await state.set_state(GoalsFSM.add_proj_stages)
        await _ask_project_template(
            cb,
            data.get("goal_title") or "Проект",
            "goal:addptpl",
            f"goal:y:{year}",
            highlight_key=data.get("goal_proj_suggest"),
        )
        await cb.answer()
        return

    if val == "rhsug" and data.get("goal_rh_suggest"):
        wt = int(data["goal_rh_suggest"])
        days = DEFAULT_DAYS_BY_TARGET.get(wt, [0, 2, 4])
        await state.update_data(goal_is_rhythm=True, goal_is_project=False, goal_rh_target=wt, goal_rh_days=days)
        await state.set_state(GoalsFSM.add_rh_days)
        await cb.message.edit_text(
            f"🔄 Цель на неделю: <b>{wt} {plural_raz(wt)}/нед.</b>\n\n📅 В какие дни напоминать?",
            reply_markup=_build_days_toggle_kb(days, "goal:addday", "goal:addday:ok", f"goal:y:{year}"),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    if val == "rhythm":
        await state.update_data(goal_is_rhythm=True, goal_is_project=False)
        await state.set_state(GoalsFSM.add_rh_target)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"{n}", callback_data=f"goal:addrhw:{n}") for n in range(1, 5)],
            [InlineKeyboardButton(text=f"{n}", callback_data=f"goal:addrhw:{n}") for n in range(5, 8)],
            cancel_row(year),
        ])
        await cb.message.edit_text(
            "🔄 <b>Недельный ритм</b>\n\nСколько раз в неделю планируете заниматься?",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return

    if val == "cust":
        await cb.message.edit_text(
            "🔢 Введите целевое число и (по желанию) единицу — например:\n"
            "• <code>12 книг</code>\n• <code>50 тренировок</code>\n• <code>300 км</code>\n• <code>20</code>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row(year)]),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    if val == "sug":
        await state.update_data(
            goal_is_rhythm=False,
            goal_is_project=False,
            goal_target_count=data.get("goal_cnt_suggest"),
            goal_count_unit=data.get("goal_unit_suggest") or "",
        )
    elif val == "0":
        await state.update_data(goal_is_rhythm=False, goal_is_project=False, goal_target_count=None, goal_count_unit="")
    else:
        await state.update_data(goal_is_rhythm=False, goal_is_project=False, goal_target_count=int(val), goal_count_unit="")

    await _ask_add_goal_note(cb, state)
    await cb.answer()


@router.message(GoalsFSM.add_counter)
async def goal_input_add_counter(message: Message, state: FSMContext):
    parsed = parse_counter_spec(message.text or "")
    if not parsed:
        await message.answer("Введите положительное число (например: <code>12 книг</code> или <code>50</code>):", parse_mode="HTML")
        return
    tgt, unit = parsed
    await state.update_data(goal_is_rhythm=False, goal_is_project=False, goal_target_count=tgt, goal_count_unit=unit)
    await _ask_add_goal_note(message, state)


# --- Мастер этапов при создании проекта ---

@router.callback_query(GoalsFSM.add_proj_stages, F.data.startswith("goal:addptpl:"))
async def add_project_pick_template(cb: CallbackQuery, state: FSMContext, bot: Bot):
    key = cb.data.split(":")[-1]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    if key == "cust":
        await cb.message.edit_text(
            "✏️ <b>Отправьте этапы проекта списком</b> (каждый этап с новой строки или через «;»):\n\n"
            "<i>Пример:</i>\n"
            "<code>Продумать идею\n"
            "Сделать прототип\n"
            "Протестировать\n"
            "Выложить релиз</code>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row(year)]),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    _, steps = PROJECT_PRESETS.get(key, PROJECT_PRESETS["generic"])
    await state.update_data(goal_is_project=True, goal_proj_stages=list(steps))
    if data.get("goal_quick"):
        await _finalize_add_goal(cb, state, bot, note="")
        await cb.answer("Проект создан!")
        return
    await _ask_add_goal_note(cb, state)
    await cb.answer()


@router.message(GoalsFSM.add_proj_stages)
async def add_project_input_stages(message: Message, state: FSMContext, bot: Bot):
    steps = parse_stages_text(message.text or "")
    if not steps:
        await message.answer("Напишите хотя бы один этап (каждый с новой строки или через «;»):")
        return
    data = await state.get_data()
    await state.update_data(goal_is_project=True, goal_proj_stages=steps)
    if data.get("goal_quick"):
        await _finalize_add_goal(message, state, bot, note="")
        return
    await _ask_add_goal_note(message, state)


# --- Мастер настройки ритма при создании цели ---

@router.callback_query(GoalsFSM.add_rh_target, F.data.startswith("goal:addrhw:"))
async def add_rhythm_pick_target(cb: CallbackQuery, state: FSMContext):
    wt = int(cb.data.split(":")[-1])
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    days = DEFAULT_DAYS_BY_TARGET.get(wt, [0, 2, 4])
    await state.update_data(goal_rh_target=wt, goal_rh_days=days)
    await state.set_state(GoalsFSM.add_rh_days)
    await cb.message.edit_text(
        f"🔄 Цель на неделю: <b>{wt} {plural_raz(wt)}/нед.</b>\n\n📅 В какие дни недели присылать напоминание?",
        reply_markup=_build_days_toggle_kb(days, "goal:addday", "goal:addday:ok", f"goal:y:{year}"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(GoalsFSM.add_rh_days, F.data.startswith("goal:addday:"))
async def add_rhythm_toggle_day(cb: CallbackQuery, state: FSMContext):
    token = cb.data.split(":")[-1]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    days = data.get("goal_rh_days") or []

    if token == "ok":
        await state.set_state(GoalsFSM.add_rh_time)
        if not days:
            await state.update_data(goal_rh_time=None)
            await state.set_state(GoalsFSM.add_rh_tags)
            await cb.message.edit_text(
                "🔕 Напоминание отключено (дни не выбраны).\n\n"
                "🏷 Добавить быстрые теги для отметок (например, <b>Зал / Дом</b>)?",
                reply_markup=_build_tags_pick_kb("goal:addtag", f"goal:y:{year}"),
                parse_mode="HTML",
            )
            await cb.answer()
            return
        await cb.message.edit_text(
            f"📅 Дни: <b>{fmt_days_list(days)}</b>\n\n⏰ В какое время присылать напоминание?",
            reply_markup=_build_time_pick_kb("goal:addtm", f"goal:y:{year}"),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    new_days = _apply_day_toggle(days, token)
    await state.update_data(goal_rh_days=new_days)
    wt = int(data.get("goal_rh_target") or 3)
    try:
        await cb.message.edit_reply_markup(
            reply_markup=_build_days_toggle_kb(new_days, "goal:addday", "goal:addday:ok", f"goal:y:{year}")
        )
    except Exception:
        pass
    await cb.answer(f"Выбрано: {len(new_days)} дн. (цель {wt}/нед.)")


@router.callback_query(GoalsFSM.add_rh_time, F.data.startswith("goal:addtm:"))
async def add_rhythm_pick_time(cb: CallbackQuery, state: FSMContext):
    val = cb.data.split(":")[-1]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    if val == "cust":
        await cb.message.edit_text(
            "⏰ Введите время напоминания в формате <b>ЧЧ:ММ</b> (например: <code>18:30</code>):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row(year)]),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    r_time = decode_time_cb(val)
    await state.update_data(goal_rh_time=r_time)
    await state.set_state(GoalsFSM.add_rh_tags)
    t_disp = f"<b>{r_time}</b>" if r_time else "<i>без напоминания</i>"
    await cb.message.edit_text(
        f"⏰ Время напоминания: {t_disp}\n\n🏷 Добавить быстрые теги для отметок?",
        reply_markup=_build_tags_pick_kb("goal:addtag", f"goal:y:{year}"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.add_rh_time)
async def add_rhythm_input_time(message: Message, state: FSMContext):
    r_time = parse_time_str(message.text or "")
    if not r_time:
        await message.answer("Введите время как <code>19:00</code> или <code>18:30</code>:", parse_mode="HTML")
        return
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    await state.update_data(goal_rh_time=r_time)
    await state.set_state(GoalsFSM.add_rh_tags)
    await message.answer(
        f"⏰ Время напоминания: <b>{r_time}</b>\n\n🏷 Добавить быстрые теги для отметок?",
        reply_markup=_build_tags_pick_kb("goal:addtag", f"goal:y:{year}"),
        parse_mode="HTML",
    )


@router.callback_query(GoalsFSM.add_rh_tags, F.data.startswith("goal:addtag:"))
async def add_rhythm_pick_tags(cb: CallbackQuery, state: FSMContext, bot: Bot):
    val = cb.data.split(":")[-1]
    data = await state.get_data()
    year = int(data.get("goal_year", date.today().year))
    if val == "cust":
        await cb.message.edit_text(
            "🏷 Введите до 4 тегов через запятую (например: <code>Зал, Дом, Пробежка</code>):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row(year)]),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    tags_csv = "" if val == "skip" else TAG_PRESETS.get(val, "")
    await state.update_data(goal_rh_tags=tags_csv)
    if data.get("goal_quick"):
        await _finalize_add_goal(cb, state, bot, note="")
        await cb.answer("Ритм-цель создана!")
        return
    await _ask_add_goal_note(cb, state)
    await cb.answer()


@router.message(GoalsFSM.add_rh_tags)
async def add_rhythm_input_tags(message: Message, state: FSMContext, bot: Bot):
    tags_csv = clean_tags_input(message.text or "")
    data = await state.get_data()
    await state.update_data(goal_rh_tags=tags_csv)
    if data.get("goal_quick"):
        await _finalize_add_goal(message, state, bot, note="")
        return
    await _ask_add_goal_note(message, state)


async def _finalize_add_goal(target: Message | CallbackQuery, state: FSMContext, bot: Bot, note: str):
    data = await state.get_data()
    await state.clear()
    year = int(data.get("goal_year", date.today().year))
    title = (data.get("goal_title") or "").strip()
    cat = data.get("goal_cat") or guess_goal_category(title)
    owner = data.get("goal_owner") or "Общее"
    is_rh = bool(data.get("goal_is_rhythm"))
    is_prj = bool(data.get("goal_is_project"))

    if is_prj:
        steps = data.get("goal_proj_stages") or []
        gid = await add_annual_goal(
            year=year,
            title=title,
            category=cat,
            owner=owner,
            note=note,
            creator_id=target.from_user.id,
            goal_type="project",
        )
        if steps:
            await add_goal_stages_bulk(gid, steps)
    elif is_rh:
        days_csv = ",".join(str(d) for d in sorted(set(data.get("goal_rh_days") or [])))
        gid = await add_annual_goal(
            year=year,
            title=title,
            category=cat,
            owner=owner,
            note=note,
            creator_id=target.from_user.id,
            goal_type="rhythm",
            weekly_target=int(data.get("goal_rh_target") or 3),
            schedule_days=days_csv,
            reminder_time=data.get("goal_rh_time"),
            session_tags_csv=data.get("goal_rh_tags") or "",
        )
    else:
        gid = await add_annual_goal(
            year=year,
            title=title,
            category=cat,
            owner=owner,
            note=note,
            creator_id=target.from_user.id,
            target_count=data.get("goal_target_count"),
            count_unit=data.get("goal_count_unit") or "",
        )

    goal = await get_annual_goal_by_id(gid)
    card_text, kb = await render_goal_card(goal)
    header = f"✅ <b>Цель на {year} год добавлена!</b>\n\n"

    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + card_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + card_text, reply_markup=kb, parse_mode="HTML")

    if _should_notify_partner(owner, target.from_user.id):
        if is_prj:
            n_st = len(data.get("goal_proj_stages") or [])
            extra = f"\n• Этапов: <b>{n_st}</b>"
            icon = "🗂"
        elif is_rh:
            extra = f"\n• Ритм: {html.escape(fmt_rhythm_schedule(goal))}"
            icon = "🔄"
        else:
            extra = html.escape(fmt_counter_badge(goal))
            icon = "🎯"
        await notify_partner(
            bot,
            target.from_user.id,
            f"{icon} <b>Новая цель на {year} год</b>\n"
            f"• <b>{html.escape(title)}</b>{extra if (not is_rh and not is_prj) else ''}\n"
            f"• {html.escape(fmt_cat(cat))} | {html.escape(fmt_owner(owner))}"
            + (extra if (is_rh or is_prj) else ""),
        )


@router.callback_query(GoalsFSM.add_note, F.data == "goal:addn:skip")
async def goal_add_skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await _finalize_add_goal(cb, state, bot, "")
    await cb.answer("Цель сохранена!")


@router.message(GoalsFSM.add_note)
async def goal_add_with_note(message: Message, state: FSMContext, bot: Bot):
    await _finalize_add_goal(message, state, bot, (message.text or "").strip())


# Быстрый ввод: "цель прочитать 12 книг" | "цель английский 3 раза в неделю" | "цель написать игру"
def _build_quick_goal_view(data: dict) -> tuple[str, InlineKeyboardMarkup]:
    year = int(data["goal_year"])
    title = data["goal_title"]
    cat = data["goal_cat"]
    rows: list[list[InlineKeyboardButton]] = []

    lines = [
        f"🎯 <b>Быстрая цель на {year} год:</b> {html.escape(title)}",
        f"• Категория: {html.escape(fmt_cat(cat))}",
    ]

    if data.get("goal_rh_suggest"):
        s_wt = int(data["goal_rh_suggest"])
        if data.get("goal_is_rhythm"):
            lines.append(f"• Формат: <b>🔄 ритм {s_wt} {plural_raz(s_wt)}/нед.</b> <i>(дни и время выберете далее)</i>")
            rows.append([InlineKeyboardButton(
                text=f"🔄 Ритм {s_wt}/нед. (сделать обычной)",
                callback_data="goal:qcnt:rhoff",
            )])
        else:
            lines.append("• Формат: <i>обычная цель</i>")
            rows.append([InlineKeyboardButton(
                text=f"🎯 Обычная (включить ритм {s_wt}/нед.)",
                callback_data="goal:qcnt:rhon",
            )])
    elif data.get("goal_proj_suggest"):
        p_lbl = PROJECT_PRESETS[data["goal_proj_suggest"]][0]
        if data.get("goal_is_project"):
            lines.append(f"• Формат: <b>🗂 проект ({p_lbl})</b> <i>(этапы выберете далее)</i>")
            rows.append([InlineKeyboardButton(
                text=f"🗂 Этапы: {p_lbl} (сделать обычной)",
                callback_data="goal:qcnt:prjoff",
            )])
        else:
            lines.append("• Формат: <i>обычная цель</i>")
            rows.append([InlineKeyboardButton(
                text=f"🎯 Обычная (добавить этапы)",
                callback_data="goal:qcnt:prjon",
            )])
    elif data.get("goal_cnt_suggest"):
        s_val = data["goal_cnt_suggest"]
        s_unit = data.get("goal_unit_suggest") or ""
        u_s = f" {s_unit}" if s_unit else ""
        if data.get("goal_target_count"):
            lines.append(f"• Счётчик: <b>0 / {data['goal_target_count']}{html.escape(u_s)}</b>")
            rows.append([InlineKeyboardButton(
                text=f"🔢 Счётчик: {s_val}{u_s} (отключить)",
                callback_data="goal:qcnt:off",
            )])
        else:
            lines.append("• Формат: <i>обычная цель</i>")
            rows.append([InlineKeyboardButton(
                text=f"🎯 Обычная (включить {s_val}{u_s})",
                callback_data="goal:qcnt:on",
            )])

    lines.append("\n👤 Чья это цель?")
    for i in range(0, len(GOAL_OWNERS), 2):
        rows.append([
            InlineKeyboardButton(text=f"{icon} {name}", callback_data=f"goal:addo:{i + j}")
            for j, (name, icon) in enumerate(GOAL_OWNERS[i:i + 2])
        ])
    rows.append(cancel_row(year))
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text.regexp(r"(?i)^цель\s+(.+)$"))
async def quick_goal_command(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^цель\s+(.+)$", message.text.strip())
    if not m:
        return
    body = m.group(1).strip()

    year = date.today().year
    m_yr = re.match(r"^(20\d{2})\s+(.+)$", body)
    if m_yr:
        year = int(m_yr.group(1))
        title = m_yr.group(2).strip()
    else:
        title = body

    if not title:
        await message.answer(
            "Напишите текст цели (например: <i>«цель написать игру»</i> или <i>«цель английский 3 раза в неделю»</i>).",
            parse_mode="HTML",
        )
        return

    cat = guess_goal_category(title)
    rh_wt = detect_rhythm_from_title(title)
    proj_tpl = None if rh_wt else detect_project_from_title(title)
    detected = None if (rh_wt or proj_tpl) else detect_counter_from_title(title)
    data = {
        "goal_year": year,
        "goal_title": title,
        "goal_cat": cat,
        "goal_quick": True,
        "goal_is_rhythm": bool(rh_wt),
        "goal_rh_suggest": rh_wt,
        "goal_rh_target": rh_wt,
        "goal_is_project": bool(proj_tpl),
        "goal_proj_suggest": proj_tpl,
        "goal_cnt_suggest": detected[0] if detected else None,
        "goal_unit_suggest": detected[1] if detected else "",
        "goal_target_count": detected[0] if detected else None,
        "goal_count_unit": detected[1] if detected else "",
    }
    await state.update_data(**data)
    await state.set_state(GoalsFSM.add_owner)
    text, kb = _build_quick_goal_view(data)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(GoalsFSM.add_owner, F.data.startswith("goal:qcnt:"))
async def quick_goal_toggle_mode(cb: CallbackQuery, state: FSMContext):
    mode = cb.data.split(":")[-1]
    data = await state.get_data()
    if mode == "rhon" and data.get("goal_rh_suggest"):
        data["goal_is_rhythm"] = True
        data["goal_rh_target"] = data["goal_rh_suggest"]
    elif mode == "rhoff":
        data["goal_is_rhythm"] = False
    elif mode == "prjon" and data.get("goal_proj_suggest"):
        data["goal_is_project"] = True
    elif mode == "prjoff":
        data["goal_is_project"] = False
    elif mode == "on" and data.get("goal_cnt_suggest"):
        data["goal_target_count"] = data["goal_cnt_suggest"]
        data["goal_count_unit"] = data.get("goal_unit_suggest") or ""
    else:
        data["goal_target_count"] = None
        data["goal_count_unit"] = ""
    await state.update_data(
        goal_is_rhythm=data.get("goal_is_rhythm", False),
        goal_rh_target=data.get("goal_rh_target"),
        goal_is_project=data.get("goal_is_project", False),
        goal_target_count=data.get("goal_target_count"),
        goal_count_unit=data.get("goal_count_unit", ""),
    )
    text, kb = _build_quick_goal_view(data)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= ОБРАБОТЧИКИ РЕЖИМА «ПРОЕКТ (ЭТАПЫ)» =================

async def _notify_goal_auto_complete(bot: Bot, actor_id: int, goal: dict):
    who_name = USERS.get(actor_id, "Семья")
    s = await get_annual_goals_summary(goal["year"])
    cnt_s = html.escape(fmt_counter_badge(goal))
    if _should_notify_partner(goal.get("owner") or "Общее", actor_id):
        await notify_partner(
            bot,
            actor_id,
            f"🎉 <b>Выполнена цель на {goal['year']} год!</b>\n"
            f"• <b>{html.escape(goal['title'])}</b>{cnt_s} ({html.escape(fmt_owner(goal.get('owner')))})\n"
            f"• Отметил(а): {who_name}\n"
            f"• Общий прогресс: <b>{s['done']} / {s['total']}</b> ({s['pct']:.0f}%)",
        )


async def _render_project_stages_screen(goal: dict, manage: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    gid = goal["id"]
    stages = await get_goal_stages(gid)
    total_st = len(stages)
    done_st = sum(1 for st in stages if int(st.get("is_done") or 0) == 1)
    pct = (done_st / total_st * 100.0) if total_st > 0 else 0.0

    mode_hint = (
        "<i>Режим настройки: ⬆️/⬇️ меняют порядок, 🗑 удаляет этап.</i>"
        if manage
        else "<i>Нажимайте на этап, чтобы отметить выполнение ⬜ → ✅.</i>"
    )
    lines = [
        f"🗂 <b>Этапы проекта: {html.escape(goal['title'])}</b>",
        f"{progress_bar(pct)} <b>{pct:.0f}%</b> — <b>{done_st} / {total_st}</b>",
        mode_hint,
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not stages:
        lines.append("Этапов пока нет — нажмите «➕ Добавить этапы» или выберите шаблон.")
        rows.append([InlineKeyboardButton(text="📋 Взять готовый шаблон", callback_data=f"goal:ptplask:{gid}")])
    else:
        for idx, st in enumerate(stages, start=1):
            st_done = int(st.get("is_done") or 0) == 1
            mark = "✅" if st_done else "⬜"
            short = st["title"][:28] + ("…" if len(st["title"]) > 28 else "")
            if manage:
                rows.append([InlineKeyboardButton(text=f"{idx}. {mark} {short}", callback_data="goal:noop")])
                ctrl_row = []
                if idx > 1:
                    ctrl_row.append(InlineKeyboardButton(text="⬆️", callback_data=f"goal:stg:up:{st['id']}"))
                if idx < total_st:
                    ctrl_row.append(InlineKeyboardButton(text="⬇️", callback_data=f"goal:stg:dn:{st['id']}"))
                ctrl_row.append(InlineKeyboardButton(text="🗑 Удалить", callback_data=f"goal:stg:del:{st['id']}"))
                rows.append(ctrl_row)
            else:
                rows.append([InlineKeyboardButton(
                    text=f"{mark} {idx}. {short}",
                    callback_data=f"goal:stg:tog:{st['id']}",
                )])

    rows.append([
        InlineKeyboardButton(text="➕ Этапы", callback_data=f"goal:padd:{gid}"),
        InlineKeyboardButton(
            text=("✅ Готово" if manage else "⚙️ Порядок / удаление"),
            callback_data=f"goal:pview:{gid}:{0 if manage else 1}",
        ),
    ])
    if manage:
        rows.append([InlineKeyboardButton(text="🧹 Выключить режим проекта", callback_data=f"goal:pclr:{gid}")])
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("goal:pmenu:"))
async def project_enable_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    if is_project_goal(goal):
        text, kb = await _render_project_stages_screen(goal, manage=False)
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()
        return

    await _ask_project_template(
        cb,
        goal["title"],
        f"goal:ptpl:{gid}",
        f"goal:view:{gid}",
        highlight_key=detect_project_from_title(goal["title"]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:ptplask:"))
async def project_pick_template_again(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await _ask_project_template(
        cb,
        goal["title"],
        f"goal:ptpl:{gid}",
        f"goal:pview:{gid}:0",
        highlight_key=detect_project_from_title(goal["title"]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:ptpl:"))
async def project_apply_template_cb(cb: CallbackQuery, state: FSMContext):
    _, _, gid_s, key = cb.data.split(":")
    gid = int(gid_s)
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    if key == "cust":
        await set_goal_project_mode(gid, stages=None)
        await state.set_state(GoalsFSM.edit_proj_add_stages)
        await state.update_data(edit_proj_gid=gid)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:view:{gid}")],
        ])
        await cb.message.edit_text(
            "✏️ Отправьте этапы проекта списком (каждый с новой строки или через «;»):",
            reply_markup=kb,
        )
        await cb.answer()
        return

    _, steps = PROJECT_PRESETS.get(key, PROJECT_PRESETS["generic"])
    updated = await set_goal_project_mode(gid, stages=list(steps))
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(
        f"✅ Режим проекта включён ({len(steps)} эт.).\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Этапы добавлены!")


@router.callback_query(F.data.startswith("goal:pview:"))
async def project_stages_view_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    _, _, gid_s, mg_s = cb.data.split(":")
    goal = await get_annual_goal_by_id(int(gid_s))
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await _render_project_stages_screen(goal, manage=(mg_s == "1"))
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("goal:padd:"))
async def project_add_stages_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await state.set_state(GoalsFSM.edit_proj_add_stages)
    await state.update_data(edit_proj_gid=gid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:pview:{gid}:0")],
    ])
    await cb.message.edit_text(
        f"➕ <b>Добавить этапы в проект: {html.escape(goal['title'])}</b>\n\n"
        "Напишите один этап или сразу несколько (каждый с новой строки или через «;»):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.edit_proj_add_stages)
async def project_add_stages_save(message: Message, state: FSMContext):
    steps = parse_stages_text(message.text or "")
    if not steps:
        await message.answer("Напишите хотя бы один этап:")
        return
    data = await state.get_data()
    gid = data.get("edit_proj_gid")
    await state.clear()
    added = await add_goal_stages_bulk(gid, steps)
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await message.answer("Цель не найдена.")
        return
    text, kb = await _render_project_stages_screen(goal, manage=False)
    await message.answer(f"✅ Добавлено этапов: <b>{added}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:stg:next:"))
async def project_complete_next_stage_cb(cb: CallbackQuery, bot: Bot):
    sid = int(cb.data.split(":")[-1])
    st, updated_goal, meta = await toggle_goal_stage(sid, cb.from_user.id)
    if not st or not updated_goal:
        await cb.answer("Этап не найден.", show_alert=True)
        return
    text, kb = await render_goal_card(updated_goal)
    if meta.get("auto_completed"):
        await cb.message.edit_text(
            f"🎉 <b>Последний этап «{html.escape(st['title'])}» закрыт — проект выполнен!</b>\n\n" + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer("🎉 Проект завершён!")
        await _notify_goal_auto_complete(bot, cb.from_user.id, updated_goal)
        return

    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer(f"✅ Закрыт: {st['title'][:30]}")


@router.callback_query(F.data.startswith("goal:stg:tog:"))
async def project_toggle_stage_cb(cb: CallbackQuery, bot: Bot):
    sid = int(cb.data.split(":")[-1])
    st, updated_goal, meta = await toggle_goal_stage(sid, cb.from_user.id)
    if not st or not updated_goal:
        await cb.answer("Этап не найден.", show_alert=True)
        return
    if meta.get("auto_completed"):
        text, kb = await render_goal_card(updated_goal)
        await cb.message.edit_text(
            f"🎉 <b>Все этапы закрыты — проект выполнен!</b>\n\n" + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer("🎉 Проект завершён!")
        await _notify_goal_auto_complete(bot, cb.from_user.id, updated_goal)
        return

    text, kb = await _render_project_stages_screen(updated_goal, manage=False)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    msg = "Этап выполнен!" if int(st.get("is_done") or 0) == 1 else "Отметка снята"
    await cb.answer(msg)


@router.callback_query(F.data.startswith("goal:stg:up:"))
async def project_move_stage_up(cb: CallbackQuery):
    sid = int(cb.data.split(":")[-1])
    updated = await move_goal_stage(sid, -1)
    if not updated:
        await cb.answer("Этап не найден.", show_alert=True)
        return
    text, kb = await _render_project_stages_screen(updated, manage=True)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("goal:stg:dn:"))
async def project_move_stage_down(cb: CallbackQuery):
    sid = int(cb.data.split(":")[-1])
    updated = await move_goal_stage(sid, 1)
    if not updated:
        await cb.answer("Этап не найден.", show_alert=True)
        return
    text, kb = await _render_project_stages_screen(updated, manage=True)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("goal:stg:del:"))
async def project_delete_stage_cb(cb: CallbackQuery):
    sid = int(cb.data.split(":")[-1])
    deleted, updated = await delete_goal_stage(sid)
    if not deleted:
        await cb.answer("Этап уже удалён.", show_alert=True)
        return
    if not updated:
        await cb.message.edit_text("🗑 Этап удалён.")
        await cb.answer("Удалено")
        return
    text, kb = await _render_project_stages_screen(updated, manage=True)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Этап удалён")


@router.callback_query(F.data.startswith("goal:pclr:"))
async def project_clear_mode_cb(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    updated = await clear_goal_project_mode(gid)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text("🧹 Режим проекта выключен (этапы сохранены в базе):\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Выключено")


# ================= ОБРАБОТЧИКИ НЕДЕЛЬНОГО РИТМА (ОТМЕТКИ, НАПОМИНАНИЯ, НАСТРОЙКИ) =================

@router.callback_query(F.data.startswith("goal:rinc:"))
async def rhythm_manual_inc_cb(cb: CallbackQuery, bot: Bot):
    _, _, gid_s, idx_s = cb.data.split(":")
    gid = int(gid_s)
    tag_idx = int(idx_s)
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    tags = parse_tags_csv(goal.get("session_tags_csv"))
    tag = tags[tag_idx] if (0 <= tag_idx < len(tags)) else ""

    _, updated, meta = await record_manual_rhythm_log(gid, cb.from_user.id, tag=tag)
    if not updated:
        await cb.answer("Ошибка записи занятия.", show_alert=True)
        return

    stats = await get_goal_rhythm_stats(gid, int(updated.get("weekly_target") or 1))
    text, kb = await render_goal_card(updated)
    tag_part = f" ({tag})" if tag else ""
    if meta.get("auto_completed"):
        await cb.message.edit_text(f"🎉 <b>+1 занятие{html.escape(tag_part)} — годовая цель достигнута!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
        await cb.answer("🎉 Годовая цель выполнена!")
        await _notify_goal_auto_complete(bot, cb.from_user.id, updated)
        return

    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer(f"+1{tag_part} | Эта неделя: {stats['week_done']}/{stats['weekly_target']}")

    if _should_notify_partner(updated.get("owner") or "Общее", cb.from_user.id):
        who = USERS.get(cb.from_user.id, "Семья")
        await notify_partner(
            bot,
            cb.from_user.id,
            f"🔄 <b>Занятие отмечено ({who}):</b> {html.escape(updated['title'])}{html.escape(tag_part)}\n"
            f"• Эта неделя: <b>{stats['week_done']} / {stats['weekly_target']}</b>",
        )


@router.callback_query(F.data.startswith("goal:rincn:"))
async def rhythm_manual_note_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal or not is_rhythm_goal(goal):
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await state.set_state(GoalsFSM.add_rh_session_note)
    await state.update_data(rh_log_gid=gid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:view:{gid}")],
    ])
    tags = parse_tags_csv(goal.get("session_tags_csv"))
    hint_tag = f" (можно начать с тега, например: <i>«{html.escape(tags[0])} — спина и пресс»</i>)" if tags else " (например: <i>«Урок 5: времена»</i> или <i>«Спина и пресс»</i>)"
    await cb.message.edit_text(
        f"➕ <b>Отметить занятие: {html.escape(goal['title'])}</b>\n\n"
        f"Напишите короткую заметку о занятии{hint_tag}:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.add_rh_session_note)
async def rhythm_manual_note_save(message: Message, state: FSMContext, bot: Bot):
    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Введите заметку о занятии:")
        return
    data = await state.get_data()
    gid = data.get("rh_log_gid")
    await state.clear()
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await message.answer("Цель не найдена.")
        return

    tags = parse_tags_csv(goal.get("session_tags_csv"))
    chosen_tag = ""
    low = raw.lower()
    for t in tags:
        if low.startswith(t.lower()):
            chosen_tag = t
            break

    _, updated, meta = await record_manual_rhythm_log(gid, message.from_user.id, tag=chosen_tag, note=raw)
    stats = await get_goal_rhythm_stats(gid, int(updated.get("weekly_target") or 1))
    text, kb = await render_goal_card(updated)
    if meta.get("auto_completed"):
        header = "🎉 <b>Занятие записано — годовая цель достигнута!</b>\n\n"
        await _notify_goal_auto_complete(bot, message.from_user.id, updated)
    else:
        header = f"✅ <b>+1 занятие</b> (эта неделя: {stats['week_done']}/{stats['weekly_target']})\n\n"
    await message.answer(header + text, reply_markup=kb, parse_mode="HTML")


async def _render_rhythm_history(goal: dict, note_prefix: str = "") -> tuple[str, InlineKeyboardMarkup]:
    gid = goal["id"]
    wt = int(goal.get("weekly_target") or 1)
    stats = await get_goal_rhythm_stats(gid, wt)
    logs = stats["recent_done"]

    lines = [
        f"📜 <b>Журнал занятий: {html.escape(goal['title'])}</b>",
        f"<i>Всего: {stats['total_done']} | Пропущено: {stats['total_skipped']} | Эта неделя: {stats['week_done']}/{wt}</i>",
    ]
    if note_prefix:
        lines.append(note_prefix)
    lines.append("")

    rows: list[list[InlineKeyboardButton]] = []
    if not logs:
        lines.append("Отмеченных занятий пока нет.")
    else:
        for idx, entry in enumerate(logs[:15], start=1):
            try:
                d_s = datetime.fromisoformat(entry["log_date"]).strftime("%d.%m.%Y")
            except Exception:
                d_s = entry.get("log_date") or ""
            tag_s = entry.get("tag") or ""
            note_s = entry.get("note") or ""
            desc_parts = [p for p in (tag_s, note_s) if p]
            desc = " — ".join(desc_parts) if desc_parts else "Занятие"
            lines.append(f"{idx}. <b>{d_s}</b> — {html.escape(desc)}")
            short = f"{d_s[:5]} {desc}"[:22]
            rows.append([
                InlineKeyboardButton(text=f"{idx}. {short}", callback_data="goal:noop"),
                InlineKeyboardButton(text="🗑", callback_data=f"goal:rdel:{entry['id']}"),
            ])
        if len(logs) > 15:
            lines.append(f"\n<i>Показаны последние 15 из {len(logs)}.</i>")

    rows.append([
        InlineKeyboardButton(text="➕ +Заметка", callback_data=f"goal:rincn:{gid}"),
        InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("goal:rlogl:"))
async def rhythm_history_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await _render_rhythm_history(goal)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("goal:rdel:"))
async def rhythm_log_delete_cb(cb: CallbackQuery):
    lid = int(cb.data.split(":")[-1])
    deleted, updated_goal = await delete_rhythm_log(lid)
    if not deleted:
        await cb.answer("Запись уже удалена.", show_alert=True)
        return
    if not updated_goal:
        await cb.message.edit_text("🗑 Запись удалена.")
        await cb.answer("Удалено")
        return
    text, kb = await _render_rhythm_history(updated_goal, note_prefix="<i>↩️ Последняя запись удалена.</i>")
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")


# --- Ответы на автоматические напоминания по дням недели ---

@router.callback_query(F.data.startswith("goal:rlog:t:"))
async def rhythm_reminder_take_cb(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    lid = int(parts[3])
    tag_idx = int(parts[4]) if len(parts) > 4 else -1

    log_pre = await get_rhythm_log_by_id(lid)
    if not log_pre:
        await cb.answer("Запись напоминания не найдена.", show_alert=True)
        return
    goal = await get_annual_goal_by_id(log_pre["goal_id"])
    tags = parse_tags_csv(goal.get("session_tags_csv") if goal else "")
    tag = tags[tag_idx] if (0 <= tag_idx < len(tags)) else ""

    log_row, updated, ok, meta = await complete_rhythm_reminder_log(lid, cb.from_user.id, tag=tag)
    if not ok:
        who = USERS.get((log_row or {}).get("logged_by"), "уже отмечено")
        st = (log_row or {}).get("status")
        msg = f"Это занятие уже отметили ({who})!" if st == "done" else "Это напоминание уже обработано."
        await cb.answer(msg, show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    wt = int((updated or {}).get("weekly_target") or 1)
    stats = await get_goal_rhythm_stats(log_row["goal_id"], wt)
    who_name = USERS.get(cb.from_user.id, "Семья")
    tag_part = f" ({html.escape(tag)})" if tag else ""
    title_s = html.escape(updated["title"] if updated else "Привычка")
    streak_line = f"\n• Серия: <b>🔥 {stats['streak_weeks']} нед. подряд</b>" if stats["streak_weeks"] > 0 else ""

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="↩️ Отменить", callback_data=f"goal:rlog:u:{lid}"),
        InlineKeyboardButton(text="📋 Карточка", callback_data=f"goal:view:{log_row['goal_id']}"),
    ]])
    await cb.message.edit_text(
        f"✅ <b>Занятие засчитано!</b>{tag_part} ({who_name})\n\n"
        f"🔄 <b>{title_s}</b>\n"
        f"• Эта неделя: <b>{stats['week_done']} / {wt}</b>"
        f"{streak_line}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Отмечено!")

    if updated and meta.get("auto_completed"):
        await _notify_goal_auto_complete(bot, cb.from_user.id, updated)
    elif updated and _should_notify_partner(updated.get("owner") or "Общее", cb.from_user.id):
        await notify_partner(
            bot,
            cb.from_user.id,
            f"✅ <b>Занятие по ритму ({who_name}):</b> {title_s}{tag_part}\n"
            f"• Эта неделя: <b>{stats['week_done']} / {wt}</b>",
        )


@router.callback_query(F.data.startswith("goal:rlog:s:"))
async def rhythm_reminder_skip_cb(cb: CallbackQuery):
    lid = int(cb.data.split(":")[-1])
    log_row, ok = await skip_rhythm_reminder_log(lid, cb.from_user.id)
    if not ok:
        await cb.answer("Это напоминание уже обработано.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return
    goal = await get_annual_goal_by_id(log_row["goal_id"])
    title_s = html.escape(goal["title"] if goal else "Цель")
    await cb.message.edit_text(
        f"⏭ <b>Пропущено сегодня:</b> {title_s}\n<i>Серия пересчитается по итогам недели.</i>",
        parse_mode="HTML",
    )
    await cb.answer("Пропущено")


@router.callback_query(F.data.startswith("goal:rlog:u:"))
async def rhythm_reminder_undo_cb(cb: CallbackQuery):
    lid = int(cb.data.split(":")[-1])
    deleted, updated = await delete_rhythm_log(lid)
    if not deleted:
        await cb.answer("Запись уже отменена.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return
    title_s = html.escape(updated["title"] if updated else "Цель")
    kb = (
        InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📋 Открыть карточку", callback_data=f"goal:view:{updated['id']}"),
        ]])
        if updated
        else None
    )
    await cb.message.edit_text(f"↩️ Отметка снята: <b>{title_s}</b>", reply_markup=kb, parse_mode="HTML")
    await cb.answer("Отметка снята")


# --- Настройка ритма существующей цели ---

@router.callback_query(F.data.startswith("goal:rcfg:"))
async def rhythm_config_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return

    is_rh = is_rhythm_goal(goal)
    if not is_rh:
        rows = [
            [InlineKeyboardButton(text=f"{n} {plural_raz(n)}/нед.", callback_data=f"goal:rwkset:{gid}:{n}") for n in range(1, 4)],
            [InlineKeyboardButton(text=f"{n} {plural_raz(n)}/нед.", callback_data=f"goal:rwkset:{gid}:{n}") for n in range(4, 7)],
            [InlineKeyboardButton(text="7 раз/нед. (каждый день)", callback_data=f"goal:rwkset:{gid}:7")],
            [InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}")],
        ]
        await cb.message.edit_text(
            f"🔄 <b>Включить недельный ритм: {html.escape(goal['title'])}</b>\n\n"
            "Сколько раз в неделю планируете заниматься?",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    tags_disp = (goal.get("session_tags_csv") or "").replace(",", ", ") or "нет"
    rows = [
        [
            InlineKeyboardButton(text="🎯 Раз в неделю", callback_data=f"goal:rwk:{gid}"),
            InlineKeyboardButton(text="📅 Дни недели", callback_data=f"goal:rday:{gid}"),
        ],
        [
            InlineKeyboardButton(text="⏰ Время пуша", callback_data=f"goal:rtime:{gid}"),
            InlineKeyboardButton(text="🏷 Теги", callback_data=f"goal:rtag:{gid}"),
        ],
        [InlineKeyboardButton(text="🧹 Выключить режим ритма", callback_data=f"goal:rclr:{gid}")],
        [InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}")],
    ]
    await cb.message.edit_text(
        f"🔄 <b>Настройки ритма: {html.escape(goal['title'])}</b>\n\n"
        f"• Сейчас: <b>{html.escape(fmt_rhythm_schedule(goal))}</b>\n"
        f"• Теги: <i>{html.escape(tags_disp)}</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:rwk:"))
async def rhythm_edit_target_menu(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    rows = [
        [InlineKeyboardButton(text=f"{n}", callback_data=f"goal:rwkset:{gid}:{n}") for n in range(1, 5)],
        [InlineKeyboardButton(text=f"{n}", callback_data=f"goal:rwkset:{gid}:{n}") for n in range(5, 8)],
        [InlineKeyboardButton(text="◀️ Назад", callback_data=f"goal:rcfg:{gid}")],
    ]
    await cb.message.edit_text(
        "🎯 Выберите новое число занятий в неделю:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:rwkset:"))
async def rhythm_save_target(cb: CallbackQuery):
    _, _, gid_s, wt_s = cb.data.split(":")
    gid, wt = int(gid_s), int(wt_s)
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    if not is_rhythm_goal(goal):
        default_days = ",".join(str(d) for d in DEFAULT_DAYS_BY_TARGET.get(wt, [0, 2, 4]))
        updated = await set_goal_rhythm(gid, wt, default_days, "19:00", session_tags_csv="")
        text, kb = await render_goal_card(updated)
        await cb.message.edit_text(
            f"✅ Режим ритма включён: <b>{html.escape(fmt_rhythm_schedule(updated))}</b>\n"
            "<i>Дни, время и теги можно изменить кнопкой «🔄 Настроить ритм».</i>\n\n" + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer("Ритм включён!")
        return

    updated = await update_goal_rhythm_field(gid, "weekly_target", wt)
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Цель: {wt} {plural_raz(wt)}/нед.")


@router.callback_query(F.data.startswith("goal:rday:"))
async def rhythm_edit_days_menu(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    days = parse_days_csv(goal.get("schedule_days"))
    await state.set_state(GoalsFSM.edit_rh_days)
    await state.update_data(edit_rh_gid=gid, edit_rh_days=days)
    await cb.message.edit_text(
        f"📅 <b>Дни напоминаний: {html.escape(goal['title'])}</b>\n"
        "Отметьте нужные дни и нажмите «Готово»:",
        reply_markup=_build_days_toggle_kb(days, "goal:rdtog", f"goal:rdok:{gid}", f"goal:rcfg:{gid}"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(GoalsFSM.edit_rh_days, F.data.startswith("goal:rdtog:"))
async def rhythm_edit_days_toggle(cb: CallbackQuery, state: FSMContext):
    token = cb.data.split(":")[-1]
    data = await state.get_data()
    gid = data.get("edit_rh_gid")
    days = _apply_day_toggle(data.get("edit_rh_days") or [], token)
    await state.update_data(edit_rh_days=days)
    try:
        await cb.message.edit_reply_markup(
            reply_markup=_build_days_toggle_kb(days, "goal:rdtog", f"goal:rdok:{gid}", f"goal:rcfg:{gid}")
        )
    except Exception:
        pass
    await cb.answer(f"Выбрано дней: {len(days)}")


@router.callback_query(F.data.startswith("goal:rdok:"))
async def rhythm_edit_days_save(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    data = await state.get_data()
    days = data.get("edit_rh_days") or []
    await state.clear()
    updated = await update_goal_rhythm_field(gid, "schedule_days", ",".join(str(d) for d in days))
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Дни обновлены!")


@router.callback_query(F.data.startswith("goal:rtime:"))
async def rhythm_edit_time_menu(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await state.clear()
    await state.update_data(edit_rh_gid=gid)
    await cb.message.edit_text(
        f"⏰ <b>Время напоминания: {html.escape(goal['title'])}</b>\n"
        f"Сейчас: <b>{goal.get('reminder_time') or 'без напоминания'}</b>",
        reply_markup=_build_time_pick_kb(f"goal:rtset:{gid}", f"goal:rcfg:{gid}"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:rtset:"))
async def rhythm_edit_time_pick(cb: CallbackQuery, state: FSMContext):
    _, _, gid_s, val = cb.data.split(":")
    gid = int(gid_s)
    if val == "cust":
        await state.set_state(GoalsFSM.edit_rh_time)
        await state.update_data(edit_rh_gid=gid)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:rcfg:{gid}")],
        ])
        await cb.message.edit_text(
            "⏰ Введите время напоминания (<code>ЧЧ:ММ</code>, например <code>19:30</code>):",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return

    r_time = decode_time_cb(val)
    await state.clear()
    updated = await update_goal_rhythm_field(gid, "reminder_time", r_time)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Время обновлено!")


@router.message(GoalsFSM.edit_rh_time)
async def rhythm_edit_time_text(message: Message, state: FSMContext):
    r_time = parse_time_str(message.text or "")
    if not r_time:
        await message.answer("Введите время в формате <code>19:00</code> или <code>18:30</code>:", parse_mode="HTML")
        return
    data = await state.get_data()
    gid = data.get("edit_rh_gid")
    await state.clear()
    updated = await update_goal_rhythm_field(gid, "reminder_time", r_time)
    if not updated:
        await message.answer("Цель не найдена.")
        return
    text, kb = await render_goal_card(updated)
    await message.answer(f"✅ Время напоминания: <b>{r_time}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:rtag:"))
async def rhythm_edit_tags_menu(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await state.clear()
    await cb.message.edit_text(
        f"🏷 <b>Теги для отметок: {html.escape(goal['title'])}</b>\n"
        f"Сейчас: <i>{html.escape((goal.get('session_tags_csv') or '').replace(',', ', ') or 'нет')}</i>",
        reply_markup=_build_tags_pick_kb(f"goal:rtgset:{gid}", f"goal:rcfg:{gid}"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:rtgset:"))
async def rhythm_edit_tags_pick(cb: CallbackQuery, state: FSMContext):
    _, _, gid_s, val = cb.data.split(":")
    gid = int(gid_s)
    if val == "cust":
        await state.set_state(GoalsFSM.edit_rh_tags)
        await state.update_data(edit_rh_gid=gid)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:rcfg:{gid}")],
        ])
        await cb.message.edit_text(
            "🏷 Введите до 4 тегов через запятую (например: <code>Зал, Дом</code>):",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return

    tags_csv = "" if val == "skip" else TAG_PRESETS.get(val, "")
    await state.clear()
    updated = await update_goal_rhythm_field(gid, "session_tags_csv", tags_csv)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Теги обновлены!")


@router.message(GoalsFSM.edit_rh_tags)
async def rhythm_edit_tags_text(message: Message, state: FSMContext):
    tags_csv = clean_tags_input(message.text or "")
    data = await state.get_data()
    gid = data.get("edit_rh_gid")
    await state.clear()
    updated = await update_goal_rhythm_field(gid, "session_tags_csv", tags_csv)
    if not updated:
        await message.answer("Цель не найдена.")
        return
    text, kb = await render_goal_card(updated)
    await message.answer("✅ Теги обновлены:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:rclr:"))
async def rhythm_clear_mode_cb(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    updated = await clear_goal_rhythm(gid)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text("🧹 Режим ритма выключен (история сохранена):\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Выключено")


# ================= ПРОГРЕСС СЧЁТЧИКА И ЗАКРЫТЫЕ ПОЗИЦИИ =================

@router.callback_query(F.data.startswith("goal:inc:"))
async def goal_increment_cb(cb: CallbackQuery, bot: Bot):
    _, _, gid_s, delta_s = cb.data.split(":")
    gid = int(gid_s)
    delta = int(delta_s)
    updated, meta = await change_annual_goal_progress(gid, delta, cb.from_user.id)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return

    text, kb = await render_goal_card(updated)
    if meta.get("auto_completed"):
        s = await get_annual_goals_summary(updated["year"])
        header = f"🎉 <b>Цель достигнута!</b> (прогресс {updated['year']}: {s['done']}/{s['total']}, {s['pct']:.0f}%)\n\n"
        await cb.message.edit_text(header + text, reply_markup=kb, parse_mode="HTML")
        await cb.answer("🎉 Цель выполнена!")
        await _notify_goal_auto_complete(bot, cb.from_user.id, updated)
        return

    if meta.get("auto_reopened"):
        await cb.message.edit_text("↩️ Счётчик снижен — цель возвращена в работу:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    else:
        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
    await cb.answer(f"Прогресс: {updated['current_count']} / {updated['target_count']}")


@router.callback_query(F.data.startswith("goal:incn:"))
async def goal_increment_with_note_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal or not has_counter(goal):
        await cb.answer("Цель не найдена или без счётчика.", show_alert=True)
        return
    await state.set_state(GoalsFSM.add_progress_item)
    await state.update_data(prog_goal_id=gid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:view:{gid}")],
    ])
    await cb.message.edit_text(
        f"➕ <b>Закрыть +1 позицию: {html.escape(goal['title'])}</b>\n\n"
        "Напишите название (например: <i>«Дюна»</i>, <i>«Казань»</i>) — "
        "счётчик увеличится на <b>+1</b>, а запись сохранится внутри цели:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.add_progress_item)
async def goal_increment_with_note_save(message: Message, state: FSMContext, bot: Bot):
    item_note = (message.text or "").strip()
    if not item_note:
        await message.answer("Введите название позиции:")
        return
    data = await state.get_data()
    gid = data.get("prog_goal_id")
    await state.clear()
    if not gid:
        await message.answer("Сессия устарела. Откройте цель заново.")
        return

    updated, meta = await change_annual_goal_progress(gid, 1, message.from_user.id, item_note=item_note)
    if not updated:
        await message.answer("Цель не найдена.")
        return

    text, kb = await render_goal_card(updated)
    if meta.get("auto_completed"):
        header = f"🎉 <b>+1 «{html.escape(item_note)}» — цель достигнута!</b>\n\n"
        await _notify_goal_auto_complete(bot, message.from_user.id, updated)
    else:
        header = f"✅ Добавлено <b>+1</b>: «{html.escape(item_note)}»\n\n"
    await message.answer(header + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:plog:"))
async def goal_progress_log_list(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    logs = await get_goal_progress_logs(gid, limit=30)
    lines = [
        f"📜 <b>Закрытые позиции: {html.escape(goal['title'])}</b>",
        f"<i>Всего записано: {len(logs)} | Счётчик: {goal.get('current_count', 0)} / {goal.get('target_count', 0)}</i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    if not logs:
        lines.append("Подписанных позиций пока нет.")
    else:
        for idx, entry in enumerate(logs[:15], start=1):
            d_s = ""
            try:
                d_s = datetime.fromisoformat(entry["created_at"]).strftime("%d.%m.%Y")
            except Exception:
                pass
            raw_lbl = (entry.get("item_note") or "Позиция").strip()
            lines.append(f"{idx}. <b>{html.escape(raw_lbl)}</b> ({d_s})")
            short = raw_lbl[:22] + ("…" if len(raw_lbl) > 22 else "")
            rows.append([
                InlineKeyboardButton(text=f"{idx}. {short}", callback_data="goal:noop"),
                InlineKeyboardButton(text="🗑", callback_data=f"goal:pldel:{entry['id']}"),
            ])
        if len(logs) > 15:
            lines.append(f"\n<i>Показаны последние 15 из {len(logs)}.</i>")

    rows.append([
        InlineKeyboardButton(text="➕ +Позиция", callback_data=f"goal:incn:{gid}"),
        InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}"),
    ])
    await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("goal:pldel:"))
async def goal_progress_log_delete(cb: CallbackQuery):
    lid = int(cb.data.split(":")[-1])
    deleted_entry, updated_goal = await delete_goal_progress_log(lid)
    if not deleted_entry:
        await cb.answer("Запись уже удалена.", show_alert=True)
        return
    if not updated_goal:
        await cb.message.edit_text("🗑 Запись удалена.")
        await cb.answer("Удалено")
        return

    logs = await get_goal_progress_logs(updated_goal["id"], limit=30)
    gid = updated_goal["id"]
    lines = [
        f"📜 <b>Закрытые позиции: {html.escape(updated_goal['title'])}</b>",
        f"<i>Удалено: <s>{html.escape(deleted_entry.get('item_note') or '')}</s> | "
        f"Счётчик: {updated_goal.get('current_count', 0)} / {updated_goal.get('target_count', 0)}</i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    for idx, entry in enumerate(logs[:15], start=1):
        d_s = ""
        try:
            d_s = datetime.fromisoformat(entry["created_at"]).strftime("%d.%m.%Y")
        except Exception:
            pass
        raw_lbl = (entry.get("item_note") or "Позиция").strip()
        lines.append(f"{idx}. <b>{html.escape(raw_lbl)}</b> ({d_s})")
        short = raw_lbl[:22] + ("…" if len(raw_lbl) > 22 else "")
        rows.append([
            InlineKeyboardButton(text=f"{idx}. {short}", callback_data="goal:noop"),
            InlineKeyboardButton(text="🗑", callback_data=f"goal:pldel:{entry['id']}"),
        ])
    rows.append([
        InlineKeyboardButton(text="➕ +Позиция", callback_data=f"goal:incn:{gid}"),
        InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}"),
    ])
    await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
    await cb.answer("Позиция удалена, счётчик пересчитан")


# ================= НАСТРОЙКА СЧЁТЧИКА В КАРТОЧКЕ =================

@router.callback_query(F.data.startswith("goal:cnt:"))
async def goal_counter_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return

    with_cnt = has_counter(goal)
    if with_cnt:
        unit_s = f" {html.escape(goal.get('count_unit') or '')}" if goal.get("count_unit") else ""
        info = f"Сейчас: <b>{goal.get('current_count', 0)} / {goal.get('target_count')}{unit_s}</b>"
    else:
        info = "Сейчас: без годового счётчика"

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="12", callback_data=f"goal:cntset:{gid}:12"),
            InlineKeyboardButton(text="24", callback_data=f"goal:cntset:{gid}:24"),
            InlineKeyboardButton(text="50", callback_data=f"goal:cntset:{gid}:50"),
            InlineKeyboardButton(text="100", callback_data=f"goal:cntset:{gid}:100"),
        ],
        [InlineKeyboardButton(text="✏️ Своя цель / единица", callback_data=f"goal:cntcust:{gid}")],
    ]
    if with_cnt:
        rows.append([InlineKeyboardButton(text="🎯 Задать текущее значение", callback_data=f"goal:cntval:{gid}")])
        rows.append([InlineKeyboardButton(text="🧹 Убрать счётчик", callback_data=f"goal:cntclr:{gid}")])
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}")])

    await cb.message.edit_text(
        f"🔢 <b>Настройка счётчика: {html.escape(goal['title'])}</b>\n{info}\n\n"
        "Выберите целевое число или настройте вручную:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:cntset:"))
async def goal_counter_preset(cb: CallbackQuery, bot: Bot):
    _, _, gid_s, target_s = cb.data.split(":")
    gid = int(gid_s)
    updated, meta = await set_annual_goal_counter(gid, int(target_s), user_id=cb.from_user.id)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    if meta.get("auto_completed"):
        await _notify_goal_auto_complete(bot, cb.from_user.id, updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Цель: {target_s}")


@router.callback_query(F.data.startswith("goal:cntcust:"))
async def goal_counter_custom_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    await state.set_state(GoalsFSM.edit_counter_target)
    await state.update_data(cnt_goal_id=gid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:cnt:{gid}")],
    ])
    await cb.message.edit_text(
        "🔢 Введите целевое число и (по желанию) единицу:\n"
        "• <code>12 книг</code>\n• <code>50 тренировок</code>\n• <code>300 км</code>\n• <code>0</code> — убрать счётчик",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.edit_counter_target)
async def goal_counter_custom_save(message: Message, state: FSMContext, bot: Bot):
    raw = (message.text or "").strip()
    data = await state.get_data()
    gid = data.get("cnt_goal_id")
    if raw == "0":
        await state.clear()
        updated, _ = await set_annual_goal_counter(gid, None)
        if not updated:
            await message.answer("Цель не найдена.")
            return
        text, kb = await render_goal_card(updated)
        await message.answer("🧹 Счётчик убран:\n\n" + text, reply_markup=kb, parse_mode="HTML")
        return

    parsed = parse_counter_spec(raw)
    if not parsed:
        await message.answer("Введите положительное число (например: <code>12 книг</code> или <code>50</code>):", parse_mode="HTML")
        return
    tgt, unit = parsed
    await state.clear()
    updated, meta = await set_annual_goal_counter(gid, tgt, count_unit=unit, user_id=message.from_user.id)
    if not updated:
        await message.answer("Цель не найдена.")
        return
    text, kb = await render_goal_card(updated)
    if meta.get("auto_completed"):
        await _notify_goal_auto_complete(bot, message.from_user.id, updated)
    await message.answer("✅ Счётчик обновлён:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:cntval:"))
async def goal_counter_current_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal or not has_counter(goal):
        await cb.answer("Счётчик не задан.", show_alert=True)
        return
    await state.set_state(GoalsFSM.edit_counter_current)
    await state.update_data(cnt_goal_id=gid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:cnt:{gid}")],
    ])
    await cb.message.edit_text(
        f"🎯 Сейчас выполнено: <b>{goal.get('current_count', 0)} / {goal.get('target_count')}</b>\n\n"
        "Введите новое текущее значение (число 0 или больше):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.edit_counter_current)
async def goal_counter_current_save(message: Message, state: FSMContext, bot: Bot):
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("Введите целое число (0 или больше):")
        return
    data = await state.get_data()
    gid = data.get("cnt_goal_id")
    await state.clear()
    updated, meta = await set_annual_goal_counter(
        gid,
        target_count=(await get_annual_goal_by_id(gid) or {}).get("target_count"),
        current_count=int(raw),
        user_id=message.from_user.id,
    )
    if not updated:
        await message.answer("Цель не найдена.")
        return
    text, kb = await render_goal_card(updated)
    if meta.get("auto_completed"):
        header = "🎉 <b>Цель достигнута!</b>\n\n"
        await _notify_goal_auto_complete(bot, message.from_user.id, updated)
    elif meta.get("auto_reopened"):
        header = "↩️ Цель возвращена в работу:\n\n"
    else:
        header = "✅ Значение обновлено:\n\n"
    await message.answer(header + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:cntclr:"))
async def goal_counter_clear_cb(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    updated, _ = await set_annual_goal_counter(gid, None)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text("🧹 Счётчик убран:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Убрано")


# ================= КАРТОЧКА, ВЫПОЛНЕНИЕ И РЕДАКТИРОВАНИЕ =================

@router.callback_query(F.data.startswith("goal:view:"))
async def view_goal_card_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(goal)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("goal:done:"))
async def mark_goal_done_cb(cb: CallbackQuery, bot: Bot):
    gid = int(cb.data.split(":")[-1])
    done_goal = await complete_annual_goal(gid, cb.from_user.id)
    if not done_goal:
        await cb.answer("Эта цель уже отмечена выполненной или удалена.", show_alert=True)
        return

    s = await get_annual_goals_summary(done_goal["year"])
    text, kb = await render_goal_card(done_goal)
    header = (
        f"🎉 <b>Отлично! Цель выполнена!</b> "
        f"(прогресс {done_goal['year']}: {s['done']}/{s['total']}, {s['pct']:.0f}%)\n\n"
    )
    await cb.message.edit_text(header + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Цель выполнена!")
    await _notify_goal_auto_complete(bot, cb.from_user.id, done_goal)


@router.callback_query(F.data.startswith("goal:reopen:"))
async def reopen_goal_cb(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    goal = await reopen_annual_goal(gid)
    if not goal:
        await cb.answer("Не удалось вернуть цель в работу.", show_alert=True)
        return
    text, kb = await render_goal_card(goal)
    await cb.message.edit_text("↩️ Цель возвращена в работу:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Возвращено в работу")


@router.callback_query(F.data.startswith("goal:title:"))
async def edit_goal_title_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await state.update_data(edit_goal_id=gid)
    await state.set_state(GoalsFSM.edit_title)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:view:{gid}")],
    ])
    await cb.message.edit_text(
        f"✏️ Текущее название:\n<b>{html.escape(goal['title'])}</b>\n\nВведите новое название:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(GoalsFSM.edit_title)
async def edit_goal_title_save(message: Message, state: FSMContext):
    new_title = (message.text or "").strip()
    if not new_title:
        await message.answer("Введите непустое название:")
        return
    data = await state.get_data()
    gid = data.get("edit_goal_id")
    await state.clear()
    updated = await update_annual_goal_field(gid, "title", new_title)
    if not updated:
        await message.answer("Цель не найдена.")
        return
    text, kb = await render_goal_card(updated)
    await message.answer("✅ Название обновлено:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:note:"))
async def edit_goal_note_prompt(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    await state.update_data(edit_goal_id=gid)
    await state.set_state(GoalsFSM.edit_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Очистить заметку", callback_data=f"goal:noteclr:{gid}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:view:{gid}")],
    ])
    await cb.message.edit_text(
        f"💬 <b>{html.escape(goal['title'])}</b>\n\nВведите заметку:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:noteclr:"))
async def edit_goal_note_clear(cb: CallbackQuery, state: FSMContext):
    gid = int(cb.data.split(":")[-1])
    await state.clear()
    updated = await update_annual_goal_field(gid, "note", "")
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Заметка очищена")


@router.message(GoalsFSM.edit_note)
async def edit_goal_note_save(message: Message, state: FSMContext):
    data = await state.get_data()
    gid = data.get("edit_goal_id")
    await state.clear()
    updated = await update_annual_goal_field(gid, "note", (message.text or "").strip())
    if not updated:
        await message.answer("Цель не найдена.")
        return
    text, kb = await render_goal_card(updated)
    await message.answer("✅ Заметка сохранена:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("goal:cat:"))
async def edit_goal_cat_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    cur = goal.get("category") or "Другое"
    rows = []
    for i in range(0, len(GOAL_CATEGORIES), 2):
        row = []
        for j, (name, icon) in enumerate(GOAL_CATEGORIES[i:i + 2]):
            mark = "• " if name == cur else ""
            row.append(InlineKeyboardButton(text=f"{mark}{icon} {name}", callback_data=f"goal:catset:{gid}:{i + j}"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}")])
    await cb.message.edit_text(
        f"🏷 Выберите категорию для цели:\n<b>{html.escape(goal['title'])}</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:catset:"))
async def edit_goal_cat_save(cb: CallbackQuery):
    _, _, gid_s, idx_s = cb.data.split(":")
    cat_name, _ = GOAL_CATEGORIES[int(idx_s)]
    updated = await update_annual_goal_field(int(gid_s), "category", cat_name)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Категория: {cat_name}")


@router.callback_query(F.data.startswith("goal:who:"))
async def edit_goal_who_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    cur = goal.get("owner") or "Общее"
    rows = []
    for i in range(0, len(GOAL_OWNERS), 2):
        row = []
        for j, (name, icon) in enumerate(GOAL_OWNERS[i:i + 2]):
            mark = "• " if name == cur else ""
            row.append(InlineKeyboardButton(text=f"{mark}{icon} {name}", callback_data=f"goal:whoset:{gid}:{i + j}"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"goal:view:{gid}")])
    await cb.message.edit_text(
        f"👤 Чья это цель?\n<b>{html.escape(goal['title'])}</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:whoset:"))
async def edit_goal_who_save(cb: CallbackQuery):
    _, _, gid_s, idx_s = cb.data.split(":")
    ow_name, _ = GOAL_OWNERS[int(idx_s)]
    updated = await update_annual_goal_field(int(gid_s), "owner", ow_name)
    if not updated:
        await cb.answer("Цель не найдена.", show_alert=True)
        return
    text, kb = await render_goal_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Владелец: {ow_name}")


@router.callback_query(F.data.startswith("goal:del:"))
async def delete_goal_confirm(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    goal = await get_annual_goal_by_id(gid)
    if not goal:
        await cb.answer("Цель уже удалена.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"goal:delok:{gid}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:view:{gid}"),
        ],
    ])
    await cb.message.edit_text(
        f"Удалить цель «<b>{html.escape(goal['title'])}</b>» ({goal['year']} г.)?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:delok:"))
async def delete_goal_execute(cb: CallbackQuery):
    gid = int(cb.data.split(":")[-1])
    deleted = await delete_annual_goal(gid)
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_goals_menu(deleted["year"])
    await cb.message.edit_text(
        f"🗑 Удалена цель: <s>{html.escape(deleted['title'])}</s>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено")


# ================= ПЕРЕНОС ОСТАВШИХСЯ ЦЕЛЕЙ В СЛЕДУЮЩИЙ ГОД =================

@router.callback_query(F.data.startswith("goal:carry:"))
async def carry_over_confirm(cb: CallbackQuery):
    from_year = int(cb.data.split(":")[-1])
    to_year = from_year + 1
    active = await get_annual_goals(from_year, status="active")
    if not active:
        await cb.answer("Невыполненных целей для переноса нет.", show_alert=True)
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✅ Перенести ({len(active)} шт.) в {to_year}", callback_data=f"goal:carryok:{from_year}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"goal:y:{from_year}")],
    ])
    await cb.message.edit_text(
        f"➡️ <b>Перенос невыполненных целей</b>\n\n"
        f"Скопировать <b>{len(active)}</b> активных целей из <b>{from_year}</b> в <b>{to_year}</b> год?\n"
        f"<i>Цели в {from_year} году останутся в истории, дубликаты в {to_year} будут пропущены; "
        f"счётчики начнутся с 0, расписание ритма и незавершённые этапы проектов сохранятся.</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("goal:carryok:"))
async def carry_over_execute(cb: CallbackQuery):
    from_year = int(cb.data.split(":")[-1])
    to_year = from_year + 1
    copied, skipped = await carry_over_goals_to_year(from_year, to_year, cb.from_user.id)
    text, kb = await render_goals_menu(to_year)
    skip_s = f" (пропущено дубликатов: {skipped})" if skipped else ""
    await cb.message.edit_text(
        f"✅ Перенесено целей из {from_year} в {to_year}: <b>{copied}</b>{skip_s}\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Готово!")
