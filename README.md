# Home Finance Bot

<p align="center">
  <img src="assets/banner.jpeg" alt="Home Finance Bot v0.3.0-beta banner" width="850" />
</p>

<p align="center">
  <a href="#русский">Русский</a> • <a href="#english">English</a>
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

**Идея проекта:** оставить **Google Таблицу** как наглядный дашборд с формулами, **Google Календарь** — как источник событий и дней рождения, **SQLite** — для локальных состояний, таймеров и дедупликации уведомлений, а **Telegram** сделать удобным интерфейсом для ввода данных «на ходу».

### Возможности

- **Финансы и аналитика:** быстрый ввод трат текстом, голосом (`ffmpeg` + `SpeechRecognition`) и по QR-коду чека (`libzbar0` + `pyzbar`), учёт кредитных карт, лимиты категорий с предупреждениями на 80% и 100%, кольцевые и столбчатые графики (`matplotlib`), отчёты за неделю/месяц, закрытие месяца с выгрузкой CSV в «Архив трат» и поиск по текущим тратам и архиву.
- **Быт и здоровье:** домашняя аптечка (остатки, сроки годности и срок после вскрытия, курсы приёма, поиск аналогов дома, чек-лист «в дорогу», архив чеков/рецептов и сводка/экспорт CSV для НДФЛ), общий список покупок, счётчики ЖКХ, реестр документов и сроков.
- **Цели и календарь:** годовые цели (счётчик, недельный ритм, этапы проекта), календарь платежей (ипотека, кредиты, рассрочки, подписки) с отметкой оплаты, постоянные дни рождения в Google Календаре, заметки без даты с ежедневными напоминаниями и события в семейный календарь.
- **Эксплуатация:** `/help`, `/status` (живой пинг Sheets/Calendar, целостность SQLite, диск, RAM, бэкапы), `/admin` (режим техработ, генерация стартового баннера и рассылка анонсов релизов), умные ночные бэкапы и автоочистка устаревших списков.

<p align="center">
  <img src="assets/bot-ui.jpeg" alt="Интерфейс бота и карточка траты" width="46%" />
  <img src="assets/google-access.jpeg" alt="Настройка доступа в Google Таблице и Календаре" width="46%" />
</p>

---

### Шаг 0. Сервер (VPS) в Европе: что выбрать и как сэкономить

Для бота на `aiogram 3` + SQLite + `ffmpeg` + `libzbar0` не нужен дорогой выделенный сервер — хватит небольшого VPS в Европе с **Ubuntu/Debian** и стабильным доступом к API Telegram и Google.

