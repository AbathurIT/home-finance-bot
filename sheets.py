import calendar
import re
from datetime import date, datetime, timedelta

import gspread
from google.oauth2.service_account import Credentials
from config import GOOGLE_CREDENTIALS_FILE, SPREADSHEET_ID

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

DEFAULT_EXPENSE_CATEGORIES = [
    "Продукты питания",
    "Кафе и обеды",
    "Коммунальные платежи",
    "Транспорт и авто",
    "Здоровье и аптека",
    "Уход и косметика",
    "Одежда и покупки",
    "Дом",
    "Питомцы",
    "Ипотека",
    "Садик",
    "Облако и связь",
    "Работа и софт",
    "Развлечения и отдых",
    "Подарки",
    "Иностранная карта",
    "Чаевые и помощь",
    "Прочее",
]


def parse_rub_amount(raw: str) -> float:
    cleaned = re.sub(r"[^\d.,]", "", str(raw)).replace(",", ".")
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def calc_next_due_date(day_of_month: int, today: date | None = None) -> tuple[date, int]:
    today = today or date.today()
    day_of_month = max(1, min(day_of_month, 31))

    max_day_cur = calendar.monthrange(today.year, today.month)[1]
    candidate = date(today.year, today.month, min(day_of_month, max_day_cur))

    if candidate < today:
        next_year = today.year + (1 if today.month == 12 else 0)
        next_month = 1 if today.month == 12 else today.month + 1
        max_day_next = calendar.monthrange(next_year, next_month)[1]
        candidate = date(next_year, next_month, min(day_of_month, max_day_next))

    return candidate, (candidate - today).days


