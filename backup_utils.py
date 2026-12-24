import asyncio
import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
from config import DATA_DIR
_D = DATA_DIR if os.path.isabs(DATA_DIR) else os.path.join(BASE_DIR, DATA_DIR)
os.makedirs(_D, exist_ok=True)
DB_PATH = os.path.join(_D, "bot_data.db")
STATE_PATH = os.path.join(_D, ".backup_state.json")
SERVICE_PATH = "/etc/systemd/system/home_finance_bot.service"

TRACKED_EXTS = (".py", ".env", ".json", ".txt", ".md")
EXCLUDE_NAMES = {".backup_state.json", "bot_data.db"}


def _iter_project_files() -> list[tuple[str, str]]:
    """Возвращает список (абсолютный_путь, относительный_путь_в_архиве) для всех файлов кода и конфигов."""
    files: list[tuple[str, str]] = []

    for fname in sorted(os.listdir(BASE_DIR)):
        if fname in EXCLUDE_NAMES or fname.startswith("bot_data"):
            continue
        full_p = os.path.join(BASE_DIR, fname)
        if os.path.isfile(full_p) and (fname == ".env" or fname.endswith(TRACKED_EXTS)):
            files.append((full_p, fname))

    handlers_dir = os.path.join(BASE_DIR, "handlers")
    if os.path.isdir(handlers_dir):
        for fname in sorted(os.listdir(handlers_dir)):
            full_p = os.path.join(handlers_dir, fname)
            if os.path.isfile(full_p) and fname.endswith(".py"):
                files.append((full_p, os.path.join("handlers", fname)))

    if os.path.isfile(SERVICE_PATH):
        files.append((SERVICE_PATH, "home_finance_bot.service"))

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
    fd, snap_path = tempfile.mkstemp(prefix="bot_db_snap_", suffix=".db")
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


def _build_full_zip_sync() -> str:
    files = _iter_project_files()
    db_snap = _create_clean_db_snapshot()

    fd, zip_path = tempfile.mkstemp(prefix="home_finance_full_", suffix=".zip")
    os.close(fd)
    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for full_p, rel_p in files:
                zf.write(full_p, arcname=rel_p)
            if db_snap and os.path.exists(db_snap):
                zf.write(db_snap, arcname="bot_data.db")
    finally:
        if db_snap and os.path.exists(db_snap):
            os.remove(db_snap)

    return zip_path


def _prepare_daily_backup_sync(today_iso: str) -> dict:
    state = _load_state()
    if state.get("last_checked_date") == today_iso:
        return {"action": "none"}

    files = _iter_project_files()
    cfg_hash = _compute_config_hash(files)

    db_snap = _create_clean_db_snapshot()
    db_hash = _sha256_file(db_snap) if db_snap else ""

    prev_cfg = state.get("cfg_hash")
    prev_db = state.get("db_hash")

    cfg_changed = (cfg_hash != prev_cfg)
    db_changed = (db_hash != prev_db) and bool(db_hash)

    new_state = {
        "last_checked_date": today_iso,
        "cfg_hash": cfg_hash,
        "db_hash": db_hash,
        "updated_at": datetime.now().isoformat(),
    }

    if not cfg_changed and not db_changed:
        if db_snap and os.path.exists(db_snap):
            os.remove(db_snap)
        _save_state(new_state)
        return {"action": "none"}

    if cfg_changed:
        if db_snap and os.path.exists(db_snap):
            os.remove(db_snap)
        zip_path = _build_full_zip_sync()
        _save_state(new_state)
        return {
            "action": "full",
            "file_path": zip_path,
            "filename": f"home_finance_full_{today_iso}.zip",
            "reason": "изменены конфигурация/код" + (" и база данных" if db_changed else ""),
        }

    # Изменилась только база данных
    _save_state(new_state)
    return {
        "action": "db",
        "file_path": db_snap,
        "filename": f"bot_data_{today_iso}.db",
        "reason": "обновлена база данных за сутки",
    }


async def build_full_backup_archive() -> tuple[str, str]:
    zip_path = await asyncio.to_thread(_build_full_zip_sync)
    filename = f"home_finance_full_{datetime.now().strftime('%Y-%m-%d_%H-%M')}.zip"
    return zip_path, filename


async def prepare_daily_backup(today_iso: str) -> dict:
    return await asyncio.to_thread(_prepare_daily_backup_sync, today_iso)
