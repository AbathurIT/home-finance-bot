import calendar
from datetime import date, timedelta
from db.pg_ledger import PostgresLedger, fmt_rub_str, HEALTH_CAT_KEYWORDS

MONTHS_RU_NOM = {
    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
    5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
}


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start, end


def _get_expenses_by_category(self: PostgresLedger) -> dict[str, float]:
    today = date.today()
    s, e = _month_bounds(today.year, today.month)
    with self.pool.connection() as conn:
        rows = conn.execute(
            """SELECT category, SUM(amount) FROM expenses
               WHERE family_id = %s AND expense_date >= %s AND expense_date < %s
               GROUP BY category ORDER BY SUM(amount) DESC""",
            (self.family_id, s, e),
        ).fetchall()
    return {r[0]: float(r[1]) for r in rows}


def _get_budget_summary(self: PostgresLedger) -> dict:
    today = date.today()
    ms, me = _month_bounds(today.year, today.month)
    ys, ye = date(today.year, 1, 1), date(today.year + 1, 1, 1)

    with self.pool.connection() as conn:
        m_exp, m_cnt = conn.execute(
            "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM expenses WHERE family_id = %s AND expense_date >= %s AND expense_date < %s",
            (self.family_id, ms, me),
        ).fetchone()
        y_exp = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE family_id = %s AND expense_date >= %s AND expense_date < %s",
            (self.family_id, ys, ye),
        ).fetchone()[0]
        m_inc = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM salaries WHERE family_id = %s AND salary_date >= %s AND salary_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0]
        y_inc = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM salaries WHERE family_id = %s AND salary_date >= %s AND salary_date < %s",
            (self.family_id, ys, ye),
        ).fetchone()[0]
        subs_m = conn.execute(
            "SELECT COALESCE(SUM(monthly_amount), 0) FROM subscriptions WHERE family_id = %s AND LOWER(status) = 'активна'",
            (self.family_id,),
        ).fetchone()[0]
        loans_m = conn.execute(
            "SELECT COALESCE(SUM(monthly_payment), 0) FROM loans WHERE family_id = %s AND LOWER(status) = 'активна'",
            (self.family_id,),
        ).fetchone()[0]
        sav_m = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM savings_logs WHERE family_id = %s AND log_date >= %s AND log_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0]

        goals = conn.execute(
            """SELECT g.name, g.goal_type, g.monthly_plan,
                      g.initial_amount + COALESCE(SUM(l.amount), 0) AS total_acc,
                      g.contributor, g.status
               FROM savings_goals g
               LEFT JOIN savings_logs l
                 ON l.family_id = g.family_id AND LOWER(l.goal_name) = LOWER(g.name)
               WHERE g.family_id = %s AND g.is_active = TRUE
               GROUP BY g.id ORDER BY g.sort_order, g.id""",
            (self.family_id,),
        ).fetchall()

    m_exp_f, y_exp_f = float(m_exp), float(y_exp)
    m_inc_f, y_inc_f = float(m_inc), float(y_inc)
    subs_f, loans_f, sav_f = float(subs_m), float(loans_m), float(sav_m)

    total_monthly_out = m_exp_f + subs_f + loans_f + sav_f
    free_bal = m_inc_f - total_monthly_out
    m_avg = (m_exp_f / m_cnt) if m_cnt else 0.0

    def _share(part: float) -> str:
        return f"{round(part / total_monthly_out * 100)}%" if total_monthly_out > 0 else "0%"

    breakdown = [
        {"name": "Повседневные траты", "monthly": fmt_rub_str(m_exp_f), "yearly": fmt_rub_str(y_exp_f), "share": _share(m_exp_f)},
        {"name": "Подписки и сервисы", "monthly": fmt_rub_str(subs_f), "yearly": fmt_rub_str(subs_f * 12), "share": _share(subs_f)},
        {"name": "Кредиты и рассрочки", "monthly": fmt_rub_str(loans_f), "yearly": fmt_rub_str(loans_f * 12), "share": _share(loans_f)},
        {"name": "Накопления", "monthly": fmt_rub_str(sav_f), "yearly": fmt_rub_str(sav_f * 12), "share": _share(sav_f)},
    ]

    savings = []
    for name, gtype, mplan, acc, contrib, status in goals:
        savings.append({
            "name": name,
            "cols": [
                ("Тип", gtype),
                ("План/мес", fmt_rub_str(mplan)),
                ("Накоплено", fmt_rub_str(acc)),
                ("Кто вносит", contrib),
                ("Статус", status),
            ],
        })

    return {
        "monthly_expenses": fmt_rub_str(total_monthly_out),
        "yearly_expenses": fmt_rub_str(y_exp_f),
        "monthly_income": fmt_rub_str(m_inc_f),
        "yearly_income": fmt_rub_str(y_inc_f),
        "free_balance": fmt_rub_str(free_bal),
        "breakdown": breakdown,
        "cur_month_spent": fmt_rub_str(m_exp_f),
        "cur_month_avg": fmt_rub_str(m_avg),
        "cur_month_count": str(m_cnt),
        "savings": savings,
    }


