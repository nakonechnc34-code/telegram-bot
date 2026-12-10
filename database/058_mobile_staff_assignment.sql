-- The primary restaurant is still the existing anchor for role/territorial access.
-- Additional work locations are not authorization grants.
ALTER TABLE users ADD COLUMN IF NOT EXISTS additional_restaurant_keys text[] NOT NULL DEFAULT '{}'::text[]
    CHECK (cardinality(additional_restaurant_keys) <= 30 AND
        (cardinality(additional_restaurant_keys) = 0 OR COALESCE(restaurant_key,'') <> ''
         AND NOT office_employee AND NOT (restaurant_key = ANY(additional_restaurant_keys))));
