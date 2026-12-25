"""Synthetic-only challenge/response contract; never imported by WOKKER runtime.

No network, source login, production credentials, real order data or send.
A real adapter would need separate authorization, an independently verified
visible UI snapshot and a mutually authenticated channel. This fixture does
not prove any of those prerequisites.
"""
import copy
import hashlib
import hmac
import json
import re
import secrets

import pytest

from utils.vendor_observation_outbox import clean_comment

TTL_SECONDS=120
HEX=re.compile(r"[0-9a-f]{64}")
FIXTURE_POINT=re.compile(r"fixture-point-[0-9]{2}")
FIXTURE_ORDER=re.compile(r"261225-00000[0-9]{2}")


class InvalidFixture(ValueError):
    pass


def canonical(value):
    try:return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
    except (ValueError,TypeError,RecursionError):raise InvalidFixture("invalid_fixture") from None


def require_hash(value):
    if type(value) is not str or not HEX.fullmatch(value):raise InvalidFixture("digest")


def require_candidate(value):
    if (type(value) is not dict or set(value)!={"restaurant_key","order_number","rating","display_day"}
        or type(value["restaurant_key"]) is not str or not FIXTURE_POINT.fullmatch(value["restaurant_key"])
        or type(value["order_number"]) is not str or not FIXTURE_ORDER.fullmatch(value["order_number"])
        or type(value["rating"]) is not int or not 1<=value["rating"]<=5
        or value["display_day"]!="2026-12-25"):
        raise InvalidFixture("synthetic_candidate")


def seal(key,domain,value):
    return hmac.new(key,domain+b"\x00"+canonical(value),hashlib.sha256).hexdigest()


def open_seal(key,domain,sealed):
    if type(sealed) is not dict or set(sealed)!={"payload","mac"}:raise InvalidFixture("invalid_seal")
    require_hash(sealed["mac"])
    if not hmac.compare_digest(sealed["mac"],seal(key,domain,sealed["payload"])):raise InvalidFixture("invalid_seal")
    return sealed["payload"]


def wrapped(key,domain,payload):
    # Copy to separate the fixture operator, source, and receiver memory.
    return {"payload":copy.deepcopy(payload),"mac":seal(key,domain,payload)}


