FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN apt-get update && apt-get install -y --no-install-recommends \
    xvfb xauth x11-utils x11vnc novnc websockify nginx apache2-utils ca-certificates curl libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir playwright==1.66.1 \
    && playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright
RUN groupadd --gid 10001 collector && useradd --uid 10001 --gid 10001 --create-home collector
WORKDIR /app
COPY utils/yandex_collector_contract.py utils/yandex_ui_poll.py utils/vendor_visible_robot.py utils/vendor_observation_outbox.py utils/vendor_observation_client.py /app/utils/
COPY deploy/vendor-collector/daemon.py deploy/vendor-collector/supervisor.py /app/
EXPOSE 8080
CMD ["python","/app/supervisor.py"]
