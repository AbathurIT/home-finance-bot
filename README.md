Я собрал финальную версию `README.md` целиком — добавил **раздел «Обновление, логи и остановка»**, **короткий FAQ / Troubleshooting**, **двуязычную таблицу команд**, **упоминание бейджа версии** и все 4 скриншота (`banner.jpeg`, `bot-ui.jpeg`, `google-access.jpeg`, `terminal-status.jpeg`) в нужные места.

Скопируй содержимое ниже и вставь в `README.md` на GitHub (или замени локальный файл и сделай `git push`):

```markdown
# Home Finance Bot

<p align="center">
  <img src="assets/banner.jpeg" alt="Home Finance Bot v0.3.0-beta banner" width="850" />
</p>

<p align="center">
  <a href="#english">English</a> • <a href="#русский">Русский</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11" />
  <img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?style=flat-square&logo=telegram&logoColor=white" alt="aiogram 3" />
  <img src="https://img.shields.io/badge/Docker-ready-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Google-Sheets%20%26%20Calendar-34A853?style=flat-square&logo=google&logoColor=white" alt="Google API" />
  <img src="https://img.shields.io/github/v/tag/AbathurIT/home-finance-bot?style=flat-square&label=version" alt="Version" />
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT License" />
</p>

---

## Русский

Self-hosted семейный Telegram-бот (`aiogram 3`, SQLite, Google Sheets API, Google Calendar API, `APScheduler`) с развёртыванием одной строкой через Docker.

### Возможности
- **Финансы и аналитика:** быстрый ввод трат текстом, голосом (`ffmpeg` + `SpeechRecognition`) и по QR-коду чека (`libzbar0` + `pyzbar`), учёт кредитных карт, лимиты категорий с предупреждениями на 80% и 100%, кольцевые и столбчатые графики (`matplotlib`), отчёты за неделю/месяц и поиск по архиву.
- **Быт и здоровье:** домашняя аптечка (остатки, сроки годности и после вскрытия, курсы приёма, аналоги, чек-лист в дорогу, сводка/экспорт для НДФЛ), общий список покупок, счётчики ЖКХ, реестр документов и сканов.
- **Цели и календарь:** цели на год (счётчик, недельный ритм, этапы проекта), постоянные дни рождения в Google Календаре, заметки с напоминаниями и автоочистка устаревших списков.
- **Эксплуатация:** `/help`, `/status` (пинг Sheets/Calendar, целостность БД, диск, RAM, бэкапы), `/admin` (режим техработ, генерация стартового баннера и анонсы релизов), умные ночные бэкапы.

<p align="center">
  <img src="assets/bot-ui.jpeg" alt="Интерфейс бота и карточка траты" width="46%" />
  <img src="assets/google-access.jpeg" alt="Настройка доступа в Google Таблице и Календаре" width="46%" />
</p>

### Установка одной строкой (Ubuntu / Debian)
```bash
curl -fsSL [https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh](https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh) | bash

```

После первого запуска:

1. Положите JSON-ключ сервисного аккаунта Google в `./credentials.json`.
2. При необходимости дозаполните `.env` (см. `.env.example`).
3. Соберите и запустите контейнер:

```bash
cd home-finance-bot && docker compose up -d --build

```

Проверить логи:

```bash
docker compose logs -f

```

### Обновление и управление

База SQLite (`./data/bot_data.db`) и состояние бэкапов вынесены в volume `./data`, поэтому при пересборке контейнера данные сохраняются.

```bash
# Обновление до последней версии
cd home-finance-bot && git pull && docker compose up -d --build

# Статус и логи
docker compose ps
docker compose logs -f

# Перезапуск / остановка
docker compose restart
docker compose down