class FinanceSheets:
    def __init__(self):
        creds = Credentials.from_service_account_file(
            GOOGLE_CREDENTIALS_FILE, scopes=SCOPES
        )
        self.client = gspread.authorize(creds)
        self.spreadsheet = self.client.open_by_key(SPREADSHEET_ID)

    def get_worksheet(self, name: str) -> gspread.Worksheet:
        return self.spreadsheet.worksheet(name)

    def get_next_row(self, worksheet: gspread.Worksheet, col_index: int, min_row: int = 7) -> int:
        values = worksheet.col_values(col_index)
        while values and not str(values[-1]).strip():
            values.pop()
        return max(len(values) + 1, min_row)

    # --- Категории трат ---
    def get_expense_categories(self) -> list[str]:
        try:
            meta = self.spreadsheet.fetch_sheet_metadata({
                "ranges": ["Траты!C7"],
                "fields": "sheets.data.rowData.values.dataValidation",
            })
            dv = meta["sheets"][0]["data"][0]["rowData"][0]["values"][0].get("dataValidation", {})
            cond = dv.get("condition", {})
            ctype = cond.get("type")
            vals = cond.get("values", [])

            if ctype == "ONE_OF_LIST":
                res = [v["userEnteredValue"].strip() for v in vals if v.get("userEnteredValue")]
                if res:
                    return res
            elif ctype == "ONE_OF_RANGE" and vals:
                rng = vals[0]["userEnteredValue"].lstrip("=")
                data = self.spreadsheet.values_get(rng).get("values", [])
                res = [row[0].strip() for row in data if row and row[0].strip() and not row[0].strip().lower().startswith("итого")]
                if res:
                    return res
        except Exception:
            pass
        return DEFAULT_EXPENSE_CATEGORIES

    # --- 1. Траты (B7:G...) ---
    def add_expense(self, date_str: str, category: str, desc: str, amount: float, payment: str, note: str = "") -> int:
        ws = self.get_worksheet("Траты")
        row = self.get_next_row(ws, col_index=2, min_row=7)
        ws.update(
            range_name=f"B{row}:G{row}",
            values=[[date_str, category, desc, amount, payment, note]],
            value_input_option="USER_ENTERED",
        )
        return row

    # --- 2. Зарплата (правый журнал N7:S...) ---
    def add_salary(self, date_str: str, month: str, recipient: str, category: str, amount: float, note: str = "") -> int:
        ws = self.get_worksheet("Зарплата")
        row = self.get_next_row(ws, col_index=14, min_row=7)
        ws.update(
            range_name=f"N{row}:S{row}",
            values=[[date_str, month, recipient, category, amount, note]],
            value_input_option="USER_ENTERED",
        )
        return row

    # --- 3. Накопления (цели из B7:B15, запись в правый журнал I7:N...) ---
    def get_savings_goals(self) -> list[str]:
        ws = self.get_worksheet("Накопления")
        raw = ws.get("B7:B15")
        return [
            row[0].strip()
            for row in raw
            if row and row[0].strip() and not row[0].strip().lower().startswith("итого")
        ]

    def add_saving(self, date_str: str, month: str, goal: str, contributor: str, amount: float, note: str = "") -> int:
        ws = self.get_worksheet("Накопления")
        row = self.get_next_row(ws, col_index=9, min_row=7)
        ws.update(
            range_name=f"I{row}:N{row}",
            values=[[date_str, month, goal, contributor, amount, note]],
            value_input_option="USER_ENTERED",
        )
        return row

    # --- 4. Отпуск (B7:J..., колонку G с формулой SUMIFS не трогаем) ---
    def get_vacations(self) -> list[dict]:
        ws = self.get_worksheet("Отпуск")
        rows = ws.get("B7:J50")
        result = []
        for idx, r in enumerate(rows, start=7):
            if not r or not str(r[0]).strip():
                continue
            if str(r[0]).strip().lower().startswith("итого"):
                continue
            r = r + [""] * (9 - len(r))
            result.append({
                "row": idx,
                "member": r[0],
                "month": r[1],
                "dates": r[2],
                "days": r[3],
                "plan": r[4],
                "budget": r[6],
                "status": r[7],
                "note": r[8],
            })
        return result

    def add_vacation(
        self,
        member: str,
        month: str,
        dates: str,
        days: int,
        plan: str,
        budget: float,
        status: str,
        note: str = "",
    ) -> int:
        ws = self.get_worksheet("Отпуск")
        row = self.get_next_row(ws, col_index=2, min_row=7)
        ws.batch_update(
            [
                {"range": f"B{row}:F{row}", "values": [[member, month, dates, days, plan]]},
                {"range": f"H{row}:J{row}", "values": [[budget, status, note]]},
            ],
            value_input_option="USER_ENTERED",
        )
        return row

    def update_vacation(self, row: int, budget: float | None = None, status: str | None = None):
        ws = self.get_worksheet("Отпуск")
        updates = []
        if budget is not None:
            updates.append({"range": f"H{row}", "values": [[budget]]})
        if status is not None:
            updates.append({"range": f"I{row}", "values": [[status]]})
        if updates:
            ws.batch_update(updates, value_input_option="USER_ENTERED")

    # --- 5. Желаемые покупки (B7:K..., формулы в G и J не перезаписываем) ---
    def get_wishes(self) -> list[dict]:
        ws = self.get_worksheet("Желаемые покупки")
        rows = ws.get("B7:K60")
        result = []
        for idx, r in enumerate(rows, start=7):
            if not r or not str(r[0]).strip():
                continue
            if str(r[0]).strip().lower().startswith("итого"):
                continue
            r = r + [""] * (10 - len(r))
            result.append({
                "row": idx,
                "item_name": str(r[0]).strip(),
                "initiator": str(r[1]).strip(),
                "total_amount": str(r[2]).strip(),
                "buy_type": str(r[3]).strip(),
                "months": str(r[4]).strip(),
                "monthly_payment": str(r[5]).strip(),
                "kostya_status": str(r[6]).strip(),
                "vika_status": str(r[7]).strip(),
                "overall_status": str(r[8]).strip(),
                "note": str(r[9]).strip(),
            })
        return result

    def add_wish(
        self,
        item_name: str,
        initiator: str,
        total_amount: float,
        buy_type: str,
        months: int | str,
        kostya_status: str,
        vika_status: str,
        note: str = "",
    ) -> tuple[int, str]:
        ws = self.get_worksheet("Желаемые покупки")
        row = self.get_next_row(ws, col_index=2, min_row=7)

        g_formula = ws.acell(f"G{row}", value_render_option="FORMULA").value
        if not g_formula or not str(g_formula).startswith("="):
            source_range = {
                "sheetId": ws.id,
                "startRowIndex": 6,
                "endRowIndex": 7,
                "startColumnIndex": 1,
                "endColumnIndex": 11,
            }
            dest_range = {
                "sheetId": ws.id,
                "startRowIndex": row - 1,
                "endRowIndex": row,
                "startColumnIndex": 1,
                "endColumnIndex": 11,
            }
            self.spreadsheet.batch_update({
                "requests": [
                    {"copyPaste": {"source": source_range, "destination": dest_range, "pasteType": "PASTE_FORMULA"}},
                    {"copyPaste": {"source": source_range, "destination": dest_range, "pasteType": "PASTE_DATA_VALIDATION"}},
                ]
            })

        updates = [
            {"range": f"B{row}:F{row}", "values": [[item_name, initiator, total_amount, buy_type, months]]},
            {"range": f"H{row}:I{row}", "values": [[kostya_status, vika_status]]},
        ]
        if note:
            updates.append({"range": f"K{row}", "values": [[note]]})

        ws.batch_update(updates, value_input_option="USER_ENTERED")
        monthly_val = ws.acell(f"G{row}").value or ""
        return row, str(monthly_val)

    def set_wish_vote(self, item_name: str, voter_col: str, decision: str) -> dict | None:
        wishes = self.get_wishes()
        target_name = item_name.strip().lower()
        found = next((w for w in wishes if w["item_name"].lower() == target_name), None)
        if not found:
            return None

        ws = self.get_worksheet("Желаемые покупки")
        row = found["row"]
        ws.update(
            range_name=f"{voter_col}{row}",
            values=[[decision]],
            value_input_option="USER_ENTERED",
        )
        updated_list = self.get_wishes()
        return next((w for w in updated_list if w["row"] == row), None)

    def delete_wish_row(self, row: int):
        ws = self.get_worksheet("Желаемые покупки")
        ws.delete_rows(row)

    # --- 6. Календарь платежей (Подписки + Рассрочки/Кредиты) ---
    def get_upcoming_payments(self) -> list[dict]:
        today = date.today()
        payments = []

        # 1) Лист "Подписки" (B7:J50)
        ws_sub = self.get_worksheet("Подписки")
        for r in ws_sub.get("B7:J50"):
            if not r or not str(r[0]).strip():
                continue
            r = r + [""] * (9 - len(r))
            name = str(r[0]).strip()
            if name.lower().startswith("итого"):
                continue
            status = str(r[7]).strip()
            if status and status.lower() != "активна":
                continue

            day_raw = re.sub(r"\D", "", str(r[5]))
            if not day_raw:
                continue
            day_num = int(day_raw)
            due_dt, days_left = calc_next_due_date(day_num, today)

            amount_str = str(r[3]).strip() or str(r[4]).strip()
            payments.append({
                "kind": "sub",
                "type_label": "Подписка",
                "name": name,
                "subtitle": str(r[6]).strip() or str(r[1]).strip(),
                "amount_str": amount_str,
                "amount_num": parse_rub_amount(amount_str),
                "day": day_num,
                "due_date": due_dt,
                "days_left": days_left,
                "extra": str(r[8]).strip(),
            })

        # 2) Лист "Рассрочки" (B7:M50)
        ws_loan = self.get_worksheet("Рассрочки")
        for r in ws_loan.get("B7:M50"):
            if not r or not str(r[0]).strip():
                continue
            r = r + [""] * (12 - len(r))
            name = str(r[0]).strip()
            if name.lower().startswith("итого"):
                continue
            status = str(r[11]).strip()
            if status and status.lower() != "активна":
                continue

            start_date_str = str(r[2]).strip()
            try:
                day_num = datetime.strptime(start_date_str, "%d.%m.%Y").day
            except ValueError:
                continue

            due_dt, days_left = calc_next_due_date(day_num, today)
            amount_str = str(r[6]).strip()  # Ежемесячный платёж (H)
            rem_months = str(r[8]).strip()  # Осталось платежей (J)
            debt_left = str(r[10]).strip()  # Остаток долга (L)

            extra_parts = []
            if rem_months:
                extra_parts.append(f"ост. {rem_months} плат.")
            if debt_left:
                extra_parts.append(f"долг {debt_left}")

            payments.append({
                "kind": "loan",
                "type_label": "Кредит / Рассрочка",
                "name": name,
                "subtitle": str(r[1]).strip(),
                "amount_str": amount_str,
                "amount_num": parse_rub_amount(amount_str),
                "day": day_num,
                "due_date": due_dt,
                "days_left": days_left,
                "extra": ", ".join(extra_parts),
            })

        payments.sort(key=lambda x: (x["days_left"], -x["amount_num"]))
        return payments


