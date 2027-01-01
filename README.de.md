<p align="center">
  <a href="README.md">🇷🇺 Русский</a> ·
  <a href="README.en.md">🇬🇧 English</a> ·
  <b>🇩🇪 Deutsch</b> ·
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

Ein Familien-Telegram-Bot für gemeinsame Budgetverwaltung, Haushaltsplanung und Aufgabensynchronisation. Läuft auf **Telegram + Google Sheets + Google Kalender + SQLite (WAL)** auf Ihrem eigenen VPS.

Die komplette Konfiguration erfolgt über eine **einzige `.env`-Datei** — ohne Änderungen im Quellcode. Unterstützt 1, 2 oder mehr Familienmitglieder mit sofortigen gegenseitigen Benachrichtigungen.

## Neuigkeiten in `v0.5.1-beta`

* **Kompaktes `4 × 2`-Menü mit Hubs** — überarbeitete Tastatur: tägliche Aktionen mit 1 Klick, weitere Bereiche übersichtlich in den Hubs **💰 Finanzen**, **🏠 Haus & Alltag** und **🛒 Einkauf & Menü** gruppiert. Aktualisierte `/`-Befehlsliste.
* **Intelligenter Text- & Sprachparser (Kreditkarten & Rückzahlungen)** — erkennt freie Formulierungen für Banken und Kreditkarten sowie Befehle für Einzahlungen und Mindestzahlungen. Rückzahlungen senken den Kreditkartensaldo, ohne Ausgaben doppelt zu erfassen (Zinsen/Gebühren können separat per Button gebucht werden).
* **18 klare Kategorien mit Icons & Top-8** — neu hinzugekommen sind **Pflege & Kosmetik** sowie **Haustiere** (auch in der öffentlichen Google-Sheets-Vorlage aktualisiert); zeigt zuerst die 8 häufigsten Kategorien an, der Rest folgt unter „Alle Kategorien“.
* **Automatischer Kategoriespeicher** — merkt sich, welche Kategorie Sie bestimmten Geschäften oder Begriffen zuordnen, und schlägt diese bei zukünftigen Text- oder Spracheingaben automatisch vor.
* **Rezeptbuch & Wochenmenü (`/menu`)** — 15 integrierte Familienrezepte, Kategorie-Filter mit Blättern, Suche nach Gericht oder Zutaten und 1-Klick-Übernahme der Zutaten in die Einkaufsliste.
* **Integrierte Sicherheit (`SecurityMiddleware` & `global_error_handler`)** — globale Whitelist (`ALLOWED_USER_IDS`) für alle Nachrichten und Buttons, Anti-Flood-Limit (20 Aktionen / 10 Sek.), 15-MB-Dateilimit vor dem RAM-Download und sichere Fehlerprotokollierung ohne technische Details im Chat.
* **Direktbearbeitung, Live-Ladeanzeige & `0.5.1`-Bugfixes** — Betrag, Kategorie oder Zahlungsart direkt auf der Bestätigungskarte korrigieren; `LiveLoader`-Animation für Sprache, QR-Scan, `/today` und Übersichten. Behoben: Start der Jahresziele aus dem Hub „Haus & Alltag“, Hänger bei `/today` beim Lesen von Google Sheets, mehrzeilige Notizen/Aufgaben und Kategorieerkennung.

<p align="center">
  <img src="assets/hubs_v051.png" alt="Home Finance Bot v0.5.1-beta Hubs" width="92%">
</p>

## Hauptfunktionen

### Finanzen & Budget

* **Schnelle Ausgabenerfassung:** per Textzeile, **Sprachnachricht** oder **QR-Code-Foto vom Kassenbon** mit Korrektur vor dem Speichern und `↩️ Rückgängig`-Button.
* **Kreditkartenverwaltung:** Übersicht über verfügbares Limit, offenen Saldo, Abbuchungen und Rückzahlungen pro Karte.
* **Budgetübersicht & Analyse:** Tageslimit für den Rest des Monats, Kategorielimits mit Warnungen (80% / 100%), Diagramme, Wochen- und Monatsberichte.
* **Planung:** Gehalt, Ersparnisse, Urlaubsbudget, Zahlungskalender (Kredite, Hypothek, Abos) und gemeinsame Wunschliste.
* **Verlaufssuche:** Sofortsuche in aktuellen und archivierten Ausgabenblättern.

