CREATE TABLE IF NOT EXISTS timesheet_cell_edits (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL,
    work_date DATE NOT NULL,
    old_restaurant TEXT,
    new_restaurant TEXT,
    actor_id BIGINT NOT NULL,
    actor_name TEXT NOT NULL,
    reason TEXT,
    before_cell JSONB,
    after_cell JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS idx_timesheet_cell_edits_lookup
    ON timesheet_cell_edits (user_id, work_date, id DESC);

CREATE OR REPLACE FUNCTION log_timesheet_cell_edit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    actor TEXT := nullif(current_setting('wokker.timesheet_edit_actor', true), '');
    before_edit JSONB;
    after_edit JSONB;
    home TEXT;
BEGIN
    IF actor IS NULL THEN
        RETURN NULL;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        before_edit := jsonb_build_object('hours',OLD.hours,'status',OLD.status,
            'restaurant',OLD.restaurant_key,'start',OLD.start_time,'end',OLD.end_time);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        after_edit := jsonb_build_object('hours',NEW.hours,'status',NEW.status,
            'restaurant',NEW.restaurant_key,'start',NEW.start_time,'end',NEW.end_time);
    END IF;
    IF before_edit IS NOT DISTINCT FROM after_edit THEN
        RETURN NULL;
    END IF;
    SELECT restaurant_key INTO home FROM users WHERE user_id=COALESCE(NEW.user_id,OLD.user_id);
    INSERT INTO timesheet_cell_edits
        (user_id,work_date,old_restaurant,new_restaurant,actor_id,actor_name,reason,before_cell,after_cell)
    SELECT COALESCE(NEW.user_id,OLD.user_id), COALESCE(NEW.work_date,OLD.work_date),
        CASE WHEN before_edit IS NOT NULL THEN COALESCE(OLD.restaurant_key,home) END,
        CASE WHEN after_edit IS NOT NULL THEN COALESCE(NEW.restaurant_key,home) END,
        actor::bigint, COALESCE(u.full_name,actor), nullif(current_setting('wokker.timesheet_edit_reason', true),''),
        before_edit,after_edit
    FROM users u WHERE u.user_id=actor::bigint;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS timesheet_cell_edit_log ON timesheet_records;
CREATE TRIGGER timesheet_cell_edit_log AFTER INSERT OR UPDATE OR DELETE ON timesheet_records
FOR EACH ROW EXECUTE FUNCTION log_timesheet_cell_edit();
