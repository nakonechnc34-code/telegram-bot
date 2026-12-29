# Standalone exact tested base; not root/Amvera default.
FROM postgres@sha256:b05ed042e6779f57c6a9b67eb475035c254a7ac8b6dfb1280491aa5bd83da3b8
RUN apt-get update && apt-get install -y --no-install-recommends python3=3.11.2-1+b1 python3-psycopg2=2.9.10-1.pgdg120+1 age=1.1.1-1+b3 ca-certificates=20250419~deb12u2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/migration-preflight
COPY migration_preflight/precheck.py migration_preflight/migration_data_inventory.py ./
COPY certs/supabase-prod-ca-2021.crt ./
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /opt/migration-preflight/supabase-prod-ca-2021.crt' | sha256sum --check --strict \
    && chmod 0444 /opt/migration-preflight/*.py /opt/migration-preflight/*.crt
RUN manifest="$(LC_ALL=C dpkg-query -W -f='${Package}\t${Version}\n' | LC_ALL=C sort | sha256sum | cut -d' ' -f1)" \
    && echo "PACKAGE_MANIFEST_SHA256 $manifest" \
    && test "$manifest" = b9cc60e332697e83d148f01f3de2fd7e6472eca2d5abe125bc5515064aca1504
EXPOSE 8080
USER postgres
ENTRYPOINT ["/usr/bin/python3", "-I", "/opt/migration-preflight/precheck.py"]
CMD []