def _get_daily_budget_allowance(self: PostgresLedger) -> dict:
    today = date.today()
    ms, me = _month_bounds(today.year, today.month)
    py, pm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    pms, pme = _month_bounds(py, pm)

    with self.pool.connection() as conn:
        cur_inc = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM salaries WHERE family_id = %s AND salary_date >= %s AND salary_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0])
        prev_inc = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM salaries WHERE family_id = %s AND salary_date >= %s AND salary_date < %s",
            (self.family_id, pms, pme),
        ).fetchone()[0])
        subs_total = float(conn.execute(
            "SELECT COALESCE(SUM(monthly_amount), 0) FROM subscriptions WHERE family_id = %s AND LOWER(status) = 'активна'",
            (self.family_id,),
        ).fetchone()[0])
        loans_total = float(conn.execute(
            "SELECT COALESCE(SUM(monthly_payment), 0) FROM loans WHERE family_id = %s AND LOWER(status) = 'активна'",
            (self.family_id,),
        ).fetchone()[0])
        savings_total = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM savings_logs WHERE family_id = %s AND log_date >= %s AND log_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0])
        spent_total = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE family_id = %s AND expense_date >= %s AND expense_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0])

    if cur_inc > 0:
        income_used, income_note = cur_inc, "факт за текущий месяц"
    elif prev_inc > 0:
        income_used, income_note = prev_inc, f"ориентир по {MONTHS_RU_NOM[pm].lower()}"
    else:
        income_used, income_note = 0.0, "доходы не внесены"

    days_in_month = calendar.monthrange(today.year, today.month)[1]
    days_left = days_in_month - today.day + 1
    initial_pool = income_used - subs_total - loans_total - savings_total
    remaining_pool = initial_pool - spent_total

    return {
        "month_name": MONTHS_RU_NOM[today.month],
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
        "daily_allowance": max(0.0, remaining_pool / days_left),
        "initial_daily": max(0.0, initial_pool / days_in_month),
        "actual_daily_pace": spent_total / max(1, today.day),
    }


def _get_weekly_expenses_summary(self: PostgresLedger) -> dict:
    today = date.today()
    week_start = today - timedelta(days=6)
    with self.pool.connection() as conn:
        rows = conn.execute(
            """SELECT expense_date, category, description, amount FROM expenses
               WHERE family_id = %s AND expense_date >= %s AND expense_date <= %s""",
            (self.family_id, week_start, today),
        ).fetchall()
    total = 0.0
    by_cat: dict[str, float] = {}
    items = []
    for dt, cat, desc, amt in rows:
        a = float(amt)
        if a <= 0:
            continue
        total += a
        by_cat[cat] = by_cat.get(cat, 0.0) + a
        items.append((desc or cat, a, dt.strftime("%d.%m.%Y")))
    by_cat = dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True))
    items.sort(key=lambda x: x[1], reverse=True)
    cnt = len(items)
    return {
        "start_str": week_start.strftime("%d.%m"),
        "end_str": today.strftime("%d.%m.%Y"),
        "total": total, "count": cnt, "avg": (total / cnt) if cnt else 0.0,
        "by_category": by_cat, "top_items": items[:3],
    }


def _get_monthly_expenses_summary(self: PostgresLedger, year: int | None = None, month: int | None = None) -> dict:
    today = date.today()
    year = int(year or today.year)
    month = int(month or today.month)
    ms, me = _month_bounds(year, month)
    py, pm = (year - 1, 12) if month == 1 else (year, month - 1)
    pms, pme = _month_bounds(py, pm)

    with self.pool.connection() as conn:
        rows = conn.execute(
            """SELECT expense_date, category, description, amount FROM expenses
               WHERE family_id = %s AND expense_date >= %s AND expense_date < %s""",
            (self.family_id, ms, me),
        ).fetchall()
        prev_total = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE family_id = %s AND expense_date >= %s AND expense_date < %s",
            (self.family_id, pms, pme),
        ).fetchone()[0])
        income_total = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM salaries WHERE family_id = %s AND salary_date >= %s AND salary_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0])
        savings_total = float(conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM savings_logs WHERE family_id = %s AND log_date >= %s AND log_date < %s",
            (self.family_id, ms, me),
        ).fetchone()[0])

    total = 0.0
    by_cat: dict[str, float] = {}
    items = []
    for dt, cat, desc, amt in rows:
        a = float(amt)
        if a <= 0:
            continue
        total += a
        by_cat[cat] = by_cat.get(cat, 0.0) + a
        items.append((desc or cat, a, dt.strftime("%d.%m.%Y")))
    by_cat = dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True))
    items.sort(key=lambda x: x[1], reverse=True)
    cnt = len(items)
    return {
        "year": year, "month": month,
        "month_name": MONTHS_RU_NOM[month],
        "month_label": f"{MONTHS_RU_NOM[month]} {year}",
        "prev_month_name": MONTHS_RU_NOM[pm],
        "total": total, "count": cnt, "avg": (total / cnt) if cnt else 0.0,
        "cur_count": cnt, "arch_count": 0,
        "prev_total": prev_total, "income_total": income_total,
        "savings_total": savings_total, "by_category": by_cat,
        "top_items": items[:5], "source_note": "PostgreSQL",
    }


