import html
import random
import re
from datetime import date

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from database import (
    add_family_dish,
    get_family_dishes,
    get_family_dish_by_id,
    update_family_dish_ingredients,
    update_family_dish_note,
    search_family_dishes,
    delete_family_dish,
    add_dish_to_weekly_menu,
    get_weekly_menu_entries,
    remove_weekly_menu_entry,
    clear_weekly_menu,
    add_shopping_items_bulk,
)
from handlers.shopping import guess_shopping_category
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

DISH_CATEGORIES = [
    ("Завтрак", "🍳"),
    ("Обед", "🍲"),
    ("Ужин", "🍽"),
    ("Выпечка / десерт", "🥧"),
    ("Разное", "🥗"),
]
CAT_ICONS = {name: icon for name, icon in DISH_CATEGORIES}
WD_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

STARTER_RECIPES = [
    ("Сырники с ванилью", "Завтрак", "творог 500 г, яйца 2 шт, мука 3 ст.л, сахар, ваниль, сметана",
     "Смешать творог, яйца, сахар и муку. Сформировать шайбы и жарить на среднем огне по 3–4 мин с каждой стороны под крышкой."),
    ("Омлет с сыром и помидорами", "Завтрак", "яйца 4 шт, молоко 80 мл, сыр 70 г, помидоры, зелень, сливочное масло",
     "Взбить яйца с молоком и солью, вылить на сковороду с помидорами, посыпать сыром и довести под крышкой 5–7 мин."),
    ("Овсяноблин с начинкой", "Завтрак", "овсяные хлопья, яйца 2 шт, молоко, творожный сыр, авокадо или ветчина",
     "Смешать хлопья, яйца и молоко, обжарить блин с двух сторон. На половину выложить начинку и сложить пополам."),
    ("Борщ классический", "Обед", "говядина, свёкла, капуста, картофель, морковь, лук, томатная паста, чеснок, сметана",
     "Сварить бульон 1.5 ч. Сделать зажарку из лука, моркови, свёклы и томатной пасты. В бульон добавить картофель, капусту, зажарку и чеснок."),
    ("Куриный суп с лапшой", "Обед", "куриное филе или голень, картофель, морковь, лук, лапша, укроп",
     "Сварить курицу 30 мин, добавить картофель и обжаренные лук с морковью, за 5 мин до конца всыпать лапшу и зелень."),
    ("Солянка мясная", "Обед", "говядина, копчёности, солёные огурцы, лук, томатная паста, оливки, лимон",
     "Обжарить лук с томатной пастой и огурцами, добавить в бульон вместе с нарезанными копчёностями и оливками. Подавать с лимоном."),
    ("Паста Карбонара", "Ужин", "спагетти, бекон, яйца 3 шт, пармезан, чеснок, чёрный перец",
     "Отварить спагетти. Обжарить бекон с чесноком. Смешать желтки с тёртым сыром и перцем, соединить с горячей пастой и беконом вне огня."),
    ("Курица в сливочно-чесночном соусе", "Ужин", "куриное филе, сливки 20%, чеснок, сыр, зелень, паста или рис",
     "Обжарить кусочки филе до золотистости, добавить чеснок и сливки, тушить 10 мин до загустения. Отлично с рисом или пастой."),
    ("Запечённая красная рыба с овощами", "Ужин", "форель или сёмга, брокколи, картофель или рис, лимон, оливковое масло",
     "Посолить рыбу, сбрызнуть лимоном и маслом. Запекать 20–25 мин при 190°C вместе с овощами."),
    ("Гречка по-купечески", "Ужин", "гречка, свинина или курица, морковь, лук, томатная паста, чеснок",
     "Обжарить мясо с луком и морковью, добавить томатную пасту, всыпать промытую гречку, залить водой 1:2 и тушить 20 мин под крышкой."),
    ("Плов домашний", "Ужин", "свинина или говядина, рис, морковь, лук, чеснок, зира, барбарис",
     "Обжарить мясо, лук и брусочки моркови со специями (зирвак), выложить рис, залить кипятком на 1.5 см выше риса и томить под крышкой 25 мин."),
    ("Котлеты с картофельным пюре", "Ужин", "фарш 600 г, лук, яйцо, хлеб, картофель, молоко, сливочное масло",
     "Смешать фарш с луком и яйцом, обжарить котлеты и дотушить 10 мин. Отварить картофель и размять с тёплым молоком и маслом."),
    ("Салат Цезарь с курицей", "Разное", "куриное филе, салат айсберг, помидоры черри, пармезан, сухарики, соус цезарь",
     "Обжарить курицу, порвать листья салата, добавить черри, сухарики, тёртый пармезан и заправить соусом перед подачей."),
    ("Шарлотка с яблоками", "Выпечка / десерт", "яблоки 4 шт, яйца 3 шт, сахар 150 г, мука 150 г, разрыхлитель, корица",
     "Взбить яйца с сахаром до пышности, вмешать муку. Выложить нарезанные яблоки в форму, залить тестом и печь 35–40 мин при 180°C."),
    ("Творожная запеканка", "Выпечка / десерт", "творог 500 г, яйца 2 шт, манка 3 ст.л, сахар, сметана, изюм",
     "Смешать все ингредиенты, дать постоять 15 мин для набухания манки. Выпекать 35 мин при 180°C до румяной корочки."),
]