### Haushalt, Haus & Gesundheit

* **Morgendlicher Familien-Digest (`/today`):** tägliche Zusammenfassung (Tagesbudget, anstehende Zahlungen, Google Kalender, Aufgaben, Gewohnheiten, Wochenmenü, dringende Dokumente & Wartungen) mit individueller Uhrzeit.
* **Einkaufsliste (`/buy`) & Rezeptbuch (`/menu`):** gemeinsame Liste nach Abteilungen, 15 Basisrezepte + Lieblingsgerichte, Zutatensuche, „Zufälliges Abendessen“ und 1-Klick-Übernahme der Zutaten in die Einkaufsliste.
* **Hauspass (`/home`) & Familiengrößen (`/sizes`):** schnelle Notizen für Verträge, Kundennummern, Verbrauchsmaterial und Kontakte + Kleider-/Schuhgrößenkarten mit optionaler 90-Tage-Erinnerung.
* **Haushaltswartung (`/to`):** Intervall-Erinnerungen (Wasserfilter, Waschmaschine, Spülmaschine, Saugroboter, Kaffeemaschine usw.), die ab dem tatsächlichen Erledigungsdatum neu zählen.
* **Wiederverwendbare Checklisten (`/pack`) & Garantien (`/warranty`):** Packlisten-Vorlagen mit 1-Klick-Reset, Garantieverwaltung mit Beleg-/PDF-Archiv und Erinnerung 14 Tage vor Ablauf.
* **Hausapotheke:** Bestands- und Haltbarkeitskontrolle (inkl. Haltbarkeit nach Anbruch), Familienprofile, Wirkstoff-Alternativen, Einnahmepläne, Reiseapotheke und Belegarchiv für die Steuererklärung.
* **Zählerstände (`/meters`), Notizen, Kalender & Ziele:** schnelle Zählerstandserfassung, mehrzeilige Aufgaben ohne Frist, Familien-Google-Kalender, Dokumentenfristen (`/docs`), wiederkehrende Geburtstage (`/birthdays`) und Jahresziele.

### Administration, Sicherheit & Zuverlässigkeit

<p align="center">
  <img src="assets/architecture_v051.png" alt="Architektur und SecurityMiddleware des Home Finance Bots" width="92%">
</p>

* **Einheitliche `SecurityMiddleware` & `global_error_handler`:** strikte Zugriffskontrolle, Rate-Limiting, 15-MB-Dateilimit und absturzsichere Fehlerprotokollierung.
* **Admin-Panel (`/admin`):** Wartungsmodus mit Nutzersperre, benutzerdefinierte Hinweise, Start-Banner mit Version und Release-Ankündigungen.
* **Systemdiagnose (`/status`):** Live-Ping für Google Sheets & Kalender, Integritätsprüfung von `bot_data.db`, RAM, Speicherplatz, Backup- und Bereinigungsstatus.
* **Nächtliches Backup, Bereinigung & WAL:** automatischer täglicher DB-Export (oder komplettes `.zip` bei Codeänderungen), Bereinigung veralteter Listen und SQLite-`WAL`-Modus.

## Schritt-für-Schritt-Installationsanleitung

### Schritt 1. Telegram-Bot erstellen & Telegram-IDs ermitteln

