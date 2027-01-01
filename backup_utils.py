import asyncio
import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime
from decimal import Decimal

import psycopg
from dotenv import load_dotenv

try:
    import pyzipper
except ImportError:
    pyzipper = None

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bot_data.db")
STATE_PATH = os.path.join(BASE_DIR, ".backup_state.json")
SERVICE_PATH = "/etc/systemd/system/domusflow.service"

TRACKED_EXTS = (".py", ".env", ".json", ".txt", ".md", ".yml")
EXCLUDE_NAMES = {".backup_state.json", "bot_data.db"}
TRACKED_DIRS = ("handlers", "db", "scripts")


def _get_backup_password() -> bytes | None:
    pwd = os.getenv("BACKUP_PASSWORD", "").strip()
    return pwd.encode("utf-8") if pwd else None


def _write_zip(zip_path: str, items: list[tuple[str, str]]) -> bool:
    """Создаёт ZIP-архив. При наличии BACKUP_PASSWORD и pyzipper шифрует в AES-256."""
    pwd = _get_backup_password()
    if pwd and pyzipper is not None:
        with pyzipper.AESZipFile(
            zip_path,
            "w",
            compression=pyzipper.ZIP_DEFLATED,
            encryption=pyzipper.WZ_AES,
        ) as zf:
            zf.setpassword(pwd)
            for full_p, rel_p in items:
                zf.write(full_p, arcname=rel_p)
        return True

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for full_p, rel_p in items:
            zf.write(full_p, arcname=rel_p)
    return False


def _iter_project_files() -> list[tuple[str, str]]:
    files: list[tuple[str, str]] = []

    for fname in sorted(os.listdir(BASE_DIR)):
        if fname in EXCLUDE_NAMES or fname.startswith("bot_data"):
            continue
        full_p = os.path.join(BASE_DIR, fname)
        if os.path.isfile(full_p) and (fname == ".env" or fname.endswith(TRACKED_EXTS)):
            files.append((full_p, fname))

    for sub in TRACKED_DIRS:
        sub_dir = os.path.join(BASE_DIR, sub)
        if os.path.isdir(sub_dir):
            for fname in sorted(os.listdir(sub_dir)):
                full_p = os.path.join(sub_dir, fname)
                if os.path.isfile(full_p) and fname.endswith(".py"):
                    files.append((full_p, os.path.join(sub, fname)))

    if os.path.isfile(SERVICE_PATH):
        files.append((SERVICE_PATH, os.path.basename(SERVICE_PATH)))

    return files


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _compute_config_hash(files: list[tuple[str, str]]) -> str:
    h = hashlib.sha256()
    for full_p, rel_p in files:
        h.update(rel_p.encode("utf-8"))
        h.update(_sha256_file(full_p).encode("utf-8"))
    return h.hexdigest()


def _create_clean_db_snapshot() -> str | None:
    if not os.path.exists(DB_PATH):
        return None
    fd, snap_path = tempfile.mkstemp(prefix="domusflow_db_snap_", suffix=".db")
    os.close(fd)
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(snap_path)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    return snap_path


def _json_default(obj):
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