import os as _os
if _os.getenv("STORAGE_BACKEND", "sheets").strip().lower() == "postgres":
    import db.pg_reports  # noqa: F401
    from db.pg_ledger import PostgresLedger
    sheets_client = PostgresLedger()
else:
    sheets_client = FinanceSheets()


def _get_budget_summary(self) -> dict:
    ws_main = self.get_worksheet("Общие расходы")
    kpi_raw = ws_main.get("B3:J3")
    kpi_row = (kpi_raw[0] if kpi_raw else []) + [""] * 9

    breakdown_raw = ws_main.get("B7:E12")
    breakdown = []
    for r in breakdown_raw:
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (4 - len(r))
        breakdown.append({
            "name": str(r[0]).strip(),
            "monthly": str(r[1]).strip(),
            "yearly": str(r[2]).strip(),
            "share": str(r[3]).strip(),
        })

    ws_exp = self.get_worksheet("Траты")
    exp_raw = ws_exp.get("B4:F4")
    exp_row = (exp_raw[0] if exp_raw else []) + [""] * 5

    ws_sav = self.get_worksheet("Накопления")
    sav_raw = ws_sav.get("B6:G15")
    sav_headers = [str(c).strip() for c in sav_raw[0]] if sav_raw else []
    savings = []
    for r in sav_raw[1:]:
        if not r or not str(r[0]).strip():
            continue
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        r = r + [""] * (len(sav_headers) - len(r))
        savings.append({
            "name": name,
            "cols": list(zip(sav_headers[1:], [str(x).strip() for x in r[1:]])),
        })

    return {
        "monthly_expenses": str(kpi_row[0]).strip() or "—",
        "yearly_expenses": str(kpi_row[2]).strip() or "—",
        "monthly_income": str(kpi_row[4]).strip() or "—",
        "yearly_income": str(kpi_row[6]).strip() or "—",
        "free_balance": str(kpi_row[8]).strip() or "—",
        "breakdown": breakdown,
        "cur_month_spent": str(exp_row[0]).strip() or "—",
        "cur_month_avg": str(exp_row[2]).strip() or "—",
        "cur_month_count": str(exp_row[4]).strip() or "—",
        "savings": savings,
    }


FinanceSheets.get_budget_summary = _get_budget_summary


def _get_expenses_by_category(self) -> dict[str, float]:
    ws = self.get_worksheet("Траты")
    rows = ws.get("B7:E500")
    totals: dict[str, float] = {}
    for r in rows:
        if len(r) < 4:
            continue
        cat = str(r[1]).strip()
        if not cat or cat.lower().startswith("итого"):
            continue
        amount = parse_rub_amount(r[3])
        if amount > 0:
            totals[cat] = totals.get(cat, 0.0) + amount
    return dict(sorted(totals.items(), key=lambda x: x[1], reverse=True))


FinanceSheets.get_expenses_by_category = _get_expenses_by_category


