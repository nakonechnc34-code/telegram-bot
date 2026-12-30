# Synthetic container boundary only; not a production image or Amvera config.
FROM python:3.12-slim
WORKDIR /opt/collector
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN python -m pip install --no-cache-dir psycopg2-binary==2.9.11
COPY utils/modular_iiko_kernel.py utils/modular_iiko_collector.py utils/iiko_sales.py utils/iiko_shared_admission.py utils/iiko_shared_admission_core.py utils/iiko_roster_sync_budget.py utils/iiko_supabase_ca.py utils/dedicated_direct_pg.py ./utils/
COPY scripts/check_iiko_sales_access.py scripts/modular_iiko_collector.py ./scripts/
USER 10001:10001
ENTRYPOINT ["python","-m","scripts.modular_iiko_collector"]
