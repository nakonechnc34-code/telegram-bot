from routes.sales import _channel_receipt_coverage


def test_partial_channel_counts_exclude_incomplete_point_and_preserve_unknown():
    def row(point, method, count, known=1):
        return dict(restaurant_key=point, payment_method=method,
                    payment_checks=count, payment_check_rows=known, row_count=1)
    groups = [
        row("a", "Cash", 4), row("a", "Card", 3),
        row("b", "Cash", 2), row("b", "Cash", None, 0),
        row("c", "Delivery", None, 0), row("d", "Kiosk", 0),
    ]
    cov = _channel_receipt_coverage(groups, {
        "Cash": "Зал", "Card": "Зал", "Delivery": "Доставка", "Kiosk": "Киоск"})
    assert cov["Зал"] == dict(confirmed_checks=7, confirmed_points=1, points_with_rows=2)
    assert cov["Доставка"] == dict(confirmed_checks=None, confirmed_points=0, points_with_rows=1)
    assert cov["Киоск"] == dict(confirmed_checks=0, confirmed_points=1, points_with_rows=1)


def test_partial_subtotal_requires_whole_hour_and_independent_check_total():
    def row(point, method, hour, count, total):
        return dict(restaurant_key=point, payment_method=method, day="2026-12-23", hour=hour,
                    payment_checks=count, payment_check_rows=int(count is not None),
                    row_count=1, check_rows=1, checks=total)
    groups = [
        row("a", "Cash", 10, 4, 5), row("a", "Delivery", 10, 1, 0),
        row("a", "Cash", 11, 2, 4), row("a", "Delivery", 11, None, 0),
        row("a", "Cash", 12, 3, 5), row("a", "Delivery", 12, 1, 0),
        row("a", "Cash", 13, None, 2),
    ]
    cov = _channel_receipt_coverage(groups, {"Cash": "Зал", "Delivery": "Доставка"})
    assert cov["Зал"] == dict(confirmed_checks=None, confirmed_points=0, points_with_rows=1,
                              confirmed_partial_checks=4)
    assert cov["Доставка"] == dict(confirmed_checks=None, confirmed_points=0, points_with_rows=1,
                                   confirmed_partial_checks=1)


def test_incomplete_point_without_channel_rows_is_separately_unassessed():
    # Keep rows/points_with_rows truthful and preserve the verified lower bound.
    groups = [
        dict(restaurant_key="a", payment_method="cash", day="2026-12-27", hour=11,
             payment_checks=None,payment_check_rows=0,row_count=1,check_rows=1,checks=7,
             iiko_day_incomplete=True,iiko_hour_verified=False),
        dict(restaurant_key="b",payment_method="kiosk",day="2026-12-27",hour=10,
             payment_checks=2,payment_check_rows=1,row_count=1,check_rows=1,checks=2,
             iiko_hour_verified=True),
    ]
    cov=_channel_receipt_coverage(groups,{"cash":"Зал","kiosk":"Киоск"})
    assert cov["Киоск"]==dict(confirmed_checks=2,confirmed_points=1,points_with_rows=1,unassessed_points=1)
    assert cov["Зал"]==dict(confirmed_checks=None,confirmed_points=0,points_with_rows=1)
    # A selected channel may already have filtered away point a entirely.
    filtered=_channel_receipt_coverage(groups[1:],{"kiosk":"Киоск"},incomplete_points={"a"})
    assert filtered["Киоск"]==cov["Киоск"]
