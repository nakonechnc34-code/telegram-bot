# Only the module-specific allowlist assembled by containers.sh.
FROM python:3.11-slim
RUN python -m pip install --no-cache-dir --only-binary=:all: psycopg2-binary==2.9.13
WORKDIR /off
COPY utils/ /off/utils/
COPY deploy/attendance_schedule_read_off/ /off/deploy/attendance_schedule_read_off/
ENV PYTHONPATH=/off PYTHONDONTWRITEBYTECODE=1
ARG READER_UID
USER ${READER_UID}
ENTRYPOINT ["python", "-B", "/off/deploy/attendance_schedule_read_off/worker.py"]