def _create_pg_snapshot() -> str | None:
    """Детерминированный JSON-дамп всех таблиц PostgreSQL (без pg_dump и прав на Docker)."""
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        return None
    fd, snap_path = tempfile.mkstemp(prefix="domusflow_pg_snap_", suffix=".json")
    os.close(fd)
    try:
        dump: dict[str, list[dict]] = {}
        with psycopg.connect(dsn, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                tables = [
                    r[0]
                    for r in cur.execute(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
                    ).fetchall()
                ]
                for tbl in tables:
                    cur.execute(f'SELECT * FROM "{tbl}" ORDER BY 1')
                    cols = [d.name for d in cur.description]
                    dump[tbl] = [dict(zip(cols, row)) for row in cur.fetchall()]
        with open(snap_path, "w", encoding="utf-8") as f:
            json.dump({"tables": dump}, f, ensure_ascii=False, sort_keys=True, indent=2, default=_json_default)
        return snap_path
    except Exception:
        if os.path.exists(snap_path):
            os.remove(snap_path)
        return None


def _load_state() -> dict:
    if not os.path.exists(STATE_PATH):
        return {}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(state: dict):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _cleanup_paths(*paths: str | None):
    for p in paths:
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def _build_full_zip_sync() -> tuple[str, bool]:
    files = _iter_project_files()
    db_snap = _create_clean_db_snapshot()
    pg_snap = _create_pg_snapshot()

    fd, zip_path = tempfile.mkstemp(prefix="domusflow_full_", suffix=".zip")
    os.close(fd)
    try:
        items = list(files)
        if db_snap and os.path.exists(db_snap):
            items.append((db_snap, "bot_data.db"))
        if pg_snap and os.path.exists(pg_snap):
            items.append((pg_snap, "postgres_backup.json"))
        encrypted = _write_zip(zip_path, items)
    finally:
        _cleanup_paths(db_snap, pg_snap)
    return zip_path, encrypted


def _build_db_zip_sync(db_snap: str | None, pg_snap: str | None) -> tuple[str, bool]:
    fd, zip_path = tempfile.mkstemp(prefix="domusflow_db_", suffix=".zip")
    os.close(fd)
    try:
        items = []
        if db_snap and os.path.exists(db_snap):
            items.append((db_snap, "bot_data.db"))
        if pg_snap and os.path.exists(pg_snap):
            items.append((pg_snap, "postgres_backup.json"))
        encrypted = _write_zip(zip_path, items)
    finally:
        _cleanup_paths(db_snap, pg_snap)
    return zip_path, encrypted


def _prepare_daily_backup_sync(today_iso: str) -> dict:
    state = _load_state()
    if state.get("last_checked_date") == today_iso:
        return {"action": "none"}

    files = _iter_project_files()
    cfg_hash = _compute_config_hash(files)

    db_snap = _create_clean_db_snapshot()
    pg_snap = _create_pg_snapshot()
    db_hash = _sha256_file(db_snap) if db_snap else ""
    pg_hash = _sha256_file(pg_snap) if pg_snap else ""

    cfg_changed = (cfg_hash != state.get("cfg_hash"))
    sqlite_changed = (db_hash != state.get("db_hash")) and bool(db_hash)
    pg_changed = (pg_hash != state.get("pg_hash")) and bool(pg_hash)
    any_db_changed = sqlite_changed or pg_changed

    new_state = {
        "last_checked_date": today_iso,
        "cfg_hash": cfg_hash,
        "db_hash": db_hash,
        "pg_hash": pg_hash,
        "updated_at": datetime.now().isoformat(),
    }

    if not cfg_changed and not any_db_changed:
        _cleanup_paths(db_snap, pg_snap)
        _save_state(new_state)
        return {"action": "none"}

    if cfg_changed:
        _cleanup_paths(db_snap, pg_snap)
        zip_path, encrypted = _build_full_zip_sync()
        _save_state(new_state)
        enc_note = " 🔒 AES-256" if encrypted else ""
        return {
            "action": "full",
            "file_path": zip_path,
            "filename": f"domusflow_full_{today_iso}.zip",
            "reason": ("изменены конфигурация/код" + (" и базы данных" if any_db_changed else "")) + enc_note,
        }

    zip_path, encrypted = _build_db_zip_sync(db_snap, pg_snap)
    _save_state(new_state)
    enc_note = " 🔒 AES-256" if encrypted else ""
    which = []
    if pg_changed:
        which.append("PostgreSQL")
    if sqlite_changed:
        which.append("SQLite")
    return {
        "action": "db",
        "file_path": zip_path,
        "filename": f"domusflow_db_{today_iso}.zip",
        "reason": f"обновлены данные ({', '.join(which)}) за сутки" + enc_note,
    }


async def build_full_backup_archive() -> tuple[str, str]:
    zip_path, _ = await asyncio.to_thread(_build_full_zip_sync)
    filename = f"domusflow_full_{datetime.now().strftime('%Y-%m-%d_%H-%M')}.zip"
    return zip_path, filename


async def prepare_daily_backup(today_iso: str) -> dict:
    return await asyncio.to_thread(_prepare_daily_backup_sync, today_iso)
