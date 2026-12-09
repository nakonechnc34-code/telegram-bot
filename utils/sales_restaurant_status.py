"""Operational directory status shared by Sales readers and import workers."""
CLOSED = ("closed", "temporarily_closed", "temporary_closed")


def active_sql(column="force_status"):
    # column is a trusted schema identifier or an alias written in application code.
    values = ", ".join(f"'{value}'" for value in CLOSED)
    return f"lower(btrim(COALESCE({column}, 'open'))) NOT IN ({values})"
