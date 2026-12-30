# CI-only generated, allowlisted build context. Never a real WOKKER image.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
FROM base AS dbbase
RUN python -m pip install --no-cache-dir psycopg2-binary==2.9.11
COPY utils/modular_iiko_kernel.py ./utils/
COPY fixture_common.py ./
FROM dbbase AS collector
COPY utils/modular_iiko_collector.py utils/iiko_sales.py utils/iiko_shared_admission.py utils/iiko_shared_admission_core.py utils/iiko_roster_sync_budget.py utils/iiko_supabase_ca.py utils/dedicated_direct_pg.py ./utils/
COPY scripts/check_iiko_sales_access.py scripts/modular_iiko_collector.py ./scripts/
COPY collector_fixture.py ./
USER 10001:10001
CMD ["python","collector_fixture.py","serve"]
FROM dbbase AS sales
COPY utils/modular_sales_kernel.py ./utils/
COPY sales_fixture.py ./
USER 10002:11002
CMD ["python","sales_fixture.py","serve"]
FROM base AS portal
COPY portal_fixture.py smoke_client.py ./
USER 10003:10003
CMD ["python","portal_fixture.py"]
FROM base AS smoke
COPY smoke_client.py ./
USER 10004:10004
CMD ["python","smoke_client.py","home"]
