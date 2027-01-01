import calendar
import os
import re
from datetime import date, datetime
from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

load_dotenv("/opt/domusflow/.env")

HEALTH_CAT_KEYWORDS = ("здоров", "аптек", "медиц", "врач", "стомат", "анализ", "лекар")


def fmt_rub_str(val: float) -> str:
    return f"{int(round(float(val or 0))):,} ₽".replace(",", " ")


def parse_dt_input(raw: str) -> date:
    s = str(raw or "").strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return date.today()


def calc_next_due_date(day_num: int, today: date) -> tuple[date, int]:
    last_day = calendar.monthrange(today.year, today.month)[1]
    d = min(max(1, int(day_num)), last_day)
    due = date(today.year, today.month, d)
    if due < today:
        ny, nm = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        last_next = calendar.monthrange(ny, nm)[1]
        due = date(ny, nm, min(max(1, int(day_num)), last_next))
    return due, (due - today).days


def _calc_wish_overall(u1: str, u2: str) -> str:
    s1, s2 = (u1 or "").strip(), (u2 or "").strip()
    if s1 == "Отклонено" or s2 == "Отклонено":
        return "Отклонено"
    if s1 == "Одобрено" and s2 == "Одобрено":
        return "Одобрено к покупке"
    return "На рассмотрении"


