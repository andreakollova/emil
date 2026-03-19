# Emil — Setup Guide

## 1. Vytvorenie PostgreSQL databázy na Render.com

1. Prihlás sa na [render.com](https://render.com)
2. Klikni **New +** → **PostgreSQL**
3. Vyplň:
   - **Name:** `emil-db`
   - **Database:** `emil`
   - **User:** `emil`
   - **Plan:** Free
4. Klikni **Create Database**
5. Po vytvorení skopíruj **Internal Database URL** (použiješ ju ako `DATABASE_URL`)

---

## 2. Spustenie SQL migrácie

Po vytvorení databázy spusti migračný skript.

### Možnosť A — cez Render Shell (odporúčané)

1. V Render dashboarde otvor tvoju databázu
2. Klikni na záložku **Connect** → **PSQL Command**
3. Skopíruj príkaz a spusti ho v termináli:
   ```bash
   psql "postgresql://emil:PASSWORD@HOST/emil"
   ```
4. V psql konzole spusti:
   ```sql
   \i migrations/001_init.sql
   ```

### Možnosť B — cez lokálny psql

```bash
psql "postgresql://emil:PASSWORD@HOST/emil" -f migrations/001_init.sql
```

### Možnosť C — automatické migrácie pri štarte

Flask SQLAlchemy vytvorí tabuľky automaticky pri prvom spustení cez `db.create_all()` v `app.py`. SQL skript je k dispozícii pre manuálnu kontrolu alebo reset databázy.

---

## 3. Lokálne spustenie (development)

```bash
# Nainštaluj závislosti
pip install -r requirements.txt

# Skopíruj .env.example
cp .env.example .env
# Vyplň hodnoty v .env

# Spusti web app
python app.py

# Spusti background worker (v samostatnom termináli)
python worker.py
```

---

## 4. Deploy na Render.com

### Možnosť A — cez render.yaml (odporúčané)

1. Pushni kód na GitHub
2. V Render: **New +** → **Blueprint** → vyber repozitár
3. Render automaticky vytvorí oba services (web + worker) podľa `render.yaml`
4. Nastav environment variables ktoré majú `sync: false`:
   - `OPENAI_API_KEY`
   - `SMTP_PASSWORD`
   - `IMAP_PASSWORD`
   - `SLACK_BOT_TOKEN`
   - `SLACK_WEBHOOK_URL`
   - `SLACK_SIGNING_SECRET`
   - `SERPAPI_KEY`
   - `DASHBOARD_PASSWORD`
   - `APP_URL` (napr. `https://emil-web.onrender.com`)

### Možnosť B — manuálny deploy

1. **Web service:**
   - Type: Web Service
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app --workers 2 --bind 0.0.0.0:$PORT --timeout 120`

2. **Worker service:**
   - Type: Background Worker
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `python worker.py`

---

## 5. Slack integrácia

### Krok 1 — Incoming Webhook (notifikácie)
1. V Slack App Settings → **Incoming Webhooks** → zapni
2. **Add New Webhook to Workspace** → vyber kanál `#emil-notifications`
3. Skopíruj URL → nastav ako `SLACK_WEBHOOK_URL`

### Krok 2 — Slash commands (/emil)
1. V Slack App Settings → **Slash Commands** → **Create New Command**
2. Command: `/emil`
3. Request URL: `https://YOUR-APP.onrender.com/slack/events`
4. Short Description: `Emil email outreach system`
5. Usage Hint: `status | pause | resume | send [počet]`

### Krok 3 — Bot Token a Signing Secret
- **Bot Token:** Settings → OAuth & Permissions → Bot User OAuth Token → `SLACK_BOT_TOKEN`
- **Signing Secret:** Settings → Basic Information → Signing Secret → `SLACK_SIGNING_SECRET`

---

## 6. Environment variables — prehľad

| Premenná | Popis |
|---|---|
| `OPENAI_API_KEY` | OpenAI API kľúč |
| `SMTP_HOST` | mail.active24.com |
| `SMTP_PORT` | 465 |
| `SMTP_USER` | treningy@sportqo.sk |
| `SMTP_PASSWORD` | Heslo k emailu |
| `IMAP_HOST` | mail.active24.com |
| `IMAP_PORT` | 993 |
| `IMAP_USER` | treningy@sportqo.sk |
| `IMAP_PASSWORD` | Heslo k emailu (rovnaké ako SMTP) |
| `SLACK_BOT_TOKEN` | xoxb-... |
| `SLACK_WEBHOOK_URL` | https://hooks.slack.com/... |
| `SLACK_CHANNEL` | #emil-notifications |
| `SLACK_SIGNING_SECRET` | Z Slack App Settings |
| `SERPAPI_KEY` | Z serpapi.com |
| `DATABASE_URL` | postgresql://... (z Render) |
| `DASHBOARD_PASSWORD` | Heslo pre dashboard (admin) |
| `SECRET_KEY` | Náhodný reťazec pre Flask session |
| `APP_URL` | URL tvojej aplikácie na Render |

---

## 7. Prvé kroky po deploy

1. Otvor dashboard: `https://YOUR-APP.onrender.com`
2. Prihlás sa: `admin` / `DASHBOARD_PASSWORD`
3. Nastav **Dátum začiatku warm-up** v Nastaveniach
4. Spusti scraper manuálne (Nastavenia → Spustiť scraper)
5. Skontroluj výsledky v záložke Scraper
6. Zapni **Automatické odosielanie** v Nastaveniach
7. Prvý email odošli manuálne cez tlačidlo "Spusti outreach"

---

## 8. Architektúra

```
Render Web Service (emil-web)
  └── Flask app (app.py)
      ├── /dashboard  — prehľad kontaktov
      ├── /queue      — schvaľovanie emailov
      ├── /scraper    — výsledky scrapera
      ├── /settings   — konfigurácia
      └── /slack/events — Slack slash commands

Render Background Worker (emil-worker)
  └── worker.py
      └── APScheduler
          ├── Každých 60s  — IMAP check (nové emaily)
          ├── Každých 15m  — odoslanie schválených emailov
          ├── Pondelok 08:19 — scraper
          ├── Každý deň 08:05 — generovanie follow-upov
          └── Každý deň 09:00 — daily outreach + Slack brief

Shared PostgreSQL (emil-db)
  ├── contacts
  ├── emails
  ├── email_queue
  ├── scraped_sites
  ├── settings
  └── agent_logs
```
