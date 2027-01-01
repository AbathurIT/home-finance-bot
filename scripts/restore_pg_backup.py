import json
import os
import sys
import psycopg
from dotenv import load_dotenv

load_dotenv("/opt/domusflow/.env")


def restore(json_path: str):
    data = json.load(open(json_path, "r", encoding="utf-8"))
    tables = data.get("tables") or {}
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            for tbl, rows in tables.items():
                cur.execute(f'TRUNCATE TABLE "{tbl}" RESTART IDENTITY CASCADE')
                if not rows:
                    continue
                cols = list(rows[0].keys())
                col_sql = ", ".join(f'"{c}"' for c in cols)
                ph_sql = ", ".join(["%s"] * len(cols))
                vals = [[r.get(c) for c in cols] for r in rows]
                cur.executemany(f'INSERT INTO "{tbl}" ({col_sql}) VALUES ({ph_sql})', vals)
                if "id" in cols:
                    cur.execute(
                        f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM \"{tbl}\"), 1))"
                    )
        conn.commit()
    print(f"✅ Restored {len(tables)} PostgreSQL tables from {json_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: venv/bin/python scripts/restore_pg_backup.py /path/to/postgres_backup.json")
        sys.exit(1)
    restore(sys.argv[1])