def _search_expenses(self: PostgresLedger, query: str) -> dict:
    tokens = [t.lower() for t in (query or "").strip().split() if t.strip()]
    if not tokens:
        return {"query": "", "count": 0, "total": 0.0, "cur_count": 0, "cur_total": 0.0, "arch_count": 0, "arch_total": 0.0, "items": []}
    with self.pool.connection() as conn:
        rows = conn.execute(
            """SELECT expense_date, category, description, amount, payment_method, note, is_archived
               FROM expenses WHERE family_id = %s ORDER BY expense_date DESC, id DESC""",
            (self.family_id,),
        ).fetchall()
    items = []
    cur_cnt = arch_cnt = 0
    cur_tot = arch_tot = 0.0
    for dt, cat, desc, amt, pay, note, is_arch in rows:
        d_str = dt.strftime("%d.%m.%Y")
        hay = f"{d_str} {cat} {desc} {pay} {note}".lower()
        if all(tok in hay for tok in tokens):
            a = float(amt)
            if is_arch:
                arch_cnt += 1
                arch_tot += a
            else:
                cur_cnt += 1
                cur_tot += a
            items.append({
                "date": d_str, "dt": dt, "category": cat, "desc": desc,
                "amount_num": a, "amount_str": fmt_rub_str(a),
                "payment": pay, "note": note,
                "source": "Архив" if is_arch else "Траты",
                "period": dt.strftime("%m.%Y") if is_arch else "",
            })
    return {
        "query": query.strip(), "count": len(items), "total": cur_tot + arch_tot,
        "cur_count": cur_cnt, "cur_total": cur_tot,
        "arch_count": arch_cnt, "arch_total": arch_tot, "items": items,
    }


def _get_health_expenses_by_year(self: PostgresLedger, target_year: int) -> dict:
    with self.pool.connection() as conn:
        rows = conn.execute(
            """SELECT expense_date, category, description, amount, payment_method, note, is_archived
               FROM expenses WHERE family_id = %s ORDER BY expense_date ASC""",
            (self.family_id,),
        ).fetchall()
    avail_years = set()
    items = []
    by_cat: dict[str, float] = {}
    by_month: dict[int, float] = {}
    cur_cnt = arch_cnt = 0
    cur_tot = arch_tot = 0.0
    for dt, cat, desc, amt, pay, note, is_arch in rows:
        c_low, n_low = cat.lower(), (note or "").lower()
        if not (any(k in c_low for k in HEALTH_CAT_KEYWORDS) or ("из раздела лекарства" in n_low)):
            continue
        avail_years.add(dt.year)
        if dt.year != int(target_year):
            continue
        a = float(amt)
        if is_arch:
            arch_cnt += 1
            arch_tot += a
        else:
            cur_cnt += 1
            cur_tot += a
        by_cat[cat] = by_cat.get(cat, 0.0) + a
        by_month[dt.month] = by_month.get(dt.month, 0.0) + a
        items.append({
            "date": dt.strftime("%d.%m.%Y"), "dt": dt, "category": cat, "desc": desc,
            "amount_num": a, "payment": pay, "note": note,
            "source": "Архив" if is_arch else "Траты",
        })
    return {
        "year": int(target_year), "count": len(items), "total": cur_tot + arch_tot,
        "cur_count": cur_cnt, "cur_total": cur_tot,
        "arch_count": arch_cnt, "arch_total": arch_tot,
        "by_category": dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True)),
        "by_month": dict(sorted(by_month.items(), key=lambda x: x[0])),
        "items": items, "available_years": sorted(avail_years, reverse=True),
    }


PostgresLedger.get_expenses_by_category = _get_expenses_by_category
PostgresLedger.get_budget_summary = _get_budget_summary
PostgresLedger.get_daily_budget_allowance = _get_daily_budget_allowance
PostgresLedger.get_weekly_expenses_summary = _get_weekly_expenses_summary
PostgresLedger.get_monthly_expenses_summary = _get_monthly_expenses_summary
PostgresLedger.search_expenses = _search_expenses
PostgresLedger.get_health_expenses_by_year = _get_health_expenses_by_year
