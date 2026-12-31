FROM wokker-source-base/postgres:central-v1 AS ledger
RUN test "$(id -u postgres)" = 999 && postgres --version | grep -q '^postgres (PostgreSQL) 17\.12 ' && \
    ! getent passwd 10011 && echo 'iikocollector:x:10011:10011::/nonexistent:/usr/sbin/nologin' >> /etc/passwd && \
    echo "iikosocket:x:10011:postgres" >> /etc/group
COPY gate.sh gate.sql pg_hba.conf pg_ident.conf /opt/gate/
USER 999:999
ENTRYPOINT ["/bin/sh","/opt/gate/gate.sh"]
CMD ["serve"]

FROM wokker-source-base/python:central-v1 AS deps
COPY wheels/ /wheels/
COPY requirements.txt /wheels/
RUN python -I -c 'import sys; assert sys.version_info[:3] == (3,11,18)' && \
    python -I -m pip --isolated --disable-pip-version-check install --target=/deps --no-index --no-deps \
    --no-cache-dir --no-compile --only-binary=:all: --require-hashes --find-links=/wheels -r /wheels/requirements.txt

FROM wokker-source-base/python:central-v1 AS collector
COPY --from=deps /deps/ /usr/local/lib/python3.11/site-packages/
WORKDIR /opt/core
COPY core/ ./
USER 10011:10011
ENTRYPOINT ["python","-I","-B","off.py"]
CMD []
