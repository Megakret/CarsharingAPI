FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

COPY src/ ./src/
COPY alembic/ ./alembic/
COPY alembic.ini ./

RUN useradd --system --uid 10001 --user-group app \
    && install -d -o app -g app /app/uploads
USER app

EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