1. Öffnen Sie [@BotFather](https://t.me/BotFather) in Telegram und senden Sie `/newbot`.
2. Wählen Sie Namen und Benutzernamen (muss auf `bot` enden).
3. Kopieren Sie das **Token** (z. B. `1234567890:AAF...`) für `BOT_TOKEN`.
4. Ermitteln Sie die numerischen Telegram-IDs aller Familienmitglieder über [@userinfobot](https://t.me/userinfobot) oder [@getmyid_bot](https://t.me/getmyid_bot) für `ADMIN_IDS` und `FAMILY_MEMBERS`.

### Schritt 2. Google-Sheets-Vorlage kopieren & Google Cloud einrichten

1. Öffnen Sie die öffentliche Vorlage (bereits auf **18 Kategorien** für `v0.5.1-beta` aktualisiert):
   👉 **[Home Finance — Google-Sheets-Vorlage](https://docs.google.com/spreadsheets/d/1uewq2bMcTitLY90QgDUcAGPAckxC0x_THPQt6UmGxFA/edit)** → **Datei → Kopie erstellen**.
2. Öffnen Sie die [Google Cloud Console](https://console.cloud.google.com/) und erstellen Sie ein neues Projekt (z. B. `HomeFinanceBot`).
3. Aktivieren Sie unter **APIs & Services → Library** zwei APIs:
   * **Google Sheets API**
   * **Google Calendar API**
4. Gehen Sie zu **IAM & Admin → Service Accounts** → **Create Service Account**, vergeben Sie einen Namen (z. B. `finance-bot`) und schließen Sie die Erstellung ab.
5. Öffnen Sie das Dienstkonto → Tab **Keys** → **Add Key → Create new key → JSON**.
6. Benennen Sie die heruntergeladene Datei in `credentials.json` um (wird in das Hauptverzeichnis des Bots hochgeladen).
7. Kopieren Sie die **E-Mail-Adresse des Dienstkontos** (`client_email`, z. B. `finance-bot@project-id.iam.gserviceaccount.com`) und erteilen Sie **Bearbeiter-Rechte**:
   * **In Ihrer Google-Sheets-Kopie:** **Teilen (Share)** → E-Mail einfügen → Rolle **Bearbeiter (Editor)**.
   * **In Google Kalender:** Einstellungen des Familienkalenders → **Für bestimmte Personen freigeben** → E-Mail hinzufügen mit Recht **Termine ändern**.

### Schritt 3. VPS vorbereiten (Ubuntu / Debian)

> 💡 Für einen stabilen, uneingeschränkten Zugriff auf Telegram- und Google-APIs empfiehlt sich ein europäischer VPS (z. B. [HostVDS](https://hostvds.com/?affiliate_uuid=a2bd43bf-e804-4536-acc9-80e2351d285a) ab ca. 1 $/Monat).

Verbinden Sie sich per SSH und installieren Sie die Systempakete (Python 3.11+, `ffmpeg`, `libzbar0`, `sqlite3`, `git`):

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip ffmpeg libzbar0 sqlite3 git
```

*(Optional) Zeitzone des Servers einstellen:*

```bash
sudo timedatectl set-timezone Europe/Berlin
timedatectl
```

### Schritt 4. Projekt klonen & Python-Abhängigkeiten installieren

```bash
cd /root
git clone https://github.com/AbathurIT/home-finance-bot.git home_finance_bot
cd /root/home_finance_bot

python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
```

Laden Sie `credentials.json` nach `/root/home_finance_bot/credentials.json` hoch (per `scp`, SFTP oder `nano credentials.json`).

### Schritt 5. `.env`-Datei konfigurieren

Vorlage kopieren, ausfüllen und Zugriffsrechte einschränken:

```bash
cp .env.example .env
nano .env
chmod 600 .env credentials.json
```

| Variable | Beschreibung & Beispiel |
| :--- | :--- |
| `BOT_TOKEN` | Token von `@BotFather` |
| `ADMIN_IDS` | Admin-IDs durch Komma getrennt (`111111111` oder `111111111,222222222`). Zugriff auf `/admin`, Backups & Banner |
| `FAMILY_MEMBERS` | Mitglieder im Format `ID:Name` (`111111111:Mann (Max),222222222:Frau (Anna)`) |
| `FAMILY_PROFILES` | Profile für Apotheke, Ziele, Größen & Dokumente (`Gemeinsam:👨‍👩‍👧,Max:👨,Anna:👩,Kind:👧`) |
| `SPREADSHEET_ID` | Google-Sheets-ID **oder vollständige URL** (ID wird automatisch extrahiert) |
| `GOOGLE_CALENDAR_ID` | Google-Kalender-ID (`...group.calendar.google.com`) **oder Embed-URL** |
| `GOOGLE_CREDENTIALS_FILE` | Pfad zum JSON-Schlüssel des Dienstkontos (Standard: `credentials.json`) |
| `CREDIT_CARDS` | Start-Kreditkarten beim ersten Start (`Karte 1:100000,Karte 2:200000`) |
| `APP_NAME` | Bot-Name auf dem Banner und in `/status` (Standard: `Home Finance Bot`) |
| `TIMEZONE` | Zeitzone für Google Kalender (z. B. `Europe/Berlin`) |
| `BACKUP_HOUR` | Stunde für das nächtliche Backup & Bereinigung, `0`–`23` (Standard: `3`) |

### Schritt 6. Erster Testlauf

Syntax prüfen und Bot manuell starten:

```bash
cd /root/home_finance_bot
venv/bin/python -m py_compile *.py handlers/*.py && echo "✅ Syntax OK"
venv/bin/python main.py
```

1. Der Admin erhält das Start-Banner `v0.5.1-beta` in Telegram.
2. Senden Sie `/start` und `/status` — prüfen Sie, ob **Sheets**, **Calendar** und **SQLite** grüne Häkchen `✅` zeigen.
3. Testlauf mit `Ctrl + C` beenden.

### Schritt 7. 24/7-Betrieb über `systemd` oder Docker

#### Option A: `systemd` (klassischer VPS-Dienst)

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

#### Nützliche Verwaltungs- & Update-Befehle

```bash
# Bot neu starten / stoppen / Live-Logs (systemd)
systemctl restart home_finance_bot
systemctl stop home_finance_bot
journalctl -u home_finance_bot -n 50 -f

# Auf die neueste Version aktualisieren (Docker)
cd /root/home_finance_bot && git pull && docker compose up -d --build
```

## Schnellbefehle in Telegram

| Befehl | Beschreibung |
| :--- | :--- |
| `/start` | Hauptmenü `4 × 2` & Start-Banner |
| `/today` | Morgendlicher Digest & Zeiteinstellung |
| `/buy` | Gemeinsame Einkaufsliste |
| `/menu` | Rezeptbuch, Wochenmenü & Lieblingsgerichte |
| `/home` | Hauspass & Schnellsuche |
| `/sizes` | Kleider- und Schuhgrößen der Familie |
| `/to` | Haushaltswartung |
| `/pack` | Wiederverwendbare Checklisten |
| `/warranty` | Gerätegarantien & Belege |
| `/meters` | Zählerstände |
| `/docs` | Dokumente & Fristen |
| `/birthdays` | Geburtstage & Geschenkideen |
| `/help` | Interaktive Befehlsübersicht |
| `/status` | System-, DB- & Backup-Diagnose |
| `/admin` | Admin-Panel (nur `ADMIN_IDS`) |

## Häufige Probleme & Lösungen

* **Fehler `403` / `404` bei Google Sheets oder Kalender:** prüfen Sie, ob beide APIs in Google Cloud aktiviert sind und die Dienstkonto-E-Mail aus `credentials.json` **Bearbeiter-Rechte** hat.
* **Sprachnachrichten funktionieren nicht:** prüfen Sie, ob `ffmpeg` installiert ist (`ffmpeg -version`).
* **QR-Code-Scan funktioniert nicht:** prüfen Sie, ob `libzbar0` installiert ist (`sudo apt install -y libzbar0`).
* **Bot antwortet einem Nutzer nicht:** prüfen Sie, ob die numerische Telegram-ID in `FAMILY_MEMBERS` oder `ADMIN_IDS` in `.env` steht, und starten Sie den Dienst neu (`systemctl restart home_finance_bot`).

## Technologie-Stack

* **Python 3.11+** · `aiogram 3` · `APScheduler` · `aiosqlite` (WAL-Modus)
* **Google API:** `gspread` (Google Sheets) · `google-api-python-client` (Google Kalender)
* **Medien & Tools:** `Pillow` (Banner & Diagramme) · `pyzbar` (QR-Belege) · `SpeechRecognition` + `ffmpeg` (Spracheingabe)