def _undo_expense(self, expected_row: int, date_str: str, amount: float) -> int | None:
    ws = self.get_worksheet("Траты")
    start_r = max(7, expected_row - 10)
    end_r = expected_row + 2
    rows = ws.get(f"B{start_r}:E{end_r}")
    target_row = None
    for offset, r in enumerate(rows):
        curr_r = start_r + offset
        if len(r) >= 4:
            r_date = str(r[0]).strip()
            r_amt = parse_rub_amount(r[3])
            if r_date == date_str and abs(r_amt - float(amount)) < 0.01:
                target_row = curr_r
                if curr_r == expected_row:
                    break
    if target_row:
        ws.delete_rows(target_row)
    return target_row


FinanceSheets.undo_expense = _undo_expense


def _increment_loan_paid_months(self, item_name: str) -> dict | None:
    ws = self.get_worksheet("Рассрочки")
    rows = ws.get("B7:M50")
    target = item_name.strip().lower()
    target_row = None
    cur_paid = 0

    for idx, r in enumerate(rows, start=7):
        if not r or not str(r[0]).strip():
            continue
        if str(r[0]).strip().lower() == target:
            target_row = idx
            raw_paid = re.sub(r"\D", "", str(r[7])) if len(r) > 7 else ""
            cur_paid = int(raw_paid) if raw_paid else 0
            break

    if not target_row:
        return None

    new_paid = cur_paid + 1
    ws.update(
        range_name=f"I{target_row}",
        values=[[new_paid]],
        value_input_option="USER_ENTERED",
    )

    updated_raw = ws.get(f"B{target_row}:M{target_row}")
    u = (updated_raw[0] if updated_raw else []) + [""] * 12
    return {
        "row": target_row,
        "name": str(u[0]).strip(),
        "paid_months": str(u[7]).strip(),
        "rem_months": str(u[8]).strip(),
        "debt_left": str(u[10]).strip(),
    }


def _resolve_payment_expense_meta(self, kind: str, item_name: str) -> tuple[str, str]:
    cats = self.get_expense_categories()
    chosen_cat = None
    pay_method = "Банковская карта"

    if kind == "sub":
        ws = self.get_worksheet("Подписки")
        for r in ws.get("B7:J50"):
            if r and str(r[0]).strip().lower() == item_name.strip().lower():
                r = r + [""] * (9 - len(r))
                sub_cat = str(r[1]).strip()
                raw_pay = str(r[6]).strip().lower()
                for c in cats:
                    if c.lower() == sub_cat.lower():
                        chosen_cat = c
                        break
                if "сбп" in raw_pay:
                    pay_method = "СБП / Перевод"
                elif "кредит" in raw_pay:
                    pay_method = "Кредитная карта"
                elif "нал" in raw_pay:
                    pay_method = "Наличные"
                break

    if not chosen_cat:
        words = [w.lower() for w in re.findall(r"[а-яА-Яa-zA-Z]{4,}", item_name)]
        for w in words:
            for c in cats:
                if w in c.lower() or c.lower() in w:
                    chosen_cat = c
                    break
            if chosen_cat:
                break

    if not chosen_cat:
        chosen_cat = next((c for c in cats if "проч" in c.lower()), cats[-1])

    return chosen_cat, pay_method


FinanceSheets.increment_loan_paid_months = _increment_loan_paid_months
FinanceSheets.resolve_payment_expense_meta = _resolve_payment_expense_meta


def _get_weekly_expenses_summary(self) -> dict:
    today = date.today()
    week_start = today - timedelta(days=today.weekday())  # Понедельник текущей недели
    ws = self.get_worksheet("Траты")
    rows = ws.get("B7:G500")

    by_category: dict[str, float] = {}
    items: list[tuple[str, float, str]] = []
    total = 0.0

    for r in rows:
        if len(r) < 4:
            continue
        date_str = str(r[0]).strip()
        cat = str(r[1]).strip()
        desc = str(r[2]).strip()
        if not date_str or not cat or cat.lower().startswith("итого"):
            continue
        try:
            dt = datetime.strptime(date_str, "%d.%m.%Y").date()
        except ValueError:
            continue

        if week_start <= dt <= today:
            amt = parse_rub_amount(r[3])
            if amt > 0:
                total += amt
                by_category[cat] = by_category.get(cat, 0.0) + amt
                label = desc if desc else cat
                items.append((label, amt, date_str))

    by_category = dict(sorted(by_category.items(), key=lambda x: x[1], reverse=True))
    items.sort(key=lambda x: x[1], reverse=True)
    count = len(items)
    avg = (total / count) if count else 0.0

    return {
        "start_str": week_start.strftime("%d.%m"),
        "end_str": today.strftime("%d.%m.%Y"),
        "total": total,
        "count": count,
        "avg": avg,
        "by_category": by_category,
        "top_items": items[:3],
    }


FinanceSheets.get_weekly_expenses_summary = _get_weekly_expenses_summary


MONTHS_GENITIVE = {
    1: "январь", 2: "февраль", 3: "март", 4: "апрель",
    5: "май", 6: "июнь", 7: "июль", 8: "август",
    9: "сентябрь", 10: "октябрь", 11: "ноябрь", 12: "декабрь",
}


