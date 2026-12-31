# Disposable connected-build/disconnected-test toolchain; never a runtime image.
FROM postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57
USER root
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
 docker.io docker-cli docker-compose docker-buildx containerd runc python3 python3-venv git \
 openssl util-linux iptables ca-certificates bash coreutils tar gzip && rm -rf /var/lib/apt/lists/*
RUN dockerd --version | grep -Eq '^Docker version 26\.1\.5\+dfsg1,' && \
 docker compose version --short | grep -Eq '^v?2\.26\.1-4$' && docker buildx version
RUN python3 -m venv /opt/build-env && /opt/build-env/bin/pip install -q cryptography pyyaml pip-audit
ENTRYPOINT ["/bin/bash"]
