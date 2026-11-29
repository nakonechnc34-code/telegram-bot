import pytest
from routes.control import score_check, executable_template


def question(kind, **kwargs):
    return dict(type=kind, weight=5, required=True, text="Пункт", **kwargs)


def definition(*questions):
    return {"sections": [{"questions": list(questions)}]}


def test_mixed_answers_and_inclusive_range():
    d = definition(question("yes_no_na", comment_required=True),
                   question("temperature", lower=-5, upper=5, create_task=True),
                   {"type": "text", "weight": 0, "required": True},
                   {"type": "photo", "weight": 0, "required": True})
    a = {"0:0": {"value": "yes", "comment": "Проверено"},
         "0:1": {"value": "5.0001"}, "0:2": {"value": "Комментарий"},
         "0:3": {"value": "photo"}}
    assert executable_template(d)
    score, violations = score_check(d, a, {"0:3"})
    assert score == 50
    assert [key for key, _ in violations] == ["0:1"]
    a["0:1"]["value"] = "5"
    assert score_check(d, a, {"0:3"}) == (100, [])


@pytest.mark.parametrize("value", [True, float("nan"), "Infinity", "1.00001", "1000001", None, [], {}])
def test_invalid_numeric_answer(value):
    with pytest.raises(ValueError):
        score_check(definition(question("number", lower=0, upper=10)), {"0:0": {"value": value}})


@pytest.mark.parametrize("answer", [{"value": "yes"}, {"value": "yes", "comment": " "}, "yes"])
def test_required_comment(answer):
    with pytest.raises(ValueError, match="comment_required"):
        score_check(definition(question("yes_no_na", comment_required=True)), {"0:0": answer})


def test_photo_must_exist_server_side():
    d = definition({"type": "photo", "weight": 0, "required": True})
    with pytest.raises(ValueError, match="photo_required"):
        score_check(d, {"0:0": {"value": "photo"}})
    assert score_check(d, {"0:0": {"value": "photo"}}, {"0:0"}) == (None, [])


@pytest.mark.parametrize("q", [question("number"), question("temperature", lower=5, upper=2), question("text"),
                                {"type": "photo", "weight": 0, "critical": True}])
def test_invalid_definition_stays_unassignable(q):
    assert not executable_template(definition(q))


def test_legacy_yes_no_still_works():
    assert score_check(definition(question("yes_no_na")), {"0:0": "yes"}) == (100, [])
