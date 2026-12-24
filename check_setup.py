import os, re, sys
from dotenv import load_dotenv

load_dotenv()
errors, warnings = [], []

tok = os.getenv("BOT_TOKEN", "").strip()
if not tok or "your_bot_token" in tok or not re.match(r"^\d+:[A-Za-z0-9_-]{20,}$", tok):
    errors.append("BOT_TOKEN не задан или некорректен")
if not [x for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()]:
    errors.append("ADMIN_IDS должен содержать хотя бы один числовой Telegram ID")
if not os.getenv("SPREADSHEET_ID", "").strip() or "your_google_spreadsheet_id" in os.getenv("SPREADSHEET_ID", ""):
    errors.append("SPREADSHEET_ID не заполнен в .env")
if not os.getenv("GOOGLE_CALENDAR_ID", "").strip() or "your_google_calendar_id" in os.getenv("GOOGLE_CALENDAR_ID", ""):
    warnings.append("GOOGLE_CALENDAR_ID не задан — календарь и ДР будут отключены")
creds = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json").strip()
if not os.path.isfile(creds):
    errors.append(f"Не найден файл ключей Google: {creds}")

for w in warnings: print(f"⚠️  {w}")
for e in errors: print(f"❌ {e}")
if errors: sys.exit(1)
print("✅ Конфигурация .env и credentials.json прошли проверку")
