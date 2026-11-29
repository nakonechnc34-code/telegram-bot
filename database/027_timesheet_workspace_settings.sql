CREATE TABLE IF NOT EXISTS timesheet_workspace_settings (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    name TEXT NOT NULL DEFAULT 'WOKKER · Табель 2.0' CHECK (length(btrim(name)) BETWEEN 1 AND 65),
    default_month DATE CHECK (default_month IS NULL OR EXTRACT(DAY FROM default_month)=1),
    suggestions BOOLEAN NOT NULL DEFAULT TRUE,
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision>=0)
);
INSERT INTO timesheet_workspace_settings(singleton) VALUES(TRUE) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS timesheet_workspace_history (
    revision INTEGER PRIMARY KEY,
    actor_id BIGINT NOT NULL,
    before_data JSONB NOT NULL,
    after_data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
