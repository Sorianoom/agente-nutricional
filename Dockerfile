FROM python:3.13-slim
WORKDIR /app

# Node.js y npm: el Agent SDK invoca el CLI de Claude Code por debajo.
RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs npm \
    && rm -rf /var/lib/apt/lists/*
RUN npm install -g @anthropic-ai/claude-code

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH="/app/.venv/bin:$PATH"

COPY app ./app
COPY db ./db
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
