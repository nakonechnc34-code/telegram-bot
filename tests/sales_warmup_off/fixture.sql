CREATE SCHEMA warmup;
CREATE TABLE warmup.directory(restaurant text COLLATE "C" PRIMARY KEY);
CREATE TABLE warmup.provider(department uuid PRIMARY KEY);
CREATE TABLE warmup.approved(restaurant text COLLATE "C" PRIMARY KEY REFERENCES warmup.directory,
 department uuid NOT NULL UNIQUE REFERENCES warmup.provider);
INSERT INTO warmup.directory SELECT CASE WHEN i=1 THEN 'Ресторан_1' ELSE 'Point_'||i END FROM generate_series(1,18) i;
INSERT INTO warmup.provider SELECT ('00000000-0000-0000-0000-'||lpad(i::text,12,'0'))::uuid FROM generate_series(1,18) i;
INSERT INTO warmup.approved SELECT CASE WHEN i=1 THEN 'Ресторан_1' ELSE 'Point_'||i END,
 ('00000000-0000-0000-0000-'||lpad(i::text,12,'0'))::uuid FROM generate_series(1,18) i;
