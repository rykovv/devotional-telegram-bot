FROM python:3.15-alpine AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Create non-root user (Alpine busybox syntax)
RUN addgroup -S app && adduser -S -G app app

# Install dependencies first for optimal Docker layer caching
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# Copy application assets and Alembic migrations
COPY alembic.ini ./
COPY alembic ./alembic
COPY files ./files

RUN chown -R app:app /app
USER app

EXPOSE 8080

CMD ["python", "-m", "devotional_bot.main"]
