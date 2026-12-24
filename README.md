# Home Finance Bot

Семейный Telegram-бот (aiogram 3, SQLite, Google Sheets API, Google Calendar API, APScheduler) в Docker.

## Установка одной строкой
```bash
curl -fsSL https://raw.githubusercontent.com/AbathurIT/home-finance-bot/main/install.sh | bash
```

После установки положите credentials.json в папку home-finance-bot, проверьте .env и запустите:
```bash
cd home-finance-bot && docker compose up -d --build
```
