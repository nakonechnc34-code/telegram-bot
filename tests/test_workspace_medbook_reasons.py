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