class MenuFSM(StatesGroup):
    add_name = State()
    add_ingredients = State()
    add_note = State()
    edit_ingredients = State()
    edit_note = State()
    search_query = State()


def current_week_key(today: date | None = None) -> str:
    d = today or date.today()
    iso = d.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def split_ingredients(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    parts = re.split(r"[\r\n,;]+", raw)
    out = []
    for p in parts:
        c = p.strip(" -•*.;,")
        if c:
            out.append(c[0].upper() + c[1:])
    return out[:30]


async def render_menu_home() -> tuple[str, InlineKeyboardMarkup]:
    wk = current_week_key()
    entries = await get_weekly_menu_entries(wk)
    all_dishes = await get_family_dishes()

    lines = [
        f"🍳 <b>Меню на неделю ({wk}) и рецепты</b>",
        f"<i>В книге рецептов: <b>{len(all_dishes)}</b> блюд</i>",
        "",
    ]

    if not entries:
        lines.append(
            "План на эту неделю пока пуст.\n"
            "Листайте <b>📖 Рецепты</b>, ищите по ингредиентам или жмите <b>🎲 Случайный ужин</b>!"
        )
    else:
        lines.append("<b>План на неделю:</b>")
        for idx, e in enumerate(entries, start=1):
            day_tag = f"<b>{WD_SHORT[e['day_idx']]}</b> · " if 0 <= e["day_idx"] <= 6 else ""
            icon = CAT_ICONS.get(e["category"], "🍽")
            ing_cnt = len(split_ingredients(e.get("ingredients") or ""))
            ing_s = f" <i>({ing_cnt} прод.)</i>" if ing_cnt else ""
            lines.append(f"{idx}. {day_tag}{icon} {html.escape(e['name'])}{ing_s}")

    lines.extend([
        "",
        "<i>В чат:</i> <code>рецепт борщ</code> · <code>блюдо Плов: рис, мясо, морковь</code>",
    ])

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="➕ В план недели", callback_data="mnu:pick:0"),
            InlineKeyboardButton(text="🎲 Случайный ужин", callback_data="mnu:rand"),
        ],
    ]
    if entries:
        rows.append([
            InlineKeyboardButton(text="🛒 Продукты в покупки", callback_data="mnu:toshop:all"),
            InlineKeyboardButton(text="🗑 Ред. план", callback_data="mnu:planedit"),
        ])
    rows.append([
        InlineKeyboardButton(text=f"📖 Листать рецепты ({len(all_dishes)})", callback_data="mnu:browse:all:0"),
        InlineKeyboardButton(text="🔎 Поиск", callback_data="mnu:find"),
    ])
    rows.append([
        InlineKeyboardButton(text="📋 Список блюд", callback_data="mnu:dishes:0"),
        InlineKeyboardButton(text="➕ Новое блюдо", callback_data="mnu:dadd"),
    ])
    if len(all_dishes) < 5:
        rows.append([InlineKeyboardButton(text="📚 Загрузить 15 базовых рецептов", callback_data="mnu:seed")])
    rows.append([InlineKeyboardButton(text="🛒 Открыть список покупок", callback_data="shp:menu")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_dish_card(
    dish: dict,
    browse_ctx: tuple[str, int, int] | None = None,
) -> tuple[str, InlineKeyboardMarkup]:
    did = dish["id"]
    icon = CAT_ICONS.get(dish.get("category") or "Ужин", "🍽")
    ings = split_ingredients(dish.get("ingredients") or "")
    ing_block = ", ".join(html.escape(x) for x in ings) if ings else "<i>не указаны</i>"
    note_txt = (dish.get("note") or "").strip()
    note_block = html.escape(note_txt) if note_txt else "<i>описание не добавлено</i>"

    pos_tag = f"  <i>({browse_ctx[1] + 1}/{browse_ctx[2]})</i>" if browse_ctx else ""
    text = (
        f"{icon} <b>{html.escape(dish['name'])}</b>{pos_tag}\n"
        f"• Раздел: <b>{html.escape(dish.get('category') or 'Ужин')}</b>\n\n"
        f"📝 <b>Краткий рецепт:</b>\n{note_block}\n\n"
        f"🥕 <b>Продукты:</b> {ing_block}"
    )

    rows: list[list[InlineKeyboardButton]] = []
    if browse_ctx:
        cat_key, idx, total = browse_ctx
        if total > 1:
            prev_i = (idx - 1) % total
            next_i = (idx + 1) % total
            rows.append([
                InlineKeyboardButton(text="◀️ Пред.", callback_data=f"mnu:browse:{cat_key}:{prev_i}"),
                InlineKeyboardButton(text=f"{idx + 1} / {total}", callback_data="mnu:noop"),
                InlineKeyboardButton(text="След. ▶️", callback_data=f"mnu:browse:{cat_key}:{next_i}"),
            ])
        rows.append([
            InlineKeyboardButton(text=("• Все" if cat_key == "all" else "Все"), callback_data="mnu:browse:all:0"),
            InlineKeyboardButton(text=("• 🍳" if cat_key == "Завтрак" else "🍳"), callback_data="mnu:browse:Завтрак:0"),
            InlineKeyboardButton(text=("• 🍲" if cat_key == "Обед" else "🍲"), callback_data="mnu:browse:Обед:0"),
            InlineKeyboardButton(text=("• 🍽" if cat_key == "Ужин" else "🍽"), callback_data="mnu:browse:Ужин:0"),
            InlineKeyboardButton(text=("• 🥧" if cat_key == "Выпечка / десерт" else "🥧"), callback_data="mnu:browse:Выпечка / десерт:0"),
        ])

    rows.append([
        InlineKeyboardButton(text="📅 В план недели", callback_data=f"mnu:pday:{did}"),
        InlineKeyboardButton(text="🛒 В покупки", callback_data=f"mnu:toshop:{did}"),
    ])
    rows.append([
        InlineKeyboardButton(text="📝 Рецепт", callback_data=f"mnu:dnote:{did}"),
        InlineKeyboardButton(text="🥕 Продукты", callback_data=f"mnu:ding:{did}"),
        InlineKeyboardButton(text="🗑", callback_data=f"mnu:ddel:{did}"),
    ])
    rows.append([
        InlineKeyboardButton(text="🔎 Поиск", callback_data="mnu:find"),
        InlineKeyboardButton(text="🍳 Меню недели", callback_data="mnu:home"),
    ])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


# ================= ВХОД, ПОИСК И БАЗОВЫЕ РЕЦЕПТЫ =================

@router.message(Command("menu", "food", "recipes"))
async def cmd_menu(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_menu_home()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:меню|меню\s+на\s+неделю|рецепты|что\s+приготовить|ужин)$"))
async def open_menu_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_menu_home()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:рецепт|рецепты|блюда)\s+(.+)$"))
async def quick_search_recipe_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^(?:рецепт|рецепты|блюда)\s+(.+)$", (message.text or "").strip())
    if not m:
        return
    q = m.group(1).strip()
    await _send_recipe_search_results(message, q)


@router.message(F.text.regexp(r"(?i)^блюдо\s+(.+)$"))
async def quick_add_dish_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^блюдо\s+(.+)$", message.text.strip(), flags=re.S)
    if not m:
        return
    body = m.group(1).strip()
    if ":" in body:
        name, ing_raw = body.split(":", 1)
    elif "—" in body:
        name, ing_raw = body.split("—", 1)
    else:
        name, ing_raw = body, ""

    name = name.strip()[:70]
    if not name:
        await message.answer("Напишите так: <code>блюдо Борщ: говядина, свёкла, капуста</code>", parse_mode="HTML")
        return

    did = await add_family_dish(name, "Ужин", ing_raw.strip(), message.from_user.id)
    dish = await get_family_dish_by_id(did)
    text, kb = await render_dish_card(dish)
    await message.answer("✅ <b>Блюдо сохранено!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "mnu:home")
async def menu_home_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_menu_home()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "mnu:seed")
async def seed_starter_recipes_cb(cb: CallbackQuery):
    existing = {d["name"].strip().lower() for d in await get_family_dishes()}
    added = 0
    for name, cat, ings, note in STARTER_RECIPES:
        if name.lower() not in existing:
            await add_family_dish(name, cat, ings, cb.from_user.id, note=note)
            added += 1
    text, kb = await render_menu_home()
    await cb.message.edit_text(
        f"📚 <b>Загружено базовых рецептов: {added}</b>\n<i>Теперь можно листать рецепты и искать по продуктам!</i>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer(f"Добавлено: {added}")


# ================= ЛИСТАЛКА РЕЦЕПТОВ И ПОИСК =================

@router.callback_query(F.data.startswith("mnu:browse:"))
async def browse_recipes_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    _, _, cat_key, idx_s = cb.data.split(":", 3)
    idx = int(idx_s)
    dishes = await get_family_dishes(category=None if cat_key == "all" else cat_key)
    if not dishes:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📚 Загрузить 15 базовых рецептов", callback_data="mnu:seed")],
            [InlineKeyboardButton(text="📖 Все разделы", callback_data="mnu:browse:all:0")],
            [InlineKeyboardButton(text="◀️ Меню недели", callback_data="mnu:home")],
        ])
        await cb.message.edit_text(
            f"В разделе «<b>{html.escape(cat_key)}</b>» пока нет рецептов.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return

    idx = max(0, min(idx, len(dishes) - 1))
    text, kb = await render_dish_card(dishes[idx], browse_ctx=(cat_key, idx, len(dishes)))
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data == "mnu:find")
async def search_recipes_prompt_cb(cb: CallbackQuery, state: FSMContext):
    await state.set_state(MenuFSM.search_query)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="mnu:home")]])
    await cb.message.edit_text(
        "🔎 <b>Поиск по блюдам и рецептам</b>\n\n"
        "Введите название блюда или ингредиент (например: <code>курица</code>, <code>творог</code>, <code>борщ</code>, <code>сливки</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def _send_recipe_search_results(message: Message, query: str):
    hits = await search_family_dishes(query)
    if not hits:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔎 Искать другое", callback_data="mnu:find")],
            [InlineKeyboardButton(text="➕ Добавить блюдо", callback_data="mnu:dadd")],
            [InlineKeyboardButton(text="🍳 Меню недели", callback_data="mnu:home")],
        ])
        await message.answer(
            f"🔎 По запросу «<b>{html.escape(query)}</b>» рецептов не найдено.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return

    if len(hits) == 1:
        text, kb = await render_dish_card(hits[0])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    lines = [f"🔎 <b>Найдено блюд по «{html.escape(query)}» ({len(hits)}):</b>", ""]
    rows = []
    for d in hits[:12]:
        ic = CAT_ICONS.get(d["category"], "🍽")
        preview = (d.get("note") or d.get("ingredients") or "")[:48]
        lines.append(f"• {ic} <b>{html.escape(d['name'])}</b>" + (f" — <i>{html.escape(preview)}…</i>" if preview else ""))
        rows.append([InlineKeyboardButton(text=f"{ic} {d['name'][:28]}", callback_data=f"mnu:dv:{d['id']}")])
    rows.append([
        InlineKeyboardButton(text="🔎 Новый поиск", callback_data="mnu:find"),
        InlineKeyboardButton(text="🍳 Меню недели", callback_data="mnu:home"),
    ])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")


@router.message(MenuFSM.search_query)
async def search_recipes_msg(message: Message, state: FSMContext):
    q = (message.text or "").strip()
    await state.clear()
    await _send_recipe_search_results(message, q)


# ================= СПИСОК БЛЮД, СОЗДАНИЕ И РЕДАКТИРОВАНИЕ =================

@router.callback_query(F.data.startswith("mnu:dishes:"))
async def list_dishes_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    page = int(cb.data.split(":")[-1])
    dishes = await get_family_dishes()
    page_size = 10
    total_pages = max(1, (len(dishes) + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    chunk = dishes[page * page_size:(page + 1) * page_size]

    lines = [f"📋 <b>Список всех блюд ({len(dishes)})</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []
    if not chunk:
        lines.append("Список блюд пуст — добавьте первые блюда или загрузите базовый набор!")
    else:
        for d in chunk:
            ic = CAT_ICONS.get(d["category"], "🍽")
            short = d["name"][:28] + ("…" if len(d["name"]) > 28 else "")
            rows.append([InlineKeyboardButton(text=f"{ic} {short}", callback_data=f"mnu:dv:{d['id']}")])
        if total_pages > 1:
            nav = []
            if page > 0:
                nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"mnu:dishes:{page - 1}"))
            nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="mnu:noop"))
            if page < total_pages - 1:
                nav.append(InlineKeyboardButton(text="➡️", callback_data=f"mnu:dishes:{page + 1}"))
            rows.append(nav)

    rows.append([
        InlineKeyboardButton(text="➕ Новое блюдо", callback_data="mnu:dadd"),
        InlineKeyboardButton(text="◀️ Меню недели", callback_data="mnu:home"),
    ])
    await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "mnu:noop")
