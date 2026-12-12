FROM ghcr.io/astral-sh/uv:0.10.12 AS uv
FROM python:3.12.13-slim-bookworm AS base
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-dev --no-cache

FROM base AS evaluator
RUN uv sync --locked --no-install-project --no-cache
COPY evaluation_fixtures/crm/verifier.py /check.py
USER 10001:10001
ENTRYPOINT ["python","-I","/check.py"]

FROM base AS runner
USER 10001:10001
CMD ["python","-m","sample_crm.collection_crm","serve","--container"]

FROM runner AS crm
COPY sample_crm/ sample_crm/
