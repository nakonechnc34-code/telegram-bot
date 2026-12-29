"""SQL readers for confirmed Sales counts, never infer checkout channel from revenue."""

from decimal import Decimal, InvalidOperation

MAX_CHECK_COUNT = 2147483647


def _validated_count(field):
    # This helper is called only with fixed SQL from the reader. Guard the cast:
    # older imports can hold strings, null, a decimal, or an unexpected payload.
    return f"""(CASE WHEN ({field}) ~ '^[0-9]{{1,10}}([.]0{{1,6}})?$'
        THEN CASE WHEN ({field})::numeric <= {MAX_CHECK_COUNT}
                  THEN ({field})::numeric END END)"""


PAYMENT_CHECKS = (
    "CASE WHEN sr.extra_data::jsonb ? 'check_count' THEN "
    + _validated_count("sr.extra_data::jsonb->>'check_count'")
    + " WHEN sr.extra_data::jsonb ? 'source_restaurant' AND sr.quantity >= 0 THEN sr.quantity END"
)

# Strict saved iiko payment evidence for the manual order diagnostic only.
# The legacy quantity fallback remains unchanged in dashboards and imports.
IIKO_PAYMENT_CHECKS = _validated_count("sr.extra_data::jsonb->>'check_count'")

# Unlike ALL_CHECKS, this is strictly the independent total contribution
# from iiko, not the legacy Excel/payment count fallback.
IIKO_HOUR_CHECKS = _validated_count("sr.extra_data::jsonb->>'iiko_hour_checks_contribution'")


# Hour contributions were matched independently against ungrouped revenue.
# Prefer them for all channels together, including the deliberate zero value
# on later payment rows. They are never a fallback for any payment channel.
ALL_CHECKS = (
    "CASE WHEN sr.extra_data::jsonb ? 'iiko_hour_checks_contribution' THEN "
    + IIKO_HOUR_CHECKS
    + f" ELSE {PAYMENT_CHECKS} END"
)


def _valid_count(value):
    if value is None or type(value) is bool:
        return False
    try:
        number = Decimal(value)
        return number.is_finite() and 0 <= number <= MAX_CHECK_COUNT and number == int(number)
    except (TypeError, ValueError, InvalidOperation, OverflowError):
        return False


def reconcile_stored_channel_groups(groups, channel_methods=None, *, other=False):
    """Revalidate only saved iiko channel counts against whole independent hours.

    Input is the unfiltered local group result for the authorized points/dates.
    Excel-only days remain unchanged. No source request, mutation, residual
    assignment or transfer between hours. Preserve independent all-channel totals.
    """
    rows = [dict(row) for row in groups]
    by_day = {}
    for row in rows:
        by_day.setdefault((row["restaurant_key"], row["day"]), []).append(row)
    for day_rows in by_day.values():
        if not any(row["iiko_rows"] for row in day_rows):
            continue
        by_hour = {}
        for row in day_rows:
            by_hour.setdefault(row["hour"], []).append(row)
        incomplete = False
        for hour, hour_rows in by_hour.items():
            verified = (
                type(hour) is int and 0 <= hour <= 23
                and all(row["row_count"] == row["iiko_rows"] == row["independent_rows"]
                        == row["payment_check_rows"] == 1
                        and _valid_count(row["independent_checks"])
                        and _valid_count(row["payment_checks"]) for row in hour_rows)
                and sum(Decimal(row["independent_checks"]) for row in hour_rows)
                    == sum(Decimal(row["payment_checks"]) for row in hour_rows)
            )
            incomplete |= not verified
            for row in hour_rows:
                row["iiko_hour_verified"] = verified
                if not verified:
                    row["payment_checks"] = None
                    row["payment_check_rows"] = 0
        # A missing payment bucket can belong to any channel. A valid hour
        # is reportable as partial evidence, but no full day/channel total is
        # claimed if another hour on this same point/day was not verified.
        for row in day_rows:
            row["iiko_day_incomplete"] = incomplete
            if channel_methods is not None and incomplete:
                row["checks"] = None
                row["check_rows"] = 0
    if channel_methods is None:
        return rows
    methods = set(channel_methods)
    return [row for row in rows
            if ((row["payment_method"] or "") in methods) != other]
