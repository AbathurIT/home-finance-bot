# Home Finance Bot

<p align="left">
  <a href="#english">English</a> • <a href="#русский">Русский</a>
</p>

Self-hosted семейный Telegram-бот (`aiogram 3`, SQLite, Google Sheets API, Google Calendar API, `APScheduler`) с установкой одной строкой через Docker.

---

## Русский

### Что умеет бот
* **Финансы:** быстрый ввод трат текстом, голосом (`ffmpeg` + `SpeechRecognition`) и по QR-коду чека (`libzbar0` + `pyzbar`), кредитные карты, лимиты категорий, графики (`matplotlib`), отчёты и поиск по текущим тратам и архиву.
* **Быт и здоровье:** домашняя аптечка (остатки, сроки годности и после вскрытия, курсы приёма, аналоги, чек-лист в дорогу, сводка/экспорт для НДФЛ), список покупок, счётчики ЖКХ, реестр документов и сканов.
* **Цели и календарь:** цели на год (счётчик, недельный ритм, этапы), постоянные дни рождения в Google Календаре, заметки и автоочистка старых списков.
* **Эксплуатация:** `/help`, `/status` (пинг Sheets/Calendar, целостность БД, диск, RAM, бэкапы), `/admin` (режим техработ, генерация баннера, рассылка релизов), ночные бэкапы.

### Установка одной строкой (Ubuntu / Debian)
```bash
curl -fsSL [https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh](https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh) | bash
```

После первого запуска:
1. Положите JSON-ключ сервисного аккаунта Google в `./credentials.json`.
2. Проверьте `.env` (см. `.env.example`).
3. Поднимите / пересоберите контейнер:
```bash
cd home-finance-bot && docker compose up -d --build
```

### Конфигурация (`.env`)
Все персональные настройки задаются в одном файле `.env` (код править не нужно):
* `BOT_TOKEN`, `ADMIN_IDS`, `FAMILY_MEMBERS`, `FAMILY_PROFILES`
* `SPREADSHEET_ID`, `GOOGLE_CALENDAR_ID`, `GOOGLE_CREDENTIALS_FILE`
* `CREDIT_CARDS`, `APP_NAME`, `TIMEZONE`, `BACKUP_HOUR`, `DATA_DIR`

### Важно про Google Таблицу и безопасность
* **Формулы и листы:** проект рассчитан на структуру таблицы *Home Finance 2026* (`Общие расходы`, `Зарплата`, `Подписки`, `Накопления`, `Отпуск`, `Рассрочки`, `Траты`, `Желаемые покупки`, `Архив трат`) — не затирайте расчётные колонки/формулы (например, `G` и `J` на листе `Желаемые покупки` и левую сводку на листе `Зарплата`), расшарьте таблицу и календарь на `client_email` из `credentials.json`[cite: 5].
* **Секреты:** `.env`, `credentials.json`, `*.db*`, `.backup_state.json` и `data/` исключены в `.gitignore` и хранятся отдельно от репозитория.

---

## English

### Overview
A self-hosted family Telegram bot (`aiogram 3`, SQLite, Google Sheets API, Google Calendar API, `APScheduler`) packaged for one-line Docker deployment.

### Key Features
* **Finance:** quick expense entry via text, voice (`ffmpeg` + `SpeechRecognition`), and receipt QR codes (`libzbar0` + `pyzbar`), credit cards, category limits, charts (`matplotlib`), reports, and archive search.
* **Household & Health:** home medicine cabinet (stock, expiration & opened-shelf timers, courses, analogs, travel kit, tax/NDFL summary), shopping list, utility meters, document registry & scans.
* **Goals & Calendar:** annual goals (counters, weekly rhythm, milestones), recurring birthdays in Google Calendar, notes, and automated cleanup.
* **Operations:** `/help`, `/status` (Sheets/Calendar latency, DB integrity, disk/RAM, backups), `/admin` (maintenance mode, startup banner, release broadcasts), nightly backups.

### One-Line Install (Ubuntu / Debian)
```bash
curl -fsSL [https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh](https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh) | bash
```

Then:
1. Place your Google Service Account key at `./credentials.json`.
2. Review `.env` (see `.env.example`).
3. Build and start:
```bash
cd home-finance-bot && docker compose up -d --build
```

### Configuration & Notes
* Configure everything via `.env` (supports both IDs and full URLs for Sheets/Calendar).
* Share the spreadsheet and calendar with `client_email` from `credentials.json` as **Editor**[cite: 5]; keep formula columns intact.
* Secrets, credentials, and SQLite files are ignored by `.gitignore`.
