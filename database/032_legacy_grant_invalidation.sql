-- An approved link must not become active again after a material is changed.
ALTER TABLE protected_legacy_upload_audit ALTER COLUMN actor_id DROP NOT NULL;
ALTER TABLE protected_legacy_upload_audit DROP CONSTRAINT IF EXISTS protected_legacy_upload_audit_action_check;
ALTER TABLE protected_legacy_upload_audit ADD CONSTRAINT protected_legacy_upload_audit_action_check
    CHECK (action IN ('approve', 'revoke', 'auto_revoke'));
ALTER TABLE protected_legacy_upload_audit DROP CONSTRAINT IF EXISTS legacy_audit_actor_check;
ALTER TABLE protected_legacy_upload_audit ADD CONSTRAINT legacy_audit_actor_check
    CHECK ((action = 'auto_revoke' AND actor_id IS NULL) OR
           (action IN ('approve', 'revoke') AND actor_id IS NOT NULL));

CREATE OR REPLACE FUNCTION invalidate_legacy_material_grants() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    WITH revoked AS (
        DELETE FROM protected_legacy_upload_grants
        WHERE material_kind = TG_ARGV[0] AND material_id = OLD.id
        RETURNING filename, material_kind, material_id
    )
    INSERT INTO protected_legacy_upload_audit(actor_id,filename,material_kind,material_id,action)
    SELECT NULL,filename,material_kind,material_id,'auto_revoke' FROM revoked;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION invalidate_legacy_course_grants() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    WITH revoked AS (
        DELETE FROM protected_legacy_upload_grants g
        USING academy_lessons l
        WHERE g.material_kind = 'academy' AND g.material_id = l.id AND l.course_id = OLD.id
        RETURNING g.filename,g.material_kind,g.material_id
    )
    INSERT INTO protected_legacy_upload_audit(actor_id,filename,material_kind,material_id,action)
    SELECT NULL,filename,material_kind,material_id,'auto_revoke' FROM revoked;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS legacy_news_change ON news;
CREATE TRIGGER legacy_news_change AFTER UPDATE ON news FOR EACH ROW
WHEN (OLD.image_url IS DISTINCT FROM NEW.image_url OR OLD.status IS DISTINCT FROM NEW.status
      OR OLD.restaurant_key IS DISTINCT FROM NEW.restaurant_key)
EXECUTE FUNCTION invalidate_legacy_material_grants('news');
DROP TRIGGER IF EXISTS legacy_news_delete ON news;
CREATE TRIGGER legacy_news_delete AFTER DELETE ON news FOR EACH ROW
EXECUTE FUNCTION invalidate_legacy_material_grants('news');

DROP TRIGGER IF EXISTS legacy_standard_change ON standards;
CREATE TRIGGER legacy_standard_change AFTER UPDATE ON standards FOR EACH ROW
WHEN (OLD.file_url IS DISTINCT FROM NEW.file_url OR OLD.image_url IS DISTINCT FROM NEW.image_url
      OR OLD.status IS DISTINCT FROM NEW.status OR OLD.restaurant_key IS DISTINCT FROM NEW.restaurant_key)
EXECUTE FUNCTION invalidate_legacy_material_grants('standard');
DROP TRIGGER IF EXISTS legacy_standard_delete ON standards;
CREATE TRIGGER legacy_standard_delete AFTER DELETE ON standards FOR EACH ROW
EXECUTE FUNCTION invalidate_legacy_material_grants('standard');

DROP TRIGGER IF EXISTS legacy_lesson_change ON academy_lessons;
CREATE TRIGGER legacy_lesson_change AFTER UPDATE ON academy_lessons FOR EACH ROW
WHEN (OLD.content IS DISTINCT FROM NEW.content OR OLD.course_id IS DISTINCT FROM NEW.course_id)
EXECUTE FUNCTION invalidate_legacy_material_grants('academy');
DROP TRIGGER IF EXISTS legacy_lesson_delete ON academy_lessons;
CREATE TRIGGER legacy_lesson_delete AFTER DELETE ON academy_lessons FOR EACH ROW
EXECUTE FUNCTION invalidate_legacy_material_grants('academy');

DROP TRIGGER IF EXISTS legacy_course_change ON academy_courses;
CREATE TRIGGER legacy_course_change AFTER UPDATE ON academy_courses FOR EACH ROW
WHEN (OLD.is_published IS DISTINCT FROM NEW.is_published)
EXECUTE FUNCTION invalidate_legacy_course_grants();