class SyntheticCommentChallenge:
    """One outstanding request, two ephemeral fixture keys, no replay.

    Instance lifetime is deliberately local; restart does not preserve a
    challenge and this component exposes no production API or fallback.
    """
    def __init__(self):
        self._request_key=secrets.token_bytes(32)
        self._response_key=secrets.token_bytes(32)
        self._active=None

    def issue(self,decision,snapshot,scope,candidate,now):
        if self._active is not None or type(now) is not int or now<0:
            raise InvalidFixture("not_ready")
        for value in (decision,snapshot,scope):require_hash(value)
        require_candidate(candidate)
        payload={"version":"synthetic-v1","nonce":secrets.token_hex(32),
                 "issued_at":now,"expires_at":now+TTL_SECONDS,
                 "decision":decision,"snapshot":snapshot,"scope":scope,
                 "candidate":copy.deepcopy(candidate)}
        challenge=wrapped(self._request_key,b"fixture-challenge",payload)
        self._active=challenge["mac"]
        return challenge

    def _challenge(self,challenge,now):
        value=open_seal(self._request_key,b"fixture-challenge",challenge)
        if (type(now) is not int or value["version"]!="synthetic-v1"
            or value["expires_at"]-value["issued_at"]!=TTL_SECONDS
            or not value["issued_at"]<=now<value["expires_at"]):
            raise InvalidFixture("expired")
        return value

    def respond(self,challenge,synthetic_card,observed_snapshot,observed_scope,now):
        value=self._challenge(challenge,now)
        # Production would independently derive these two digests from the
        # complete rendered snapshot and authorized source, not a caller.
        if (observed_snapshot!=value["snapshot"] or observed_scope!=value["scope"]
            or type(synthetic_card) is not dict
            or set(synthetic_card)!={"candidate","state","comment"}):
            raise InvalidFixture("mismatch")
        require_candidate(synthetic_card["candidate"])
        if canonical(synthetic_card["candidate"])!=canonical(value["candidate"]):
            raise InvalidFixture("mismatch")
        state=synthetic_card["state"];raw=synthetic_card["comment"]
        if state=="absent" and raw is None:comment=None
        elif state=="visible" and type(raw) is str:
            try:comment=clean_comment(raw)
            except ValueError:raise InvalidFixture("comment") from None
            if comment is None:raise InvalidFixture("comment")
        else:raise InvalidFixture("unknown")
        payload={"challenge_mac":challenge["mac"],"decision":value["decision"],
                 "snapshot":observed_snapshot,"scope":observed_scope,
                 "candidate":copy.deepcopy(value["candidate"]),"state":state,
                 "comment":comment}
        return wrapped(self._response_key,b"fixture-response",payload)

    def consume(self,challenge,response,now):
        active=self._active
        self._active=None # Any receive attempt burns this one-shot challenge.
        value=self._challenge(challenge,now)
        if active is None or not hmac.compare_digest(active,challenge["mac"]):
            raise InvalidFixture("not_active")
        proof=open_seal(self._response_key,b"fixture-response",response)
        required={"challenge_mac","decision","snapshot","scope","candidate","state","comment"}
        if (type(proof) is not dict or set(proof)!=required
            or proof["challenge_mac"]!=active
            or any(canonical(proof[k])!=canonical(value[k]) for k in ("decision","snapshot","scope","candidate"))):
            raise InvalidFixture("mismatch")
        if proof["state"]=="absent" and proof["comment"] is None:pass
        elif (proof["state"]=="visible" and type(proof["comment"]) is str
              and clean_comment(proof["comment"])==proof["comment"] and proof["comment"]):pass
        else:raise InvalidFixture("unknown")
        # No delivery action or durable mutation. This is only test evidence.
        return {"decision":proof["decision"],"candidate":copy.deepcopy(proof["candidate"]),
                "state":proof["state"],"comment":proof["comment"]}


DECISION="a"*64;SNAPSHOT="b"*64;SCOPE="c"*64
CANDIDATE={"restaurant_key":"fixture-point-01","order_number":"261225-0000001","rating":2,"display_day":"2026-12-25"}


def setup_fixture():
    fixture=SyntheticCommentChallenge()
    challenge=fixture.issue(DECISION,SNAPSHOT,SCOPE,CANDIDATE,100)
    return fixture,challenge


def card(state="visible",comment="Synthetic <test> guest@example.invalid"):
    return {"candidate":copy.deepcopy(CANDIDATE),"state":state,"comment":comment}


@pytest.mark.parametrize("state,text,expected",[("visible","Synthetic <test> guest@example.invalid","Synthetic <test> [контакт скрыт]"),("absent",None,None)])
def test_accept_and_never_repeat(state,text,expected):
    fixture,challenge=setup_fixture()
    response=fixture.respond(challenge,card(state,text),SNAPSHOT,SCOPE,101)
    assert fixture.consume(challenge,response,102)=={"decision":DECISION,"candidate":CANDIDATE,"state":state,"comment":expected}
    with pytest.raises(InvalidFixture):fixture.consume(challenge,response,103)


@pytest.mark.parametrize("state,text",[("unknown",None),("visible",""),("visible"," "*10),("visible","x"*8001),("absent","unexpected")])
def test_unknown_never_claims(state,text):
    fixture,challenge=setup_fixture()
    with pytest.raises(InvalidFixture):fixture.respond(challenge,card(state,text),SNAPSHOT,SCOPE,101)


@pytest.mark.parametrize("field,value",[("restaurant_key","fixture-point-02"),("order_number","261225-0000002"),("rating",5),("rating",True),("display_day","2026-12-24")])
def test_card_must_be_exact(field,value):
    fixture,challenge=setup_fixture()
    different=card()
    different["candidate"][field]=value
    with pytest.raises(InvalidFixture):fixture.respond(challenge,different,SNAPSHOT,SCOPE,101)


