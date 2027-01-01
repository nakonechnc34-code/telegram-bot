# Exact reviewed full WOKKER source+dependencies image required.
ARG WOKKER_SOURCE_IMAGE
FROM ${WOKKER_SOURCE_IMAGE}
WORKDIR /app
COPY deploy/admin_service_off/ /app/deploy/admin_service_off/
USER 10009:11009
ENTRYPOINT ["python","-I","-B","/app/deploy/admin_service_off/runtime.py"]
