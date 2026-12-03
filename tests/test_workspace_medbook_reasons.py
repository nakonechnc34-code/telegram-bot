from routes.medbooks import compute_medbook_status, medbook_issue_reasons


def test_medbook_reasons_are_independent_without_changing_general_status():
    refs = [{"id": i, "validity_months": 12} for i in range(1, 5)]
    book = {"doctors": {"2": "01.01.2000", "3": "bad-date", "4": "01.01.2099"}}
    assert medbook_issue_reasons(book, refs, [], []) == ["missing", "expired", "invalid_date"]
    assert compute_medbook_status(book, refs, [], []) == "invalid"


def test_medbook_reasons_empty_for_valid_record():
    refs = [{"id": 1, "validity_months": 12}]
    book = {"doctors": {"1": "01.01.2099"}}
    assert medbook_issue_reasons(book, refs, [], []) == []
    assert compute_medbook_status(book, refs, [], []) == "ok"


def test_medbook_tests_without_expiry_apply_only_to_selected_citizenships():
    ref = {"id": 5, "validity_months": None, "requirement_scope": "selected", "citizenship_ids": [2, 4]}
    for citizenship_id in [None, 1]:
        assert compute_medbook_status({}, [], [ref], [], citizenship_id) == "ok"
        assert medbook_issue_reasons({}, [], [ref], [], citizenship_id) == []
    for citizenship_id in (2, 4):
        assert compute_medbook_status({}, [], [ref], [], citizenship_id) == "invalid"
        assert medbook_issue_reasons({}, [], [ref], [], citizenship_id) == ["missing"]
        assert compute_medbook_status({"tests": {"5": "01.01.2000"}}, [], [ref], [], citizenship_id) == "ok"
        assert medbook_issue_reasons({"tests": {"5": "31.02.2000"}}, [], [ref], [], citizenship_id) == ["invalid_date"]


def test_legacy_tests_stay_required_and_optional_tests_do_not_block_status():
    legacy = {"id": 1, "validity_months": 12, "required": False}
    optional = {"id": 2, "validity_months": 12, "requirement_scope": "optional"}
    assert medbook_issue_reasons({}, [], [legacy, optional], []) == ["missing"]
    assert medbook_issue_reasons({"tests": {"1": "01.01.2099", "2": "01.01.2000"}}, [], [legacy, optional], []) == []


def test_test_reference_validates_scope_ids_and_validity():
    import pytest
    from routes.medbooks import _reference_changes

    changes, ids = _reference_changes({
        "name": " Анализ ", "validity_months": None,
        "requirement_scope": "selected", "citizenship_ids": [4, 2, 4],
    }, "test", creating=True)
    assert changes == {"name": "Анализ", "no_expiry": True, "requirement_scope": "selected", "required": False}
    assert ids == [2, 4]
    for payload in [
        {"validity_months": False}, {"validity_months": 0}, {"validity_months": 121},
        {"requirement_scope": "selected", "citizenship_ids": []},
        {"requirement_scope": "selected", "citizenship_ids": [True]},
        {"requirement_scope": "selected", "citizenship_ids": [2147483648]},
        {"requirement_scope": "all", "citizenship_ids": [1]},
        {"requirement_scope": "legacy"}, {"citizenship_ids": [1]},
    ]:
        with pytest.raises(ValueError):
            _reference_changes(payload, "test")
    with pytest.raises(ValueError):
        _reference_changes({"validity_months": None}, "doctor")
    with pytest.raises(ValueError):
        _reference_changes({"requirement_scope": "optional"}, "vaccine")
