-- Retain CONTROL 2.0 per-user drafts, and support typed answers/comments in 3.2.
ALTER TABLE control_check_drafts ADD COLUMN IF NOT EXISTS draft_payload JSONB;
-- The global revision serializes edits/photos on the check, but payloads remain private.
UPDATE control_checks c SET draft_revision=GREATEST(c.draft_revision,d.revision)
FROM (SELECT check_id,MAX(revision) AS revision FROM control_check_drafts GROUP BY check_id) d
WHERE c.id=d.check_id AND c.completed_at IS NULL AND c.draft_revision<d.revision;
-- The completed report replaces all unfinished personal drafts atomically.
CREATE OR REPLACE FUNCTION control_clear_completed_private_drafts() RETURNS trigger
LANGUAGE plpgsql AS $clear_drafts$
BEGIN
 IF OLD.completed_at IS NULL AND NEW.completed_at IS NOT NULL THEN
  DELETE FROM control_check_drafts WHERE check_id=NEW.id;
 END IF;
 RETURN NEW;
END;
$clear_drafts$;
DROP TRIGGER IF EXISTS control_clear_private_drafts_on_completion ON control_checks;
CREATE TRIGGER control_clear_private_drafts_on_completion AFTER UPDATE OF completed_at
ON control_checks FOR EACH ROW EXECUTE FUNCTION control_clear_completed_private_drafts();
