import os
import re
from datetime import date, datetime
import psycopg
from dotenv import load_dotenv

load_dotenv("/opt/domusflow/.env")

from sheets import sheets_client, parse_rub_amount  # noqa: E402


def parse_dt(raw: str, fallback_ym: str = "") -> date:
    s = str(raw or "").strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    fm = str(fallback_ym or "").strip()
    for fmt in ("%m.%Y", "%Y-%m"):
        try:
            return datetime.strptime(fm, fmt).date()
        except ValueError:
            continue
    return date.today()


def parse_int(raw) -> int:
    digits = re.sub(r"\D", "", str(raw or ""))
    return int(digits) if digits else 0


def run_migration(family_id: int = 1):
    # 1. Категории трат
    categories = sheets_client.get_expense_categories()

    # 2. Траты (текущие) + Архив трат
    exp_rows = []
    gs_exp_sum = 0.0
    ws_cur = sheets_client.get_worksheet("Траты")
    for r in ws_cur.get("B7:G2000"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (6 - len(r))
        if str(r[0]).strip().lower().startswith("итого"):
            continue
        amt = parse_rub_amount(r[3])
        gs_exp_sum += amt
        exp_rows.append((
            family_id, parse_dt(r[0]), str(r[1]).strip() or "Прочее",
            str(r[2]).strip(), amt, str(r[4]).strip() or "Банковская карта",
            str(r[5]).strip(), False,
        ))

    ws_arch = sheets_client.get_worksheet("Архив трат")
    for r in ws_arch.get("B7:H5000"):
        if not r or not any(str(x).strip() for x in r[:4]):
            continue
        r = r + [""] * (7 - len(r))
        if str(r[0]).strip().lower().startswith("итого"):
            continue
        amt = parse_rub_amount(r[3])
        gs_exp_sum += amt
        exp_rows.append((
            family_id, parse_dt(r[0], r[6]), str(r[1]).strip() or "Прочее",
            str(r[2]).strip(), amt, str(r[4]).strip() or "Банковская карта",
            str(r[5]).strip(), True,
        ))

    # 3. Зарплата (N7:S1000)
    sal_rows = []
    gs_sal_sum = 0.0
    ws_sal = sheets_client.get_worksheet("Зарплата")
    for r in ws_sal.get("N7:S1000"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (6 - len(r))
        if str(r[0]).strip().lower().startswith("итого"):
            continue
        amt = parse_rub_amount(r[4])
        gs_sal_sum += amt
        sal_rows.append((
            family_id, parse_dt(r[0]), str(r[1]).strip(),
            str(r[2]).strip(), str(r[3]).strip(), amt, str(r[5]).strip(),
        ))

    # 4. Накопления: журнал (I7:N1000) и цели (B7:G20)
    ws_sav = sheets_client.get_worksheet("Накопления")
    sav_logs = []
    logs_by_goal: dict[str, float] = {}
    gs_sav_log_sum = 0.0
    for r in ws_sav.get("I7:N1000"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (6 - len(r))
        if str(r[0]).strip().lower().startswith("итого"):
            continue
        goal_name = str(r[2]).strip()
        amt = parse_rub_amount(r[4])
        gs_sav_log_sum += amt
        logs_by_goal[goal_name.lower()] = logs_by_goal.get(goal_name.lower(), 0.0) + amt
        sav_logs.append((
            family_id, parse_dt(r[0]), str(r[1]).strip(),
            goal_name, str(r[3]).strip(), amt, str(r[5]).strip(),
        ))

    sav_goals = []
    for idx, r in enumerate(ws_sav.get("B7:G25"), start=1):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (6 - len(r))
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        total_acc = parse_rub_amount(r[3])
        logged = logs_by_goal.get(name.lower(), 0.0)
        init_amt = max(0.0, round(total_acc - logged, 2))
        status = str(r[5]).strip() or "Активна"
        sav_goals.append((
            family_id, name, str(r[1]).strip(), parse_rub_amount(r[2]),
            init_amt, str(r[4]).strip(), status, idx, status.lower() != "закрыта",
        ))

    # 5. Подписки (B7:J50)
    sub_rows = []
    ws_sub = sheets_client.get_worksheet("Подписки")
    for r in ws_sub.get("B7:J50"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (9 - len(r))
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        amt_period = parse_rub_amount(r[3])
        amt_month = parse_rub_amount(r[4]) or amt_period
        sub_rows.append((
            family_id, name, str(r[1]).strip(), str(r[2]).strip() or "Ежемесячно",
            amt_period or amt_month, amt_month, parse_int(r[5]) or 1,
            str(r[6]).strip(), str(r[7]).strip() or "Активна", str(r[8]).strip(),
        ))

    # 6. Рассрочки (B7:M50)
    loan_rows = []
    ws_loan = sheets_client.get_worksheet("Рассрочки")
    for r in ws_loan.get("B7:M50"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (12 - len(r))
        name = str(r[0]).strip()
        if name.lower().startswith("итого"):
            continue
        start_dt = parse_dt(r[2]) if str(r[2]).strip() else None
        loan_rows.append((
            family_id, name, str(r[1]).strip(), start_dt,
            parse_rub_amount(r[5]), parse_rub_amount(r[4]), parse_int(r[3]),
            parse_rub_amount(r[6]), parse_int(r[7]), parse_rub_amount(r[9]),
            parse_rub_amount(r[10]), str(r[11]).strip() or "Активна",
        ))

    # 7. Отпуск (B7:J50)
    vac_rows = []
    ws_vac = sheets_client.get_worksheet("Отпуск")
    for r in ws_vac.get("B7:J50"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (9 - len(r))
        if str(r[0]).strip().lower().startswith("итого"):
            continue
        vac_rows.append((
            family_id, str(r[0]).strip(), str(r[1]).strip(), str(r[2]).strip(),
            parse_int(r[3]), str(r[4]).strip(), parse_rub_amount(r[6]),
            str(r[7]).strip(), str(r[8]).strip(),
        ))

    # 8. Желаемые покупки (B7:K60)
    wish_rows = []
    ws_wish = sheets_client.get_worksheet("Желаемые покупки")
    for r in ws_wish.get("B7:K60"):
        if not r or not str(r[0]).strip():
            continue
        r = r + [""] * (10 - len(r))
        if str(r[0]).strip().lower().startswith("итого"):
            continue
        wish_rows.append((
            family_id, str(r[0]).strip(), str(r[1]).strip(),
            parse_rub_amount(r[2]), str(r[3]).strip(), parse_int(r[4]) or 1,
            parse_rub_amount(r[5]), str(r[6]).strip(), str(r[7]).strip(),
            str(r[8]).strip(), str(r[9]).strip(),
        ))

    # Записываем всё в PostgreSQL одной транзакцией
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            for tbl in (
                "expense_categories", "expenses", "salaries", "savings_goals",
                "savings_logs", "subscriptions", "loans", "vacations", "wishes",
            ):
                cur.execute(f"DELETE FROM {tbl} WHERE family_id = %s", (family_id,))

            cur.executemany(
                "INSERT INTO expense_categories (family_id, name, sort_order) VALUES (%s, %s, %s)",
                [(family_id, c, i) for i, c in enumerate(categories, start=1)],
            )
            cur.executemany(
                """INSERT INTO expenses
                   (family_id, expense_date, category, description, amount, payment_method, note, is_archived)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                exp_rows,
            )
            cur.executemany(
                """INSERT INTO salaries
                   (family_id, salary_date, month_label, recipient, category, amount, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                sal_rows,
            )
            cur.executemany(
                """INSERT INTO savings_goals
                   (family_id, name, goal_type, monthly_plan, initial_amount, contributor, status, sort_order, is_active)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                sav_goals,
            )
            cur.executemany(
                """INSERT INTO savings_logs
                   (family_id, log_date, month_label, goal_name, contributor, amount, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                sav_logs,
            )
            cur.executemany(
                """INSERT INTO subscriptions
                   (family_id, name, category, period, amount, monthly_amount, pay_day, payment_method, status, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                sub_rows,
            )
            cur.executemany(
                """INSERT INTO loans
                   (family_id, name, bank, start_date, total_amount, rate, total_months,
                    monthly_payment, paid_months, early_repaid, debt_left, status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                loan_rows,
            )
            cur.executemany(
                """INSERT INTO vacations
                   (family_id, member, month_label, dates_text, days, plan, budget, status, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                vac_rows,
            )
            cur.executemany(
                """INSERT INTO wishes
                   (family_id, item_name, initiator, total_amount, buy_type, months,
                    monthly_payment, user1_status, user2_status, overall_status, note)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                wish_rows,
            )
        conn.commit()

        # Сверка итогов
        with conn.cursor() as cur:
            pg_exp_cnt, pg_exp_sum = cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM expenses WHERE family_id = %s", (family_id,)
            ).fetchone()
            pg_sal_cnt, pg_sal_sum = cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM salaries WHERE family_id = %s", (family_id,)
            ).fetchone()
            pg_sav_cnt, pg_sav_sum = cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM savings_logs WHERE family_id = %s", (family_id,)
            ).fetchone()
            counts = {
                t: cur.execute(f"SELECT COUNT(*) FROM {t} WHERE family_id = %s", (family_id,)).fetchone()[0]
                for t in ("expense_categories", "savings_goals", "subscriptions", "loans", "vacations", "wishes")
            }

    print("\n=== СВЕРКА: GOOGLE SHEETS vs POSTGRESQL ===")
    print(f"Траты + Архив : GS {len(exp_rows)} шт. ({gs_exp_sum:,.2f} ₽) | PG {pg_exp_cnt} шт. ({float(pg_exp_sum):,.2f} ₽)")
    print(f"Зарплата      : GS {len(sal_rows)} шт. ({gs_sal_sum:,.2f} ₽) | PG {pg_sal_cnt} шт. ({float(pg_sal_sum):,.2f} ₽)")
    print(f"Накопления    : GS {len(sav_logs)} шт. ({gs_sav_log_sum:,.2f} ₽) | PG {pg_sav_cnt} шт. ({float(pg_sav_sum):,.2f} ₽)")
    print(f"Справочники   : {counts}")
    assert abs(gs_exp_sum - float(pg_exp_sum)) < 0.01, "Mismatch in expenses sum!"
    assert abs(gs_sal_sum - float(pg_sal_sum)) < 0.01, "Mismatch in salaries sum!"
    assert abs(gs_sav_log_sum - float(pg_sav_sum)) < 0.01, "Mismatch in savings sum!"
    print("✅ ВСЕ СУММЫ СОВПАЛИ ДО КОПЕЙКИ!")


if __name__ == "__main__":
    run_migration()
