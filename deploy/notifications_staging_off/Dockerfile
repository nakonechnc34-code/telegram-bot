FROM wokker-portal-staged-off:38c948db987a
USER 0:0
COPY overlay/ /app/
COPY guard.py /opt/notifications-off/guard.py
ENV WOKKER_VENDOR_WORKER_MODE=off WOKKER_VENDOR_PERIODIC_AUTO_PREPARE=0 WOKKER_REVIEW_ALERT_WORKER_MODE=off WOKKER_VENDOR_REVIEW_WORKER=0 WOKKER_RATINGS_SCHEDULE_WORKER_MODE=off WOKKER_YANDEX_RATINGS_WORKER=0 WOKKER_STOPLIST_WORKER_MODE=off PYTHON_DOTENV_DISABLED=1
RUN chmod 0444 /opt/notifications-off/guard.py && chmod -R a+rX /app/scripts /app/routes /app/utils && python -I -B -c "import ast,pathlib; ps=('scripts/review_alert_worker.py','scripts/ratings_schedule_worker.py','scripts/stoplists_worker.py','utils/review_alert_runtime.py','utils/ratings_schedule_runtime.py','utils/vendor_review_worker.py','utils/yandex_db.py','routes/yandex_ratings.py'); [ast.parse((pathlib.Path('/app')/p).read_bytes(),filename=p) for p in ps]"
USER 10003:11003
ENTRYPOINT ["python","-I","-B","/opt/notifications-off/guard.py"]
CMD ["--off"]
