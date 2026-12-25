# Web Core fixture dependencies (no runtime npm or new Node installation).
FROM node:24.24.0-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS web_core_fixture
WORKDIR /opt/wokker-web-core
COPY web_core_fixture/package.json web_core_fixture/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY web_core_fixture/probe.mjs web_core_fixture/flow.mjs web_core_fixture/flow.py ./

# =====================
# Stage 1: Build (не обязателен, просто установка зависимостей)
# =====================
FROM python:3.11-slim AS base

# Установка системных зависимостей
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl fonts-noto-core libatomic1 xvfb xauth x11-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Копируем только requirements для кэширования Docker
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Isolated non-root Firefox for explicitly armed local resource preflight only.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN pip install --no-cache-dir playwright==1.66.1 \
    && playwright install --with-deps firefox \
    && chmod -R a+rX /ms-playwright \
    && groupadd --gid 10001 collector && useradd --uid 10001 --gid 10001 --create-home collector

# Existing Playwright bundled Node runs only the fixed offline fixture.
COPY --from=web_core_fixture /opt/wokker-web-core /opt/wokker-web-core
# Копируем весь проект
COPY . .

# Public Supabase root, scoped to the dedicated DB connection only.
# Pinned provider bytes; never add to or overwrite the system CA store.
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /app/certs/supabase-prod-ca-2021.crt' | sha256sum --check --strict - \
    && chmod 0444 /app/certs/supabase-prod-ca-2021.crt

# Создаём папку для загрузок
RUN mkdir -p /app/uploads

# Открываем порт
EXPOSE 8080

# Health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8080/api/health || exit 1

# Команда запуска
CMD ["python", "app.py"]
