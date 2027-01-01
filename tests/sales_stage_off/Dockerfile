# Disposable exact Debian toolchain for disconnected CI only, not project runtime.
FROM postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57
USER root
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    docker.io docker-cli docker-compose containerd runc python3 git \
    util-linux iptables ca-certificates bash coreutils tar gzip && rm -rf /var/lib/apt/lists/*
RUN dockerd --version | grep -Eq '^Docker version 26\.1\.5\+dfsg1,' && \
    docker compose version --short | grep -Eq '^v?2\.26\.1-4$'
ENTRYPOINT ["/bin/bash"]
