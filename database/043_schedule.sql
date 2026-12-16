-- Isolated manual scheduling, no writes to Sales or attendance.
CREATE TABLE IF NOT EXISTS schedule_role_rules (
    position_id INTEGER PRIMARY KEY REFERENCES positions(id) ON DELETE RESTRICT,
    hourly_rate NUMERIC(12,2) CHECK (hourly_rate >= 0),
    min_shift_minutes INTEGER NOT NULL DEFAULT 0 CHECK (min_shift_minutes BETWEEN 0 AND 1440),
    max_shift_minutes INTEGER NOT NULL DEFAULT 1440 CHECK (max_shift_minutes BETWEEN 1 AND 1440),
    minimum_present INTEGER NOT NULL DEFAULT 0 CHECK (minimum_present BETWEEN 0 AND 100),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (min_shift_minutes <= max_shift_minutes)
);
CREATE TABLE IF NOT EXISTS schedule_restaurant_settings (
    restaurant_key TEXT PRIMARY KEY REFERENCES restaurants(key) ON DELETE RESTRICT,
    fot_percent NUMERIC(5,2) CHECK (fot_percent BETWEEN 0 AND 100),
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS schedule_restaurant_hours (
    restaurant_key TEXT NOT NULL REFERENCES schedule_restaurant_settings(restaurant_key) ON DELETE CASCADE,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    open_minute INTEGER NOT NULL CHECK (open_minute BETWEEN 0 AND 1439),
    close_minute INTEGER NOT NULL CHECK (close_minute BETWEEN 1 AND 1440),
    CHECK (open_minute < close_minute),
    PRIMARY KEY (restaurant_key,weekday)
);
CREATE TABLE IF NOT EXISTS schedule_days (
    restaurant_key TEXT NOT NULL REFERENCES restaurants(key) ON DELETE RESTRICT,
    work_date DATE NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    shifts JSONB NOT NULL CHECK (jsonb_typeof(shifts) = 'array'),
    updated_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (restaurant_key,work_date)
);
CREATE TABLE IF NOT EXISTS schedule_day_history (
    restaurant_key TEXT NOT NULL REFERENCES restaurants(key) ON DELETE RESTRICT,
    work_date DATE NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    shifts JSONB NOT NULL CHECK (jsonb_typeof(shifts) = 'array'),
    actor_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (restaurant_key,work_date,revision)
);

CREATE TABLE IF NOT EXISTS schedule_company_settings (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0)
);
INSERT INTO schedule_company_settings(singleton) VALUES(TRUE) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS schedule_settings_history (
    id BIGSERIAL PRIMARY KEY,
    scope TEXT NOT NULL CHECK (scope IN ('company','restaurant')),
    target_key TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    before_data JSONB NOT NULL,
    after_data JSONB NOT NULL,
    actor_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(scope,target_key,revision)
);

-- A draft is not a publication; do not backfill existing schedules.
CREATE TABLE IF NOT EXISTS schedule_day_publications (
    restaurant_key TEXT NOT NULL REFERENCES restaurants(key) ON DELETE RESTRICT,
    work_date DATE NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    shifts JSONB NOT NULL CHECK (jsonb_typeof(shifts) = 'array'),
    published_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (restaurant_key,work_date,revision)
);
