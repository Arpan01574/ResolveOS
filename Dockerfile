FROM ghcr.io/astral-sh/uv:0.10.12 AS uv
FROM python:3.12.13-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH="/app" PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable --no-cache && useradd --system --create-home api
COPY alembic.ini .
COPY migrations/ migrations/
COPY sample_crm/__init__.py sample_crm/diagnose.py sample_crm/
COPY sample_crm/collection_crm/ sample_crm/collection_crm/
COPY sample_crm/README.md sample_crm/
COPY sample_crm/business_docs/operations.md sample_crm/business_docs/requests.md sample_crm/business_docs/
COPY sample_crm/tests/test_window.py sample_crm/tests/
USER api
EXPOSE 8000
CMD ["resolveos", "serve"]
