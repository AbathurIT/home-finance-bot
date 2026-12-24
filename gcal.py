import os
from datetime import datetime, timedelta
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

from config import GOOGLE_CREDENTIALS_FILE, TIMEZONE, _extract_calendar_id

load_dotenv()

SCOPES = ["https://www.googleapis.com/auth/calendar"]


class GoogleCalendarClient:
    def __init__(self):
        creds = Credentials.from_service_account_file(
            GOOGLE_CREDENTIALS_FILE, scopes=SCOPES
        )
        self.service = build("calendar", "v3", credentials=creds, cache_discovery=False)

    @property
    def calendar_id(self) -> str:
        load_dotenv(override=True)
        cal_id = _extract_calendar_id(os.getenv("GOOGLE_CALENDAR_ID", ""))
        if not cal_id:
            raise RuntimeError("Не задан GOOGLE_CALENDAR_ID в файле .env")
        return cal_id

    def add_event(
        self,
        title: str,
        date_str: str,
        time_str: str | None = None,
        description: str = "",
    ) -> dict:
        dt_date = datetime.strptime(date_str, "%d.%m.%Y").date()

        if time_str:
            hh, mm = map(int, time_str.split(":"))
            start_dt = datetime(dt_date.year, dt_date.month, dt_date.day, hh, mm)
            end_dt = start_dt + timedelta(hours=1)
            body = {
                "summary": title,
                "description": description,
                "start": {"dateTime": start_dt.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": TIMEZONE},
                "end": {"dateTime": end_dt.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": TIMEZONE},
                "reminders": {
                    "useDefault": False,
                    "overrides": [
                        {"method": "popup", "minutes": 60},
                        {"method": "popup", "minutes": 10},
                    ],
                },
            }
        else:
            next_day = dt_date + timedelta(days=1)
            body = {
                "summary": title,
                "description": description,
                "start": {"date": dt_date.isoformat()},
                "end": {"date": next_day.isoformat()},
                "reminders": {
                    "useDefault": False,
                    "overrides": [{"method": "popup", "minutes": 540}],
                },
            }

        created = self.service.events().insert(
            calendarId=self.calendar_id,
            body=body,
        ).execute()

        return {
            "id": created.get("id", ""),
            "link": created.get("htmlLink", ""),
        }

    def get_upcoming_events(self, days_ahead: int = 14) -> list[dict]:
        now = datetime.now()
        time_min = now.strftime("%Y-%m-%dT00:00:00+03:00")
        time_max = (now + timedelta(days=days_ahead)).strftime("%Y-%m-%dT23:59:59+03:00")

        res = self.service.events().list(
            calendarId=self.calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy="startTime",
            maxResults=25,
        ).execute()

        events = []
        for item in res.get("items", []):
            start = item.get("start", {})
            if "dateTime" in start:
                raw_dt = start["dateTime"][:19]
                dt_obj = datetime.strptime(raw_dt, "%Y-%m-%dT%H:%M:%S")
                date_disp = dt_obj.strftime("%d.%m")
                time_disp = dt_obj.strftime("%H:%M")
                is_all_day = False
            elif "date" in start:
                dt_obj = datetime.strptime(start["date"], "%Y-%m-%d")
                date_disp = dt_obj.strftime("%d.%m")
                time_disp = "Весь день"
                is_all_day = True
            else:
                continue

            events.append({
                "id": item.get("id", ""),
                "title": item.get("summary", "(Без названия)").strip(),
                "dt": dt_obj,
                "date_disp": date_disp,
                "time_disp": time_disp,
                "is_all_day": is_all_day,
            })

        return events

    def delete_event(self, event_id: str) -> bool:
        if not event_id:
            return False
        try:
            self.service.events().delete(
                calendarId=self.calendar_id,
                eventId=event_id,
            ).execute()
            return True
        except Exception:
            return False


gcal_client = GoogleCalendarClient()


import calendar as _cal_mod
import hashlib as _hashlib
import re as _re
from datetime import date as _date

_RU_MONTH_GEN = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


def make_bday_key(event_id: str) -> str:
    return _hashlib.md5((event_id or "").encode("utf-8")).hexdigest()[:10]


def next_bday_occurrence(day: int, month: int, today: _date | None = None) -> _date:
    if today is None:
        today = _date.today()
    for y in (today.year, today.year + 1):
        try:
            cand = _date(y, month, day)
        except ValueError:
            cand = _date(y, 2, 28)
        if cand >= today:
            return cand
    return _date(today.year + 1, month, min(day, 28))


def _build_bday_event_body(
    name: str,
    day: int,
    month: int,
    birth_year: int | None = None,
    note: str = "",
) -> dict:
    today = _date.today()
    clean_name = name.strip()
    if day == 29 and month == 2:
        start_y = birth_year if (birth_year and _cal_mod.isleap(birth_year)) else 2024
        start_dt = _date(start_y, 2, 29)
        rrule = ["RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1"]
    else:
        start_y = birth_year if (birth_year and 1900 <= birth_year <= today.year) else today.year
        start_dt = _date(start_y, month, day)
        rrule = ["RRULE:FREQ=YEARLY"]

    end_dt = start_dt + timedelta(days=1)
    desc_lines = []
    if birth_year:
        desc_lines.append(f"Год рождения: {birth_year}")
    if note.strip():
        desc_lines.append(note.strip())
    desc_lines.append("Добавлено через Telegram-бот (постоянный повтор)")

    return {
        "summary": f"🎂 День рождения: {clean_name}",
        "description": "\n".join(desc_lines),
        "start": {"date": start_dt.isoformat()},
        "end": {"date": end_dt.isoformat()},
        "recurrence": rrule,
        "reminders": {
            "useDefault": False,
            "overrides": [
                {"method": "popup", "minutes": 4320},  # за 3 дня
                {"method": "popup", "minutes": 1440},  # за 1 день
            ],
        },
        "extendedProperties": {
            "private": {
                "source": "home_finance_bot",
                "type": "birthday",
                "bday_name": clean_name,
                "bday_day": str(day),
                "bday_month": str(month),
                "birth_year": str(birth_year) if birth_year else "",
            }
        },
    }


def _parse_bday_item(item: dict, today: _date | None = None) -> dict | None:
    if not item or item.get("status") == "cancelled":
        return None
    if today is None:
        today = _date.today()

    ext = (item.get("extendedProperties") or {}).get("private") or {}
    summary = (item.get("summary") or "").strip()
    desc = (item.get("description") or "").strip()
    recurrence = item.get("recurrence") or []
    is_yearly = any("FREQ=YEARLY" in str(r).upper() for r in recurrence)
    event_type = item.get("eventType") or ""

    is_bot_bday = (ext.get("type") == "birthday")
    is_native_bday = (event_type == "birthday")
    sum_low = summary.lower().replace("ё", "е")
    is_manual_bday = is_yearly and bool(
        "🎂" in summary
        or "день рождения" in sum_low
        or "днем рождения" in sum_low
        or _re.search(r"(?<![а-яa-z])др(?![а-яa-z])", sum_low)
    )
    if not (is_bot_bday or is_native_bday or is_manual_bday):
        return None

    start = item.get("start") or {}
    start_date_s = start.get("date") or (start.get("dateTime") or "")[:10]
    day = month = birth_year = None

    if is_bot_bday and ext.get("bday_day") and ext.get("bday_month"):
        try:
            day = int(ext["bday_day"])
            month = int(ext["bday_month"])
        except ValueError:
            day = month = None
        if ext.get("birth_year", "").isdigit():
            birth_year = int(ext["birth_year"])
    else:
        if start_date_s:
            try:
                sd = _date.fromisoformat(start_date_s)
                day, month = sd.day, sd.month
                if not is_bot_bday and is_native_bday and 1900 <= sd.year < today.year:
                    birth_year = sd.year
            except ValueError:
                pass
        m_by = _re.search(r"год\s+рождения\s*[:\-]?\s*(19\d{2}|20\d{2})", desc.lower())
        if m_by:
            birth_year = int(m_by.group(1))

    if not day or not month:
        return None

    if is_bot_bday and ext.get("bday_name"):
        clean_name = ext["bday_name"].strip()
    else:
        clean_name = _re.sub(r"🎂", "", summary)
        clean_name = _re.sub(
            r"^\s*(?:день\s+рождения|дн[её]м\s+рождения|др)\s*[:\-–—]?\s*",
            "",
            clean_name,
            flags=_re.IGNORECASE,
        ).strip() or summary

    next_dt = next_bday_occurrence(day, month, today)
    days_left = (next_dt - today).days
    turning_age = (next_dt.year - birth_year) if (birth_year and 1900 <= birth_year <= next_dt.year) else None
    event_id = item.get("id", "")

    return {
        "id": event_id,
        "bkey": make_bday_key(event_id),
        "name": clean_name,
        "day": day,
        "month": month,
        "date_short": f"{day} {_RU_MONTH_GEN.get(month, str(month))}",
        "date_num": f"{day:02d}.{month:02d}",
        "birth_year": birth_year,
        "next_date": next_dt,
        "next_date_iso": next_dt.isoformat(),
        "days_left": days_left,
        "turning_age": turning_age,
        "note": desc,
        "is_bot_bday": is_bot_bday,
    }


def _add_recurring_birthday(
    self,
    name: str,
    day: int,
    month: int,
    birth_year: int | None = None,
    note: str = "",
) -> dict:
    body = _build_bday_event_body(name, day, month, birth_year, note)
    created = self.service.events().insert(
        calendarId=self.calendar_id,
        body=body,
    ).execute()
    return _parse_bday_item(created) or {
        "id": created.get("id", ""),
        "bkey": make_bday_key(created.get("id", "")),
        "name": name.strip(),
        "day": day,
        "month": month,
    }


def _list_birthdays(self) -> list[dict]:
    today = _date.today()
    items = []
    page_token = None
    while True:
        res = self.service.events().list(
            calendarId=self.calendar_id,
            singleEvents=False,
            showDeleted=False,
            maxResults=2500,
            pageToken=page_token,
        ).execute()
        items.extend(res.get("items", []))
        page_token = res.get("nextPageToken")
        if not page_token:
            break

    parsed = []
    for item in items:
        b = _parse_bday_item(item, today)
        if b:
            parsed.append(b)
    parsed.sort(key=lambda x: (x["days_left"], x["name"].lower()))
    return parsed


def _get_birthday_by_id(self, event_id: str) -> dict | None:
    if not event_id:
        return None
    try:
        item = self.service.events().get(
            calendarId=self.calendar_id,
            eventId=event_id,
        ).execute()
    except Exception:
        return None
    return _parse_bday_item(item)


def _update_birthday_event(
    self,
    event_id: str,
    name: str | None = None,
    day: int | None = None,
    month: int | None = None,
    birth_year: int | None = None,
    update_birth_year: bool = False,
) -> dict | None:
    cur = self.get_birthday_by_id(event_id)
    if not cur:
        return None
    new_name = name.strip() if name is not None else cur["name"]
    new_day = int(day) if day is not None else cur["day"]
    new_month = int(month) if month is not None else cur["month"]
    new_by = birth_year if update_birth_year else cur.get("birth_year")

    # Сохраняем пользовательскую заметку без служебных строк
    old_note_lines = [
        ln for ln in (cur.get("note") or "").splitlines()
        if not ln.strip().lower().startswith("год рождения:")
        and "добавлено через telegram-бот" not in ln.strip().lower()
    ]
    body = _build_bday_event_body(new_name, new_day, new_month, new_by, "\n".join(old_note_lines))
    updated = self.service.events().update(
        calendarId=self.calendar_id,
        eventId=event_id,
        body=body,
    ).execute()
    return _parse_bday_item(updated)


GoogleCalendarClient.add_recurring_birthday = _add_recurring_birthday
GoogleCalendarClient.list_birthdays = _list_birthdays
GoogleCalendarClient.get_birthday_by_id = _get_birthday_by_id
GoogleCalendarClient.update_birthday_event = _update_birthday_event
