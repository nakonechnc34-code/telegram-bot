FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS base
RUN --mount=type=secret,id=proxy_ca,mode=0444 \
    set -eu; if [ -f /run/secrets/proxy_ca ]; then \
      sed -i 's|http://|https://|g' /etc/apt/sources.list.d/debian.sources; \
      echo 'Acquire::https::CaInfo "/run/secrets/proxy_ca";' > /etc/apt/apt.conf.d/99build; fi; \
    apt-get update -o APT::Update::Error-Mode=any; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends age python3 postgresql-client-17; \
    rm -rf /var/lib/apt/lists/*
ENV PATH="/usr/lib/postgresql/17/bin:/usr/bin:/bin"
WORKDIR /opt/once
ENTRYPOINT ["python3","-I","-B","once.py"]

FROM base AS lab
RUN --mount=type=secret,id=proxy_ca,mode=0444 \
    mkdir -p /etc/postgresql-common && echo 'create_main_cluster = false' > /etc/postgresql-common/createcluster.conf && \
    apt-get update -o APT::Update::Error-Mode=any && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends postgresql-17 openssl && \
    /usr/sbin/useradd -u 10004 -M -s /usr/sbin/nologin verifier && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/99build
USER 10004:10004
COPY --chmod=0444 once.py catalog.sql verify.py ./
ENTRYPOINT ["python3","-I","-B","verify.py"]

FROM base AS sender
RUN rm -f /etc/apt/apt.conf.d/99build
USER 10004:10004
COPY --chmod=0444 once.py catalog.sql ./
