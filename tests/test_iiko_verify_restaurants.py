"""Synthetic tests: reviewed Cloud IDs, never a name-only deployment map."""
import pytest

from scripts import wokker_iiko_verify_restaurants as bridge


def uid(n):
    return f"00000000-0000-4000-8000-{n:012x}"


WOKKER = [("a", "006", "Ереван Плаза"), ("b", "7", "Беляево")]
IIKO = [(uid(1), "Ереван   Плаза"), (uid(2), "Беляево")]


def test_preview_never_emits_name_match_into_map():
    preview, verified = bridge.proposal(WOKKER, IIKO[::-1])
    assert verified == []
    assert preview[0]["candidate_organization_id"] == uid(1)
    assert preview[0]["status"] == "review_required"


def test_explicit_department_id_can_be_proposed_but_rms_id_is_ignored():
    tree = [{"type":"DEPARTMENT","code":"006","name":"Ереван Плаза",
             "organizationId":uid(1),"iikoUid":uid(9)},
            {"type":"DEPARTMENT","code":"7","name":"Беляево","iikoUid":uid(2)}]
    rows = bridge.tree_rows(tree)
    assert rows == [("006", uid(1), "Ереван Плаза")]
    preview, verified = bridge.proposal(WOKKER, IIKO, tree_evidence=rows)
    assert verified == []
    assert [row["status"] for row in preview] == ["tree_code_candidate", "review_required"]


def test_conflicting_tree_and_duplicate_names_do_not_pair():
    preview, _ = bridge.proposal(WOKKER, IIKO + [(uid(3), "Беляево")],
                                 tree_evidence=[("006", uid(2), "Ереван Плаза")])
    assert [row["candidate_organization_id"] for row in preview] == [None, None]


@pytest.mark.parametrize("bad_bridge", [
    [("a", "6", uid(1), uid(4))],
    [("a", "006", uid(8), uid(4))],
    [("a", "006", uid(1), uid(4)), ("b", "7", uid(1), uid(5))],
])
def test_reviewed_bridge_rejects_changed_code_unknown_org_and_reuse(bad_bridge):
    with pytest.raises(ValueError):
        bridge.proposal(WOKKER, IIKO, bad_bridge)


def test_reviewed_bridge_emits_only_explicit_reviewed_rows():
    preview, verified = bridge.proposal(WOKKER, IIKO, [("a", "006", uid(1), uid(4))])
    assert [row["status"] for row in preview] == ["reviewed", "review_required"]
    assert verified == [("a", uid(1), uid(4))]
