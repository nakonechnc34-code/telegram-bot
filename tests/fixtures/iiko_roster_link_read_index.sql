-- Separate explicit migration candidate; not an auto-startup migration.
CREATE INDEX roster_link_point_lookup
 ON wokker_review_private.roster_link_review(base_digest,point_key,staff_id);
