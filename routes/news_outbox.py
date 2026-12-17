"""Transactional producer for published News. No audience lookup or delivery here."""
from utils.wokker_notification_contract import Event, Kind, event_enabled, enqueue_if_enabled


def enabled():
    return event_enabled(Kind.NEWS_PUBLISHED)


def published(cur, news_id, restaurant_key):
    return enqueue_if_enabled(cur, Event(Kind.NEWS_PUBLISHED, f"news:{news_id}", restaurant_key))
