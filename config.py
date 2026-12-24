import os
import re
from urllib.parse import urlparse, parse_qs
from dotenv import load_dotenv

load_dotenv()


def _extract_spreadsheet_id(raw: str) -> str:
    val = (raw or "").strip()
    m = re.search(r"/d/([a-zA-Z0-9-_]+)", val)
    return m.group(1) if m else val


def _extract_calendar_id(raw: str) -> str:
    val = (raw or "").strip()
    if val.startswith("http") and "src=" in val:
        qs = parse_qs(urlparse(val).query)
        if qs.get("src"):
            return qs["src"][0].strip()
    return val


def _parse_int_set(raw: str) -> set[int]:
    out: set[int] = set()
    for part in (raw or "").split(","):
        p = part.strip()
        if p.isdigit() and int(p) > 0:
            out.add(int(p))
    return out


def _parse_members(raw: str) -> dict[int, str]:
    members: dict[int, str] = {}
    for chunk in (raw or "").split(","):
        if ":" not in chunk:
            continue
        uid_s, name = chunk.split(":", 1)
        uid_s = uid_s.strip()
        if uid_s.isdigit() and int(uid_s) > 0:
            members[int(uid_s)] = name.strip() or f"User {uid_s}"
    return members


def _parse_profiles(raw: str) -> list[tuple[str, str]]:
    profiles: list[tuple[str, str]] = []
    for chunk in (raw or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" in chunk:
            name, icon = chunk.split(":", 1)
            name, icon = name.strip(), icon.strip() or "👤"
        else:
            name, icon = chunk, "👤"
        if name:
            profiles.append((name, icon))
    return profiles


def _parse_credit_cards(raw: str) -> list[tuple[str, float]]:
    cards: list[tuple[str, float]] = []
    for chunk in (raw or "").split(","):
        if ":" not in chunk:
            continue
        name, limit_s = chunk.rsplit(":", 1)
        name = name.strip()
        limit_clean = limit_s.strip().replace(" ", "").replace(",", ".")
        try:
            limit_val = float(limit_clean)
        except ValueError:
            continue
        if name and limit_val > 0:
            cards.append((name, limit_val))
    return cards


# === БАЗОВЫЕ НАСТРОЙКИ ===
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
SPREADSHEET_ID = _extract_spreadsheet_id(os.getenv("SPREADSHEET_ID", ""))
GOOGLE_CALENDAR_ID = _extract_calendar_id(os.getenv("GOOGLE_CALENDAR_ID", ""))
GOOGLE_CREDENTIALS_FILE = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json").strip()

TIMEZONE = os.getenv("TIMEZONE", "Europe/Moscow").strip()
BACKUP_HOUR = int(os.getenv("BACKUP_HOUR", "3") or 3)
APP_NAME = os.getenv("APP_NAME", "Home Finance Bot").strip()
DATA_DIR = os.getenv("DATA_DIR", ".").strip() or "."
os.makedirs(DATA_DIR, exist_ok=True)

# === ПОЛЬЗОВАТЕЛИ И АДМИНЫ ===
USERS = _parse_members(os.getenv("FAMILY_MEMBERS", ""))

# Обратная совместимость со старым форматом KOSTYA_ID / VIKA_ID в .env
_legacy_k = int(os.getenv("KOSTYA_ID", "0") or 0)
_legacy_v = int(os.getenv("VIKA_ID", "0") or 0)
if not USERS:
    if _legacy_k:
        USERS[_legacy_k] = "Участник 1"
    if _legacy_v:
        USERS[_legacy_v] = "Участник 2"

ADMIN_IDS = _parse_int_set(os.getenv("ADMIN_IDS", "") or os.getenv("ADMIN_ID", ""))
if not ADMIN_IDS:
    if _legacy_k:
        ADMIN_IDS.add(_legacy_k)
    elif USERS:
        ADMIN_IDS.add(next(iter(USERS.keys())))

ADMIN_ID = next(iter(sorted(ADMIN_IDS)), 0)
ALLOWED_USER_IDS = set(USERS.keys()) | ADMIN_IDS

# Псевдонимы для совместимости со старыми модулями
_user_ids_ordered = list(USERS.keys())
KOSTYA_ID = ADMIN_ID or (_user_ids_ordered[0] if len(_user_ids_ordered) > 0 else 0)
VIKA_ID = next((uid for uid in _user_ids_ordered if uid != KOSTYA_ID), 0)

# === ПРОФИЛИ СЕМЬИ И СТАРТОВЫЕ КРЕДИТКИ ===
FAMILY_PROFILES = _parse_profiles(os.getenv("FAMILY_PROFILES", "")) or [
    ("Общее", "👨‍👩‍👧"),
    ("Участник 1", "👨"),
    ("Участник 2", "👩"),
    ("Ребёнок", "👧"),
]

DEFAULT_CREDIT_CARDS = _parse_credit_cards(os.getenv("CREDIT_CARDS", "")) or [
    ("Кредитка 1", 100000.0),
    ("Кредитка 2", 200000.0),
]


def get_partners(sender_id: int) -> list[int]:
    """Возвращает ID всех остальных участников семьи (кроме отправителя)."""
    return [uid for uid in ALLOWED_USER_IDS if uid and uid != sender_id]


def get_user_recipients(owner_name: str | None = None) -> list[int]:
    """Определяет получателей уведомления по имени профиля ('Общее' -> всем, личное имя -> конкретному пользователю)."""
    clean = (owner_name or "").strip().lower()
    if not clean or clean in ("общее", "семья", "все"):
        return list(ALLOWED_USER_IDS)
    matched = [uid for uid, uname in USERS.items() if clean in uname.lower()]
    return matched if matched else list(ALLOWED_USER_IDS)
