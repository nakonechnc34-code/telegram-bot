# Source-only rehearsal; fixed LOCAL tags for the two verified amd64 base image IDs.
# The build driver checks their official digest/config before and after each build.
FROM wokker-source-base/python:central-v1 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1
WORKDIR /lab

FROM base AS probe
RUN install -d -o 10002 -g 11002 -m 2750 /reader
COPY app/tests/central_entry_off/probe.py .
USER 10002:11002
ENTRYPOINT ["python","-I","probe.py"]
CMD ["4"]

FROM probe AS candidate
CMD ["8"]

FROM base AS portal-deps
COPY wheelhouse/ /wheels/
COPY locked-requirements.txt /wheels/requirements.txt
RUN python -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir --no-compile --no-deps --only-binary=:all: --require-hashes --find-links=/wheels -r /wheels/requirements.txt && python -m pip --isolated --disable-pip-version-check check

FROM base AS portal
COPY --from=portal-deps /usr/local/lib/python3.11/site-packages/ /usr/local/lib/python3.11/site-packages/
COPY app/ .
COPY app/tests/central_entry_off/portal.py app/tests/central_entry_off/check.py ./
USER 10003:11002
ENTRYPOINT ["python","portal.py"]
CMD ["portal"]

FROM wokker-source-base/postgres:central-v1 AS db
COPY pg-off /usr/local/bin/pg-off
ENTRYPOINT ["/usr/local/bin/pg-off"]
