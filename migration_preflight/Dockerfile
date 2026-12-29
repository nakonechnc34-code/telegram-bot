# Synthetic client-only candidate; exact observed current Debian13 base.
FROM debian@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends python3=3.13.5-1 python3-psycopg2=2.9.10-1+b1 ca-certificates=20250419+deb13u1 libpq5=17.12-0+deb13u1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 precheck \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin precheck
WORKDIR /opt/migration-preflight
COPY migration_preflight/precheck.py migration_preflight/migration_data_inventory.py ./
COPY certs/supabase-prod-ca-2021.crt ./
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /opt/migration-preflight/supabase-prod-ca-2021.crt' | sha256sum --check --strict \
    && chmod 0444 /opt/migration-preflight/*.py /opt/migration-preflight/*.crt
RUN manifest="$(LC_ALL=C dpkg-query -W -f='${Package}\t${Version}\n' | LC_ALL=C sort | sha256sum | cut -d' ' -f1)" \
    && echo "PACKAGE_MANIFEST_SHA256 $manifest" \
    && test "$manifest" = d7a1845849c62ed6306833b426cd919c0ca32aa6efe4ba6a1998503088fd9abc \
    && dpkg-query -W python3 python3-psycopg2 ca-certificates libpq5
EXPOSE 8080
USER 10001:10001
ENTRYPOINT ["/usr/bin/python3", "-I", "/opt/migration-preflight/precheck.py"]
CMD []