@pytest.mark.parametrize("snapshot,scope",[("d"*64,SCOPE),(SNAPSHOT,"d"*64)])
def test_complete_snapshot_scope_required(snapshot,scope):
    fixture,challenge=setup_fixture()
    with pytest.raises(InvalidFixture):fixture.respond(challenge,card(),snapshot,scope,101)


@pytest.mark.parametrize("now",[99,220,221])
def test_no_stale_or_future_challenge(now):
    fixture,challenge=setup_fixture()
    with pytest.raises(InvalidFixture):fixture.respond(challenge,card(),SNAPSHOT,SCOPE,now)


def test_late_response_rejected_and_burned():
    fixture,challenge=setup_fixture()
    response=fixture.respond(challenge,card(),SNAPSHOT,SCOPE,219)
    with pytest.raises(InvalidFixture):fixture.consume(challenge,response,220)
    with pytest.raises(InvalidFixture):fixture.consume(challenge,response,219)


@pytest.mark.parametrize("changed",["decision","snapshot","scope","nonce","expires_at"])
def test_tampered_challenge(changed):
    fixture,challenge=setup_fixture()
    challenge["payload"][changed]="tampered"
    with pytest.raises(InvalidFixture):fixture.respond(challenge,card(),SNAPSHOT,SCOPE,101)


@pytest.mark.parametrize("changed",["decision","snapshot","scope","candidate","state","comment","challenge_mac"])
def test_tampered_response_is_invalid_and_burns(changed):
    fixture,challenge=setup_fixture()
    original=fixture.respond(challenge,card(),SNAPSHOT,SCOPE,101)
    changed_response=copy.deepcopy(original)
    changed_response["payload"][changed]="tampered"
    with pytest.raises(InvalidFixture):fixture.consume(challenge,changed_response,102)
    with pytest.raises(InvalidFixture):fixture.consume(challenge,original,102)


def test_other_instance_and_reissued_slot_cannot_replay():
    fixture,challenge=setup_fixture()
    original=fixture.respond(challenge,card(),SNAPSHOT,SCOPE,101)
    other,_=setup_fixture()
    with pytest.raises(InvalidFixture):other.consume(challenge,original,102)
    assert fixture.consume(challenge,original,102)["candidate"]==CANDIDATE
    replacement=fixture.issue(DECISION,SNAPSHOT,SCOPE,CANDIDATE,103)
    with pytest.raises(InvalidFixture):fixture.consume(replacement,original,104)


def test_reject_nonfixture_restaurant_and_unbounded_parallel_challenge():
    fixture,challenge=setup_fixture()
    with pytest.raises(InvalidFixture):fixture.issue(DECISION,SNAPSHOT,SCOPE,CANDIDATE,101)
    fresh=SyntheticCommentChallenge()
    with pytest.raises(InvalidFixture):fresh.issue(DECISION,SNAPSHOT,SCOPE,dict(CANDIDATE,restaurant_key="real"),101)


@pytest.mark.parametrize("changes",[
    {"candidate":dict(CANDIDATE,rating=1)},{"state":"unknown","comment":None},
    {"state":"visible","comment":"email guest@example.invalid"},
])
def test_valid_fixture_signature_is_not_sufficient(changes):
    fixture,challenge=setup_fixture()
    original=fixture.respond(challenge,card(),SNAPSHOT,SCOPE,101)
    payload=dict(original["payload"],**changes)
    signed=wrapped(fixture._response_key,b"fixture-response",payload)
    with pytest.raises(InvalidFixture):fixture.consume(challenge,signed,102)
    with pytest.raises(InvalidFixture):fixture.consume(challenge,original,102)


def test_same_candidate_new_snapshot_is_not_same_decision():
    fixture,challenge=setup_fixture()
    original=fixture.respond(challenge,card(),SNAPSHOT,SCOPE,101)
    fixture.consume(challenge,original,102)
    successor=fixture.issue(DECISION,"d"*64,SCOPE,CANDIDATE,103)
    assert successor["payload"]["nonce"]!=challenge["payload"]["nonce"]
    with pytest.raises(InvalidFixture):fixture.consume(successor,original,104)