def _collect_expenses_for_archive(self, only_past_months: bool = False) -> dict:
    today = date.today()
    ws = self.get_worksheet("Траты")
    rows = ws.get("B7:G500")

    to_archive = []
    to_keep = []
    months_found = set()
    total_amount = 0.0
    last_non_empty_row = 6

    for idx, r in enumerate(rows, start=7):
        if not r or not any(str(c).strip() for c in r):
            continue
        last_non_empty_row = idx
        r = r + [""] * (6 - len(r))
        date_str = str(r[0]).strip()
        cat = str(r[1]).strip()
        desc = str(r[2]).strip()
        amt_num = parse_rub_amount(r[3])
        amt_val = int(amt_num) if amt_num.is_integer() else amt_num
        payment = str(r[4]).strip()
        note = str(r[5]).strip()

        if not date_str or not cat or cat.lower().startswith("итого"):
            continue

        try:
            dt = datetime.strptime(date_str, "%d.%m.%Y").date()
            arch_month = dt.strftime("%m.%Y")
            is_past = (dt.year, dt.month) < (today.year, today.month)
        except ValueError:
            arch_month = today.strftime("%m.%Y")
            is_past = False

        if only_past_months and not is_past:
            to_keep.append([date_str, cat, desc, amt_val, payment, note])
        else:
            to_archive.append([date_str, cat, desc, amt_val, payment, note, arch_month])
            months_found.add(arch_month)
            total_amount += amt_num

    return {
        "to_archive": to_archive,
        "to_keep": to_keep,
        "count": len(to_archive),
        "total": total_amount,
        "months": sorted(months_found),
        "last_row": last_non_empty_row,
    }


def _execute_archive_expenses(self, only_past_months: bool = False) -> dict:
    info = self.collect_expenses_for_archive(only_past_months=only_past_months)
    if info["count"] == 0:
        return info

    ws_arch = self.get_worksheet("Архив трат")
    start_row = self.get_next_row(ws_arch, col_index=2, min_row=7)
    end_row = start_row + info["count"] - 1

    ws_arch.update(
        range_name=f"B{start_row}:H{end_row}",
        values=info["to_archive"],
        value_input_option="USER_ENTERED",
    )

    ws_exp = self.get_worksheet("Траты")
    if info["last_row"] >= 7:
        ws_exp.batch_clear([f"B7:G{info['last_row']}"])

    if info["to_keep"]:
        keep_end = 7 + len(info["to_keep"]) - 1
        ws_exp.update(
            range_name=f"B7:G{keep_end}",
            values=info["to_keep"],
            value_input_option="USER_ENTERED",
        )

    # Обновляем заголовок B2 на текущий месяц, если там обычный текст (не формула)
    b2_val = ws_exp.acell("B2", value_render_option="FORMULA").value
    if b2_val and not str(b2_val).startswith("="):
        today = date.today()
        ws_exp.update(
            range_name="B2",
            values=[[f"Учет расходов за {MONTHS_GENITIVE[today.month]} {today.year}"]],
            value_input_option="USER_ENTERED",
        )

    info["archive_range"] = f"B{start_row}:H{end_row}"
    return info


FinanceSheets.collect_expenses_for_archive = _collect_expenses_for_archive
FinanceSheets.execute_archive_expenses = _execute_archive_expenses


def _get_active_loans(self) -> list[dict]:
    ws = self.get_worksheet("Рассрочки")
    rows = ws.get("B7:M50")
    loans = []
    for idx, r in enumerate(rows, start=7):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (12 - len(r))
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        status = str(r[11]).strip()
        if status and status.lower() != "активна":
            continue

        rem_digits = re.sub(r"\D", "", str(r[8]))
        loans.append({
            "row": idx,
            "name": name,
            "bank": str(r[1]).strip(),
            "rate_str": str(r[4]).strip(),
            "rate_num": parse_rub_amount(r[4]),
            "monthly_str": str(r[6]).strip(),
            "monthly_num": parse_rub_amount(r[6]),
            "paid_months": str(r[7]).strip(),
            "rem_months": int(rem_digits) if rem_digits else 0,
            "early_str": str(r[9]).strip() or "0 ₽",
            "early_num": parse_rub_amount(r[9]),
            "debt_str": str(r[10]).strip(),
            "debt_num": parse_rub_amount(r[10]),
        })
    return loans


def _add_early_repayment(self, row: int, add_amount: float) -> dict:
    ws = self.get_worksheet("Рассрочки")
    cur_raw = ws.acell(f"K{row}").value or "0"
    cur_val = parse_rub_amount(cur_raw)
    new_val = cur_val + float(add_amount)
    new_val_clean = int(new_val) if new_val.is_integer() else round(new_val, 2)

    ws.update(
        range_name=f"K{row}",
        values=[[new_val_clean]],
        value_input_option="USER_ENTERED",
    )

    updated_raw = ws.get(f"B{row}:M{row}")
    u = (updated_raw[0] if updated_raw else []) + [""] * 12
    return {
        "row": row,
        "name": str(u[0]).strip(),
        "early_str": str(u[9]).strip(),
        "debt_str": str(u[10]).strip(),
        "rem_months": str(u[8]).strip(),
    }


FinanceSheets.get_active_loans = _get_active_loans
FinanceSheets.add_early_repayment = _add_early_repayment


