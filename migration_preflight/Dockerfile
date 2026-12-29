# Build requires an explicitly selected base-image digest; not root/Amvera default.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-psycopg2 age ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/migration-preflight
COPY migration_preflight/precheck.py migration_preflight/migration_data_inventory.py ./
COPY certs/supabase-prod-ca-2021.crt ./
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /opt/migration-preflight/supabase-prod-ca-2021.crt' | sha256sum --check --strict \
    && chmod 0444 /opt/migration-preflight/*.py /opt/migration-preflight/*.crt
USER postgres
ENTRYPOINT ["/usr/bin/python3", "-I", "/opt/migration-preflight/precheck.py"]
CMD []
