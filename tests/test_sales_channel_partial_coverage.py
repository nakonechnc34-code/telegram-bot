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
