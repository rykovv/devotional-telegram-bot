# devotional-telegram-bot (v2)

Async Spanish devotional Telegram bot powered by **Python 3.15** (`>=3.12`), **python-telegram-bot 22.x**, **FastAPI** (Telegram Mini App), **SQLAlchemy 2.x** (`psycopg` v3), **Alembic**, and stdlib **`zoneinfo` + `tzdata`** for universal Daylight Saving Time (DST) support across all global timezones.

## Quick Start (Local Dev Bot Testing)

1. **Create `.env` for your dev bot:**
   ```bash
   cp .env.example .env
   ```
   Set:
   - `BOT_TOKEN=<your dev bot token>`
   - `ADMIN_CHAT_ID=<your telegram user id>`
   - `ENVIRONMENT=test`
   - `DATABASE_URL=sqlite+aiosqlite:///./dev_local.db` (or local Postgres URL)
   - Optional for local browser-only Mini App preview without Telegram: `WEBAPP_DEV_USER_ID=<your telegram user id>`

2. **Install & initialize database + content:**
   ```bash
   pip install -e ".[dev]"
   alembic upgrade head
   python -m devotional_bot.db.seed
   ```

3. **Run the bot + Mini App locally:**
   ```bash
   python -m devotional_bot.main
   ```
   - Native Bot UI is immediately active in Telegram (chat menu commands + inline `/start`, `/ajustar`, `/estado`, `/baja`, `/cuestionario`).
   - Mini App preview is available at `http://localhost:8080/app`.
   - To test the **real Telegram Mini App inside Telegram** with your dev bot before production:
     ```bash
     cloudflared tunnel --url http://localhost:8080
     ```
     Copy the temporary `https://....trycloudflare.com` URL into `WEBAPP_URL=https://....trycloudflare.com/app` in `.env` and restart `python -m devotional_bot.main`. The bot automatically registers `MenuButtonWebApp` (`⚙️ Ajustes`)!

## Production Server Deployment (Automatic HTTPS via Caddy — No Custom Domain Required)

Telegram Mini Apps require HTTPS. If you don't own a domain, point a free hostname to your server's public IP (e.g. [DuckDNS](https://www.duckdns.org) or `sslip.io` like `203-0-113-10.sslip.io`), then:

1. Set in `.env`:
   ```env
   ENVIRONMENT=production
   WEBAPP_DOMAIN=yourbot.duckdns.org
   WEBAPP_URL=https://yourbot.duckdns.org/app
   ```
2. Open ports `80` and `443` on your server firewall.
3. Launch Postgres 17 + Bot + Caddy (auto Let's Encrypt TLS):
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
   docker compose exec bot alembic upgrade head
   docker compose exec bot python -m devotional_bot.db.seed
   ```

## Development & Automated Tests

```bash
pytest -v
ruff check src tests
mypy src
```
