FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1
WORKDIR /lab

FROM base AS probe
RUN install -d -o 10002 -g 11002 -m 2750 /reader
COPY --chmod=555 tests/central_entry_off/probe.py .
USER 10002:11002
ENTRYPOINT ["python","-I","probe.py"]
CMD ["4"]

FROM probe AS candidate
CMD ["8"]

FROM base AS portal
RUN --mount=type=bind,source=requirements.txt,target=/requirements.txt \
    pip install --no-cache-dir -q --upgrade pip 'setuptools>=84.1.0' wheel -r /requirements.txt
COPY --chmod=755 . .
COPY --chmod=555 tests/central_entry_off/portal.py tests/central_entry_off/check.py ./
USER 10003:11002
ENTRYPOINT ["python","portal.py"]
CMD ["portal"]

FROM postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57 AS db
COPY --chmod=755 pg-off.sh /usr/local/bin/pg-off
ENTRYPOINT ["/usr/local/bin/pg-off"]
