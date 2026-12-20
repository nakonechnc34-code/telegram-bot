"""SQL readers for confirmed Sales counts, never infer checkout channel from revenue."""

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

# Hour contributions were matched independently against ungrouped revenue.
# Prefer them for all channels together, including the deliberate zero value
# on later payment rows. They are never a fallback for any payment channel.
ALL_CHECKS = (
    "CASE WHEN sr.extra_data::jsonb ? 'iiko_hour_checks_contribution' THEN "
    + _validated_count("sr.extra_data::jsonb->>'iiko_hour_checks_contribution'")
    + f" ELSE {PAYMENT_CHECKS} END"
)