def _search_expenses(self, query: str) -> dict:
    tokens = [t.lower() for t in query.strip().split() if t.strip()]
    results = []
    cur_count, cur_total = 0, 0.0
    arch_count, arch_total = 0, 0.0

    def parse_dt_safe(d_str: str) -> date:
        try:
            return datetime.strptime(d_str, "%d.%m.%Y").date()
        except ValueError:
            return date.min

    # 1. Текущий месяц — лист "Траты" (B7:G1000)
    ws_cur = self.get_worksheet("Траты")
    for r in ws_cur.get("B7:G1000"):
        if not r or not any(str(c).strip() for c in r):
            continue
        r = r + [""] * (6 - len(r))
        d_str, cat, desc, amt_raw, pay, note = [str(x).strip() for x in r[:6]]
        if not cat or cat.lower().startswith("итого"):
            continue
        haystack = f"{d_str} {cat} {desc} {pay} {note}".lower()
        if all(tok in haystack for tok in tokens):
            amt_num = parse_rub_amount(amt_raw)
            cur_count += 1
            cur_total += amt_num
            results.append({
                "date": d_str,
                "dt": parse_dt_safe(d_str),
                "category": cat,
                "desc": desc,
                "amount_num": amt_num,
                "amount_str": amt_raw or f"{int(round(amt_num))} ₽",
                "payment": pay,
                "note": note,
                "source": "Траты",
                "period": "",
            })

    # 2. Прошлые периоды — лист "Архив трат" (B7:H5000)
    ws_arch = self.get_worksheet("Архив трат")
    for r in ws_arch.get("B7:H5000"):
        if not r or not any(str(c).strip() for c in r):
            continue
        r = r + [""] * (7 - len(r))
        d_str, cat, desc, amt_raw, pay, note, arch_m = [str(x).strip() for x in r[:7]]
        if not cat or cat.lower().startswith("итого"):
            continue
        haystack = f"{d_str} {cat} {desc} {pay} {note} {arch_m}".lower()
        if all(tok in haystack for tok in tokens):
            amt_num = parse_rub_amount(amt_raw)
            arch_count += 1
            arch_total += amt_num
            results.append({
                "date": d_str,
                "dt": parse_dt_safe(d_str),
                "category": cat,
                "desc": desc,
                "amount_num": amt_num,
                "amount_str": amt_raw or f"{int(round(amt_num))} ₽",
                "payment": pay,
                "note": note,
                "source": "Архив",
                "period": arch_m,
            })

    results.sort(key=lambda x: x["dt"], reverse=True)
    return {
        "query": query.strip(),
        "count": len(results),
        "total": cur_total + arch_total,
        "cur_count": cur_count,
        "cur_total": cur_total,
        "arch_count": arch_count,
        "arch_total": arch_total,
        "items": results,
    }


FinanceSheets.search_expenses = _search_expenses


MONTHS_NOMINATIVE = {
    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
    5: "Май", 6: "Июнь", 7: "Июль", 8: "август",
    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
}


