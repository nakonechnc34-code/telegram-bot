import asyncio
from pathlib import Path
from uuid import uuid4

from utils.wokker_notification_private_pipe import Handoff,bind_private_pipe


def test_private_single_frame_child_ack_and_timeout_not_a_retry(capsys):
    script=Path(__file__).with_name("wokker_notification_fake_pipe_child.py").resolve()
    handoff=bind_private_pipe(script)
    assert asyncio.run(handoff(uuid4().hex)) is Handoff.CHILD_ACK
    assert asyncio.run(handoff("a"*4097)) is Handoff.UNKNOWN
    assert asyncio.run(handoff("a"*24+"\n"+"b"*24)) is Handoff.UNKNOWN
    assert asyncio.run(bind_private_pipe(script,deadline=.15)("synthetic_timeout_"+uuid4().hex)) is Handoff.UNKNOWN
    assert capsys.readouterr()==("","")
