FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/lab PYTHON_DOTENV_DISABLED=1
WORKDIR /lab
COPY requirements.txt .
RUN pip install --no-cache-dir -q -r requirements.txt && install -d -o 10002 -g 11002 -m 2750 /reader
COPY . .
USER 10002:11002
ENTRYPOINT ["python","-m","deploy.sales_history_pilot_off.integration.exercise"]
