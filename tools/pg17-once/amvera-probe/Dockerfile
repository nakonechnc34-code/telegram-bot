FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS build
RUN apt-get update -o APT::Update::Error-Mode=any && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
COPY bootstrap.c /src/bootstrap.c
RUN gcc -O2 -Wall -Wextra -Werror -fstack-protector-strong -static -o /bootstrap /src/bootstrap.c

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update -o APT::Update::Error-Mode=any && apt-get install -y --no-install-recommends python3 postgresql-client-17 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/probe
COPY --from=build --chmod=0555 /bootstrap ./bootstrap
COPY --chmod=0444 once.py probe_adapter.py ./
USER 10004:10004
ENTRYPOINT ["/opt/probe/bootstrap"]
