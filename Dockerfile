# Reviewer UI + CLIs. The entrypoint bootstraps roles, migrates, loads sample data, then
# starts Streamlit. Configuration comes only from environment variables (no .env is copied).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir uv==0.13.10

WORKDIR /app

# Dependencies first (cached layer), then the project itself.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY sql ./sql
COPY app ./app
COPY data ./data
COPY .streamlit ./.streamlit
COPY docker/entrypoint.sh /entrypoint.sh
RUN uv sync --frozen --no-dev

RUN useradd --create-home triage && chown -R triage /app
USER triage

EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --retries=6 \
    CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://localhost:8501/_stcore/health').read()!=b'ok')"

ENTRYPOINT ["sh", "/entrypoint.sh"]
