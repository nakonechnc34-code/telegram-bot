-- Completed guest audits publish evidence immediately within existing access scopes.
-- Preserve prior review history and keep unfinished guest evidence private.
CREATE OR REPLACE FUNCTION control_guest_evidence_public(c control_checks)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT (($1).guest_id IS NULL AND NOT EXISTS (
   SELECT 1 FROM control_template_versions v WHERE v.id=($1).version_id
   AND v.definition->>'category'='mystery_guest'
 )) OR ($1).completed_at IS NOT NULL;
$$;