async def mnu_noop_cb(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("mnu:dv:"))
async def view_dish_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    dish = await get_family_dish_by_id(int(cb.data.split(":")[-1]))
    if not dish:
        await cb.answer("Блюдо не найдено.", show_alert=True)
        return
    text, kb = await render_dish_card(dish)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "mnu:dadd")
async def add_dish_start_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(MenuFSM.add_name)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="mnu:home")]])
    await cb.message.edit_text(
        "➕ <b>Новое семейное блюдо</b>\n\nВведите название (например: <i>«Паста карбонара»</i> или <i>«Сырники»</i>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MenuFSM.add_name)
async def add_dish_name_msg(message: Message, state: FSMContext):
    name = (message.text or "").strip()[:70]
    if not name:
        await message.answer("Введите название блюда:")
        return
    await state.update_data(dish_name=name)
    rows = []
    for i in range(0, len(DISH_CATEGORIES), 2):
        rows.append([
            InlineKeyboardButton(text=f"{ic} {nm}", callback_data=f"mnu:dcat:{i + j}")
            for j, (nm, ic) in enumerate(DISH_CATEGORIES[i:i + 2])
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mnu:home")])
    await message.answer(
        f"🍽 <b>{html.escape(name)}</b>\n\nВыберите раздел:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("mnu:dcat:"))
async def add_dish_cat_cb(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    cat_name, _ = DISH_CATEGORIES[idx]
    await state.update_data(dish_cat=cat_name)
    await state.set_state(MenuFSM.add_ingredients)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Без продуктов", callback_data="mnu:dskip_ing")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="mnu:home")],
    ])
    await cb.message.edit_text(
        f"Раздел: <b>{html.escape(cat_name)}</b>\n\n"
        "🥕 Перечислите продукты через запятую (они будут падать в «Список покупок»):\n"
        "<i>Пример: спагетти, бекон, сливки, яйца, пармезан</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_dish_note(target: Message | CallbackQuery, state: FSMContext):
    await state.set_state(MenuFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить рецепт", callback_data="mnu:dskip_note")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="mnu:home")],
    ])
    txt = "📝 Введите краткое описание / рецепт приготовления (или нажмите «Пропустить»):"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(txt, reply_markup=kb)
    else:
        await target.answer(txt, reply_markup=kb)


@router.callback_query(MenuFSM.add_ingredients, F.data == "mnu:dskip_ing")
async def add_dish_skip_ing_cb(cb: CallbackQuery, state: FSMContext):
    await state.update_data(dish_ing="")
    await _ask_dish_note(cb, state)
    await cb.answer()


@router.message(MenuFSM.add_ingredients)
async def add_dish_ing_msg(message: Message, state: FSMContext):
    await state.update_data(dish_ing=(message.text or "").strip())
    await _ask_dish_note(message, state)


@router.callback_query(MenuFSM.add_note, F.data == "mnu:dskip_note")
async def add_dish_skip_note_cb(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    did = await add_family_dish(data["dish_name"], data.get("dish_cat") or "Ужин", data.get("dish_ing", ""), cb.from_user.id, note="")
    dish = await get_family_dish_by_id(did)
    text, kb = await render_dish_card(dish)
    await cb.message.edit_text("✅ <b>Блюдо добавлено!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Сохранено")


@router.message(MenuFSM.add_note)
async def add_dish_note_msg(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    did = await add_family_dish(
        data["dish_name"],
        data.get("dish_cat") or "Ужин",
        data.get("dish_ing", ""),
        message.from_user.id,
        note=(message.text or "").strip(),
    )
    dish = await get_family_dish_by_id(did)
    text, kb = await render_dish_card(dish)
    await message.answer("✅ <b>Блюдо добавлено!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("mnu:ding:"))
async def edit_dish_ing_prompt(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    dish = await get_family_dish_by_id(did)
    if not dish:
        await cb.answer("Блюдо не найдено.", show_alert=True)
        return
    await state.set_state(MenuFSM.edit_ingredients)
    await state.update_data(edit_dish_id=did)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"mnu:dv:{did}")]])
    await cb.message.edit_text(
        f"🥕 <b>Продукты для «{html.escape(dish['name'])}»</b>\n"
        f"Сейчас: <i>{html.escape(dish.get('ingredients') or 'пусто')}</i>\n\n"
        "Отправьте новый список продуктов через запятую:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MenuFSM.edit_ingredients)
async def edit_dish_ing_save(message: Message, state: FSMContext):
    data = await state.get_data()
    did = data.get("edit_dish_id")
    await state.clear()
    updated = await update_family_dish_ingredients(did, (message.text or "").strip())
    if not updated:
        await message.answer("Блюдо не найдено.")
        return
    text, kb = await render_dish_card(updated)
    await message.answer("✅ Продукты обновлены:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("mnu:dnote:"))
async def edit_dish_note_prompt(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    dish = await get_family_dish_by_id(did)
    if not dish:
        await cb.answer("Блюдо не найдено.", show_alert=True)
        return
    await state.set_state(MenuFSM.edit_note)
    await state.update_data(edit_dish_id=did)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"mnu:dv:{did}")]])
    await cb.message.edit_text(
        f"📝 <b>Рецепт / описание для «{html.escape(dish['name'])}»</b>\n"
        f"Сейчас: <i>{html.escape(dish.get('note') or 'пусто')}</i>\n\n"
        "Отправьте краткое описание приготовления:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MenuFSM.edit_note)
async def edit_dish_note_save(message: Message, state: FSMContext):
    data = await state.get_data()
    did = data.get("edit_dish_id")
    await state.clear()
    updated = await update_family_dish_note(did, (message.text or "").strip())
    if not updated:
        await message.answer("Блюдо не найдено.")
        return
    text, kb = await render_dish_card(updated)
    await message.answer("✅ Рецепт обновлён:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("mnu:ddel:"))
async def delete_dish_cb(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    deleted = await delete_family_dish(did)
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_menu_home()
    await cb.message.edit_text(
        f"🗑 Удалено блюдо: <s>{html.escape(deleted['name'])}</s>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено")


# ================= ПЛАН НЕДЕЛИ, СЛУЧАЙНЫЙ УЖИН И ОТПРАВКА В ПОКУПКИ =================

@router.callback_query(F.data.startswith("mnu:pick:"))
async def pick_dish_for_week_cb(cb: CallbackQuery):
    page = int(cb.data.split(":")[-1])
    dishes = await get_family_dishes()
    if not dishes:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📚 Загрузить 15 базовых рецептов", callback_data="mnu:seed")],
            [InlineKeyboardButton(text="➕ Добавить первое блюдо", callback_data="mnu:dadd")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="mnu:home")],
        ])
        await cb.message.edit_text("Сначала добавьте блюда или загрузите 15 базовых рецептов:", reply_markup=kb)
        await cb.answer()
        return

    page_size = 10
    total_pages = max(1, (len(dishes) + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    chunk = dishes[page * page_size:(page + 1) * page_size]

    rows = [
        [InlineKeyboardButton(
            text=f"{CAT_ICONS.get(d['category'], '🍽')} {d['name'][:28]}",
            callback_data=f"mnu:pday:{d['id']}",
        )]
        for d in chunk
    ]
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"mnu:pick:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="mnu:noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=f"mnu:pick:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="◀️ К меню недели", callback_data="mnu:home")])

    await cb.message.edit_text(
        "➕ <b>Выберите блюдо для плана на неделю:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("mnu:pday:"))
async def pick_day_for_dish_cb(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    dish = await get_family_dish_by_id(did)
    if not dish:
        await cb.answer("Блюдо не найдено.", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text=WD_SHORT[d], callback_data=f"mnu:padd:{did}:{d}") for d in range(0, 4)],
        [InlineKeyboardButton(text=WD_SHORT[d], callback_data=f"mnu:padd:{did}:{d}") for d in range(4, 7)],
        [InlineKeyboardButton(text="📋 Просто на неделю (без дня)", callback_data=f"mnu:padd:{did}:-1")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="mnu:home")],
    ]
    await cb.message.edit_text(
        f"📅 <b>На какой день поставить «{html.escape(dish['name'])}»?</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("mnu:padd:"))
async def add_dish_to_plan_cb(cb: CallbackQuery):
    _, _, did_s, day_s = cb.data.split(":")
    did, day_idx = int(did_s), int(day_s)
    await add_dish_to_weekly_menu(current_week_key(), did, cb.from_user.id, day_idx=day_idx)
    text, kb = await render_menu_home()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Добавлено в план недели!")


@router.callback_query(F.data == "mnu:rand")
async def random_dish_cb(cb: CallbackQuery):
    dishes = await get_family_dishes()
    if not dishes:
        await cb.answer("Сначала добавьте блюда или загрузите базовые рецепты!", show_alert=True)
        return
    dinner_pool = [d for d in dishes if d.get("category") in ("Ужин", "Обед")] or dishes
    chosen = random.choice(dinner_pool)
    ings = split_ingredients(chosen.get("ingredients") or "")
    ing_line = f"\n• Продукты: <i>{html.escape(', '.join(ings))}</i>" if ings else ""
    note_line = f"\n• Рецепт: <i>{html.escape(chosen['note'])}</i>" if (chosen.get("note") or "").strip() else ""

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ В план недели", callback_data=f"mnu:pday:{chosen['id']}"),
            InlineKeyboardButton(text="🎲 Другое", callback_data="mnu:rand"),
        ],
        [InlineKeyboardButton(text="🛒 Продукты в покупки", callback_data=f"mnu:toshop:{chosen['id']}")],
        [InlineKeyboardButton(text="◀️ К меню недели", callback_data="mnu:home")],
    ])
    await cb.message.edit_text(
        f"🎲 <b>Идея на сегодня: {html.escape(chosen['name'])}</b>{note_line}{ing_line}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data == "mnu:planedit")
async def edit_weekly_plan_cb(cb: CallbackQuery):
    wk = current_week_key()
    entries = await get_weekly_menu_entries(wk)
    rows = []
    for e in entries:
        day_s = f"{WD_SHORT[e['day_idx']]} · " if 0 <= e["day_idx"] <= 6 else ""
        rows.append([InlineKeyboardButton(
            text=f"🗑 {day_s}{e['name'][:26]}",
            callback_data=f"mnu:pdel:{e['entry_id']}",
        )])
    if entries:
        rows.append([InlineKeyboardButton(text="🧹 Очистить весь план недели", callback_data="mnu:pclear")])
    rows.append([InlineKeyboardButton(text="◀️ Готово", callback_data="mnu:home")])
    await cb.message.edit_text(
        "🗑 <b>Нажмите на блюдо, чтобы убрать его из плана недели:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("mnu:pdel:"))
async def remove_plan_entry_cb(cb: CallbackQuery):
    await remove_weekly_menu_entry(int(cb.data.split(":")[-1]))
    await edit_weekly_plan_cb(cb)


@router.callback_query(F.data == "mnu:pclear")
async def clear_plan_cb(cb: CallbackQuery):
    await clear_weekly_menu(current_week_key())
    text, kb = await render_menu_home()
    await cb.message.edit_text("🧹 План недели очищен.\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Очищено")


@router.callback_query(F.data.startswith("mnu:toshop:"))
async def push_ingredients_to_shopping_cb(cb: CallbackQuery, bot: Bot):
    target = cb.data.split(":")[-1]
    raw_ings: list[str] = []

    if target == "all":
        entries = await get_weekly_menu_entries(current_week_key())
        for e in entries:
            raw_ings.extend(split_ingredients(e.get("ingredients") or ""))
        source_lbl = "меню на неделю"
    else:
        dish = await get_family_dish_by_id(int(target))
        if not dish:
            await cb.answer("Блюдо не найдено.", show_alert=True)
            return
        raw_ings = split_ingredients(dish.get("ingredients") or "")
        source_lbl = f"блюда «{dish['name']}»"

    if not raw_ings:
        await cb.answer("У выбранных блюд не указаны продукты!", show_alert=True)
        return

    unique_ings = []
    seen = set()
    for ing in raw_ings:
        k = ing.lower()
        if k not in seen:
            seen.add(k)
            unique_ings.append(ing)

    pairs = [(item, guess_shopping_category(item)) for item in unique_ings]
    added, restored, dups = await add_shopping_items_bulk(pairs, cb.from_user.id)

    notes = []
    if added:
        notes.append(f"✅ Добавлено в покупки: <b>{len(added)}</b>")
    if restored:
        notes.append(f"↩️ Вернулось из корзины: <b>{len(restored)}</b>")
    if dups:
        notes.append(f"ℹ️ Уже были в списке: <b>{len(dups)}</b>")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛒 Открыть список покупок", callback_data="shp:menu")],
        [InlineKeyboardButton(text="🍳 К меню недели", callback_data="mnu:home")],
    ])
    await cb.message.edit_text(
        f"🛒 <b>Продукты из {html.escape(source_lbl)} перенесены!</b>\n\n" + "\n".join(notes),
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Перенесено в покупки!")

    changed = added + restored
    if changed:
        shown = ", ".join(html.escape(x["name"]) for x in changed[:10])
        tail = f" и ещё {len(changed) - 10}" if len(changed) > 10 else ""
        await notify_partner(
            bot,
            cb.from_user.id,
            f"🍳 <b>Продукты из {html.escape(source_lbl)} добавлены в покупки:</b>\n{shown}{tail}",
        )