- **Рекомендуемый провайдер (партнёрская ссылка):** [HostVDS](https://hostvds.com/?affiliate_uuid=a2bd43bf-e804-4536-acc9-80e2351d285a) — одни из самых дешёвых тарифов для старта, почасовой/помесячный биллинг и быстрое разворачивание Docker-контейнеров без лишних сложностей.
- **Наличие локаций в Европе:** перед оплатой проверьте доступность конкретного европейского узла в панели заказа (например, **Нидерланды / Амстердам**, **Франция / Париж**, **Финляндия / Хельсинки** — часть регионов у провайдеров может временно заканчиваться при создании нового VPS).

| Вариант | Ориентир по характеристикам | Кому подходит | Плюсы и нюансы |
| :--- | :--- | :--- | :--- |
| **Минимальный (дешёвый)** | 1 vCPU, 1 ГБ RAM, 10–20 ГБ NVMe | 1–2 человека, базовый учёт и напоминания | Самый низкий чек; при сборке Docker-образа с `matplotlib` и `Pillow` обязательно проверьте наличие swap (1–2 ГБ) |
| **Оптимальный (без проблем)** | 2 vCPU, 2–4 ГБ RAM, 20–40 ГБ NVMe | Семья + голос/QR + частые отчёты и бэкапы | Спокойно переносит `docker compose up -d --build`, не упирается в память при рендере графиков |
| **Альтернативы в ЕС** | 2 vCPU / 4 ГБ RAM (например, бюджетные линейки EU у крупных хостеров) | Если нужный узел в конкретном ДЦ временно недоступен | Сравнивайте реальную доступность IPv4, трафик и стоимость продления, а не только промо-цену первого месяца |

> **Совет по эксплуатации:** берите ОС **Ubuntu 24.04 / Debian 12** (чистый образ без панелей), включите `ufw` (только SSH 22), задайте часовой пояс через `timedatectl set-timezone <Zone>` и держите локальные бэкапы БД в `./data`.

---

### Шаг 1. Подготовка Google Таблицы (обязательный шаблон)

Бот работает со структурой из **9 листов** и **не перезаписывает расчётные формулы** и сводные блоки:
`Общие расходы`, `Зарплата`, `Подписки`, `Накопления`, `Отпуск`, `Рассрочки`, `Траты`, `Желаемые покупки`, `Архив трат`.

1. Откройте [публичный шаблон **Home Finance — Шаблон**](https://docs.google.com/spreadsheets/d/1uewq2bMcTitLY90QgDUcAGPAckxC0x_THPQt6UmGxFA/edit?usp=sharing).
2. Нажмите **«Файл → Создать копию»** и сохраните копию на свой Google Диск (доступ к оригиналу открыт только на просмотр).
3. Скопируйте **ID вашей копии** из адресной строки браузера — это строка между `/d/` и `/edit`:

```text
https://docs.google.com/spreadsheets/d/ВОТ_ЭТОТ_ID/edit
```

*(В `.env` можно вставить как сам ID, так и полную ссылку — `config.py` автоматически извлечёт ID.)*

> **Важно:** не переименовывайте листы и не удаляйте формулы в расчётных столбцах (`Траты!I:K`, левая сводка в `Зарплата`, `Отпуск!G`, `Желаемые покупки!G` и `J`). Бот пишет только в разрешённые диапазоны журналов.

---

### Шаг 2. Настройка Google Cloud и доступов для бота

Чтобы бот мог читать и записывать данные в вашу таблицу и календарь, создайте **Service Account** (привязывать платёжный аккаунт для базовых квот Sheets/Calendar API обычно не требуется):

1. Перейдите в [Google Cloud Console](https://console.cloud.google.com/) и создайте новый проект (например, `HomeFinanceBot`).
2. Откройте **APIs & Services → Library** и включите два API:
   - **Google Sheets API**
   - **Google Calendar API** *(если планируете использовать заметки и дни рождения в календаре)*
3. Откройте **APIs & Services → Credentials → Create Credentials → Service Account**, задайте имя и создайте аккаунт.
4. Перейдите в созданный аккаунт → вкладка **Keys → Add Key → Create new key → JSON**.
5. Скачанный файл переименуйте в **`credentials.json`** — позже его нужно положить в корень папки `home-finance-bot/`.
6. Откройте `credentials.json` любым текстовым редактором и скопируйте значение поля **`client_email`** (выглядит примерно так: `bot-name@project-id.iam.gserviceaccount.com`).
7. **Выдайте доступ к своей копии Google Таблицы:**
   - Нажмите **«Настройки доступа»** в правом верхнем углу вашей копии таблицы.
   - Вставьте скопированный `client_email`, выберите роль **«Редактор»** (Editor), при необходимости снимите галочку уведомления и нажмите **«Отправить» / «Сохранить»**.
8. **Выдайте доступ к Google Календарю (опционально):**
   - Откройте [Google Календарь](https://calendar.google.com/) → наведите на нужный календарь слева → **⋮ → Настройки и общий доступ**.
   - В блоке **«Доступ для отдельных пользователей»** добавьте тот же `client_email` с правом **«Внесение изменений в мероприятия»**.
   - Прокрутите ниже до раздела **«Интеграция календаря»** и скопируйте **«Идентификатор календаря»** (обычно вида `...@group.calendar.google.com` или email) — это значение `GOOGLE_CALENDAR_ID` для `.env`.

---

### Шаг 3. Токен Telegram-бота и ID участников

1. Откройте `@BotFather` → `/newbot` → задайте имя и username → скопируйте **`BOT_TOKEN`**.
2. Напишите `@userinfobot` со всех аккаунтов участников семьи, чтобы получить числовые Telegram ID (`ADMIN_IDS`, `FAMILY_MEMBERS`).

---

### Шаг 4. Установка одной строкой (Ubuntu / Debian)

```bash
curl -fsSL https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh | bash
```

Установщик автоматически поставит Docker (если его нет), склонирует репозиторий, создаст папку `./data` для SQLite и бэкапов и подготовит `.env` из `.env.example`.

После выполнения скрипта:
1. Положите ваш **`credentials.json`** в папку `home-finance-bot/`.
2. При необходимости проверьте и дозаполните `.env` (`nano home-finance-bot/.env`).
3. Соберите образ, проверьте конфигурацию и запустите бота в фоне:

```bash
cd home-finance-bot
docker compose up -d --build
docker compose logs -f
```

<p align="center">
  <img src="assets/terminal-status.jpeg" alt="Проверка check_setup.py, docker compose ps и ответ на /status" width="850" />
</p>

---

### Конфигурация (`.env`)

Все персональные настройки задаются **в одном файле `.env`** — код править не нужно:

| Переменная | Описание |
| :--- | :--- |
| `BOT_TOKEN` | Токен от `@BotFather` |
| `ADMIN_IDS` | Числовые Telegram ID администраторов (через запятую) |
| `FAMILY_MEMBERS` | Участники в формате `ID:Имя,ID:Имя` |
| `FAMILY_PROFILES` | Профили для аптечки/целей/документов: `Общее:👨‍👩‍👧,Участник 1:👨,Участник 2:👩` |
| `SPREADSHEET_ID` | ID или полная ссылка на вашу копию Google Таблицы |
| `GOOGLE_CALENDAR_ID` | ID или ссылка на Google Календарь *(можно оставить пустым)* |
| `GOOGLE_CREDENTIALS_FILE` | Путь к JSON-ключу (по умолчанию `credentials.json`) |
| `CREDIT_CARDS` | Карты и лимиты в формате `Название:Лимит,Название 2:Лимит` |
| `TIMEZONE` | Часовой пояс (например, `Europe/Moscow`) |
| `BACKUP_HOUR` | Час запуска ночного обслуживания и бэкапа (по умолчанию `3`) |
| `DATA_DIR` | Каталог для SQLite и состояния бэкапов (в Docker — `/app/data`) |

---

### Основные команды

| Команда / формат | Описание |
| :--- | :--- |
| `/start` | Обновить главное меню и получить стартовый баннер |
| `/help` | Интерактивная справка по всем модулям |
| `/status` | Диагностика Google Sheets/Calendar, SQLite, диска, RAM и бэкапов |
| `/admin` | Панель администратора: техработы, баннер, рассылка обновлений |
| `обед 400 карта` / голос / фото QR | Быстрая запись траты с подтверждением и лимитами |
| `поиск аптека` / `поиск 10.2026` | Поиск по текущим тратам и архиву |
| `/buy` / `купить молоко хлеб` | Общий список покупок |
| `/meters` / `/docs` / `/birthdays` | Счётчики ЖКХ, реестр документов и дни рождения |

---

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

---

### Частые вопросы (FAQ)

- **`APIError [403]: Google Sheets API has not been used`:** перейдите по ссылке из текста ошибки в Google Cloud Console, нажмите **Enable** и подождите 1–2 минуты.
- **`PermissionError` при открытии таблицы:** проверьте, что `client_email` из `credentials.json` добавлен в **«Настройки доступа»** именно вашей копии таблицы с ролью **«Редактор»**.
- **`APIError [-1]` / HTML вместо JSON:** убедитесь, что в `SPREADSHEET_ID` нет лишних символов, пробелов или кавычек.
- **Где хранится база данных:** в папке `./data/bot_data.db` на хосте (внутри контейнера — `/app/data/bot_data.db`).
- **Безопасность:** файлы `.env`, `credentials.json`, `data/` и `*.db*` исключены из Git через `.gitignore`.

---

## English

Self-hosted family Telegram bot (`aiogram 3`, SQLite, Google Sheets API, Google Calendar API, `APScheduler`) with a one-line Docker installer.

### Quick Setup

1. Rent a small European VPS (e.g. via [HostVDS](https://hostvds.com/?affiliate_uuid=a2bd43bf-e804-4536-acc9-80e2351d285a) — check regional availability before checkout) and open the [public **Home Finance — Template**](https://docs.google.com/spreadsheets/d/1uewq2bMcTitLY90QgDUcAGPAckxC0x_THPQt6UmGxFA/edit?usp=sharing), then click **File → Make a copy**.
2. In **Google Cloud Console**, enable **Google Sheets API** and **Google Calendar API**, create a **Service Account**, download the JSON key as `credentials.json`, and copy its `client_email`.
3. Share your copied spreadsheet (role: **Editor**) and target calendar (permission: **Make changes to events**) with that `client_email`.
4. Run the installer on Ubuntu / Debian:

```bash
curl -fsSL https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh | bash
```

5. Place `credentials.json` inside `home-finance-bot/`, review `.env`, and start the bot:

```bash
cd home-finance-bot
docker compose up -d --build
docker compose logs -f
```

### Configuration & Security

- All personal settings live in a single `.env` file (`BOT_TOKEN`, `ADMIN_IDS`, `FAMILY_MEMBERS`, `FAMILY_PROFILES`, `SPREADSHEET_ID`, `GOOGLE_CALENDAR_ID`, `CREDIT_CARDS`, `TIMEZONE`, `BACKUP_HOUR`, `DATA_DIR`). Both raw IDs and full Google URLs are supported.
- Keep formula columns intact (`Траты!I:K`, left summary in `Зарплата`, `Отпуск!G`, `Желаемые покупки!G` & `J`).
- Persistent data is stored in `./data/bot_data.db`. Secrets, keys, and databases are ignored via `.gitignore`.
- **Update:** `git pull && docker compose up -d --build`.

### License

MIT License — see [LICENSE](LICENSE) for details.
