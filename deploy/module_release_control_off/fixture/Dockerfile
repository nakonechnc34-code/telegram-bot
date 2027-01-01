# Only synthetic isolated fixture. Never deploy this image.
FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
ARG MODULE
ARG RELEASE
ARG HEALTH=ok
ARG SOURCE_COMMIT
LABEL org.opencontainers.image.revision=${SOURCE_COMMIT} org.wokker.fixture.module=${MODULE} org.wokker.fixture.release=${RELEASE}
ENV FIXTURE_MODULE=${MODULE} FIXTURE_RELEASE=${RELEASE} FIXTURE_HEALTH=${HEALTH} PYTHONDONTWRITEBYTECODE=1
COPY health_fixture.py /opt/fixture.py
USER 10003:11003
ENTRYPOINT ["python","-I","-B","/opt/fixture.py"]
HEALTHCHECK --interval=1s --timeout=2s --retries=2 CMD ["python","-I","-B","/opt/fixture.py","--probe"]
