import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS expense_categories (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (family_id, name)
);

CREATE TABLE IF NOT EXISTS expenses (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    expense_date DATE NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    payment_method TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_expenses_family_date
    ON expenses (family_id, expense_date DESC);

CREATE TABLE IF NOT EXISTS salaries (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    salary_date DATE NOT NULL,
    month_label TEXT NOT NULL DEFAULT '',
    recipient TEXT NOT NULL,
    category TEXT NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_salaries_family_date
    ON salaries (family_id, salary_date DESC);

CREATE TABLE IF NOT EXISTS savings_goals (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL,
    target_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
    initial_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (family_id, name)
);

CREATE TABLE IF NOT EXISTS savings_logs (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    log_date DATE NOT NULL,
    month_label TEXT NOT NULL DEFAULT '',
    goal_name TEXT NOT NULL,
    contributor TEXT NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_savings_logs_family_date
    ON savings_logs (family_id, log_date DESC);

CREATE TABLE IF NOT EXISTS subscriptions (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL DEFAULT 'Ежемесячно',
    amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
    pay_day INTEGER NOT NULL,
    payment_method TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Активна',
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS loans (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL,
    bank TEXT NOT NULL DEFAULT '',
    start_date DATE,
    total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
    rate NUMERIC(6, 2) NOT NULL DEFAULT 0,
    total_months INTEGER NOT NULL DEFAULT 0,
    monthly_payment NUMERIC(12, 2) NOT NULL DEFAULT 0,
    paid_months INTEGER NOT NULL DEFAULT 0,
    early_repaid NUMERIC(12, 2) NOT NULL DEFAULT 0,
    debt_left NUMERIC(12, 2) NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Активна'
);

CREATE TABLE IF NOT EXISTS vacations (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    member TEXT NOT NULL,
    month_label TEXT NOT NULL DEFAULT '',
    dates_text TEXT NOT NULL DEFAULT '',
    days INTEGER NOT NULL DEFAULT 0,
    plan TEXT NOT NULL DEFAULT '',
    budget NUMERIC(12, 2) NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS wishes (
    id SERIAL PRIMARY KEY,
    family_id INTEGER NOT NULL DEFAULT 1,
    item_name TEXT NOT NULL,
    initiator TEXT NOT NULL,
    total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
    buy_type TEXT NOT NULL DEFAULT '',
    months INTEGER NOT NULL DEFAULT 1,
    monthly_payment NUMERIC(12, 2) NOT NULL DEFAULT 0,
    user1_status TEXT NOT NULL DEFAULT '',
    user2_status TEXT NOT NULL DEFAULT '',
    overall_status TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def init_pg_schema(dsn: str | None = None):
    dsn = dsn or os.environ["DATABASE_URL"]
    with psycopg.connect(dsn) as conn:
        conn.execute(SCHEMA_SQL)
        conn.commit()


if __name__ == "__main__":
    init_pg_schema()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
            ).fetchall()
        ]
    print(f"✅ PostgreSQL schema ready ({len(tables)} tables): {', '.join(tables)}")
