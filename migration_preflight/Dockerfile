# Synthetic client-only candidate; explicit immutable base required per build.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends python3 python3-psycopg2 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 precheck \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin precheck
WORKDIR /opt/migration-preflight
COPY migration_preflight/precheck.py migration_preflight/migration_data_inventory.py ./
COPY certs/supabase-prod-ca-2021.crt ./
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /opt/migration-preflight/supabase-prod-ca-2021.crt' | sha256sum --check --strict \
    && chmod 0444 /opt/migration-preflight/*.py /opt/migration-preflight/*.crt
RUN LC_ALL=C dpkg-query -W -f='${Package}\t${Version}\n' | LC_ALL=C sort | sha256sum \
    && dpkg-query -W python3 python3-psycopg2 ca-certificates libpq5
EXPOSE 8080
USER 10001:10001
ENTRYPOINT ["/usr/bin/python3", "-I", "/opt/migration-preflight/precheck.py"]
CMD []
