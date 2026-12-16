from routes import core, news_outbox


def test_scheduled_news_outbox_only_when_enabled(monkeypatch):
    statements = []
    seen = []

    class Cursor:
        def execute(self, sql):
            statements.append(sql)

        def fetchall(self):
            return [{"id": 1, "restaurant_key": "local-01"}, {"id": 2, "restaurant_key": None}]

    cur = Cursor()
    monkeypatch.setattr(news_outbox, "enqueue_if_enabled", lambda cursor, event: seen.append((cursor, event)))
    monkeypatch.delenv("WOKKER_NOTIFICATION_OUTBOX_NEWS", raising=False)
    core._auto_publish_scheduled(cur)
    assert len(statements) == 1 and "RETURNING" not in statements[0] and not seen

    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS", "1")
    core._auto_publish_scheduled(cur)
    assert "status = 'scheduled'" in statements[1] and "RETURNING id, restaurant_key" in statements[1]
    assert seen == [
        (cur, news_outbox.Event(news_outbox.Kind.NEWS_PUBLISHED, "news:1", "local-01")),
        (cur, news_outbox.Event(news_outbox.Kind.NEWS_PUBLISHED, "news:2", None)),
    ]
