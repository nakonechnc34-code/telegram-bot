FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/lab
RUN --mount=type=bind,source=requirements.txt,target=/requirements.txt \
    --mount=type=secret,id=proxy_ca,required=true \
    PIP_CERT=/run/secrets/proxy_ca pip install --no-cache-dir -q -r /requirements.txt && \
    install -d -o 10002 -g 11002 -m 2750 /reader
WORKDIR /lab
COPY --chmod=755 . .
USER 10002:11002
CMD ["python", "tests/sales_portal_lab/reader.py"]
