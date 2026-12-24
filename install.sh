#!/usr/bin/env bash
set -euo pipefail
REPO_URL="${REPO_URL:-https://github.com/AbathurIT/home-finance-bot.git}"
DIR="${INSTALL_DIR:-home-finance-bot}"
if [ ! -f "./Dockerfile" ]; then
  command -v git >/dev/null || (sudo apt-get update -y && sudo apt-get install -y git)
  [ -d "$DIR" ] || git clone "$REPO_URL" "$DIR"
  cd "$DIR"
fi
command -v docker >/dev/null || (curl -fsSL https://get.docker.com | sh && sudo systemctl enable --now docker || true)
mkdir -p ./data
if [ ! -f ./.env ]; then
  cp ./.env.example ./.env
  if [ -r /dev/tty ]; then
    read -r -p "BOT_TOKEN: " V1 < /dev/tty || true
    read -r -p "ADMIN_IDS: " V2 < /dev/tty || true
    read -r -p "SPREADSHEET_ID: " V3 < /dev/tty || true
    read -r -p "GOOGLE_CALENDAR_ID: " V4 < /dev/tty || true
    [ -n "${V1:-}" ] && sed -i "s|^BOT_TOKEN=.*|BOT_TOKEN=${V1}|" ./.env
    [ -n "${V2:-}" ] && sed -i "s|^ADMIN_IDS=.*|ADMIN_IDS=${V2}|" ./.env
    [ -n "${V3:-}" ] && sed -i "s|^SPREADSHEET_ID=.*|SPREADSHEET_ID=${V3}|" ./.env
    [ -n "${V4:-}" ] && sed -i "s|^GOOGLE_CALENDAR_ID=.*|GOOGLE_CALENDAR_ID=${V4}|" ./.env
  fi
fi
[ -f ./credentials.json ] || { echo "Положите credentials.json в $(pwd) и запустите: docker compose up -d --build"; exit 0; }
docker compose build && docker compose run --rm bot python check_setup.py && docker compose up -d
