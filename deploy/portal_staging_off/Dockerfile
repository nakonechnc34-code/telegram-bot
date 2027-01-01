# OFF staging only. Base config ID is verified externally before/after build.
FROM wokker-source-base/python:central-v1 AS deps
COPY wheelhouse/ /wheels/
COPY requirements-locked.txt /wheels/requirements.txt
RUN python -m pip --isolated --disable-pip-version-check install --no-index --no-deps --only-binary=:all: --require-hashes --no-cache-dir --no-compile --find-links=/wheels -r /wheels/requirements.txt && python -m pip --isolated --disable-pip-version-check check

FROM wokker-source-base/python:central-v1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1
COPY --from=deps /usr/local/lib/python3.11/site-packages/ /usr/local/lib/python3.11/site-packages/
WORKDIR /app
COPY app/ /app/
COPY guard.py /opt/portal-off/guard.py
RUN chmod -R a+rX /app && chmod 0444 /opt/portal-off/guard.py && test -f /app/app.py && test -f /app/routes/portal_session.py && test ! -e /app/.env && test ! -e /app/database && test ! -e /app/migrations
USER 10003:11003
ENTRYPOINT ["python","-I","-B","/opt/portal-off/guard.py"]
CMD ["--off"]
