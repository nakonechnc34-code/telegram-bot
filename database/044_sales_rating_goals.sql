CREATE TABLE IF NOT EXISTS sales_rating_goal_versions (
    effective_from date PRIMARY KEY,
    starters integer CHECK (starters BETWEEN 1 AND 100000),
    extras integer CHECK (extras BETWEEN 1 AND 100000),
    topping integer CHECK (topping BETWEEN 1 AND 100000),
    lemonades integer CHECK (lemonades BETWEEN 1 AND 100000),
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by bigint NOT NULL
);
