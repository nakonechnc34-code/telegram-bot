# Build only from the generated, allowlisted context.
FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/lab
RUN --mount=type=bind,source=requirements.txt,target=/requirements.txt \
    --mount=type=secret,id=proxy_ca,required=true \
    PIP_CERT=/run/secrets/proxy_ca pip install --no-cache-dir -q -r /requirements.txt && \
    install -d -o 10002 -g 11002 -m 2750 /reader
WORKDIR /lab
COPY --chmod=755 . .
ARG REVISION
LABEL org.opencontainers.image.revision=$REVISION
USER 10004:10004
ENTRYPOINT ["python","-m","services"]
