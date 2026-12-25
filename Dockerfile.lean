# Locked offline Web Core fixture dependencies.
FROM node:24.24.0-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS web_core_fixture
WORKDIR /opt/wokker-web-core
COPY web_core_fixture/package.json web_core_fixture/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY web_core_fixture/probe.mjs web_core_fixture/flow.mjs web_core_fixture/flow.py ./

# Lean application runtime. Full Firefox diagnostics keeps its own Playwright.
# The offline fixture uses Node from the already pinned fixture image.
FROM python:3.11-slim AS runtime_dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl fonts-noto-core libatomic1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN groupadd --gid 10001 collector && useradd --uid 10001 --gid 10001 --create-home collector

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8080/api/health || exit 1
CMD ["python", "app.py"]

# Explicit lean production profile: no browser packages or Python driver.
FROM runtime_dependencies AS application
COPY --from=web_core_fixture /opt/wokker-web-core /opt/wokker-web-core
COPY --from=web_core_fixture /usr/local/bin/node /opt/wokker-node/node
RUN chmod 0555 /opt/wokker-node /opt/wokker-node/node
COPY . .
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /app/certs/supabase-prod-ca-2021.crt' | sha256sum --check --strict - \
    && chmod 0444 /app/certs/supabase-prod-ca-2021.crt \
    && mkdir -p /app/uploads