class PostgresLedger:
    def __init__(self, dsn: str | None = None, family_id: int = 1):
        self.dsn = dsn or os.environ["DATABASE_URL"]
        self.family_id = family_id
        self.pool = ConnectionPool(conninfo=self.dsn, min_size=1, max_size=5, open=True)

    def health_check(self) -> dict:
        with self.pool.connection() as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public'"
            ).fetchone()[0]
        return {"title": "DomusFlow PostgreSQL", "sheet_count": cnt}

    # --- Категории и траты ---
    def get_expense_categories(self) -> list[str]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT name FROM expense_categories WHERE family_id = %s AND is_active = TRUE ORDER BY sort_order, id",
                (self.family_id,),
            ).fetchall()
        return [r[0] for r in rows] or ["Продукты питания", "Кафе и рестораны", "Транспорт", "Прочее"]

    def add_expense(self, date_str: str, category: str, desc: str, amount: float, payment: str, note: str = "") -> int:
        dt = parse_dt_input(date_str)
        with self.pool.connection() as conn:
            row_id = conn.execute(
                """INSERT INTO expenses (family_id, expense_date, category, description, amount, payment_method, note, is_archived)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE) RETURNING id""",
                (self.family_id, dt, category, desc, float(amount), payment, note or ""),
            ).fetchone()[0]
            conn.commit()
        return int(row_id)

    def undo_expense(self, expected_row: int, date_str: str, amount: float) -> int | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT id, amount FROM expenses WHERE id = %s AND family_id = %s",
                (int(expected_row), self.family_id),
            ).fetchone()
            if not row or abs(float(row[1]) - float(amount)) > 0.05:
                return None
            conn.execute("DELETE FROM expenses WHERE id = %s AND family_id = %s", (int(expected_row), self.family_id))
            conn.commit()
        return int(expected_row)

    # --- Зарплата и накопления ---
    def add_salary(self, date_str: str, month: str, recipient: str, category: str, amount: float, note: str = "") -> int:
        dt = parse_dt_input(date_str)
        with self.pool.connection() as conn:
            row_id = conn.execute(
                """INSERT INTO salaries (family_id, salary_date, month_label, recipient, category, amount, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (self.family_id, dt, month, recipient, category, float(amount), note or ""),
            ).fetchone()[0]
            conn.commit()
        return int(row_id)

    def get_savings_goals(self) -> list[str]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT name FROM savings_goals WHERE family_id = %s AND is_active = TRUE ORDER BY sort_order, id",
                (self.family_id,),
            ).fetchall()
        return [r[0] for r in rows]

    def add_saving(self, date_str: str, month: str, goal: str, contributor: str, amount: float, note: str = "") -> int:
        dt = parse_dt_input(date_str)
        with self.pool.connection() as conn:
            row_id = conn.execute(
                """INSERT INTO savings_logs (family_id, log_date, month_label, goal_name, contributor, amount, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (self.family_id, dt, month, goal, contributor, float(amount), note or ""),
            ).fetchone()[0]
            conn.commit()
        return int(row_id)

    # --- Отпуск ---
    def get_vacations(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT id, member, month_label, dates_text, days, plan, budget, status, note
                   FROM vacations WHERE family_id = %s ORDER BY id""",
                (self.family_id,),
            ).fetchall()
        return [
            {
                "row": r[0], "member": r[1], "month": r[2], "dates": r[3],
                "days": str(r[4] or ""), "plan": r[5],
                "budget": fmt_rub_str(r[6]) if r[6] else "",
                "status": r[7], "note": r[8],
            }
            for r in rows
        ]

    def add_vacation(self, member: str, month: str, dates: str, days: int, plan: str, budget: float, status: str, note: str = "") -> int:
        with self.pool.connection() as conn:
            row_id = conn.execute(
                """INSERT INTO vacations (family_id, member, month_label, dates_text, days, plan, budget, status, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (self.family_id, member, month, dates, int(days or 0), plan, float(budget or 0), status, note or ""),
            ).fetchone()[0]
            conn.commit()
        return int(row_id)

    def update_vacation(self, row: int, budget: float | None = None, status: str | None = None):
        with self.pool.connection() as conn:
            if budget is not None:
                conn.execute("UPDATE vacations SET budget = %s WHERE id = %s AND family_id = %s", (float(budget), int(row), self.family_id))
            if status is not None:
                conn.execute("UPDATE vacations SET status = %s WHERE id = %s AND family_id = %s", (status, int(row), self.family_id))
            conn.commit()

    # --- Желаемые покупки ---
    def _row_to_wish(self, r) -> dict:
        return {
            "row": r[0], "item_name": r[1], "initiator": r[2],
            "total_amount": fmt_rub_str(r[3]), "buy_type": r[4],
            "months": str(r[5]), "monthly_payment": fmt_rub_str(r[6]),
            "kostya_status": r[7], "vika_status": r[8],
            "overall_status": r[9], "note": r[10],
        }

    def get_wishes(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT id, item_name, initiator, total_amount, buy_type, months,
                          monthly_payment, user1_status, user2_status, overall_status, note
                   FROM wishes WHERE family_id = %s ORDER BY id""",
                (self.family_id,),
            ).fetchall()
        return [self._row_to_wish(r) for r in rows]

    def add_wish(self, item_name: str, initiator: str, total_amount: float, buy_type: str, months: int | str, kostya_status: str, vika_status: str, note: str = "") -> tuple[int, str]:
        m_int = max(1, int(re.sub(r"\D", "", str(months or "1")) or "1"))
        monthly = round(float(total_amount) / m_int, 2)
        overall = _calc_wish_overall(kostya_status, vika_status)
        with self.pool.connection() as conn:
            row_id = conn.execute(
                """INSERT INTO wishes (family_id, item_name, initiator, total_amount, buy_type, months,
                                       monthly_payment, user1_status, user2_status, overall_status, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (self.family_id, item_name, initiator, float(total_amount), buy_type, m_int, monthly, kostya_status, vika_status, overall, note or ""),
            ).fetchone()[0]
            conn.commit()
        return int(row_id), fmt_rub_str(monthly)

    def set_wish_vote(self, item_name: str, voter_col: str, decision: str) -> dict | None:
        col = "user1_status" if voter_col.upper() == "H" else "user2_status"
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT id, user1_status, user2_status FROM wishes WHERE family_id = %s AND LOWER(item_name) = LOWER(%s) LIMIT 1",
                (self.family_id, item_name.strip()),
            ).fetchone()
            if not row:
                return None
            u1 = decision if col == "user1_status" else row[1]
            u2 = decision if col == "user2_status" else row[2]
            overall = _calc_wish_overall(u1, u2)
            updated = conn.execute(
                """UPDATE wishes SET user1_status = %s, user2_status = %s, overall_status = %s
                   WHERE id = %s
                   RETURNING id, item_name, initiator, total_amount, buy_type, months,
                             monthly_payment, user1_status, user2_status, overall_status, note""",
                (u1, u2, overall, row[0]),
            ).fetchone()
            conn.commit()
        return self._row_to_wish(updated)

    def delete_wish_row(self, row: int):
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM wishes WHERE id = %s AND family_id = %s", (int(row), self.family_id))
            conn.commit()

    # --- Подписки и рассрочки ---
    def get_upcoming_payments(self) -> list[dict]:
        today = date.today()
        payments = []
        with self.pool.connection() as conn:
            subs = conn.execute(
                """SELECT name, category, amount, monthly_amount, pay_day, payment_method, note
                   FROM subscriptions WHERE family_id = %s AND LOWER(status) = 'активна'""",
                (self.family_id,),
            ).fetchall()
            for name, cat, amt, m_amt, pday, pay_m, note in subs:
                due_dt, days_left = calc_next_due_date(pday or 1, today)
                val = float(amt or m_amt or 0)
                payments.append({
                    "kind": "sub", "type_label": "Подписка", "name": name,
                    "subtitle": pay_m or cat, "amount_str": fmt_rub_str(val),
                    "amount_num": val, "day": int(pday or 1),
                    "due_date": due_dt, "days_left": days_left, "extra": note,
                })

            loans = conn.execute(
                """SELECT name, bank, start_date, total_months, monthly_payment, paid_months, debt_left
                   FROM loans WHERE family_id = %s AND LOWER(status) = 'активна'""",
                (self.family_id,),
            ).fetchall()
            for name, bank, s_dt, tot_m, m_pay, paid_m, debt in loans:
                day_num = s_dt.day if s_dt else 1
                due_dt, days_left = calc_next_due_date(day_num, today)
                rem = max(0, int(tot_m or 0) - int(paid_m or 0))
                extra_parts = []
                if rem:
                    extra_parts.append(f"ост. {rem} плат.")
                if debt and float(debt) > 0:
                    extra_parts.append(f"долг {fmt_rub_str(debt)}")
                payments.append({
                    "kind": "loan", "type_label": "Рассрочка", "name": name,
                    "subtitle": bank, "amount_str": fmt_rub_str(m_pay),
                    "amount_num": float(m_pay or 0), "day": day_num,
                    "due_date": due_dt, "days_left": days_left, "extra": ", ".join(extra_parts),
                })
        payments.sort(key=lambda x: (x["days_left"], x["name"]))
        return payments

    def get_active_loans(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT id, name, bank, rate, total_months, monthly_payment, paid_months, early_repaid, debt_left
                   FROM loans WHERE family_id = %s AND LOWER(status) = 'активна' ORDER BY id""",
                (self.family_id,),
            ).fetchall()
        out = []
        for lid, name, bank, rate, tot_m, m_pay, paid_m, early, debt in rows:
            rem = max(0, int(tot_m or 0) - int(paid_m or 0))
            out.append({
                "row": lid, "name": name, "bank": bank,
                "rate_str": f"{float(rate or 0):g}%", "rate_num": float(rate or 0),
                "monthly_str": fmt_rub_str(m_pay), "monthly_num": float(m_pay or 0),
                "paid_months": str(paid_m or 0), "rem_months": rem,
                "early_str": fmt_rub_str(early), "early_num": float(early or 0),
                "debt_str": fmt_rub_str(debt), "debt_num": float(debt or 0),
            })
        return out

    def increment_loan_paid_months(self, item_name: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                """SELECT id, name, total_months, monthly_payment, paid_months, debt_left
                   FROM loans WHERE family_id = %s AND LOWER(name) = LOWER(%s) LIMIT 1""",
                (self.family_id, item_name.strip()),
            ).fetchone()
            if not row:
                return None
            lid, name, tot_m, m_pay, paid_m, debt = row
            new_paid = int(paid_m or 0) + 1
            new_debt = max(0.0, round(float(debt or 0) - float(m_pay or 0), 2))
            rem = max(0, int(tot_m or 0) - new_paid)
            new_status = "Закрыта" if (new_debt <= 0 or (tot_m and rem == 0)) else "Активна"
            conn.execute(
                "UPDATE loans SET paid_months = %s, debt_left = %s, status = %s WHERE id = %s",
                (new_paid, new_debt, new_status, lid),
            )
            conn.commit()
        return {
            "row": lid, "name": name, "paid_months": str(new_paid),
            "rem_months": str(rem), "debt_left": fmt_rub_str(new_debt),
        }

    def add_early_repayment(self, row: int, add_amount: float) -> dict:
        with self.pool.connection() as conn:
            r = conn.execute(
                "SELECT id, name, total_months, monthly_payment, paid_months, early_repaid, debt_left FROM loans WHERE id = %s AND family_id = %s",
                (int(row), self.family_id),
            ).fetchone()
            lid, name, tot_m, m_pay, paid_m, early, debt = r
            new_early = round(float(early or 0) + float(add_amount), 2)
            new_debt = max(0.0, round(float(debt or 0) - float(add_amount), 2))
            rem = max(0, int(tot_m or 0) - int(paid_m or 0)) if new_debt > 0 else 0
            new_status = "Закрыта" if new_debt <= 0 else "Активна"
            conn.execute(
                "UPDATE loans SET early_repaid = %s, debt_left = %s, status = %s WHERE id = %s",
                (new_early, new_debt, new_status, lid),
            )
            conn.commit()
        return {
            "row": lid, "name": name, "early_str": fmt_rub_str(new_early),
            "debt_str": fmt_rub_str(new_debt), "rem_months": str(rem),
        }

    def resolve_payment_expense_meta(self, kind: str, item_name: str) -> tuple[str, str]:
        cats = self.get_expense_categories()
        pay_method = "Банковская карта"
        chosen_cat = cats[0]
        if kind == "loan":
            for c in cats:
                if any(k in c.lower() for k in ("кредит", "рассроч", "долг", "ипотек")):
                    chosen_cat = c
                    break
        else:
            with self.pool.connection() as conn:
                r = conn.execute(
                    "SELECT category, payment_method FROM subscriptions WHERE family_id = %s AND LOWER(name) = LOWER(%s) LIMIT 1",
                    (self.family_id, item_name.strip()),
                ).fetchone()
            if r:
                sub_cat, sub_pay = r
                if sub_pay:
                    pay_method = sub_pay
                for c in cats:
                    if sub_cat and sub_cat.lower() in c.lower():
                        chosen_cat = c
                        break
                else:
                    for c in cats:
                        if any(k in c.lower() for k in ("подпис", "связ", "интернет", "сервис")):
                            chosen_cat = c
                            break
        return chosen_cat, pay_method

    def collect_expenses_for_archive(self, past_only: bool = True) -> dict:
        # В PostgreSQL архивация не требуется — все месяцы хранятся нативно по дате
        return {"count": 0, "total": 0.0, "months": []}

    def bulk_import_expenses(self, items: list[dict], dry_run: bool = False) -> dict:
        """Проверяет дубли по (family_id, date, amount, desc) и при dry_run=False вставляет пачкой."""
        if not items:
            return {"new_count": 0, "dup_count": 0, "new_total": 0.0, "dup_total": 0.0, "new_items": []}

        dates = [it["date"] for it in items]
        min_dt, max_dt = min(dates), max(dates)
        with self.pool.connection() as conn:
            existing_rows = conn.execute(
                """SELECT expense_date, ROUND(amount::numeric, 2), LOWER(TRIM(description))
                   FROM expenses
                   WHERE family_id = %s AND expense_date >= %s AND expense_date <= %s""",
                (self.family_id, min_dt, max_dt),
            ).fetchall()
            existing_keys = {(r[0], float(r[1]), r[2]) for r in existing_rows}

            new_items = []
            dup_count = 0
            dup_total = 0.0
            seen_in_batch = set()

            for it in items:
                key = (it["date"], round(float(it["amount"]), 2), it["desc"].strip().lower())
                if key in existing_keys or key in seen_in_batch:
                    dup_count += 1
                    dup_total += float(it["amount"])
                    continue
                seen_in_batch.add(key)
                new_items.append(it)

            if not dry_run and new_items:
                with conn.cursor() as cur:
                    cur.executemany(
                        """INSERT INTO expenses
                           (family_id, expense_date, category, description, amount, payment_method, note, is_archived)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE)""",
                        [
                            (
                                self.family_id, it["date"], it["category"], it["desc"],
                                float(it["amount"]), it["payment"], it.get("note", ""),
                            )
                            for it in new_items
                        ],
                    )
                conn.commit()

        return {
            "new_count": len(new_items),
            "dup_count": dup_count,
            "new_total": sum(float(x["amount"]) for x in new_items),
            "dup_total": dup_total,
            "new_items": new_items,
        }
