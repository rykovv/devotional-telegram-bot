# devotional-telegram-bot (v2)

Async Spanish devotional Telegram bot powered by **Python 3.15** (`>=3.12`), **python-telegram-bot 22.x**, **SQLAlchemy 2.x** (`psycopg` v3), **Alembic**, and stdlib **`zoneinfo` + `tzdata`** for universal Daylight Saving Time (DST) support across all global timezones.

## Quick Start

1. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Edit .env with your rotated BOT_TOKEN, ADMIN_CHAT_ID, and POSTGRES_PASSWORD
   ```

2. **Run database migrations (Alembic):**
   ```bash
   alembic upgrade head
   ```

3. **Seed devotional, book, study, quiz, Bible, promise, and counsel content:**
   ```bash
   python -m devotional_bot.db.seed
   ```

4. **Run the bot:**
   ```bash
   python -m devotional_bot.main
   ```

   Or via Docker Compose (`python:3.15-slim` + `postgres:17-alpine`):
   ```bash
   docker compose up -d --build
   ```

## Development & Testing

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy src
```
