<p align="center">
  <a href="README.md">🇷🇺 Русский</a> ·
  <b>🇬🇧 English</b> ·
  <a href="README.de.md">🇩🇪 Deutsch</a> ·
  <a href="README.zh.md">🇨🇳 中文</a>
</p>

<p align="center">
  <img src="assets/banner_v051.png" alt="Home Finance Bot v0.5.1-beta" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.5.1--beta-10b981?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/python-3.11+-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/aiogram-3.x-2ca5e0?style=flat-square&logo=telegram&logoColor=white" alt="aiogram">
  <img src="https://img.shields.io/badge/Docker-ready-2496ed?style=flat-square&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/SQLite-WAL-003b57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite WAL">
</p>

# Home Finance Bot (`v0.5.1-beta`)

A family Telegram bot for shared budgeting, household planning, and daily task synchronization. Powered by **Telegram + Google Sheets + Google Calendar + SQLite (WAL)** on your own VPS.

The bot is configured entirely via a **single `.env` file** — no code edits required. Supports 1, 2, or more family members with instant mutual notifications.

## What's New in `v0.5.1-beta`

* **Compact `4 × 2` Menu with Hubs** — redesigned bottom keyboard: daily actions are 1 tap away, while secondary sections are grouped into **💰 Finance**, **🏠 Home & Life**, and **🛒 Shopping & Menu** hubs. Updated quick `/` commands list.
* **Smart Text & Voice Parser (Credit Cards & Repayments)** — understands natural phrasing for banks and credit cards, plus repayment and minimum payment commands. Repayments reduce card debt without duplicating entries in the Expenses sheet, with an optional button to log interest/fees separately.
* **18 Clean Categories with Icons & Top-8** — added **Personal Care & Cosmetics** and **Pets** (the public Google Sheet template is updated too); displays the 8 most frequent categories first, with the rest under an "All Categories" button.
* **Auto-Learning Category Memory** — remembers which category you usually assign to specific stores or keywords and automatically suggests it on future quick text or voice entries.
* **Recipe Book & Weekly Menu (`/menu`)** — 15 built-in family recipes, category filter pager, search by dish name or ingredients, and 1-tap ingredient transfer to the shared shopping list.
* **Built-in Security (`SecurityMiddleware` & `global_error_handler`)** — global allowlist (`ALLOWED_USER_IDS`) across all messages and callbacks, sliding-window rate limiting (20 events / 10s), 15 MB incoming file size cap before RAM download, and safe error handling that logs tracebacks without exposing internal details to chat.
* **On-the-Fly Editing, Live Loading & `0.5.1` Bugfixes** — edit amount, category, or payment method right on the confirmation card; `LiveLoader` progress animation across voice, QR scanning, `/today`, and summaries. Fixed annual goals launch from the Home & Life hub, `/today` hang on Google Sheets reads, multiline note/task entry, and category matching for the new categories.

<p align="center">
  <img src="assets/hubs_v051.png" alt="Home Finance Bot v0.5.1-beta Hubs" width="92%">
</p>

## Key Features

### Finance & Budget

* **Quick Expense Entry:** single-line text, **voice messages**, or **receipt QR code photos** with pre-save editing and a `↩️ Undo` button.
* **Credit Card Tracking:** monitor available limits, debt, charges, and repayments per card.
* **Budget Summary & Analytics:** daily spending allowance for the rest of the month, category limits with 80%/100% alerts, charts, weekly and monthly reports.
* **Planning:** salary tracking, savings, vacation funds, recurring payments calendar (loans, mortgage, subscriptions), and shared wishlist approval.
* **History Search:** instant search across current and archived expense sheets.

### Household, Home & Health

* **Morning Family Digest (`/today`):** unified daily summary (budget limit, upcoming payments, Google Calendar, tasks, habits, meal plan, urgent documents & maintenance) with per-user schedule settings.
* **Shopping List (`/buy`) & Recipe Book (`/menu`):** shared list grouped by store aisles, 15 built-in recipes + favorite meals database, ingredient search, "random dinner" picker, and 1-tap ingredient transfer to the shopping list.
* **Home Passport (`/home`) & Family Sizes (`/sizes`):** quick reference for utility accounts, contracts, consumables, and contacts + clothing/shoe size cards with optional 90-day update reminders.
* **Home Maintenance (`/to`):** interval-based reminders (water filter, washing machine, dishwasher, robot vacuum, coffee machine, etc.) that reset from the actual completion date.
* **Reusable Checklists (`/pack`) & Warranties (`/warranty`):** trip/departure checklist templates with 1-tap reset, appliance warranty tracker with receipt/PDF storage and 14-day expiry alerts.
* **Home Medicine Cabinet:** stock & expiry tracking (including post-opening shelf life), family profiles, active-ingredient analog lookup, medication courses, travel kit builder, and receipt archive for tax deductions.
* **Utility Meters (`/meters`), Notes, Calendar & Goals:** single-line meter readings, multiline dateless to-do notes, family Google Calendar sync, document deadlines (`/docs`), recurring birthdays (`/birthdays`), and annual goals with rhythm habits.

