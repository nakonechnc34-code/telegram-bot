FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN --mount=type=secret,id=proxy_ca,mode=0444 \
    set -eu; if [ -f /run/secrets/proxy_ca ]; then \
      sed -i 's|http://|https://|g' /etc/apt/sources.list.d/debian.sources; \
      echo 'Acquire::https::CaInfo "/run/secrets/proxy_ca";' > /etc/apt/apt.conf.d/99build; fi; \
    apt-get update -o APT::Update::Error-Mode=any; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends age python3 openssl; \
    rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/99build
WORKDIR /opt/files
COPY --chmod=0444 files.py once.py ./
USER 10004:10004
ENTRYPOINT ["python3","-I","-B","files.py"]
