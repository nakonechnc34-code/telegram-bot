-- Guest evidence is private until a human reviewer confirms the exact content revision.
-- Original scores, answers and photos are not rewritten.
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS guest_evidence_revision BIGINT NOT NULL DEFAULT 0;
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS guest_evidence_reviewed_revision BIGINT;
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS guest_evidence_reviewed_at TIMESTAMPTZ;
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS guest_evidence_reviewed_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL;

CREATE OR REPLACE FUNCTION control_guest_evidence_public(c control_checks)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT (($1).guest_id IS NULL AND NOT EXISTS (
   SELECT 1 FROM control_template_versions v WHERE v.id=($1).version_id
   AND v.definition->>'category'='mystery_guest'
 )) OR (($1).completed_at IS NOT NULL AND ($1).guest_evidence_reviewed_at IS NOT NULL
       AND ($1).guest_evidence_reviewed_revision IS NOT DISTINCT FROM ($1).guest_evidence_revision);
$$;

CREATE OR REPLACE FUNCTION control_guest_evidence_check_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (NEW.answers,NEW.guest_id,NEW.version_id,NEW.completed_at) IS DISTINCT FROM
    (OLD.answers,OLD.guest_id,OLD.version_id,OLD.completed_at) THEN
   NEW.guest_evidence_revision := OLD.guest_evidence_revision+1;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS control_guest_evidence_check_revision ON control_checks;
CREATE TRIGGER control_guest_evidence_check_revision BEFORE UPDATE OF answers,guest_id,version_id,completed_at
ON control_checks FOR EACH ROW EXECUTE FUNCTION control_guest_evidence_check_revision();

CREATE OR REPLACE FUNCTION control_guest_evidence_photo_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE check_key BIGINT;
BEGIN
 IF TG_TABLE_NAME='control_check_photos' THEN
   check_key := NEW.check_id;
 ELSE
   SELECT check_id INTO check_key FROM control_tasks WHERE id=NEW.task_id;
 END IF;
 UPDATE control_checks SET guest_evidence_revision=guest_evidence_revision+1 WHERE id=check_key;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS control_guest_evidence_photo_revision ON control_check_photos;
CREATE TRIGGER control_guest_evidence_photo_revision AFTER INSERT OR UPDATE ON control_check_photos
FOR EACH ROW EXECUTE FUNCTION control_guest_evidence_photo_revision();
DROP TRIGGER IF EXISTS control_guest_evidence_photo_revision ON control_task_photos;
CREATE TRIGGER control_guest_evidence_photo_revision AFTER INSERT OR UPDATE ON control_task_photos
FOR EACH ROW EXECUTE FUNCTION control_guest_evidence_photo_revision();

-- Correction comments are part of the reviewed evidence, not just status transitions.
CREATE OR REPLACE FUNCTION control_guest_evidence_history_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE check_key BIGINT;
BEGIN
 IF TG_OP='UPDATE' THEN
   IF (NEW.task_id,NEW.details->>'comment') IS NOT DISTINCT FROM
      (OLD.task_id,OLD.details->>'comment') THEN RETURN NEW; END IF;
 ELSE
   IF COALESCE(NEW.details->>'comment','')='' THEN RETURN NEW; END IF;
 END IF;
 SELECT check_id INTO check_key FROM control_tasks WHERE id=NEW.task_id;
 UPDATE control_checks SET guest_evidence_revision=guest_evidence_revision+1 WHERE id=check_key;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS control_guest_evidence_history_revision ON control_task_history;
CREATE TRIGGER control_guest_evidence_history_revision AFTER INSERT OR UPDATE ON control_task_history
FOR EACH ROW EXECUTE FUNCTION control_guest_evidence_history_revision();
