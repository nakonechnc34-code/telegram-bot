-- Store private integration settings separately from the public restaurant directory.
CREATE TABLE IF NOT EXISTS restaurant_integrations (
    restaurant_key TEXT PRIMARY KEY REFERENCES restaurants(key) ON DELETE CASCADE,
    iiko_name VARCHAR(150),
    iiko_code VARCHAR(40),
    restaurant_email VARCHAR(254),
    CONSTRAINT restaurant_integrations_iiko_pair
        CHECK ((iiko_name IS NULL) = (iiko_code IS NULL)),
    CONSTRAINT restaurant_integrations_nonblank
        CHECK ((iiko_name IS NULL OR btrim(iiko_name) <> '')
           AND (iiko_code IS NULL OR btrim(iiko_code) <> '')
           AND (restaurant_email IS NULL OR btrim(restaurant_email) <> ''))
);
CREATE UNIQUE INDEX IF NOT EXISTS restaurant_integrations_iiko_code_unique
    ON restaurant_integrations (lower(iiko_code)) WHERE iiko_code IS NOT NULL;
