import time
from unittest.mock import Mock, call

import pytest

from scripts import sales_telegram_demo as demo


def message(nonce, now, kind="private", chat_id=41, sender=41):
    return {"message": {"text": f"/start {nonce}", "chat": {"type": kind, "id": chat_id},
                        "from": {"id": sender, "is_bot": False}, "date": now}}


def test_markers_and_ranking():
    assert [demo.marker(n, 15) for n in (None, 0, 1, 4, 5, 13, 14, 15)] == [
        " 🆘", " 🆘", " ⚠️", " ⚠️", "", "", " ✅", " ✅"]
    output = demo.render_report()
    assert output.index("16 шт.") < output.index("6 шт.", output.index("Топпинг"))
    assert "Демо" in output and "<b>Нет данных</b> 🆘" in output
    assert "Москва Сити — <b>16 шт.</b> ✅" in output
    assert "Сити ·" not in output
    names = demo.example_names(["  Сити  ", "Полное & длинное название ресторана", "Москва Сити"])
    assert names == ("Москва Сити", "Полное & длинное название ресторана")
    assert "Полное &amp; длинное название ресторана —" in demo.render_report(names)
    assert "Нет активных ресторанов" in demo.render_report(())


def test_private_opt_in_only():
    now, nonce = 100, 'token'
    rejected = [message(nonce, now, "supergroup", -61), message(nonce, now, sender=52),
                message(nonce, now - 1), message("unrelated", now)]
    with pytest.raises(demo.DemoError):
        demo.find_recipient(rejected, nonce, now, now)
    assert demo.find_recipient([*rejected, message(nonce, now)], nonce, now, now) == 41
    with pytest.raises(demo.DemoError):
        demo.find_recipient([message(nonce, now), message(nonce, now, chat_id=52, sender=52)], nonce, now, now)


def test_one_post_only(tmp_path):
    api = Mock()
    state = tmp_path / "demo.json"
    link = demo.prepare(api, state)
    nonce = link.split("=", 1)[-1]
    api.call.side_effect = [[message(nonce, int(time.time()))],
                            {"message_id": 1, "chat": {"id": 41, "type": "private"}}]
    assert "отправлен" in demo.send(api, state)
    assert api.call.call_args_list == [call("getUpdates", timeout=0, limit=100),
        call("sendMessage", chat_id=41, text=demo.render_report(), parse_mode="HTML")]
    with pytest.raises(demo.DemoError, match="Попытка"):
        demo.send(api, state)
    assert api.call.call_count == 2


def test_no_retry_on_uncertain_send(tmp_path):
    api = Mock()
    state = tmp_path / "demo.json"
    nonce = demo.prepare(api, state).split("=", 1)[-1]
    api.call.side_effect = [[message(nonce, int(time.time()))], demo.DemoError("таймаут")]
    with pytest.raises(demo.DemoError, match="таймаут"):
        demo.send(api, state)
    with pytest.raises(demo.DemoError, match="Попытка"):
        demo.send(api, state)
    assert api.call.call_count == 2


@pytest.mark.parametrize("username,webhook", [("other_bot", ""), (demo.BOT, "https://example.test")])
def test_unexpected_identity_or_webhook_never_prepares(tmp_path, username, webhook):
    api = demo.Telegram("123:dummy")
    api.call = Mock(side_effect=[{"username": username}, {"url": webhook}])
    with pytest.raises(demo.DemoError):
        demo.prepare(api, tmp_path / "demo.json")
    assert not list(tmp_path.iterdir())
