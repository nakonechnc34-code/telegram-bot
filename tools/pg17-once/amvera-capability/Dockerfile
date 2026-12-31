FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update -o APT::Update::Error-Mode=any && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/diagnostic
COPY --chmod=0444 diagnostic.py ./
RUN sha256sum diagnostic.py > diagnostic.sha256 && chmod 0444 diagnostic.sha256
USER 10004:10004
ENTRYPOINT ["/usr/bin/python3","-I","-B","/opt/diagnostic/diagnostic.py"]