def _get_daily_budget_allowance(self) -> dict:
    today = date.today()
    cur_month_name = MONTHS_NOMINATIVE[today.month].lower()

    # 1. Доходы за текущий месяц (лист "Зарплата", правый журнал N7:S200)
    ws_sal = self.get_worksheet("Зарплата")
    actual_income = 0.0
    for r in ws_sal.get("N7:S200"):
        if not r or not any(str(c).strip() for c in r):
            continue
        r = r + [""] * (6 - len(r))
        d_str = str(r[0]).strip()
        mon_str = str(r[1]).strip().lower()
        amt = parse_rub_amount(r[4])
        if amt <= 0:
            continue

        matched = (mon_str == cur_month_name)
        if not mon_str and d_str:
            try:
                dt = datetime.strptime(d_str, "%d.%m.%Y").date()
                matched = (dt.year, dt.month) == (today.year, today.month)
            except ValueError:
                pass
        if matched:
            actual_income += amt

    if actual_income > 0:
        income_used = actual_income
        income_note = f"факт за {MONTHS_NOMINATIVE[today.month]}"
    else:
        ws_main = self.get_worksheet("Общие расходы")
        avg_raw = ws_main.acell("F3").value or "0"
        income_used = parse_rub_amount(avg_raw)
        income_note = "средний по бюджету"

    # 2. Активные подписки (лист "Подписки", B7:J50)
    ws_sub = self.get_worksheet("Подписки")
    subs_total = 0.0
    for r in ws_sub.get("B7:J50"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (9 - len(r))
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        status = str(r[7]).strip()
        if status and status.lower() != "активна":
            continue
        subs_total += parse_rub_amount(r[4]) or parse_rub_amount(r[3])

    # 3. Активные кредиты и рассрочки (лист "Рассрочки", B7:M50)
    ws_loan = self.get_worksheet("Рассрочки")
    loans_total = 0.0
    for r in ws_loan.get("B7:M50"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (12 - len(r))
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        status = str(r[11]).strip()
        if status and status.lower() != "активна":
            continue
        loans_total += parse_rub_amount(r[6])

    # 4. Накопления за текущий месяц (лист "Накопления", I7:N200)
    ws_sav = self.get_worksheet("Накопления")
    savings_total = 0.0
    for r in ws_sav.get("I7:N200"):
        if not r or not any(str(c).strip() for c in r):
            continue
        r = r + [""] * (6 - len(r))
        d_str = str(r[0]).strip()
        mon_str = str(r[1]).strip().lower()
        amt = parse_rub_amount(r[4])
        if amt <= 0:
            continue

        matched = (mon_str == cur_month_name)
        if not mon_str and d_str:
            try:
                dt = datetime.strptime(d_str, "%d.%m.%Y").date()
                matched = (dt.year, dt.month) == (today.year, today.month)
            except ValueError:
                pass
        if matched:
            savings_total += amt

    # 5. Фактические повседневные траты за текущий месяц (лист "Траты")
    spent_total = sum(self.get_expenses_by_category().values())

    days_in_month = calendar.monthrange(today.year, today.month)[1]
    days_left = days_in_month - today.day + 1

    initial_pool = income_used - subs_total - loans_total - savings_total
    remaining_pool = initial_pool - spent_total

    daily_allowance = max(0.0, remaining_pool / days_left)
    initial_daily = max(0.0, initial_pool / days_in_month)
    actual_daily_pace = spent_total / max(1, today.day)

    return {
        "month_name": MONTHS_NOMINATIVE[today.month].capitalize(),
        "income_used": income_used,
        "income_note": income_note,
        "subs_total": subs_total,
        "loans_total": loans_total,
        "savings_total": savings_total,
        "spent_total": spent_total,
        "initial_pool": initial_pool,
        "remaining_pool": remaining_pool,
        "days_in_month": days_in_month,
        "days_passed": today.day,
        "days_left": days_left,
        "daily_allowance": daily_allowance,
        "initial_daily": initial_daily,
        "actual_daily_pace": actual_daily_pace,
    }


FinanceSheets.get_daily_budget_allowance = _get_daily_budget_allowance


HEALTH_CAT_KEYWORDS = (
    "аптек", "здоров", "медиц", "лекар", "врач", "стомат", "анализ", "клиник",
)


def _get_health_expenses_by_year(self, target_year: int) -> dict:
    items = []
    available_years = {date.today().year, int(target_year)}
    by_category: dict[str, float] = {}
    by_month: dict[str, float] = {}
    cur_count, cur_total = 0, 0.0
    arch_count, arch_total = 0, 0.0

    def _is_health_row(cat: str, note: str) -> bool:
        c_low = cat.lower()
        n_low = note.lower()
        return any(k in c_low for k in HEALTH_CAT_KEYWORDS) or ("из раздела лекарства" in n_low)

    def _parse_dt(d_str: str, arch_m: str = "") -> date | None:
        if d_str:
            try:
                return datetime.strptime(d_str, "%d.%m.%Y").date()
            except ValueError:
                pass
        if arch_m:
            try:
                return datetime.strptime(arch_m, "%m.%Y").date()
            except ValueError:
                pass
        return None

    # 1. Текущий лист «Траты» (B7:G1000)
    ws_cur = self.get_worksheet("Траты")
    for r in ws_cur.get("B7:G1000"):
        if not r or not any(str(c).strip() for c in r):
            continue
        r = r + [""] * (6 - len(r))
        d_str, cat, desc, amt_raw, pay, note = [str(x).strip() for x in r[:6]]
        if not cat or cat.lower().startswith("итого") or not _is_health_row(cat, note):
            continue
        dt = _parse_dt(d_str)
        if not dt:
            continue
        available_years.add(dt.year)
        if dt.year != int(target_year):
            continue
        amt_num = parse_rub_amount(amt_raw)
        if amt_num <= 0:
            continue
        cur_count += 1
        cur_total += amt_num
        by_category[cat] = by_category.get(cat, 0.0) + amt_num
        m_key = f"{dt.month:02d}"
        by_month[m_key] = by_month.get(m_key, 0.0) + amt_num
        items.append({
            "date": d_str,
            "dt": dt,
            "category": cat,
            "desc": desc,
            "amount_num": amt_num,
            "payment": pay,
            "note": note,
            "source": "Траты",
        })

    # 2. Лист «Архив трат» (B7:H5000)
    ws_arch = self.get_worksheet("Архив трат")
    for r in ws_arch.get("B7:H5000"):
        if not r or not any(str(c).strip() for c in r):
            continue
        r = r + [""] * (7 - len(r))
        d_str, cat, desc, amt_raw, pay, note, arch_m = [str(x).strip() for x in r[:7]]
        if not cat or cat.lower().startswith("итого") or not _is_health_row(cat, note):
            continue
        dt = _parse_dt(d_str, arch_m)
        if not dt:
            continue
        available_years.add(dt.year)
        if dt.year != int(target_year):
            continue
        amt_num = parse_rub_amount(amt_raw)
        if amt_num <= 0:
            continue
        arch_count += 1
        arch_total += amt_num
        by_category[cat] = by_category.get(cat, 0.0) + amt_num
        m_key = f"{dt.month:02d}"
        by_month[m_key] = by_month.get(m_key, 0.0) + amt_num
        items.append({
            "date": d_str or arch_m,
            "dt": dt,
            "category": cat,
            "desc": desc,
            "amount_num": amt_num,
            "payment": pay,
            "note": note,
            "source": "Архив",
        })

    items.sort(key=lambda x: x["dt"])
    by_category = dict(sorted(by_category.items(), key=lambda x: x[1], reverse=True))
    by_month = dict(sorted(by_month.items(), key=lambda x: x[0]))

    return {
        "year": int(target_year),
        "count": len(items),
        "total": cur_total + arch_total,
        "cur_count": cur_count,
        "cur_total": cur_total,
        "arch_count": arch_count,
        "arch_total": arch_total,
        "by_category": by_category,
        "by_month": by_month,
        "items": items,
        "available_years": sorted(available_years, reverse=True),
    }


FinanceSheets.get_health_expenses_by_year = _get_health_expenses_by_year


_MONTHS_RU_NOM = {
    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
    5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
}


def _get_monthly_expenses_summary(
    self,
    year: int | None = None,
    month: int | None = None,
) -> dict:
    """Собирает только-чтение сводку за указанный месяц (по умолчанию — прошлый закрытый) по листам Траты, Архив трат, Зарплата и Накопления."""
    today = date.today()
    if year is None or month is None:
        if today.month == 1:
            year, month = today.year - 1, 12
        else:
            year, month = today.year, today.month - 1
    year, month = int(year), int(month)

    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)

    by_category: dict[str, float] = {}
    items: list[tuple[str, float, str]] = []
    cur_count, cur_total = 0, 0.0
    arch_count, arch_total = 0, 0.0
    prev_total = 0.0

    def _parse_dt(d_str: str, arch_m: str = "") -> date | None:
        if d_str:
            try:
                return datetime.strptime(d_str, "%d.%m.%Y").date()
            except ValueError:
                pass
        if arch_m:
            try:
                return datetime.strptime(arch_m, "%m.%Y").date()
            except ValueError:
                pass
        return None

    # 1. Лист «Траты» (B7:G1500)
    ws_cur = self.get_worksheet("Траты")
    for r in ws_cur.get("B7:G1500"):
        if not r or len(r) < 4:
            continue
        r = r + [""] * (6 - len(r))
        d_str, cat, desc, amt_raw = [str(x).strip() for x in r[:4]]
        if not cat or cat.lower().startswith("итого"):
            continue
        dt = _parse_dt(d_str)
        if not dt:
            continue
        amt = parse_rub_amount(amt_raw)
        if amt <= 0:
            continue
        if (dt.year, dt.month) == (year, month):
            cur_count += 1
            cur_total += amt
            by_category[cat] = by_category.get(cat, 0.0) + amt
            items.append((desc or cat, amt, d_str))
        elif (dt.year, dt.month) == (prev_year, prev_month):
            prev_total += amt

    # 2. Лист «Архив трат» (B7:H5000)
    ws_arch = self.get_worksheet("Архив трат")
    for r in ws_arch.get("B7:H5000"):
        if not r or len(r) < 4:
            continue
        r = r + [""] * (7 - len(r))
        d_str, cat, desc, amt_raw, _pay, _note, arch_m = [str(x).strip() for x in r[:7]]
        if not cat or cat.lower().startswith("итого"):
            continue
        dt = _parse_dt(d_str, arch_m)
        if not dt:
            continue
        amt = parse_rub_amount(amt_raw)
        if amt <= 0:
            continue
        if (dt.year, dt.month) == (year, month):
            arch_count += 1
            arch_total += amt
            by_category[cat] = by_category.get(cat, 0.0) + amt
            items.append((desc or cat, amt, d_str or arch_m))
        elif (dt.year, dt.month) == (prev_year, prev_month):
            prev_total += amt

    # 3. Доходы («Зарплата» N7:S200) и накопления («Накопления» I7:N200)
    def _sum_journal_month(ws_name: str, rng: str) -> float:
        total_j = 0.0
        target_name = _MONTHS_RU_NOM[month].lower()
        try:
            ws_j = self.get_worksheet(ws_name)
            for r in ws_j.get(rng):
                if not r or not any(str(c).strip() for c in r):
                    continue
                r = r + [""] * (6 - len(r))
                d_str = str(r[0]).strip()
                mon_str = str(r[1]).strip().lower()
                amt = parse_rub_amount(r[4])
                if amt <= 0:
                    continue
                if d_str:
                    try:
                        dt = datetime.strptime(d_str, "%d.%m.%Y").date()
                        matched = (dt.year, dt.month) == (year, month)
                    except ValueError:
                        matched = (mon_str == target_name)
                else:
                    matched = (mon_str == target_name)
                if matched:
                    total_j += amt
        except Exception:
            pass
        return total_j

    income_total = _sum_journal_month("Зарплата", "N7:S200")
    savings_total = _sum_journal_month("Накопления", "I7:N200")

    by_category = dict(sorted(by_category.items(), key=lambda x: x[1], reverse=True))
    items.sort(key=lambda x: x[1], reverse=True)

    total = cur_total + arch_total
    count = cur_count + arch_count
    avg = (total / count) if count else 0.0

    if cur_count > 0 and arch_count > 0:
        source_note = f"«Траты» ({cur_count}) + «Архив трат» ({arch_count})"
    elif arch_count > 0:
        source_note = "лист «Архив трат»"
    elif cur_count > 0:
        source_note = "лист «Траты»"
    else:
        source_note = ""

    return {
        "year": year,
        "month": month,
        "month_name": _MONTHS_RU_NOM[month],
        "month_label": f"{_MONTHS_RU_NOM[month]} {year}",
        "prev_month_name": _MONTHS_RU_NOM[prev_month],
        "total": total,
        "count": count,
        "avg": avg,
        "cur_count": cur_count,
        "arch_count": arch_count,
        "prev_total": prev_total,
        "income_total": income_total,
        "savings_total": savings_total,
        "by_category": by_category,
        "top_items": items[:5],
        "source_note": source_note,
    }


FinanceSheets.get_monthly_expenses_summary = _get_monthly_expenses_summary
