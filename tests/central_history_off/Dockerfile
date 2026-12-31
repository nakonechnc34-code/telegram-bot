FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/lab PYTHON_DOTENV_DISABLED=1
WORKDIR /lab
COPY wheels/ /wheels/
COPY locked-requirements.txt /wheels/requirements.txt
RUN pip --isolated --disable-pip-version-check install --no-index --no-cache-dir --no-compile --no-deps --only-binary=:all: --require-hashes --find-links=/wheels -r /wheels/requirements.txt && pip --isolated --disable-pip-version-check check && install -d -o 10002 -g 11002 -m 2750 /reader
COPY app/ .
USER 10003:11002
ENTRYPOINT ["python","/lab/tests/central_history_off/exercise.py"]
