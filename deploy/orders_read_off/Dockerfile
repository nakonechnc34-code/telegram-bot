# OFF build-only. Independently validate the #1021 local base config ID.
FROM wokker-module-read-staged-off:971-af6f10afa0fc-orders
USER root
COPY --chmod=0644 orders_read_contract.py employee_orders_peer_off.py /lab/
USER 10007:11007
WORKDIR /lab
ENTRYPOINT ["python","-I","-B","/opt/reader-off/guard.py"]