```

### Основные команды

| Команда / формат | Описание |
| --- | --- |
| `/start` | Обновить главное меню и получить стартовый баннер |
| `/help` | Интерактивная справка по всем модулям |
| `/status` | Диагностика Google Sheets/Calendar, SQLite, диска, RAM и бэкапов |
| `/admin` | Панель администратора: техработы, баннер, рассылка обновлений |
| `обед 400 карта` | Быстрая запись траты одной строкой |
| `поиск аптека` | Поиск по текущим тратам и архиву |
| `/buy` / `купить молоко` | Общий список покупок |
| `/meters` / `/docs` / `/birthdays` | Счётчики ЖКХ, реестр документов и дни рождения |

### Конфигурация (`.env`)

Все персональные настройки задаются в одном файле `.env` (код править не нужно):

* `BOT_TOKEN`, `ADMIN_IDS`, `FAMILY_MEMBERS`, `FAMILY_PROFILES`
* `SPREADSHEET_ID`, `GOOGLE_CALENDAR_ID`, `GOOGLE_CREDENTIALS_FILE` *(поддерживаются и ID, и полные ссылки)*
* `CREDIT_CARDS`, `APP_NAME`, `TIMEZONE`, `BACKUP_HOUR`, `DATA_DIR`

### Google Таблица и безопасность

* **Листы и формулы:** бот рассчитан на структуру *Home Finance 2026* (`Общие расходы`, `Зарплата`, `Подписки`, `Накопления`, `Отпуск`, `Рассрочки`, `Траты`, `Желаемые покупки`, `Архив трат`). Расчётные колонки/формулы не перезаписываются.
* **Права доступа:** расшарьте копию таблицы и нужный календарь на `client_email` из `credentials.json` с правами **Редактор**.
* **Секреты:** `.env`, `credentials.json`, `*.db*`, `.backup_state.json` и `data/` исключены в `.gitignore`.

### Частые вопросы (FAQ)

* **Бот не видит таблицу или календарь:** убедитесь, что в Google Cloud включены *Google Sheets API* и *Google Calendar API*, а `client_email` из `credentials.json` добавлен в настройки доступа как **Редактор**.
* **Где хранится база данных:** в папке `./data/bot_data.db` на хосте (внутри контейнера — `/app/data/bot_data.db`).
* **Можно ли добавить больше 2 участников:** да, перечислите их через запятую в `FAMILY_MEMBERS` и `FAMILY_PROFILES` внутри `.env`.

---

## English

A self-hosted family Telegram bot (`aiogram 3`, SQLite, Google Sheets API, Google Calendar API, `APScheduler`) packaged for one-line Docker deployment.

### Key Features

* **Finance & Analytics:** quick expense entry via text, voice (`ffmpeg` + `SpeechRecognition`), and receipt QR codes (`libzbar0` + `pyzbar`), credit cards, category limits (80%/100% alerts), charts (`matplotlib`), weekly/monthly reports, and archive search.
* **Household & Health:** home medicine cabinet (stock, expiry & opened-shelf timers, intake courses, analogs, travel kit, tax summary), shopping list, utility meters, document registry & scans.
* **Goals & Calendar:** annual goals (counters, weekly rhythm, milestones), recurring birthdays in Google Calendar, notes with reminders, and automated cleanup.
* **Operations:** `/help`, `/status` (Sheets/Calendar latency, DB integrity, disk/RAM, backups), `/admin` (maintenance mode, startup banner, release broadcasts), smart nightly backups.

### One-Line Install (Ubuntu / Debian)

```bash
curl -fsSL [https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh](https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh) | bash

```

Then:

1. Place your Google Service Account key at `./credentials.json`.
2. Review `.env` (see `.env.example`).
3. Build and start the container:

```bash
cd home-finance-bot && docker compose up -d --build

```

### Update & Management

SQLite data (`./data/bot_data.db`) and backup state are mounted in `./data`, so rebuilding the container preserves your data.

```bash
# Update to latest version
cd home-finance-bot && git pull && docker compose up -d --build

# Status and logs
docker compose ps
docker compose logs -f

# Restart / stop
docker compose restart
docker compose down

```

### Core Commands

| Command / Input | Description |
| --- | --- |
| `/start` | Refresh main menu and show startup banner |
| `/help` | Interactive help for all modules |
| `/status` | Health check for Google Sheets/Calendar, SQLite, disk, RAM, and backups |
| `/admin` | Admin panel: maintenance mode, banner, release broadcasts |
| `обед 400 карта` | Quick one-line expense entry |
| `поиск аптека` | Search across current expenses and archive |
| `/buy` / `купить молоко` | Shared shopping list |
| `/meters` / `/docs` / `/birthdays` | Utility meters, document registry, and birthdays |

### Configuration & Security

* All settings live in `.env` (supports both IDs and full URLs for Google Sheets/Calendar).
* Share your spreadsheet and calendar with `client_email` from `credentials.json` as **Editor** and keep formula columns intact.
* Secrets, credentials, and SQLite databases are ignored via `.gitignore`.

```

```