### Administration, Security & Reliability

<p align="center">
  <img src="assets/architecture_v051.png" alt="Home Finance Bot Architecture and SecurityMiddleware" width="92%">
</p>

* **Unified `SecurityMiddleware` & `global_error_handler`:** strict allowlist enforcement, anti-flood throttling, 15 MB file cap, and crash-proof exception logging.
* **Admin Panel (`/admin`):** maintenance mode with user lockout, custom announcements, startup version banner, and release broadcast.
* **System Diagnostics (`/status`):** live Google Sheets & Calendar ping, `bot_data.db` integrity check, RAM, disk usage, backup & cleanup status.
* **Smart Nightly Backup, Auto-Cleanup & WAL:** automated daily DB backup (or full `.zip` when code changes) at a configurable hour, cleanup of expired temporary lists, and SQLite `WAL` mode.

## Step-by-Step Installation Guide

### Step 1. Create a Telegram Bot & Get Your Telegram IDs

1. Open [@BotFather](https://t.me/BotFather) in Telegram and send `/newbot`.
2. Choose a name and username (must end with `bot`).
3. Copy the **token** (e.g., `1234567890:AAF...`) — this is your `BOT_TOKEN`.
4. Get the numeric Telegram IDs of all family members via [@userinfobot](https://t.me/userinfobot) or [@getmyid_bot](https://t.me/getmyid_bot) for `ADMIN_IDS` and `FAMILY_MEMBERS`.

### Step 2. Copy the Google Sheet Template & Configure Google Cloud

1. Open the public template (already updated to **18 categories** for `v0.5.1-beta`):
   👉 **[Home Finance — Google Sheets Template](https://docs.google.com/spreadsheets/d/1uewq2bMcTitLY90QgDUcAGPAckxC0x_THPQt6UmGxFA/edit)** → **File → Make a copy**.
2. Go to [Google Cloud Console](https://console.cloud.google.com/) and create a new project (e.g., `HomeFinanceBot`).
3. Under **APIs & Services → Library**, search for and enable:
   * **Google Sheets API**
   * **Google Calendar API**
4. Go to **IAM & Admin → Service Accounts** → click **Create Service Account**, enter a name (e.g., `finance-bot`), and finish creation.
5. Open the created service account → **Keys** tab → **Add Key → Create new key → JSON**.
6. Rename the downloaded file to `credentials.json` (you will upload it to the bot's root folder on your VPS).
7. Copy the **service account email** (`client_email`, e.g., `finance-bot@project-id.iam.gserviceaccount.com`) and grant it **Editor** access:
   * **In your Google Sheet copy:** click **Share** → paste the service account email → role **Editor**.
   * **In Google Calendar:** open your family calendar settings → **Share with specific people** → add the service account email with **Make changes to events** permission.

### Step 3. Prepare Your VPS (Ubuntu / Debian)

> 💡 For reliable, unrestricted access to Telegram and Google APIs, a European VPS is recommended (e.g., [HostVDS](https://hostvds.com/?affiliate_uuid=a2bd43bf-e804-4536-acc9-80e2351d285a) from ~$1/mo).

Connect via SSH and install system dependencies (Python 3.11+, `ffmpeg` for voice recognition, `libzbar0` for QR receipts, `sqlite3`, and `git`):

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip ffmpeg libzbar0 sqlite3 git
```

*(Optional) Set your server timezone to match your local time:*

```bash
sudo timedatectl set-timezone Europe/Moscow
timedatectl
```

### Step 4. Clone the Repository & Install Python Dependencies

```bash
cd /root
git clone https://github.com/AbathurIT/home-finance-bot.git home_finance_bot
cd /root/home_finance_bot

python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
```

Upload your `credentials.json` file to `/root/home_finance_bot/credentials.json` (via `scp`, SFTP, or `nano credentials.json`).

### Step 5. Configure `.env`

Copy the template, fill in your values, and lock down file permissions:

```bash
cp .env.example .env
nano .env
chmod 600 .env credentials.json
```

| Variable | Description & Example |
| :--- | :--- |
| `BOT_TOKEN` | Token from `@BotFather` |
| `ADMIN_IDS` | Comma-separated admin IDs (`111111111` or `111111111,222222222`). Access to `/admin`, backups & banner |
| `FAMILY_MEMBERS` | Members as `ID:Name` (`111111111:Husband (John),222222222:Wife (Anna)`) |
| `FAMILY_PROFILES` | Profiles for medicine, goals, sizes & docs (`Shared:👨‍👩‍👧,John:👨,Anna:👩,Child:👧`) |
| `SPREADSHEET_ID` | Google Sheet ID **or full URL** (ID is extracted automatically) |
| `GOOGLE_CALENDAR_ID` | Google Calendar ID (`...group.calendar.google.com`) **or embed URL** |
| `GOOGLE_CREDENTIALS_FILE` | Path to service account JSON key (default: `credentials.json`) |
| `CREDIT_CARDS` | Initial credit cards on first launch (`Card 1:100000,Card 2:200000`) |
| `APP_NAME` | Bot title on startup banner and `/status` (default: `Home Finance Bot`) |
| `TIMEZONE` | Timezone for Google Calendar (e.g., `Europe/Moscow`, `UTC`) |
| `BACKUP_HOUR` | Hour for nightly backup & DB cleanup, `0`–`23` (default: `3`) |

### Step 6. First Test Run

Verify syntax and start the bot manually to confirm all keys work:

```bash
cd /root/home_finance_bot
venv/bin/python -m py_compile *.py handlers/*.py && echo "✅ Syntax OK"
venv/bin/python main.py
```

1. The admin should receive the `v0.5.1-beta` startup banner in Telegram.
2. Send `/start`, then `/status` — verify that **Sheets**, **Calendar**, and **SQLite** all show green checkmarks `✅`.
3. Stop the test run with `Ctrl + C`.

### Step 7. Run 24/7 with `systemd` or Docker

#### Option A: `systemd` (native VPS service)

```bash
cat << 'EOF' > /etc/systemd/system/home_finance_bot.service
[Unit]
Description=Home Finance Telegram Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/root/home_finance_bot
ExecStart=/root/home_finance_bot/venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now home_finance_bot
sudo systemctl status home_finance_bot --no-pager
```

#### Option B: Docker Compose

```bash
cd /root/home_finance_bot
docker compose up -d --build
```

#### Useful Management & Update Commands

```bash
# Restart / stop / live logs (systemd)
systemctl restart home_finance_bot
systemctl stop home_finance_bot
journalctl -u home_finance_bot -n 50 -f

# Update to the latest release (Docker)
cd /root/home_finance_bot && git pull && docker compose up -d --build
```

## Quick Telegram Commands

| Command | Description |
| :--- | :--- |
| `/start` | Main `4 × 2` menu & startup banner |
| `/today` | Morning daily digest & schedule settings |
| `/buy` | Shared shopping list |
| `/menu` | Recipe book, weekly meal plan & favorite dishes |
| `/home` | Home passport & quick search |
| `/sizes` | Family clothing & shoe sizes |
| `/to` | Household maintenance reminders |
| `/pack` | Reusable packing checklists |
| `/warranty` | Appliance warranties & receipt scans |
| `/meters` | Utility meter readings |
| `/docs` | Document deadlines & registry |
| `/birthdays` | Birthdays & gift ideas |
| `/help` | Interactive command cheatsheet |
| `/status` | System, DB & backup diagnostics |
| `/admin` | Admin panel (`ADMIN_IDS` only) |

## Troubleshooting

* **`403` / `404` error on Google Sheets or Calendar:** ensure both APIs are enabled in Google Cloud and the service account email from `credentials.json` has **Editor** access.
* **Voice messages not working:** verify `ffmpeg` is installed (`ffmpeg -version`).
* **QR receipt scanning not working:** verify `libzbar0` is installed (`sudo apt install -y libzbar0`).
* **Bot doesn't respond to a user:** check that their numeric Telegram ID is listed in `FAMILY_MEMBERS` or `ADMIN_IDS` in `.env`, then restart (`systemctl restart home_finance_bot`).

## Tech Stack

* **Python 3.11+** · `aiogram 3` · `APScheduler` · `aiosqlite` (WAL mode)
* **Google API:** `gspread` (Google Sheets) · `google-api-python-client` (Google Calendar)
* **Media & Utilities:** `Pillow` (banners & charts) · `pyzbar` (QR receipts) · `SpeechRecognition` + `ffmpeg` (voice input)
